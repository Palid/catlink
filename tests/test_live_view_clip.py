"""Tests for writing Pre-Roll media to MP4 clips."""

from __future__ import annotations

import asyncio
import errno
import io
import logging
from pathlib import Path
import threading
from unittest.mock import patch

import av
from custom_components.catlink.modules.live_view import clip, pre_roll
from custom_components.catlink.modules.live_view.clip import (
    ClipError,
    async_record_clip,
)
from custom_components.catlink.modules.live_view.pre_roll import (
    PreRoll,
    PreRollError,
)
import pytest

from homeassistant.core import HomeAssistant

from .live_view_fakes import until

FRAME_MS = 40
GOP = 25
CLOCK = 5_000_000


@pytest.fixture(scope="module")
def frames() -> list[tuple[bytes, bool]]:
    """Return one group of H.265 access units, encoded with PyAV."""
    try:
        encoder = av.CodecContext.create("libx265", "w")
    except ValueError:
        pytest.skip("this PyAV build has no H.265 encoder")
    encoder.width = encoder.height = 64
    encoder.pix_fmt = "yuv420p"
    encoder.framerate = 1000 // FRAME_MS
    encoder.options = {
        "preset": "ultrafast",
        "x265-params": f"keyint={GOP}:bframes=0:repeat-headers=1:log-level=error",
    }
    packets = []
    for index in range(GOP):
        frame = av.VideoFrame(64, 64, "yuv420p")
        for plane in frame.planes:
            plane.update(bytes([index]) * plane.buffer_size)
        frame.pts = index
        packets += encoder.encode(frame)
    packets += encoder.encode(None)
    return [(bytes(packet), packet.is_keyframe) for packet in packets]


class Feed:
    """A camera pushing the encoded group and A-law audio over and over."""

    def __init__(self, buffer: PreRoll, frames: list[tuple[bytes, bool]]) -> None:
        """Start at the group's keyframe."""
        self.buffer = buffer
        self.frames = frames
        self.sent = 0
        self.clock = CLOCK

    def push(self, count: int) -> None:
        """Push the next few frames, each with its audio."""
        for _ in range(count):
            data, key = self.frames[self.sent % GOP]
            clock = self.clock + self.sent * FRAME_MS
            self.buffer.push_video(data, clock, key)
            self.buffer.push_audio(b"\xd5" * 8 * FRAME_MS, clock)
            self.sent += 1

    async def run(self) -> None:
        """Push in real time until cancelled."""
        while True:
            self.push(1)
            await asyncio.sleep(FRAME_MS / 1000)


def durations(path: Path) -> tuple[float, float]:
    """Decode a clip's video and audio; return the seconds each spans."""
    spans = []
    for kind in ("video", "audio"):
        with av.open(str(path)) as container:
            decoded = [frame.time for frame in container.decode(**{kind: 0})]
        assert decoded == sorted(set(decoded))
        spans.append(decoded[-1] - decoded[0])
    return spans[0], spans[1]


async def test_clip_holds_the_lookback_and_the_duration(
    hass: HomeAssistant, tmp_path: Path, frames
) -> None:
    """The pre-roll reaches the partial file at once; the final file has all of it."""
    path = tmp_path / "new" / "visit.mp4"
    partial = tmp_path / "new" / "visit.mp4.tmp"
    buffer = PreRoll(4)
    feed = Feed(buffer, frames)
    feed.push(6 * GOP)

    pushing = asyncio.create_task(feed.run())
    recording = asyncio.create_task(
        async_record_clip(hass, buffer.subscribe(3), str(path), 2)
    )
    try:
        await asyncio.sleep(1)
        assert not path.exists()
        with av.open(str(partial)) as container:
            buffered = [p for p in container.demux(video=0) if p.pts is not None]
        await recording
    finally:
        pushing.cancel()

    assert len(buffered) >= 3 * GOP
    assert not partial.exists()
    assert buffer._subscriptions == set()
    with av.open(str(path)) as container:
        assert container.streams.video[0].codec_context.name == "hevc"
        assert container.streams.video[0].codec_context.codec_tag == "hvc1"
        assert container.streams.audio[0].codec_context.name == "aac"
    video, audio = durations(path)
    assert 4.5 < video < 6.5
    assert audio == pytest.approx(video, abs=0.3)


