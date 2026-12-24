"""Clips: a Pre-Roll subscription written to an MP4 file."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from fractions import Fraction
import io
import os

import av

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from ...const import _LOGGER
from .pre_roll import Media, PreRollError, Subscription

AUDIO_RATE = 8000
# Chunks this close to where the previous one ended are taken as contiguous.
AUDIO_TOLERANCE = AUDIO_RATE // 10

_MS = Fraction(1, 1000)

_active_paths: set[str] = set()


class ClipError(HomeAssistantError):
    """A clip could not be written; the message is the reason to show."""


def writable_path(hass: HomeAssistant, filename: str) -> str:
    """Return the path a clip may be written to, its directory resolved; blocking."""
    if not hass.config.is_allowed_path(filename):
        raise ClipError(f"Cannot write {filename}, no access to path")
    directory, name = os.path.split(filename)
    if not name or os.path.isdir(filename):
        raise ClipError(f"Cannot write {filename}, it is a directory")
    return os.path.join(os.path.realpath(directory), name)


class _PartialFile(io.FileIO):
    """A file whose writes reach the disk whole or raise.

    When PyAV opens a path itself, an error in the last writes is lost, as is the rest
    of a short write to an unbuffered file on a full disk.
    """

    def write(self, data: bytes) -> int:
        """Write all of the data."""
        rest = memoryview(data)
        while rest:
            rest = rest[super().write(rest) :]
        return len(data)


class _ClipWriter:
    """Muxes media to a fragmented MP4 beside its final path; blocking."""

    def __init__(self, path: str) -> None:
        """Take the final path; the first batch opens the partial file."""
        self._path = path
        self._partial = f"{path}.tmp"
        self._file: _PartialFile | None = None
        self._output: av.container.OutputContainer | None = None
        self._start = 0
        self._video_position = -1
        self._audio_position = 0

    def write(self, batch: list[Media]) -> None:
        """Mux a batch; the first one starts with a keyframe."""
        if self._output is None:
            self._open(batch[0])
        for media in batch:
            if media.video:
                self._write_video(media)
            elif media.position >= self._start:
                self._write_audio(media)

    def finish(self) -> None:
        """Complete the file and move it to its final path."""
        if self._output is None:
            raise ClipError("The camera sent no video")
        self._output.mux(self._encoder.encode(None))
        self._output.close()
        self._file.close()
        os.replace(self._partial, self._path)

    def discard(self) -> None:
        """Close and delete the partial file."""
        if self._file is None:
            return
        if self._output is not None:
            with suppress(OSError, av.FFmpegError):
                self._output.close()
        with suppress(OSError):
            self._file.close()
        with suppress(OSError):
            os.unlink(self._partial)

    def _open(self, keyframe: Media) -> None:
        """Create the file with the keyframe's H.265 parameters and an AAC track."""
        self._start = keyframe.position
        os.makedirs(os.path.dirname(self._partial), exist_ok=True)
        self._file = _PartialFile(self._partial, "wb")
        with av.open(io.BytesIO(keyframe.data), format="hevc") as source:
            self._output = av.open(
                self._file,
                "w",
                format="mp4",
                options={
                    "movflags": "frag_keyframe+empty_moov+default_base_moof",
                    "flush_packets": "1",
                },
            )
            self._video = self._output.add_stream_from_template(
                source.streams.video[0], opaque=True
            )
        self._video.codec_context.codec_tag = "hvc1"
        self._video.time_base = _MS
        self._encoder = self._output.add_stream("aac", rate=AUDIO_RATE, layout="mono")
        self._decoder = av.CodecContext.create("pcm_alaw", "r")
        self._decoder.sample_rate = AUDIO_RATE
        self._decoder.layout = "mono"

    def _write_video(self, media: Media) -> None:
        """Copy an access unit, unless it is not later than the previous one."""
        position = media.position - self._start
        if position <= self._video_position:
            return
        self._video_position = position
        packet = av.Packet(media.data)
        packet.time_base = _MS
        packet.pts = packet.dts = position
        packet.is_keyframe = media.keyframe
        packet.stream = self._video
        self._output.mux(packet)

    def _write_audio(self, media: Media) -> None:
        """Transcode a chunk, placed where the last one ended unless there is a gap."""
        position = (media.position - self._start) * AUDIO_RATE // 1000
        if position > self._audio_position + AUDIO_TOLERANCE:
            self._audio_position = position
        for frame in self._decoder.decode(av.Packet(media.data)):
            frame.pts = self._audio_position
            frame.time_base = Fraction(1, AUDIO_RATE)
            self._audio_position += frame.samples
            self._output.mux(self._encoder.encode(frame))


async def async_record_clip(
    hass: HomeAssistant, media: Subscription, path: str, duration: int
) -> None:
    """Write the buffered media and the next duration seconds to an MP4 file.

    Cancelling ends the clip early: what was captured is kept as a complete file.
    """
    timer = hass.loop.call_later(duration, media.close)
    writing = hass.async_create_task(_async_write(hass, media, path))
    try:
        await asyncio.wait({writing})
    except asyncio.CancelledError:
        media.close()
        await asyncio.wait({writing})
        if error := writing.exception():
            _LOGGER.warning("Problem with the stopped clip %s: %s", path, error)
        raise
    finally:
        timer.cancel()
        media.close()
    writing.result()


async def _async_write(hass: HomeAssistant, media: Subscription, path: str) -> None:
    """Write media to the file until the subscription ends, then complete the file."""
    if path in _active_paths:
        raise ClipError(f"Cannot write {path}, another clip is being written to it")
    _active_paths.add(path)
    writer = _ClipWriter(path)
    overrun: PreRollError | None = None
    try:
        try:
            async for batch in media:
                await hass.async_add_executor_job(writer.write, batch)
        except PreRollError as exc:
            overrun = exc
        await hass.async_add_executor_job(writer.finish)
    except Exception as exc:
        await hass.async_add_executor_job(writer.discard)
        if isinstance(exc, (OSError, av.FFmpegError)):
            raise ClipError(f"Cannot write {path}: {exc}") from exc
        raise
    finally:
        _active_paths.discard(path)
    if overrun is not None:
        raise overrun
