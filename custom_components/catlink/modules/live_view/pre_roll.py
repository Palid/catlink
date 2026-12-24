"""Pre-Roll: the last seconds of a camera's media, in memory, and its subscribers."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import time

from homeassistant.exceptions import HomeAssistantError

# How far the camera's clock may stray from ours before it counts as a jump.
GAP_MS = 2000
# The camera sends a keyframe every 1.3 s; without one, nothing new can be played.
MAX_GROUP_MS = 10_000
# Audio and video interleave, but neither goes back in time by more than jitter.
MAX_STEP_BACK_MS = 100
# About 80 s of the camera's media, so a storage that stalls has time to recover.
BACKLOG_LIMIT = 16 << 20


class PreRollError(HomeAssistantError):
    """A subscriber fell too far behind the camera."""


@dataclass(frozen=True, slots=True)
class Media:
    """A video access unit or an audio chunk, placed on the buffer's timeline."""

    data: bytes
    position: int
    video: bool = False
    keyframe: bool = False


class PreRoll:
    """Ring buffer of groups of media, each led by a video keyframe."""

    def __init__(self, seconds: int) -> None:
        """Start empty, to hold at least this many seconds."""
        self._window = seconds * 1000
        self._groups: list[list[Media]] = []
        self._subscriptions: set[Subscription] = set()
        self._origin = 0
        self._clocks: dict[bool, int] = {}
        self._latest = 0
        self._pushed_at = time.monotonic()
        self._rebase = True

    def push_video(self, access_unit: bytes, clock_ms: int, keyframe: bool) -> None:
        """Keep one Annex-B access unit; after a discontinuity, wait for a keyframe."""
        if not access_unit or (self._rebase and not keyframe):
            return
        position = self._position(clock_ms, True)
        self._push(Media(access_unit, position, True, keyframe))

    def push_audio(self, alaw: bytes, clock_ms: int) -> None:
        """Keep one A-law audio chunk."""
        if alaw and not self._rebase:
            self._push(Media(alaw, self._position(clock_ms, False)))

    def discontinuity(self) -> None:
        """Resume at the next keyframe, with positions still rising."""
        self._rebase = True

    def end_subscriptions(self) -> None:
        """Close every subscription; each can still read what it has queued."""
        for subscription in list(self._subscriptions):
            subscription.close()

    def subscribe(self, lookback: int) -> Subscription:
        """Return the last lookback seconds from a keyframe on, then all that follows."""
        edge = self._now() - min(lookback * 1000, self._window)
        groups = self._groups[self._first_needed(edge) :]
        subscription = Subscription(
            self, [media for group in groups for media in group]
        )
        self._subscriptions.add(subscription)
        return subscription

    def _push(self, media: Media) -> None:
        """Buffer the media, dropping what the window no longer needs, and pass it on."""
        if media.keyframe:
            self._groups.append([media])
            del self._groups[: self._first_needed(media.position - self._window)]
        elif media.position - self._groups[-1][0].position <= MAX_GROUP_MS:
            self._groups[-1].append(media)
        for subscription in list(self._subscriptions):
            subscription.push(media)

    def _first_needed(self, edge: int) -> int:
        """Return the index of the first group needed to show everything since edge."""
        index = len(self._groups)
        while index:
            group = self._groups[index - 1]
            if group[-1].position < edge - GAP_MS:
                break
            index -= 1
            if group[0].position <= edge:
                break
        return index

    def _now(self) -> int:
        """Return the present on the timeline, later than anything pushed."""
        elapsed = round((time.monotonic() - self._pushed_at) * 1000)
        return self._latest + max(elapsed, 1)

    def _position(self, clock_ms: int, video: bool) -> int:
        """Place a camera clock reading, re-anchored after a gap or a clock jump."""
        now = self._now()
        position = clock_ms - self._origin
        if (
            self._rebase
            or clock_ms < self._clocks.get(video, clock_ms) - MAX_STEP_BACK_MS
            or not self._latest - GAP_MS <= position <= now + GAP_MS
        ):
            self._origin = clock_ms - now
            self._clocks.clear()
            position = now
        self._rebase = False
        self._clocks[video] = clock_ms
        self._pushed_at = time.monotonic()
        self._latest = max(self._latest, position)
        return position


class Subscription:
    """Batches of one subscriber's media, until it is closed."""

    def __init__(self, pre_roll: PreRoll, buffered: list[Media]) -> None:
        """Start with the buffered media, which counts towards no limit."""
        self._pre_roll = pre_roll
        self._pending = buffered
        self._started = bool(buffered)
        self._size = 0
        self._error: PreRollError | None = None
        self._closed = False
        self._ready = asyncio.Event()
        if buffered:
            self._ready.set()

    def push(self, media: Media) -> None:
        """Queue media from the first keyframe on; end once BACKLOG_LIMIT waits."""
        self._started = self._started or media.keyframe
        if not self._started:
            return
        self._pending.append(media)
        self._size += len(media.data)
        self._ready.set()
        if self._size > BACKLOG_LIMIT:
            self._error = PreRollError("The recording fell too far behind the camera")
            self._pending = []
            self.close()

    def close(self) -> None:
        """Take no more media; what is queued can still be read."""
        self._pre_roll._subscriptions.discard(self)
        self._closed = True
        self._ready.set()

    def __aiter__(self) -> Subscription:
        """Iterate over batches of media."""
        return self

    async def __anext__(self) -> list[Media]:
        """Wait for media and return all that is queued."""
        await self._ready.wait()
        if self._error is not None:
            raise self._error
        if not self._pending:
            raise StopAsyncIteration
        batch, self._pending = self._pending, []
        self._size = 0
        if not self._closed:
            self._ready.clear()
        return batch