async def test_clip_spans_a_gap(hass: HomeAssistant, tmp_path: Path, frames) -> None:
    """Media lost for a while leaves both tracks in step after it."""
    path = tmp_path / "visit.mp4"
    buffer = PreRoll(10)
    feed = Feed(buffer, frames)
    feed.push(GOP)
    buffer.discontinuity()
    buffer._pushed_at -= 3
    feed.push(GOP)

    await async_record_clip(hass, buffer.subscribe(10), str(path), 0)

    video, audio = durations(path)
    assert video == pytest.approx(5, abs=0.2)
    assert audio == pytest.approx(video, abs=0.3)


async def test_clip_without_video_leaves_no_file(
    hass: HomeAssistant, tmp_path: Path
) -> None:
    """When the camera sends nothing, the clip fails and no file remains."""
    media = PreRoll(3).subscribe(3)

    with pytest.raises(ClipError, match="^The camera sent no video$"):
        await async_record_clip(hass, media, str(tmp_path / "visit.mp4"), 0)

    assert list(tmp_path.iterdir()) == []


async def test_clip_that_falls_behind_keeps_what_was_written(
    hass: HomeAssistant, tmp_path: Path, frames
) -> None:
    """A clip whose storage stalls past the bound fails, but its file is completed."""
    path = tmp_path / "visit.mp4"
    buffer = PreRoll(3)
    feed = Feed(buffer, frames)
    feed.push(GOP)
    stalled = threading.Event()
    write = clip._ClipWriter.write

    def slow_write(writer, batch) -> None:
        """Write, then stall."""
        write(writer, batch)
        stalled.wait(5)

    with (
        patch.object(clip._ClipWriter, "write", slow_write),
        patch.object(pre_roll, "BACKLOG_LIMIT", 1000),
    ):
        recording = asyncio.create_task(
            async_record_clip(hass, buffer.subscribe(3), str(path), 30)
        )
        await until(lambda: list(tmp_path.iterdir()))
        feed.push(GOP)
        stalled.set()
        with pytest.raises(PreRollError):
            await recording

    assert list(tmp_path.iterdir()) == [path]
    assert durations(path)[0] == pytest.approx(1, abs=0.1)


@pytest.mark.parametrize("cancels", [1, 2])
async def test_cancelled_clip_is_completed_with_what_was_captured(
    hass: HomeAssistant, tmp_path: Path, frames, cancels: int
) -> None:
    """Cancelling mid-recording, even twice, leaves a readable, shorter clip."""
    path = tmp_path / "visit.mp4"
    buffer = PreRoll(3)
    feed = Feed(buffer, frames)
    feed.push(GOP)
    recording = asyncio.create_task(
        async_record_clip(hass, buffer.subscribe(3), str(path), 30)
    )
    await until(lambda: list(tmp_path.iterdir()))
    feed.push(GOP)

    for _ in range(cancels):
        recording.cancel()
        await asyncio.sleep(0)
    with pytest.raises(asyncio.CancelledError):
        await recording
    await until(path.exists)

    assert buffer._subscriptions == set()
    assert list(tmp_path.iterdir()) == [path]
    video, audio = durations(path)
    assert video == pytest.approx(2, abs=0.1)
    assert audio == pytest.approx(video, abs=0.3)


async def test_cancelled_clip_without_video_leaves_no_file(
    hass: HomeAssistant, tmp_path: Path
) -> None:
    """Cancelling before the camera sent anything still ends as a cancellation."""
    buffer = PreRoll(3)
    recording = asyncio.create_task(
        async_record_clip(hass, buffer.subscribe(3), str(tmp_path / "visit.mp4"), 30)
    )
    await asyncio.sleep(0.05)

    recording.cancel()
    with pytest.raises(asyncio.CancelledError):
        await recording

    assert buffer._subscriptions == set()
    assert list(tmp_path.iterdir()) == []


async def test_unwritable_path_is_a_clip_error(
    hass: HomeAssistant, tmp_path: Path, frames
) -> None:
    """A storage error is raised with the path."""
    (tmp_path / "file").touch()
    buffer = PreRoll(3)
    Feed(buffer, frames).push(GOP)
    path = str(tmp_path / "file" / "visit.mp4")

    with pytest.raises(ClipError, match=f"^Cannot write {path}: "):
        await async_record_clip(hass, buffer.subscribe(3), path, 0)


