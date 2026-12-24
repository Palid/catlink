"""Camera entity for CatLink integration."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from homeassistant.components.camera import (
    Camera,
    CameraEntityFeature,
    get_dynamic_camera_stream_settings,
)
from homeassistant.components.ffmpeg import get_ffmpeg_manager
from homeassistant.components.stream import Orientation, Stream, create_stream
from homeassistant.core import CoreState
from homeassistant.exceptions import HomeAssistantError

from ..const import (
    _LOGGER,
    CAMERA_CODEC_H264,
    CONF_CAMERA_CODEC,
    CONF_PRE_ROLL_SECONDS,
    DEFAULT_PRE_ROLL_SECONDS,
)
from ..modules.live_view.clip import async_record_clip, writable_path
from ..modules.live_view.session import LiveSession, LiveViewError
from .base import CatlinkEntity

if TYPE_CHECKING:
    from ..devices.scooper_pro_ultra import ScooperProUltraDevice

STILL_TIMEOUT = 5
STILL_ARGS = (
    "-f",
    "hevc",
    "-i",
    "pipe:0",
    "-frames:v",
    "1",
    "-f",
    "image2",
    "-c:v",
    "mjpeg",
    "pipe:1",
)


class CatlinkCameraEntity(Camera, CatlinkEntity):
    """A camera's live view, served from its Device's Live Session."""

    _attr_supported_features = CameraEntityFeature.STREAM

    def __init__(self, name, device: ScooperProUltraDevice, option=None) -> None:
        """Initialize the entity."""
        CatlinkEntity.__init__(self, name, device, option)
        Camera.__init__(self)
        self._pre_roll_seconds = self.account.get_config(
            CONF_PRE_ROLL_SECONDS, DEFAULT_PRE_ROLL_SECONDS
        )
        self._session = LiveSession(self.account.hass, device, self._pre_roll_seconds)
        self._stream_lock = asyncio.Lock()
        self._still_lock = asyncio.Lock()
        self._still_keyframe: bytes | None = None
        self._still: bytes | None = None
        self._startup_preload = False

    async def async_added_to_hass(self) -> None:
        """Note a due startup preload, start the session, hold it for a Pre-Roll."""
        settings = await get_dynamic_camera_stream_settings(self.hass, self.entity_id)
        self._startup_preload = (
            settings.preload_stream and self.hass.state is not CoreState.running
        )
        await self._session.async_start()
        self.async_on_remove(
            self._session.async_add_listener(self.async_write_ha_state)
        )
        self.async_on_remove(
            self._session.async_add_activity_listener(self._device.async_camera_activity)
        )
        self.async_on_remove(self._device.async_stop_weight_burst)
        await super().async_added_to_hass()
        if self._pre_roll_seconds > 0:
            self.async_on_remove(self._session.async_hold())

    async def async_will_remove_from_hass(self) -> None:
        """Stop the Live Session, its RTSP server and the Stream reading from it."""
        await self._session.async_stop()
        if self.stream is not None:
            await self.stream.stop()
            self.stream = None

    @property
    def is_on(self) -> bool:
        """Return whether the camera is switched on."""
        return not self._device.camera_off

    @property
    def is_streaming(self) -> bool:
        """Return whether the Live Session is delivering media."""
        return self._session.streaming

    async def stream_source(self) -> str:
        """Return the RTSP URL, wrapped for H.264 unless go2rtc transcodes it anyway."""
        url = self._session.rtsp_url
        if self.account.get_config(CONF_CAMERA_CODEC) != CAMERA_CODEC_H264:
            return url
        settings = await get_dynamic_camera_stream_settings(self.hass, self.entity_id)
        if settings.orientation is not Orientation.NO_TRANSFORM:
            return url
        return f"ffmpeg:{url}#video=h264#audio=copy"

    async def async_create_stream(self) -> Stream | None:
        """Wait for media, then give a Stream the H.265 URL, which PyAV can open."""
        settings = await get_dynamic_camera_stream_settings(self.hass, self.entity_id)
        startup_preload, self._startup_preload = self._startup_preload, False
        # Home Assistant's preload at startup catches no error, and needs no media yet.
        if not (startup_preload and self.stream is None):
            await self._async_ensure_ready()
        async with self._stream_lock:
            if self.stream is None:
                self.stream = create_stream(
                    self.hass,
                    self._session.rtsp_url,
                    options=self.stream_options,
                    dynamic_stream_settings=settings,
                    stream_label=self.entity_id,
                )
                self.stream.set_update_callback(self.async_write_ha_state)
            return self.stream

    async def _async_ensure_ready(self) -> None:
        """Wait for media; raise with the reason when the camera cannot deliver any."""
        if not self.is_on:
            raise HomeAssistantError(f"{self.name} is switched off")
        try:
            await self._session.async_ensure_ready()
        except LiveViewError as exc:
            raise HomeAssistantError(
                f"Live view for {self.name} failed: {exc}"
            ) from exc

    async def async_record_clip(
        self, filename: str, duration: int, lookback: int
    ) -> None:
        """Write the last lookback and the next duration seconds to an MP4 file."""
        # Before any wait, so that the lookback counts from the call.
        media = self._session.pre_roll.subscribe(lookback)
        try:
            path = await self.hass.async_add_executor_job(
                writable_path, self.hass, filename
            )
            await self._async_ensure_ready()
            release = self._session.async_hold()
            try:
                await async_record_clip(self.hass, media, path, duration)
            finally:
                release()
        finally:
            media.close()

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        """Return the last keyframe as a JPEG, caching only successful decodes."""
        if (keyframe := self._session.last_keyframe) is None:
            return None
        async with self._still_lock:
            if keyframe is not self._still_keyframe:
                self._still = await self._async_decode(keyframe)
                self._still_keyframe = keyframe if self._still is not None else None
        return self._still

    async def _async_decode(self, keyframe: bytes) -> bytes | None:
        """Decode an Annex-B H.265 keyframe to a JPEG with Home Assistant's ffmpeg."""
        try:
            process = await asyncio.create_subprocess_exec(
                get_ffmpeg_manager(self.hass).binary,
                *STILL_ARGS,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                async with asyncio.timeout(STILL_TIMEOUT):
                    jpeg, _ = await process.communicate(keyframe)
            finally:
                if process.returncode is None:
                    process.kill()
        except TimeoutError:
            reason = "ffmpeg timed out"
        except OSError as exc:
            reason = f"ffmpeg did not start: {exc}"
        else:
            if process.returncode == 0 and jpeg:
                return jpeg
            reason = f"ffmpeg exited with {process.returncode}"
        _LOGGER.debug("No still image for %s: %s", self._device.name, reason)
        return None
