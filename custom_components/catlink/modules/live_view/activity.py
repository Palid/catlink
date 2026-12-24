"""Notices something entering the litter box from the camera's undecoded video."""

from __future__ import annotations

from bisect import bisect_left, insort
from collections import deque
from collections.abc import Callable

from .depacketiser import VideoFrame

START_CODE = b"\x00\x00\x01"
NAL_TRAIL_R = 1
NAL_VPS = 32
NAL_SPS = 33
NAL_PPS = 34
HEADER_BYTES = 24

PROFILE_MAIN = 1
CHROMA_420 = 1
POC_LSB_BITS = 10
SLICE_P = 1
QP_BASE = 26
QP_MAX = 51

FAST_FRAMES = 15
BASELINE_START_MS = 32_000
BASELINE_END_MS = 2_000
WARM_UP_MS = 10_000
COOL_DOWN_MS = 60_000
MAX_GAP_MS = 2_000
QP_STEP = 3.0


class _Bits:
    """Reads a NAL unit's fields; ValueError past the end, from the negative shift."""

    def __init__(self, unit: bytes) -> None:
        """Start after the two-byte NAL header, without emulation prevention."""
        payload = unit[2:].replace(b"\x00\x00\x03", b"\x00\x00")
        self._value = int.from_bytes(payload, "big")
        self._left = 8 * len(payload)

    def u(self, size: int) -> int:
        """Read an unsigned field of a fixed size."""
        self._left -= size
        return self._value >> self._left & (1 << size) - 1

    def ue(self) -> int:
        """Read an unsigned Exp-Golomb field."""
        zeros = 0
        while not self.u(1):
            zeros += 1
        return (1 << zeros) - 1 + self.u(zeros)

    def skip_ue(self, count: int) -> None:
        """Pass over unsigned Exp-Golomb fields."""
        for _ in range(count):
            self.ue()

    def se(self) -> int:
        """Read a signed Exp-Golomb field."""
        code = self.ue()
        return (code + 1) // 2 if code & 1 else -(code // 2)


def _nal_type(unit: bytes) -> int:
    """Return a NAL unit's type."""
    return unit[0] >> 1 & 0x3F


def _leading_units(access_unit: bytes) -> list[bytes]:
    """Return the NAL units up to the first slice, which is cut to its header."""
    units = []
    start = access_unit.find(START_CODE)
    while start != -1 and start + 3 < len(access_unit):
        start += 3
        is_slice = _nal_type(access_unit[start : start + 1]) < NAL_VPS
        limit = start + HEADER_BYTES if is_slice else len(access_unit)
        end = access_unit.find(START_CODE, start + 2, limit)
        unit = access_unit[start : end if end != -1 else limit]
        if end != -1:
            # The zeros belong to the next start code, not to this unit.
            unit = unit[:2] + unit[2:].rstrip(b"\x00")
        units.append(unit)
        if is_slice:
            break
        start = end
    return units


def _sps_fits(sps: _Bits) -> bool:
    """Return whether an SPS implies the slice header that slice_qp reads."""
    sps.u(4)
    if sps.u(3):
        return False
    sps.u(1)
    profile_space, _, profile = sps.u(2), sps.u(1), sps.u(5)
    sps.u(88)  # compatibility and constraint flags, level
    sps.ue()
    # The Main profile also rules out the extensions that add slice header fields.
    if (profile_space, profile, sps.ue()) != (0, PROFILE_MAIN, CHROMA_420):
        return False
    sps.skip_ue(2)
    if sps.u(1):
        sps.skip_ue(4)
    sps.skip_ue(2)
    poc_lsb_bits = sps.ue() + 4
    sps.u(1)
    sps.skip_ue(9)
    if sps.u(1) and sps.u(1):
        return False
    sps.u(1)
    adaptive_offset, pcm = sps.u(1), sps.u(1)
    reference_sets, long_term, temporal_mvp = sps.ue(), sps.u(1), sps.u(1)
    return (
        poc_lsb_bits,
        adaptive_offset,
        pcm,
        reference_sets,
        long_term,
        temporal_mvp,
    ) == (POC_LSB_BITS, 0, 0, 0, 0, 1)


def _pps_fits(pps: _Bits) -> bool:
    """Return whether a PPS implies the slice header that slice_qp reads."""
    pps.skip_ue(2)
    pps.u(1)
    output_flag, extra_bits = pps.u(1), pps.u(3)
    pps.u(1)
    cabac_init, references = pps.u(1), pps.ue()
    pps.ue()
    init_qp = pps.se()
    pps.u(2)
    if pps.u(1):
        pps.ue()
    pps.skip_ue(2)
    pps.u(1)
    weighted = pps.u(1)
    return (output_flag, extra_bits, cabac_init, references, init_qp, weighted) == (
        0,
        0,
        1,
        0,
        0,
        0,
    )