async def test_second_clip_to_the_same_path_is_refused(
    hass: HomeAssistant, tmp_path: Path, frames
) -> None:
    """An overlapping clip fails at once; the first is whole, and the path free after."""
    path = tmp_path / "visit.mp4"
    buffer = PreRoll(3)
    feed = Feed(buffer, frames)
    feed.push(2 * GOP)
    media = buffer.subscribe(3)
    first = asyncio.create_task(async_record_clip(hass, media, str(path), 30))
    await until(lambda: list(tmp_path.iterdir()))

    with pytest.raises(ClipError, match="another clip is being written to it$"):
        await async_record_clip(hass, buffer.subscribe(0), str(path), 30)
    feed.push(GOP)
    media.close()
    await first

    assert durations(path)[0] == pytest.approx(3, abs=0.1)
    await async_record_clip(hass, buffer.subscribe(0), str(path), 0)
    assert durations(path)[0] == pytest.approx(1, abs=0.1)
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("missing", [1, 500, 5000])
async def test_full_disk_fails_the_clip_and_deletes_its_file(
    hass: HomeAssistant, tmp_path: Path, frames, missing: int
) -> None:
    """Space running out anywhere, even in the last byte, is not reported as done."""
    buffer = PreRoll(3)
    Feed(buffer, frames).push(2 * GOP)
    whole = tmp_path / "whole.mp4"
    await async_record_clip(hass, buffer.subscribe(3), str(whole), 0)
    space = whole.stat().st_size - missing
    whole.unlink()
    write = clip._PartialFile.write

    def write_until_full(file: clip._PartialFile, data: bytes) -> int:
        """Write while there is space."""
        if file.tell() + len(data) > space:
            raise OSError(errno.ENOSPC, "No space left on device")
        return write(file, data)

    with (
        patch.object(clip._PartialFile, "write", write_until_full),
        pytest.raises(ClipError, match="No space left on device"),
    ):
        await async_record_clip(
            hass, buffer.subscribe(3), str(tmp_path / "visit.mp4"), 0
        )

    assert list(tmp_path.iterdir()) == []
    assert clip._active_paths == set()


def test_short_writes_are_completed(tmp_path: Path) -> None:
    """A disk that takes only part of each write still gets all of it, in order."""

    class ShortFile(io.FileIO):
        """A file that takes at most three bytes at a time."""

        def write(self, data) -> int:
            """Write the first bytes."""
            return super().write(data[:3])

    class PartialFile(clip._PartialFile, ShortFile):
        """The clip's file on such a disk."""

    with PartialFile(tmp_path / "x", "wb") as file:
        assert file.write(b"0123456789") == 10

    assert (tmp_path / "x").read_bytes() == b"0123456789"


async def test_empty_audio_chunk_does_not_harm_the_clip(
    hass: HomeAssistant, tmp_path: Path, frames
) -> None:
    """A chunk without data leaves the sound around it intact."""
    path = tmp_path / "visit.mp4"
    buffer = PreRoll(3)
    feed = Feed(buffer, frames)
    feed.push(GOP)
    buffer.push_audio(b"", CLOCK + GOP * FRAME_MS)
    feed.push(GOP)

    await async_record_clip(hass, buffer.subscribe(3), str(path), 0)

    video, audio = durations(path)
    assert video == pytest.approx(2, abs=0.1)
    assert audio == pytest.approx(video, abs=0.3)


@pytest.mark.parametrize("step", [-80, -1500])
async def test_camera_clock_set_back_keeps_the_tracks_in_step(
    hass: HomeAssistant, tmp_path: Path, frames, step: int
) -> None:
    """Whether the step is smoothed over or re-anchored, sound and video stay level."""
    path = tmp_path / "visit.mp4"
    buffer = PreRoll(10)
    feed = Feed(buffer, frames)
    feed.push(2 * GOP)
    feed.clock += step
    feed.push(2 * GOP)

    await async_record_clip(hass, buffer.subscribe(10), str(path), 0)

    video, audio = durations(path)
    assert video == pytest.approx(4, abs=0.2)
    assert audio == pytest.approx(video, abs=0.2)


async def test_cancelled_clip_that_fell_behind_is_not_logged_as_lost(
    hass: HomeAssistant, tmp_path: Path, frames, caplog: pytest.LogCaptureFixture
) -> None:
    """The log names the clip and the problem, and the file is kept."""
    path = tmp_path / "visit.mp4"
    buffer = PreRoll(3)
    feed = Feed(buffer, frames)
    feed.push(GOP)
    recording = asyncio.create_task(
        async_record_clip(hass, buffer.subscribe(3), str(path), 30)
    )
    await until(lambda: list(tmp_path.iterdir()))
    with patch.object(pre_roll, "BACKLOG_LIMIT", 1000):
        feed.push(GOP)

    recording.cancel()
    with caplog.at_level(logging.WARNING), pytest.raises(asyncio.CancelledError):
        await recording

    assert (
        f"Problem with the stopped clip {path}: The recording fell too far behind"
        in caplog.text
    )
    assert durations(path)[0] == pytest.approx(1, abs=0.1)
