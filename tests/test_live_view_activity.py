"""Tests for the activity detector, on recorded slice headers and QP sequences."""

from __future__ import annotations

import json
from pathlib import Path
import re

import pytest

from custom_components.catlink.modules.live_view.activity import (
    COOL_DOWN_MS,
    WARM_UP_MS,
    ActivityDetector,
    slice_qp,
)
from custom_components.catlink.modules.live_view.depacketiser import VideoFrame

from .live_view_fakes import (
    CAMERA_PPS as PPS,
    CAMERA_SPS as SPS,
    CAMERA_VPS as VPS,
    p_slice,
    ue,
)

START = b"\x00\x00\x00\x01"
IDR = bytes.fromhex("2601a0")
FIRST_CLOCK = 10_000_000

RECORDED = json.loads(
    Path(__file__).with_name("live_view_activity_qp.json").read_text(encoding="utf-8")
)


def edit(unit, position, old, new):
    """Replace bits of a parameter set, counted after its NAL header."""
    payload = unit[2:].replace(b"\x00\x00\x03", b"\x00\x00")
    bits = f"{int.from_bytes(payload, 'big'):0{8 * len(payload)}b}"
    assert bits[position:].startswith(old)
    bits = bits[:position] + new + bits[position + len(old) :]
    bits += "0" * (-len(bits) % 8)
    payload = int(bits, 2).to_bytes(len(bits) // 8, "big")
    return unit[:2] + re.sub(rb"\x00\x00(?=[\x00-\x03])", b"\x00\x00\x03", payload)


def keyframe(clock, sps=SPS, pps=PPS):
    """Return a keyframe access unit with its parameter sets."""
    data = b"".join(START + unit for unit in (VPS, sps, pps, IDR))
    return VideoFrame(data, 0, clock, True)


class Replay:
    """Feeds QP sequences to a detector and notes when it fires."""

    def __init__(self, sps=SPS, pps=PPS):
        """Start a stream with a keyframe."""
        self.clock = FIRST_CLOCK
        self.fired = []
        self.detector = ActivityDetector(
            lambda *step: self.fired.append((self.clock - FIRST_CLOCK, *step))
        )
        self.detector.feed(keyframe(self.clock, sps, pps))

    def play(self, qps, interval_ms=46):
        """Feed one P frame per QP."""
        for qp in qps:
            self.clock += interval_ms
            self.detector.feed(VideoFrame(START + p_slice(qp), 0, self.clock))
        return self

    def recorded(self, name):
        """Feed a recorded sequence."""
        return self.play(RECORDED[name]["qp"], RECORDED[name]["interval_ms"])


class TestSliceQp:
    """The QP parser."""

    @pytest.mark.parametrize(
        ("header", "qp"),
        [
            ("0201d02855b08b9a38", 18),
            ("0201d04c55b6c09b0a", 25),
            ("0201d02c55bb9b88f7", 26),
            ("0201d06455b4c09b88", 27),
            ("0201d04055b2309ba2", 28),
            ("0201d04055b0a3b444", 36),
            ("0201d06855b04cc00f", 45),
        ],
    )
    def test_recorded_headers(self, header, qp):
        """The QP is the one ffmpeg reports, after either length of start code."""
        assert slice_qp(START + bytes.fromhex(header)) == qp
        assert slice_qp(START[1:] + bytes.fromhex(header)) == qp

    def test_first_slice_after_other_units(self):
        """Units before the slice are passed over, and a second slice is ignored."""
        units = (b"\x46\x01\x50", PPS, p_slice(30), p_slice(40))
        assert slice_qp(b"".join(START + unit for unit in units)) == 30

    @pytest.mark.parametrize(
        "access_unit",
        [
            b"",
            START,
            START + b"\x02",
            p_slice(30),
            keyframe(0).data,
            START + PPS,
            START + p_slice(30)[:6],
            START + p_slice(30)[:6] + START + p_slice(40),
            START + b"\x02\x01" + bytes(20),
            START + b"\x02\x01" + b"\xff" * 20,
            START + p_slice(30, slice_type=0),
            START + p_slice(30, slice_type=2),
            START + p_slice(30, first="0"),
            START + p_slice(30, references="1"),
            START + p_slice(30, references="0" + ue(2) + ue(0) + ue(0) + "1"),
            START + p_slice(30, override="1" + ue(1)),
            START + p_slice(52),
            START + p_slice(-1),
        ],
    )
    def test_unreadable(self, access_unit):
        """Anything but a whole P slice in the known layout gives None."""
        assert slice_qp(access_unit) is None


class TestRecordedSequences:
    """The detector on what the camera sent."""

    def test_dark_entry(self):
        """The lamp coming on at 22 s fires once, about 1.5 s later."""
        ((clock, baseline, fast),) = Replay().recorded("dark_entry").fired
        assert 23_000 <= clock <= 24_000
        assert baseline == 36
        assert fast <= 33

    def test_day_step(self):
        """A QP that rises after 20 s fires once."""
        ((clock, baseline, fast),) = Replay().recorded("day_step").fired
        assert 20_000 <= clock <= 21_500
        assert fast >= baseline + 3

    def test_empty(self):
        """Empty footage never fires."""
        assert Replay().recorded("empty_dark").fired == []

    def test_lamp_switching_within_the_cool_down(self, monkeypatch):
        """The lamp going off and on again within the cool-down does not fire."""
        assert len(Replay().recorded("lamp_cycle").fired) == 1
        monkeypatch.setattr(f"{ActivityDetector.__module__}.COOL_DOWN_MS", 0)
        assert len(Replay().recorded("lamp_cycle").fired) == 3

    def test_drum_refill(self):
        """The drum being refilled fires repeatedly, a cool-down or more apart."""
        clocks = [clock for clock, _, _ in Replay().recorded("drum_refill").fired]
        assert len(clocks) > 1
        assert all(b - a >= COOL_DOWN_MS for a, b in zip(clocks, clocks[1:]))


class TestTiming:
    """Warm-up, gaps and cool-down."""

    def test_warm_up(self):
        """A step before the baseline spans the warm-up is not reported."""
        assert Replay().play([36] * 200).play([28] * 40).fired == []
        assert len(Replay().play([36] * 300).play([28] * 40).fired) == 1

    def test_discontinuity(self):
        """A reported gap restarts the warm-up."""
        replay = Replay().play([36] * 300)
        replay.detector.discontinuity()
        assert replay.play([28] * 300).fired == []
        assert len(replay.play([36] * 40).fired) == 1

    @pytest.mark.parametrize("jump", [-3_600_000, -100, 5_000])
    def test_clock_jump(self, jump):
        """A clock that jumps either way restarts the warm-up too."""
        replay = Replay().play([36] * 300)
        replay.clock += jump
        assert replay.play([28] * 300).fired == []
        assert len(replay.play([36] * 40).fired) == 1

    def test_cool_down_survives_a_gap_but_not_a_clock_set_back(self):
        """The cool-down outlasts a gap and never exceeds its length."""
        replay = Replay().play([36] * 300).play([28] * 40)
        ((fired, _, _),) = replay.fired
        replay.detector.discontinuity()
        replay.play([28] * 300).play([36] * 40)
        assert len(replay.fired) == 1

        set_back = fired - 10_000
        replay.clock = FIRST_CLOCK + set_back
        replay.play([28] * (COOL_DOWN_MS // 46)).play([28] * 300).play([36] * 40)
        assert len(replay.fired) == 2
        assert replay.fired[1][0] >= set_back + COOL_DOWN_MS + WARM_UP_MS

    @pytest.mark.parametrize(("seconds", "fires"), [(55, 1), (74, 2)])
    def test_cool_down_lasts_60_s(self, seconds, fires):
        """A second step fires only once 60 s and a new warm-up have passed."""
        replay = Replay().play([36] * 300).play([28] * 40)
        ((fired, _, _),) = replay.fired
        waited = replay.clock - FIRST_CLOCK - fired
        replay.play([28] * ((seconds * 1000 - waited) // 46)).play([20] * 300)
        assert len(replay.fired) == fires

    @pytest.mark.parametrize(("gap_ms", "fires"), [(2_000, 1), (2_001, 0)])
    def test_longest_gap(self, gap_ms, fires):
        """Frames up to 2 s apart belong to one baseline."""
        replay = Replay().play([36] * 300).play([28], gap_ms).play([28] * 40)
        assert len(replay.fired) == fires

    def test_step_of_exactly_the_threshold(self):
        """A step of 3.0 is enough."""
        ((_, baseline, fast),) = Replay().play([36] * 300).play([33] * 20).fired
        assert (baseline, fast) == (36, 33)

    def test_baseline_reaches_back_32_s(self):
        """After 16 s at 34 the median of the window is still the 36 before it."""
        replay = Replay().play([36] * 700).play([34] * 340).play([33] * 20)
        ((_, baseline, fast),) = replay.fired
        assert (baseline, fast) == (36, 33)

    def test_state_stays_bounded(self):
        """Ten minutes of frames leave no more than 32 s of them behind."""
        detector = Replay().play([36] * 13_000).detector
        assert len(detector._baseline) == len(detector._ranked) <= 30_000 // 46 + 1
        assert len(detector._recent) <= 2_000 // 46 + 1

    def test_stuck_clock(self):
        """Frames whose clock stands still are ignored; a later step still fires."""
        replay = Replay().play([36] * 300)
        held = len(replay.detector._recent)
        replay.play([28] * 5_000, interval_ms=0)
        assert replay.fired == []
        assert len(replay.detector._recent) == held
        assert len(replay.play([28] * 40).fired) == 1

    def test_frame_without_a_clock(self):
        """A frame without a clock is skipped."""
        replay = Replay().play([36] * 300)
        for _ in range(40):
            replay.detector.feed(VideoFrame(START + p_slice(28), 0, None))
        assert replay.fired == []


class TestLayoutGuard:
    """Parameter sets that decide whether the parser applies."""

    @pytest.mark.parametrize(
        "sets",
        [
            {"sps": edit(SPS, 4, "000", "001")},
            {"sps": edit(SPS, 11, "00001", "00010")},
            {"sps": edit(SPS, 105, "010", "00100")},
            {"sps": edit(SPS, 151, "00111", "00101")},
            {"sps": edit(SPS, 178, "10", "11")},
            {"sps": edit(SPS, 181, "0", "1")},
            {"sps": edit(SPS, 183, "1", "010")},
            {"sps": edit(SPS, 184, "0", "1")},
            {"sps": edit(SPS, 185, "1", "0")},
            {"sps": SPS[:20]},
            {"pps": edit(PPS, 3, "0", "1")},
            {"pps": edit(PPS, 4, "000", "001")},
            {"pps": edit(PPS, 8, "1", "0")},
            {"pps": edit(PPS, 9, "1", "010")},
            {"pps": edit(PPS, 11, "1", "010")},
            {"pps": edit(PPS, 19, "0", "1")},
            {"pps": PPS[:3]},
        ],
    )
    def test_other_layout_stays_silent(self, sets):
        """A parameter set implying another slice header silences the detector."""
        assert Replay(**sets).play([36] * 300).play([28] * 40).fired == []

    def test_other_resolution_still_works(self):
        """A resolution change alone does not silence the detector."""
        sps = edit(SPS, 108, ue(720), ue(1080))
        assert len(Replay(sps=sps).play([36] * 300).play([28] * 40).fired) == 1

    def test_silent_before_the_first_keyframe(self):
        """Without parameter sets nothing is read."""
        replay = Replay()
        replay.detector = ActivityDetector(lambda *step: replay.fired.append(step))
        assert replay.play([36] * 300).play([28] * 40).fired == []

    def test_changed_parameter_set_restarts_the_warm_up(self):
        """Only a parameter set that changes restarts the warm-up."""
        replay = Replay().play([36] * 300)
        replay.detector.feed(keyframe(replay.clock))
        assert len(replay.play([28] * 40).fired) == 1

        replay = Replay().play([36] * 300)
        sps = edit(SPS, 108, ue(720), ue(1080))
        replay.detector.feed(keyframe(replay.clock, sps=sps))
        assert replay.play([28] * 40).fired == []