_FITS = {NAL_SPS: _sps_fits, NAL_PPS: _pps_fits}


def _fits(unit: bytes) -> bool:
    """Return whether a parameter set is whole and implies the known layout."""
    try:
        return _FITS[_nal_type(unit)](_Bits(unit))
    except ValueError:
        return False


def slice_qp(access_unit: bytes) -> int | None:
    """Return the QP of an Annex-B P frame's first slice, or None if unreadable.

    Only valid while the stream's SPS and PPS imply the layout read here.
    """
    units = _leading_units(access_unit)
    if not units or _nal_type(units[-1]) != NAL_TRAIL_R:
        return None
    header = _Bits(units[-1])
    try:
        first_slice, _, slice_type = header.u(1), header.ue(), header.ue()
        if not first_slice or slice_type != SLICE_P:
            return None
        header.u(POC_LSB_BITS)
        # More than one reference picture would add fields further on.
        if (header.u(1), header.ue(), header.ue()) != (0, 1, 0):
            return None
        header.ue()
        header.u(2)
        if header.u(1):
            return None
        header.u(1)
        header.ue()
        qp = QP_BASE + header.se()
    except ValueError:
        return None
    return qp if 0 <= qp <= QP_MAX else None


class ActivityDetector:
    """Calls back when the P-frame QP steps away from its recent baseline."""

    def __init__(self, on_activity: Callable[[float, float], None]) -> None:
        """Take the callback, given the baseline QP and the QP it stepped to."""
        self._on_activity = on_activity
        self._parameter_sets: dict[int, bytes] = {}
        self._readable = False
        self._cool_until = 0
        self._latest: int | None = None
        self._fast: deque[int] = deque(maxlen=FAST_FRAMES)
        self._recent: deque[tuple[int, int]] = deque()
        self._baseline: deque[tuple[int, int]] = deque()
        self._ranked: list[int] = []

    def feed(self, frame: VideoFrame) -> None:
        """Consume the next video frame."""
        self._learn(frame.data)
        if not self._readable or frame.clock is None:
            return
        qp = slice_qp(frame.data)
        if qp is not None:
            self._measure(frame.clock, qp)

    def discontinuity(self) -> None:
        """Forget the frames so far, so that the baseline warms up again."""
        self._latest = None
        self._fast.clear()
        self._recent.clear()
        self._baseline.clear()
        self._ranked.clear()

    def _learn(self, access_unit: bytes) -> None:
        """Check the layout and start over when a parameter set changes."""
        for unit in _leading_units(access_unit):
            nal_type = _nal_type(unit)
            if nal_type in _FITS and self._parameter_sets.get(nal_type) != unit:
                self._parameter_sets[nal_type] = unit
                self._readable = len(self._parameter_sets) == len(_FITS) and all(
                    map(_fits, self._parameter_sets.values())
                )
                self.discontinuity()

    def _measure(self, clock: int, qp: int) -> None:
        """Add one P frame's QP and compare the latest ones with the baseline."""
        if clock == self._latest:
            return
        if self._latest is not None and not 0 <= clock - self._latest <= MAX_GAP_MS:
            self.discontinuity()
        self._latest = clock
        # The bound ends the cool-down even if the camera's clock was set back.
        self._cool_until = min(self._cool_until, clock + COOL_DOWN_MS)
        if clock < self._cool_until:
            return
        self._fast.append(qp)
        self._recent.append((clock, qp))
        while self._recent[0][0] <= clock - BASELINE_END_MS:
            aged = self._recent.popleft()
            self._baseline.append(aged)
            insort(self._ranked, aged[1])
        while self._baseline and self._baseline[0][0] < clock - BASELINE_START_MS:
            del self._ranked[bisect_left(self._ranked, self._baseline.popleft()[1])]
        if (
            len(self._fast) < FAST_FRAMES
            or not self._baseline
            or self._baseline[-1][0] - self._baseline[0][0] < WARM_UP_MS
        ):
            return
        middle = len(self._ranked) // 2
        baseline = (self._ranked[middle] + self._ranked[~middle]) / 2
        fast = sum(self._fast) / FAST_FRAMES
        if abs(fast - baseline) >= QP_STEP:
            self._cool_until = clock + COOL_DOWN_MS
            self.discontinuity()
            self._on_activity(baseline, fast)
