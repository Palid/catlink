"""Tests for the Pre-Roll buffer and its subscriptions."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from unittest.mock import patch

from custom_components.catlink.modules.live_view import pre_roll
from custom_components.catlink.modules.live_view.pre_roll import (
    Media,
    PreRoll,
    PreRollError,
    Subscription,
)
import pytest

from .live_view_fakes import keyframe, p_frame

CLOCK = 5_000_000
FRAME_MS = 50
GOP = 20


class FakeTime:
    """A monotonic clock the test moves."""

    def __init__(self) -> None:
        """Start well after boot."""
        self.now = 1000.0

    def monotonic(self) -> float:
        """Return the present."""
        return self.now


@pytest.fixture
def clock() -> Iterator[FakeTime]:
    """Put the buffer on a clock the test moves."""
    fake = FakeTime()
    with patch.object(pre_roll, "time", fake):
        yield fake


def feed(
    buffer: PreRoll, clock: FakeTime, frames: int, start: int = CLOCK, first: int = 0
) -> int:
    """Push frames with audio in real time; return the camera clock after them."""
    for index in range(first, first + frames):
        key = index % GOP == 0
        camera_clock = start + (index - first) * FRAME_MS
        buffer.push_video(keyframe() if key else p_frame(), camera_clock, key)
        buffer.push_audio(b"\xd5" * 320, camera_clock)
        clock.now += FRAME_MS / 1000
    return start + frames * FRAME_MS


async def drain(subscription: Subscription) -> list[Media]:
    """Close the subscription and return everything it still holds."""
    subscription.close()
    return [media async for batch in subscription for media in batch]


async def test_the_window_stays_covered_and_the_rest_is_dropped(clock) -> None:
    """Trimming keeps at least the window and at most one group more."""
    buffer = PreRoll(3)
    for index in range(10 * GOP):
        feed(buffer, clock, 1, CLOCK + index * FRAME_MS, index)
        held = buffer._latest - buffer._groups[0][0].position
        assert held >= min(index * FRAME_MS, 3000)
        assert held < 3000 + 2 * GOP * FRAME_MS
        assert all(group[0].keyframe for group in buffer._groups)


@pytest.mark.parametrize(
    ("lookback", "expected_ms"), [(0, 500), (1, 1500), (2, 2500), (60, 3500)]
)
async def test_lookback_starts_at_the_keyframe_before_it(
    clock, lookback: int, expected_ms: int
) -> None:
    """The first media is the keyframe at or before the lookback, capped at the window."""
    buffer = PreRoll(3)
    feed(buffer, clock, 6 * GOP + GOP // 2)

    media = await drain(buffer.subscribe(lookback))

    assert media[0].keyframe
    assert buffer._latest + FRAME_MS - media[0].position == expected_ms
    assert media[-1].position == buffer._latest


async def test_live_media_follows_the_buffered_media(clock) -> None:
    """A subscriber gets the buffer first and then each push, with no hole."""
    buffer = PreRoll(3)
    after = feed(buffer, clock, 2 * GOP)
    subscription = buffer.subscribe(1)

    buffered = await anext(subscription)
    waiting = asyncio.create_task(anext(subscription))
    await asyncio.sleep(0)
    assert not waiting.done()
    feed(buffer, clock, 3, after, 2 * GOP)
    video = [media for media in buffered + await waiting if media.video]

    assert {b.position - a.position for a, b in zip(video, video[1:])} == {FRAME_MS}


async def test_a_subscriber_to_an_empty_buffer_starts_on_a_keyframe(clock) -> None:
    """With nothing buffered, media before the first keyframe is withheld."""
    buffer = PreRoll(3)
    subscription = buffer.subscribe(3)

    feed(buffer, clock, GOP, first=GOP // 2)
    media = await drain(subscription)

    assert media[0].keyframe
    assert len(media) == GOP


async def test_a_gap_is_re_anchored_in_real_time(clock) -> None:
    """After a discontinuity a new clock resumes at a keyframe, past the time lost."""
    buffer = PreRoll(10)
    feed(buffer, clock, GOP)
    last = buffer._latest

    buffer.discontinuity()
    clock.now += 4
    feed(buffer, clock, 2 * GOP, start=7, first=GOP // 2)
    media = await drain(buffer.subscribe(10))

    positions = [m.position for m in media if m.video]
    assert positions == sorted(set(positions))
    resumed = next(m for m in media if m.position > last)
    assert resumed.keyframe
    assert resumed.position - last == 4000 + FRAME_MS * (1 + GOP // 2)


@pytest.mark.parametrize("jump", [-3_600_000, -1500, -200, 3_600_000])
async def test_a_camera_clock_jump_keeps_the_timeline(clock, jump: int) -> None:
    """A camera clock set back or forward mid-stream neither stalls nor empties it."""
    buffer = PreRoll(3)
    after = feed(buffer, clock, 3 * GOP)
    feed(buffer, clock, 3 * GOP, after + jump)

    video = [m for m in await drain(buffer.subscribe(3)) if m.video]

    assert {b.position - a.position for a, b in zip(video, video[1:])} == {FRAME_MS}
    assert len(video) == 3 * GOP


async def test_empty_media_is_dropped(clock) -> None:
    """Payloads without data, which a decoder takes as its end, are not kept."""
    buffer = PreRoll(3)
    buffer.push_video(b"", CLOCK, True)
    after = feed(buffer, clock, 1)
    buffer.push_audio(b"", after)
    buffer.push_video(b"", after, False)

    media = await drain(buffer.subscribe(3))

    assert [bool(m.data) for m in media] == [True, True]


async def test_ending_the_subscriptions_leaves_what_is_queued(clock) -> None:
    """Every subscriber reads what it has and then ends; new ones still work."""
    buffer = PreRoll(3)
    feed(buffer, clock, 2 * GOP)
    subscriptions = [buffer.subscribe(1), buffer.subscribe(1)]

    buffer.end_subscriptions()

    assert buffer._subscriptions == set()
    for subscription in subscriptions:
        assert [batch async for batch in subscription]
    assert await anext(buffer.subscribe(1))


async def test_media_from_before_an_outage_leaves_the_window(clock) -> None:
    """Media much older than the lookback is not joined onto what follows an outage."""
    buffer = PreRoll(3)
    feed(buffer, clock, 2 * GOP)
    buffer.discontinuity()
    clock.now += 3600

    during = buffer.subscribe(3)
    feed(buffer, clock, 2, start=7)
    after = buffer.subscribe(3)

    for subscription in (during, after):
        media = await drain(subscription)
        assert media[0].keyframe
        assert len(media) == 4


async def test_a_group_without_a_next_keyframe_stops_growing(clock) -> None:
    """A camera that stops sending keyframes does not fill the memory."""
    buffer = PreRoll(3)
    after = feed(buffer, clock, 1)

    for index in range(1000):
        buffer.push_audio(b"\xd5" * 320, after + index * FRAME_MS)
        clock.now += FRAME_MS / 1000

    held = buffer._groups[0]
    assert held[-1].position - held[0].position == pre_roll.MAX_GROUP_MS


async def test_a_slow_subscriber_is_cut_off_at_the_bound(clock) -> None:
    """Exceeding the bound ends one subscription with an error, not the others."""
    buffer = PreRoll(3)
    after = feed(buffer, clock, 2 * GOP)
    with patch.object(pre_roll, "BACKLOG_LIMIT", 2000):
        slow, reading = buffer.subscribe(2), buffer.subscribe(2)
        for index in range(20):
            feed(buffer, clock, 1, after + index * FRAME_MS, 2 * GOP + index)
            assert await anext(reading)

    assert buffer._subscriptions == {reading}
    assert slow._pending == []
    with pytest.raises(PreRollError, match="fell too far behind"):
        await anext(slow)
