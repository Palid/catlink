"""Tests for the camera entity on a real entry against a fake CatLink Cloud and Aliyun."""

import asyncio
import logging
from pathlib import Path
import re
import threading
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

from custom_components.catlink.const import (
    CAMERA_CODEC_H264,
    CONF_ACCOUNT_ID,
    CONF_ALIYUN_CLOUD_KEY,
    CONF_ALIYUN_CLOUD_SECRET,
    CONF_API_BASE,
    CONF_CAMERA_CODEC,
    CONF_PHONE,
    CONF_PHONE_IAC,
    CONF_PRE_ROLL_SECONDS,
    DOMAIN,
)
from custom_components.catlink.devices import scooper_pro_ultra
from custom_components.catlink.modules.live_view import session as live_view
from custom_components.catlink.modules.live_view.session import LiveSession
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.camera import (
    CameraEntityFeature,
    CameraState,
    StreamType,
    async_get_image,
    async_get_stream_source,
)
from homeassistant.components.camera.webrtc import (
    CameraWebRTCProvider,
    async_register_webrtc_provider,
)
from homeassistant.components.event import EventDeviceClass
from homeassistant.components.ffmpeg import get_ffmpeg_manager
from homeassistant.components.stream import Orientation
from homeassistant.const import (
    CONF_PASSWORD,
    EVENT_HOMEASSISTANT_STARTED,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    entity_platform,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.template import Template
from homeassistant.setup import async_setup_component

from .live_view_fakes import keyframe, p_frame, play, until

CAMERA_ENTITY_ID = "camera.visual_pro_ultra_eeff_camera"
ACTIVITY_ENTITY_ID = "event.visual_pro_ultra_eeff_camera_activity"
WEIGHT_ENTITY_ID = "sensor.visual_pro_ultra_eeff_weight"
SIGN_IN_ENTITY_ID = "switch.catlink_sign_in"
CREATE_STREAM = "custom_components.catlink.entities.camera.create_stream"
RECORD_CLIP = "custom_components.catlink.entities.camera.async_record_clip"
RECORD = {"entity_id": CAMERA_ENTITY_ID, "filename": "/media/visit.mp4"}
# Not a code the Aliyun Channel takes for a rejected session, which it would renew.
AUTH_ERROR = {"code": 403, "message": "auth error"}
# The Aliyun Channel may append the response code to the reason.
AUTH_FAILURE = (
    r"^Live view for PU Camera failed: stream/query failed: auth error"
    r"( \(code 403\))?$"
)
IDLE_TIMEOUT = 0.05
BACKOFF = 0.2
PRO_ULTRA = {
    "id": "pu-1",
    "deviceType": "VISUAL_PRO_ULTRA",
    "mac": "AABBCCDDEEFF",
    "model": "ScooperPROUltra",
    "deviceName": "PU",
}
SCOOPER = {
    "id": "sc-1",
    "deviceType": "SCOOPER",
    "mac": "112233445566",
    "deviceName": "S",
}


def _response(body: dict) -> MagicMock:
    """Wrap a JSON body as an aiohttp response."""
    resp = MagicMock()
    resp.json = AsyncMock(return_value=body)
    return resp


class FakeCloud:
    """A fake CatLink Cloud and Aliyun gateway counting sign-ins and stream/query."""

    def __init__(self) -> None:
        """Accept the stored token; report the camera on; give no Signalling URL."""
        self.login_count = 0
        self.valid_tokens = {"tok-1"}
        self.sleep_mode = 0
        self.stream_queries = 0
        self.stream_query_answer = {"code": 200, "data": {}}

    async def request(self, method, url, **kwargs):
        """Answer a CatLink Cloud request."""
        pms = kwargs.get("data") or kwargs.get("params") or {}
        if url.endswith("login/password"):
            self.login_count += 1
            self.valid_tokens.add("fresh-tok")
            body = {"returnCode": 0, "data": {"token": "fresh-tok"}}
        elif pms.get("token") not in self.valid_tokens:
            body = {"returnCode": 1002, "msg": "Illegal token"}
        elif url.endswith("token/user/info"):
            body = {"returnCode": 0, "data": {"appUser": {"id": "acc-1"}}}
        elif url.endswith("token/device/union/list/sorted"):
            body = {"returnCode": 0, "data": {"devices": [PRO_ULTRA, SCOOPER]}}
        elif url.endswith("visualScooper/briefInfo"):
            body = {"returnCode": 0, "data": {"deviceInfo": {"iotId": "iot-1"}}}
        elif url.endswith("aliLive/authCode"):
            body = {"returnCode": 0, "data": "auth-code"}
        else:
            body = {"returnCode": 0, "data": {}}
        return _response(body)

    async def post(self, url, **kwargs):
        """Answer an Aliyun gateway request; stream/query gets stream_query_answer."""
        if url.endswith("/living/account/region/get"):
            body = {
                "code": 200,
                "data": {
                    "apiGatewayEndpoint": "gateway.invalid",
                    "oaApiGatewayEndpoint": "oa.invalid",
                },
            }
        elif url.endswith("/api/prd/loginbyoauth.json"):
            body = {"data": {"code": 1, "data": {"loginSuccessResult": {"sid": "s"}}}}
        elif url.endswith("/account/createSessionByAuthCode"):
            body = {
                "code": 200,
                "data": {
                    "identityId": "identity",
                    "iotToken": "iot-tok",
                    "iotTokenExpire": 72000,
                    "refreshToken": "refresh-tok",
                    "refreshTokenExpire": 720000,
                },
            }
        elif url.endswith("/thing/properties/get"):
            body = {
                "code": 200,
                "data": {
                    "SleepMode": {"value": self.sleep_mode},
                    "DeviceWeihgt": {"value": "4300"},
                },
            }
        elif url.endswith("/vision/customer/stream/query"):
            self.stream_queries += 1
            body = self.stream_query_answer
        else:
            body = {"code": 200, "data": {}}
        return _response(body)


@pytest.fixture
def fake_cloud():
    """Patch the Account's HTTP session onto a fake cloud and return it."""
    fake = FakeCloud()
    session = MagicMock(request=fake.request, post=fake.post)
    with patch(
        "custom_components.catlink.modules.account.aiohttp_client."
        "async_create_clientsession",
        return_value=session,
    ):
        yield fake


@pytest.fixture
async def setup_entry(
    hass: HomeAssistant,
    enable_custom_integrations,
    hass_storage,
    fake_cloud,
    socket_enabled,
):
    """Set up an entry signed in with a stored token; unload it afterwards."""
    hass_storage["catlink/auth-acc-1.json"] = {
        "version": 1,
        "data": {"phone": "13812345678", "token": "tok-1"},
    }
    entries: list[MockConfigEntry] = []

    async def _setup(**options) -> MockConfigEntry:
        """Set up the entry with these options."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={
                CONF_PHONE_IAC: "86",
                CONF_PHONE: "13812345678",
                CONF_API_BASE: "https://app.catlinks.cn/api/",
                CONF_PASSWORD: "secret",
                CONF_ACCOUNT_ID: "acc-1",
                CONF_ALIYUN_CLOUD_KEY: "key",
                CONF_ALIYUN_CLOUD_SECRET: "secret",
            },
            options=options,
            unique_id="acc-1",
            entry_id="camera-entry",
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        entries.append(entry)
        return entry

    yield _setup
    for entry in entries:
        await hass.config_entries.async_unload(entry.entry_id)


def camera_entity(hass: HomeAssistant):
    """Return the Pro Ultra's camera entity object."""
    return next(
        e
        for p in entity_platform.async_get_platforms(hass, DOMAIN)
        for e in p.entities.values()
        if e.entity_id == CAMERA_ENTITY_ID
    )


def live_session(hass: HomeAssistant) -> LiveSession:
    """Return the Live Session the Pro Ultra's camera entity started."""
    return camera_entity(hass)._session


async def turn_on_preload(hass: HomeAssistant, hass_ws_client) -> None:
    """Turn on Home Assistant's Preload stream setting for the Pro Ultra's camera."""
    # The client freezes the HTTP routes, which stream adds to when it is set up.
    assert await async_setup_component(hass, "stream", {})
    assert await async_setup_component(hass, "camera", {})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": "camera/update_prefs",
            "entity_id": CAMERA_ENTITY_ID,
            "preload_stream": True,
        }
    )
    assert (await client.receive_json())["success"]


async def test_one_camera_per_pro_ultra(hass: HomeAssistant, setup_entry) -> None:
    """Test the Pro Ultra gets exactly one camera and the Scooper none."""
    entry = await setup_entry()

    cameras = [
        (e.entity_id, e.unique_id)
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if e.domain == "camera"
    ]
    assert cameras == [(CAMERA_ENTITY_ID, "VISUAL_PRO_ULTRA_AABBCCDDEEFF-camera")]
    state = hass.states.get(CAMERA_ENTITY_ID)
    assert state.state == CameraState.IDLE
    assert state.attributes["supported_features"] == CameraEntityFeature.STREAM


async def test_camera_activity_fires_the_event_and_the_weight_burst(
    hass: HomeAssistant, setup_entry
) -> None:
    """Test only the Pro Ultra gets the event entity, and a QP step reaches it."""
    entry = await setup_entry()
    events = [
        (e.entity_id, e.unique_id)
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if e.domain == "event"
    ]
    assert events == [
        (ACTIVITY_ENTITY_ID, "VISUAL_PRO_ULTRA_AABBCCDDEEFF-camera_activity")
    ]
    state = hass.states.get(ACTIVITY_ENTITY_ID)
    assert state.state == STATE_UNKNOWN
    assert state.attributes["device_class"] == EventDeviceClass.MOTION
    assert state.attributes["event_types"] == ["activity"]
    device = camera_entity(hass)._device
    session = live_session(hass)

    session._activity_detected(36.0, 32.7333)
    await hass.async_block_till_done()

    state = hass.states.get(ACTIVITY_ENTITY_ID)
    assert state.state != STATE_UNKNOWN
    assert state.attributes["event_type"] == "activity"
    assert state.attributes["baseline_qp"] == 36.0
    assert state.attributes["fast_qp"] == 32.7
    burst = device._weight_burst
    assert not burst.done()

    await hass.config_entries.async_unload(entry.entry_id)
    await asyncio.wait({burst}, timeout=1)
    assert burst.cancelled()
    session._activity_detected(36.0, 32.7333)
    assert device._weight_burst is None


@pytest.mark.parametrize("change", ["rename", "reload"])
async def test_camera_activity_survives_a_rename_and_a_reload(
    hass: HomeAssistant, setup_entry, change: str
) -> None:
    """Test the camera entity added again is connected once, with no burst left."""
    entry = await setup_entry()
    before = live_session(hass)
    device = camera_entity(hass)._device
    before._activity_detected(36.0, 32.0)
    burst = device._weight_burst

    if change == "rename":
        er.async_get(hass).async_update_entity(
            CAMERA_ENTITY_ID, new_entity_id="camera.renamed"
        )
        await hass.async_block_till_done()
        session = before
    else:
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        session = live_session(hass)
        assert not before._activity_listeners
    await asyncio.wait({burst}, timeout=1)
    assert burst.cancelled()
    assert device._weight_burst is None

    assert len(session._activity_listeners) == 1
    session._activity_detected(30.0, 36.0)
    await hass.async_block_till_done()
    assert hass.states.get(ACTIVITY_ENTITY_ID).attributes["baseline_qp"] == 30.0
    assert device._weight_burst is not None


async def test_hanging_sign_in_during_a_burst_happens_once(
    hass: HomeAssistant, setup_entry, fake_cloud
) -> None:
    """Test a burst that needs a sign-in which hangs gives up without trying again."""
    await setup_entry()
    device = camera_entity(hass)._device
    account = device.account
    sign_ins = []

    async def request(method, url, **kwargs):
        """Hang every sign-in."""
        if url.endswith("login/password"):
            sign_ins.append(url)
            await asyncio.Event().wait()
        return await fake_cloud.request(method, url, **kwargs)

    fake_cloud.valid_tokens.clear()
    account.http.request = request
    account._aliyun._issued_at = 0
    with (
        patch.object(scooper_pro_ultra, "WEIGHT_READ_TIMEOUT", 0.02),
        patch.object(scooper_pro_ultra, "WEIGHT_BURST_INTERVAL", 0.01),
        patch.object(scooper_pro_ultra, "WEIGHT_BURST_DURATION", 0.1),
    ):
        device.async_camera_activity(36.0, 32.0)
        await device._weight_burst

    assert len(sign_ins) == 1
    assert len(account._eviction_times) == 1
    assert not ir.async_get(hass).issues


async def test_weight_says_when_it_was_read(
    hass: HomeAssistant, setup_entry, fake_cloud
) -> None:
    """Test a template can parse the weight's read_at, which a failed read keeps."""
    await setup_entry()
    device = camera_entity(hass)._device
    recent = Template(
        f"{{{{ now() - as_datetime(state_attr('{WEIGHT_ENTITY_ID}', 'read_at'),"
        " as_datetime(0)) < timedelta(seconds=30) }}",
        hass,
    )
    read_at = hass.states.get(WEIGHT_ENTITY_ID).attributes["read_at"]
    assert isinstance(read_at, str)
    assert read_at.endswith("+00:00")
    assert recent.async_render() is True

    device.account.http.post = AsyncMock(return_value=_response(AUTH_ERROR))
    await device.update_device_detail()
    await hass.async_block_till_done()

    assert hass.states.get(WEIGHT_ENTITY_ID).attributes["read_at"] == read_at

    device._weight_read_at = None
    device._handle_listeners()
    assert recent.async_render() is False


async def test_stream_source_is_the_rtsp_url_without_opening_a_session(
    hass: HomeAssistant, setup_entry, fake_cloud
) -> None:
    """Test the default stream source is the loopback RTSP URL, taken at once."""
    await setup_entry()
    session = live_session(hass)

    source = await async_get_stream_source(hass, CAMERA_ENTITY_ID)

    assert source == session.rtsp_url
    assert source.startswith("rtsp://127.0.0.1:")
    await hass.async_block_till_done()
    assert not session.streaming
    assert fake_cloud.stream_queries == 0


async def test_h264_option_hands_go2rtc_an_ffmpeg_source(
    hass: HomeAssistant, setup_entry
) -> None:
    """Test the H.264 option wraps the RTSP URL for go2rtc's ffmpeg."""
    await setup_entry(**{CONF_CAMERA_CODEC: CAMERA_CODEC_H264})
    session = live_session(hass)

    source = await async_get_stream_source(hass, CAMERA_ENTITY_ID)

    assert source == f"ffmpeg:{session.rtsp_url}#video=h264#audio=copy"


async def test_h264_option_leaves_the_stream_component_on_h265(
    hass: HomeAssistant, setup_entry, hass_ws_client
) -> None:
    """Test the HLS fallback's Stream opens the plain RTSP URL in H.264 mode."""
    await setup_entry(**{CONF_CAMERA_CODEC: CAMERA_CODEC_H264})
    session = live_session(hass)
    client = await hass_ws_client(hass)

    with (
        patch.object(LiveSession, "async_ensure_ready"),
        patch(CREATE_STREAM) as create_stream,
    ):
        create_stream.return_value.start = AsyncMock()
        create_stream.return_value.stop = AsyncMock()
        create_stream.return_value.endpoint_url.return_value = "/api/hls/t/m.m3u8"
        await client.send_json_auto_id(
            {"type": "camera/stream", "entity_id": CAMERA_ENTITY_ID}
        )
        msg = await client.receive_json()

    assert msg["success"]
    assert msg["result"] == {"url": "/api/hls/t/m.m3u8"}
    create_stream.assert_called_once()
    assert create_stream.call_args.args == (hass, session.rtsp_url)
    assert (
        await async_get_stream_source(hass, CAMERA_ENTITY_ID)
        == f"ffmpeg:{session.rtsp_url}#video=h264#audio=copy"
    )


async def test_h264_option_leaves_an_orientation_to_go2rtc(
    hass: HomeAssistant, setup_entry, hass_ws_client
) -> None:
    """Test H.264 mode hands go2rtc the plain URL once an orientation transcodes it."""
    await setup_entry(**{CONF_CAMERA_CODEC: CAMERA_CODEC_H264})
    session = live_session(hass)
    client = await hass_ws_client(hass)

    await client.send_json_auto_id(
        {
            "type": "camera/update_prefs",
            "entity_id": CAMERA_ENTITY_ID,
            "orientation": Orientation.ROTATE_RIGHT,
        }
    )
    assert (await client.receive_json())["success"]

    assert await async_get_stream_source(hass, CAMERA_ENTITY_ID) == session.rtsp_url


async def test_switched_off_camera_refuses_to_stream(
    hass: HomeAssistant, setup_entry, fake_cloud, hass_ws_client
) -> None:
    """Test SleepMode 1 turns the camera off; Home Assistant refuses its streams."""
    fake_cloud.sleep_mode = 1
    entry = await setup_entry()
    entity = camera_entity(hass)
    client = await hass_ws_client(hass)

    assert not entity.is_on
    assert (
        hass.states.get(CAMERA_ENTITY_ID).attributes["supported_features"]
        == CameraEntityFeature.STREAM
    )
    with pytest.raises(HomeAssistantError, match="Camera is off"):
        await async_get_stream_source(hass, CAMERA_ENTITY_ID)
    with patch(CREATE_STREAM) as create_stream:
        await client.send_json_auto_id(
            {"type": "camera/stream", "entity_id": CAMERA_ENTITY_ID}
        )
        msg = await client.receive_json()
    assert msg["error"] == {"code": "start_stream_failed", "message": "Camera is off"}
    create_stream.assert_not_called()
    assert fake_cloud.stream_queries == 0

    fake_cloud.sleep_mode = 0
    await hass.data[DOMAIN]["entry_coordinators"][entry.entry_id].async_refresh()

    assert entity.is_on
    assert (
        await async_get_stream_source(hass, CAMERA_ENTITY_ID)
        == live_session(hass).rtsp_url
    )


async def test_record_fails_fast_when_the_live_session_cannot_open(
    hass: HomeAssistant, setup_entry, fake_cloud
) -> None:
    """Test camera.record raises the Live Session's reason at once, with no Stream."""
    fake_cloud.stream_query_answer = AUTH_ERROR
    await setup_entry()
    session = live_session(hass)

    with (
        patch(CREATE_STREAM) as create_stream,
        pytest.raises(HomeAssistantError, match=AUTH_FAILURE),
    ):
        async with asyncio.timeout(5):
            await hass.services.async_call("camera", "record", RECORD, blocking=True)

    create_stream.assert_not_called()
    assert fake_cloud.stream_queries == 1
    assert session._runner is None
    assert not session.streaming


async def test_record_refuses_a_switched_off_camera_without_a_live_session(
    hass: HomeAssistant, setup_entry, fake_cloud
) -> None:
    """Test camera.record on a switched-off camera fails at once and opens nothing."""
    fake_cloud.sleep_mode = 1
    await setup_entry()

    with (
        patch.object(LiveSession, "async_ensure_ready") as ensure_ready,
        patch(CREATE_STREAM) as create_stream,
        pytest.raises(HomeAssistantError, match="^PU Camera is switched off$"),
    ):
        await hass.services.async_call("camera", "record", RECORD, blocking=True)

    ensure_ready.assert_not_called()
    create_stream.assert_not_called()
    assert fake_cloud.stream_queries == 0


async def test_stream_request_answers_with_the_live_session_failure(
    hass: HomeAssistant, setup_entry, fake_cloud, hass_ws_client
) -> None:
    """Test the HLS stream request returns the Live Session's failure, not a hang."""
    fake_cloud.stream_query_answer = AUTH_ERROR
    await setup_entry()
    client = await hass_ws_client(hass)

    with patch(CREATE_STREAM) as create_stream:
        await client.send_json_auto_id(
            {"type": "camera/stream", "entity_id": CAMERA_ENTITY_ID}
        )
        async with asyncio.timeout(5):
            msg = await client.receive_json()

    assert msg["error"]["code"] == "start_stream_failed"
    assert re.match(AUTH_FAILURE, msg["error"]["message"])
    create_stream.assert_not_called()
    assert fake_cloud.stream_queries == 1


@pytest.mark.parametrize(
    ("sleep_mode", "refusal"),
    [(1, "^PU Camera is switched off$"), (0, AUTH_FAILURE)],
    ids=["switched_off", "live_session_fails"],
)
async def test_preload_gets_its_stream_and_record_is_still_gated(
    hass: HomeAssistant,
    setup_entry,
    fake_cloud,
    hass_ws_client,
    sleep_mode: int,
    refusal: str,
) -> None:
    """Test startup preload gets its Stream at once, and a later record is refused."""
    fake_cloud.sleep_mode = sleep_mode
    fake_cloud.stream_query_answer = AUTH_ERROR
    await turn_on_preload(hass, hass_ws_client)
    hass.set_state(CoreState.starting)
    await setup_entry()

    with patch(CREATE_STREAM) as create_stream:
        stream = create_stream.return_value
        stream.start = AsyncMock()
        stream.stop = AsyncMock()
        stream.async_record = AsyncMock()
        hass.set_state(CoreState.running)
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        await hass.async_block_till_done()
        assert fake_cloud.stream_queries == 0
        with pytest.raises(HomeAssistantError, match=refusal):
            await hass.services.async_call("camera", "record", RECORD, blocking=True)

    create_stream.assert_called_once()
    stream.start.assert_awaited_once()
    assert camera_entity(hass).stream is stream
    stream.async_record.assert_not_called()


@pytest.mark.parametrize(
    ("sleep_mode", "refusal"),
    [(1, "^PU Camera is switched off$"), (0, AUTH_FAILURE)],
    ids=["switched_off", "live_session_fails"],
)
async def test_camera_added_after_startup_is_gated_despite_preload(
    hass: HomeAssistant,
    setup_entry,
    fake_cloud,
    hass_ws_client,
    sleep_mode: int,
    refusal: str,
) -> None:
    """Test a camera re-added after startup with preload on gates its first record."""
    fake_cloud.sleep_mode = sleep_mode
    fake_cloud.stream_query_answer = AUTH_ERROR
    entry = await setup_entry()
    await turn_on_preload(hass, hass_ws_client)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert camera_entity(hass).stream is None

    with (
        patch(CREATE_STREAM) as create_stream,
        pytest.raises(HomeAssistantError, match=refusal),
    ):
        async with asyncio.timeout(5):
            await hass.services.async_call("camera", "record", RECORD, blocking=True)

    create_stream.assert_not_called()


async def test_startup_preload_skips_the_wait_only_once(
    hass: HomeAssistant, setup_entry, fake_cloud, hass_ws_client
) -> None:
    """Test only the first Stream request after startup skips the wait, even failed."""
    fake_cloud.stream_query_answer = AUTH_ERROR
    await turn_on_preload(hass, hass_ws_client)
    hass.set_state(CoreState.starting)
    await setup_entry()
    hass.set_state(CoreState.running)
    entity = camera_entity(hass)
    unavailable = HomeAssistantError("Stream integration is not set up.")

    with patch(CREATE_STREAM, side_effect=unavailable) as create_stream:
        with pytest.raises(HomeAssistantError, match="^Stream integration is not"):
            await entity.async_create_stream()
        with pytest.raises(HomeAssistantError, match=AUTH_FAILURE):
            await entity.async_create_stream()

    create_stream.assert_called_once()
    assert entity.stream is None
    assert fake_cloud.stream_queries == 1


async def test_every_stream_request_waits_for_the_live_session(
    hass: HomeAssistant, setup_entry
) -> None:
    """Test a Stream already held is handed out only once its Live Session opens."""
    await setup_entry()
    entity = camera_entity(hass)
    failure = live_view.LiveViewError("stream/query failed: auth error")

    with (
        patch.object(
            LiveSession, "async_ensure_ready", side_effect=[None, failure]
        ) as ensure_ready,
        patch(CREATE_STREAM) as create_stream,
    ):
        create_stream.return_value.stop = AsyncMock()
        stream = await entity.async_create_stream()
        with pytest.raises(HomeAssistantError, match=AUTH_FAILURE):
            await entity.async_create_stream()

    assert stream is create_stream.return_value
    assert entity.stream is stream
    create_stream.assert_called_once()
    assert ensure_ready.await_count == 2


class FakeWebRtcProvider(CameraWebRTCProvider):
    """A WebRTC provider, like go2rtc, that records the sources it is asked about."""

    def __init__(self) -> None:
        """Start with no sources seen."""
        self.sources: list[str] = []

    @property
    def domain(self) -> str:
        """Return the provider's domain."""
        return "test"

    def async_is_supported(self, stream_source: str) -> bool:
        """Record the source and accept it."""
        self.sources.append(stream_source)
        return True

    async def async_handle_async_webrtc_offer(self, *args) -> None:
        """Ignore offers."""

    async def async_on_webrtc_candidate(self, *args) -> None:
        """Ignore candidates."""


async def test_camera_switched_off_at_startup_still_loads_under_webrtc(
    hass: HomeAssistant, setup_entry, fake_cloud
) -> None:
    """Test a camera asleep at startup is added, and waking it flips no feature."""
    assert await async_setup_component(hass, "camera", {})
    provider = FakeWebRtcProvider()
    async_register_webrtc_provider(hass, provider)
    await hass.async_block_till_done()
    fake_cloud.sleep_mode = 1

    entry = await setup_entry()
    entity = camera_entity(hass)
    url = live_session(hass).rtsp_url

    assert hass.states.get(CAMERA_ENTITY_ID).state == CameraState.IDLE
    assert not entity.is_on
    assert len(provider.sources) == 1
    assert provider.sources[0].startswith("rtsp://")
    assert entity.camera_capabilities.frontend_stream_types == {
        StreamType.HLS,
        StreamType.WEB_RTC,
    }

    fake_cloud.sleep_mode = 0
    await hass.data[DOMAIN]["entry_coordinators"][entry.entry_id].async_refresh()
    await hass.async_block_till_done()

    assert entity.is_on
    assert entity.supported_features == CameraEntityFeature.STREAM
    assert len(provider.sources) == 1
    assert await async_get_stream_source(hass, CAMERA_ENTITY_ID) == url
    assert fake_cloud.stream_queries == 0


async def test_still_before_any_keyframe_opens_no_session(
    hass: HomeAssistant, setup_entry, fake_cloud
) -> None:
    """Test a still request before the first keyframe has no image and no session."""
    await setup_entry()
    session = live_session(hass)

    with (
        patch("asyncio.create_subprocess_exec") as spawn,
        pytest.raises(HomeAssistantError, match="Unable to get image"),
    ):
        await async_get_image(hass, CAMERA_ENTITY_ID)
    await hass.async_block_till_done()

    spawn.assert_not_called()
    assert not session.streaming
    assert fake_cloud.stream_queries == 0


async def test_still_decodes_each_keyframe_once(
    hass: HomeAssistant, setup_entry, fake_cloud
) -> None:
    """Test the last keyframe is decoded to a JPEG once and then served from cache."""
    await setup_entry()
    entity = camera_entity(hass)
    session = live_session(hass)
    process = MagicMock(returncode=0)
    process.communicate = AsyncMock(return_value=(b"jpeg-1", b""))

    with (
        patch.object(
            LiveSession, "last_keyframe", new_callable=PropertyMock
        ) as keyframe,
        patch(
            "asyncio.create_subprocess_exec", AsyncMock(return_value=process)
        ) as spawn,
    ):
        keyframe.return_value = b"keyframe-1"
        first = await async_get_image(hass, CAMERA_ENTITY_ID)
        again = await entity.async_camera_image()
        keyframe.return_value = b"keyframe-2"
        process.communicate.return_value = (b"jpeg-2", b"")
        second = await entity.async_camera_image()

    assert (first.content, again, second) == (b"jpeg-1", b"jpeg-1", b"jpeg-2")
    assert spawn.await_count == 2
    assert spawn.await_args.args == (
        get_ffmpeg_manager(hass).binary,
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
    assert [c.args for c in process.communicate.await_args_list] == [
        (b"keyframe-1",),
        (b"keyframe-2",),
    ]
    await hass.async_block_till_done()
    assert session._runner is None
    assert not session.streaming
    assert fake_cloud.stream_queries == 0


async def test_failed_still_decode_is_retried_on_the_next_request(
    hass: HomeAssistant, setup_entry, caplog: pytest.LogCaptureFixture
) -> None:
    """Test a failed decode is not cached: the next request retries, at debug."""
    await setup_entry()
    entity = camera_entity(hass)
    process = MagicMock(returncode=1)
    process.communicate = AsyncMock(return_value=(b"", b""))

    with (
        patch.object(
            LiveSession,
            "last_keyframe",
            new_callable=PropertyMock,
            return_value=b"keyframe-1",
        ),
        patch(
            "asyncio.create_subprocess_exec", AsyncMock(return_value=process)
        ) as spawn,
        caplog.at_level(logging.DEBUG),
    ):
        failed = [await entity.async_camera_image() for _ in range(2)]
        process.returncode = 0
        process.communicate.return_value = (b"jpeg-1", b"")
        recovered = [await entity.async_camera_image() for _ in range(2)]

    assert failed == [None, None]
    assert recovered == [b"jpeg-1", b"jpeg-1"]
    assert spawn.await_count == 3
    still = [r for r in caplog.records if r.getMessage().startswith("No still image")]
    assert [r.levelno for r in still] == [logging.DEBUG] * 2


async def test_live_view_uses_the_current_session_without_signing_in(
    hass: HomeAssistant, setup_entry, fake_cloud, connect
) -> None:
    """Test a failed open queries once, not after the reader left, and never signs in."""
    await setup_entry()
    session = live_session(hass)

    with (
        patch.object(live_view, "IDLE_TIMEOUT", IDLE_TIMEOUT),
        patch.object(live_view, "RECONNECT_BACKOFF", BACKOFF),
    ):
        reader = await play(connect, session.rtsp_url)
        await until(lambda: fake_cloud.stream_queries)
        reader.writer.close()
        await asyncio.sleep(2 * BACKOFF)

    assert fake_cloud.stream_queries == 1
    assert fake_cloud.login_count == 0


async def test_renaming_the_entity_restarts_the_live_view_on_a_new_url(
    hass: HomeAssistant, setup_entry, fake_cloud, connect
) -> None:
    """Test the re-added camera listens on a new URL and a reader there opens a session."""
    await setup_entry()
    entity = camera_entity(hass)
    session = entity._session
    old_url = session.rtsp_url
    old_reader = await play(connect, old_url)

    er.async_get(hass).async_update_entity(
        CAMERA_ENTITY_ID, new_entity_id="camera.renamed"
    )
    await hass.async_block_till_done()

    assert entity._session is session
    assert session.rtsp_url != old_url
    assert await asyncio.wait_for(old_reader.reader.read(), 2) == b""
    with pytest.raises(OSError):
        await connect(old_url)
    assert await async_get_stream_source(hass, "camera.renamed") == session.rtsp_url
    queries = fake_cloud.stream_queries
    with (
        patch.object(live_view, "IDLE_TIMEOUT", IDLE_TIMEOUT),
        patch.object(live_view, "RECONNECT_BACKOFF", BACKOFF),
    ):
        reader = await play(connect, session.rtsp_url)
        await until(lambda: fake_cloud.stream_queries > queries)
        reader.writer.close()
        await asyncio.sleep(2 * BACKOFF)


async def test_paused_and_ended_session_makes_the_camera_unavailable(
    hass: HomeAssistant, setup_entry, fake_cloud, connect, caplog
) -> None:
    """Test a paused, ended Session fails live view and the camera, signing in never."""
    entry = await setup_entry()
    session = live_session(hass)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": SIGN_IN_ENTITY_ID}, blocking=True
    )
    fake_cloud.valid_tokens.clear()
    account = hass.data[DOMAIN]["accounts"]["acc-1"]
    await (await account.async_aliyun_channel()).async_close()

    reader = await play(connect, session.rtsp_url)
    await until(lambda: "Live view for" in caplog.text)
    reader.writer.close()
    assert "failed: CatLink sign-in is paused\n" in caplog.text
    await hass.data[DOMAIN]["entry_coordinators"][entry.entry_id].async_refresh()

    assert hass.states.get(CAMERA_ENTITY_ID).state == STATE_UNAVAILABLE
    assert fake_cloud.stream_queries == 0
    assert fake_cloud.login_count == 0


async def test_unloading_the_entry_stops_the_live_view(
    hass: HomeAssistant, setup_entry, connect
) -> None:
    """Test unloading the entry closes the Live Session, its server and its readers."""
    entry = await setup_entry()
    session = live_session(hass)
    reader = await play(connect, session.rtsp_url)

    assert await hass.config_entries.async_unload(entry.entry_id)

    assert await asyncio.wait_for(reader.reader.read(), 2) == b""
    with pytest.raises(OSError):
        await connect(session.rtsp_url)
    assert session._runner is None


async def test_failed_server_start_does_not_break_the_unload(
    hass: HomeAssistant, setup_entry, caplog: pytest.LogCaptureFixture
) -> None:
    """Test a camera whose RTSP server cannot start is not added, and unload is clean."""
    with patch(
        "custom_components.catlink.modules.live_view.rtsp.asyncio.start_server",
        side_effect=OSError("no ports"),
    ):
        entry = await setup_entry()
    assert "Error adding entity camera" in caplog.text
    assert hass.states.get(CAMERA_ENTITY_ID) is None
    caplog.clear()

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert "Error while removing entity" not in caplog.text


async def record_clip(hass: HomeAssistant, filename: Path, **data) -> None:
    """Call catlink.record_clip on the Pro Ultra's camera."""
    async with asyncio.timeout(5):
        await hass.services.async_call(
            DOMAIN,
            "record_clip",
            {"entity_id": CAMERA_ENTITY_ID, "filename": str(filename), **data},
            blocking=True,
        )


@pytest.fixture
def allowed(hass: HomeAssistant, tmp_path: Path) -> Path:
    """Return a directory Home Assistant may write to."""
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    hass.config.allowlist_external_dirs = {str(allowed)}
    return allowed


def push_seconds(session: LiveSession, seconds: int) -> None:
    """Push media into the Pre-Roll, a keyframe leading each second."""
    for index in range(10 * seconds):
        key = index % 10 == 0
        session.pre_roll.push_video(keyframe() if key else p_frame(), 100 * index, key)


async def test_pre_roll_holds_the_live_session_until_the_unload(
    hass: HomeAssistant, setup_entry, fake_cloud
) -> None:
    """Test the pre-roll option opens a session at once, which the unload lets go."""
    entry = await setup_entry(**{CONF_PRE_ROLL_SECONDS: 10})
    session = live_session(hass)

    assert len(session._holds) == 1
    await until(lambda: fake_cloud.stream_queries)

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert session._holds == set()
    assert session._runner is None


@pytest.mark.parametrize("options", [{}, {CONF_PRE_ROLL_SECONDS: 0}])
async def test_without_a_pre_roll_the_camera_stays_on_demand(
    hass: HomeAssistant, setup_entry, fake_cloud, options: dict
) -> None:
    """Test no option, or 0, takes no hold and opens no session."""
    await setup_entry(**options)
    session = live_session(hass)

    assert session._holds == set()
    assert session._runner is None
    assert fake_cloud.stream_queries == 0


async def test_record_clip_refuses_a_path_that_is_not_allowed(
    hass: HomeAssistant, setup_entry, fake_cloud, allowed: Path
) -> None:
    """Test a path outside the allowed directories is refused with no session."""
    await setup_entry()

    with pytest.raises(HomeAssistantError, match="^Cannot write .* no access to path$"):
        await record_clip(hass, allowed.parent / "visit.mp4")

    assert fake_cloud.stream_queries == 0


async def test_record_clip_refuses_a_switched_off_camera(
    hass: HomeAssistant, setup_entry, fake_cloud, allowed: Path
) -> None:
    """Test a switched-off camera is refused at once, whatever the Pre-Roll holds."""
    fake_cloud.sleep_mode = 1
    await setup_entry(**{CONF_PRE_ROLL_SECONDS: 10})
    push_seconds(live_session(hass), 2)

    with pytest.raises(HomeAssistantError, match="^PU Camera is switched off$"):
        await record_clip(hass, allowed / "visit.mp4")

    assert list(allowed.iterdir()) == []
    assert fake_cloud.stream_queries == 0


async def test_record_clip_fails_fast_when_the_live_session_cannot_open(
    hass: HomeAssistant, setup_entry, fake_cloud, allowed: Path
) -> None:
    """Test the Live Session's reason is raised at once and nothing is retried."""
    fake_cloud.stream_query_answer = AUTH_ERROR
    await setup_entry()
    session = live_session(hass)

    with pytest.raises(HomeAssistantError, match=AUTH_FAILURE):
        await record_clip(hass, allowed / "visit.mp4")

    assert list(allowed.iterdir()) == []
    assert fake_cloud.stream_queries == 1
    assert session._runner is None
    assert session.pre_roll._subscriptions == set()


@pytest.mark.parametrize(
    ("pre_roll", "lookback", "expected"), [(3, 1, 1), (3, 60, 3), (0, 60, 0)]
)
async def test_record_clip_caps_the_lookback_at_the_pre_roll(
    hass: HomeAssistant,
    setup_entry,
    allowed: Path,
    pre_roll: int,
    lookback: int,
    expected: int,
) -> None:
    """Test the clip gets the lookback the Pre-Roll has, from a keyframe, and a hold."""
    await setup_entry(**{CONF_PRE_ROLL_SECONDS: pre_roll})
    session = live_session(hass)
    holds = len(session._holds)
    clips = []

    async def record(hass, media, path, duration) -> None:
        """Note what the clip starts with and the holds taken meanwhile."""
        clips.append((await anext(media), path, duration, len(session._holds)))

    with (
        patch.object(LiveSession, "async_ensure_ready"),
        patch(RECORD_CLIP, record),
    ):
        push_seconds(session, 6)
        await record_clip(hass, allowed / "visit.mp4", duration=7, lookback=lookback)

    [(media, path, duration, held)] = clips
    assert media[0].keyframe
    assert expected <= (media[-1].position - media[0].position + 100) / 1000
    assert (media[-1].position - media[0].position) / 1000 < expected + 1
    assert (path, duration) == (str(allowed / "visit.mp4"), 7)
    assert held == holds + 1
    assert len(session._holds) == holds
    assert session.pre_roll._subscriptions == set()


async def test_record_clips_can_overlap(
    hass: HomeAssistant, setup_entry, allowed: Path
) -> None:
    """Test a clip starts while another is still recording."""
    await setup_entry()
    both = asyncio.Barrier(2)

    async def record(*args) -> None:
        """Return once two clips are recording."""
        await both.wait()

    with (
        patch.object(LiveSession, "async_ensure_ready"),
        patch(RECORD_CLIP, record),
    ):
        await asyncio.gather(
            record_clip(hass, allowed / "1.mp4"), record_clip(hass, allowed / "2.mp4")
        )
    # Older Home Assistant versions skip this semaphore when one entity is called.
    assert camera_entity(hass).parallel_updates is None


@pytest.mark.parametrize("options", [{}, {CONF_PRE_ROLL_SECONDS: 3}])
async def test_a_hold_and_a_clip_leave_the_state_to_the_live_session(
    hass: HomeAssistant, setup_entry, allowed: Path, options: dict
) -> None:
    """Test the camera is idle or streaming as media flows, and never recording."""
    await setup_entry(**options)
    session = live_session(hass)
    states = [hass.states.get(CAMERA_ENTITY_ID).state]

    async def record(*args) -> None:
        """Note the state while the clip records."""
        states.append(hass.states.get(CAMERA_ENTITY_ID).state)

    with (
        patch.object(LiveSession, "async_ensure_ready"),
        patch(RECORD_CLIP, record),
    ):
        await record_clip(hass, allowed / "1.mp4")
        session._set_state(True)
        states.append(hass.states.get(CAMERA_ENTITY_ID).state)
        await record_clip(hass, allowed / "2.mp4")
        session._set_state(False)
    states.append(hass.states.get(CAMERA_ENTITY_ID).state)

    assert states == [
        CameraState.IDLE,
        CameraState.IDLE,
        CameraState.STREAMING,
        CameraState.STREAMING,
        CameraState.IDLE,
    ]


async def test_record_clip_refuses_a_directory(
    hass: HomeAssistant, setup_entry, fake_cloud, allowed: Path
) -> None:
    """Test a filename that is a directory is refused before anything is recorded."""
    await setup_entry()

    for filename in (allowed, f"{allowed}/new/"):
        with pytest.raises(HomeAssistantError, match="it is a directory$"):
            await record_clip(hass, filename)

    assert list(allowed.iterdir()) == []
    assert fake_cloud.stream_queries == 0


async def test_record_clip_resolves_the_directory(
    hass: HomeAssistant, setup_entry, allowed: Path
) -> None:
    """Test two names of one directory give the same path, so clips cannot collide."""
    await setup_entry()
    (allowed / "real").mkdir()
    (allowed / "link").symlink_to(allowed / "real")

    with (
        patch.object(LiveSession, "async_ensure_ready"),
        patch(RECORD_CLIP) as record,
    ):
        await record_clip(hass, allowed / "real" / "visit.mp4")
        await record_clip(hass, allowed / "link" / "visit.mp4")

    first, second = (call.args[2] for call in record.await_args_list)
    assert first == second


async def test_unloading_the_entry_completes_a_running_clip(
    hass: HomeAssistant, setup_entry, allowed: Path
) -> None:
    """Test an unload ends a clip at once, long before its duration is up."""
    entry = await setup_entry(**{CONF_PRE_ROLL_SECONDS: 10})
    session = live_session(hass)
    written = []

    async def record(hass, media, path, duration) -> None:
        """Take media until it ends."""
        written.extend([m async for batch in media for m in batch])

    with (
        patch.object(LiveSession, "async_ensure_ready"),
        patch(RECORD_CLIP, record),
    ):
        push_seconds(session, 2)
        clip = asyncio.create_task(
            record_clip(hass, allowed / "visit.mp4", duration=600, lookback=10)
        )
        await until(lambda: written or session.pre_roll._subscriptions)
        assert await hass.config_entries.async_unload(entry.entry_id)
        await clip

    assert len(written) == 20
    assert session._holds == set()
    assert session._runner is None


async def test_record_clip_during_an_unload_opens_no_session(
    hass: HomeAssistant, setup_entry, fake_cloud, allowed: Path
) -> None:
    """Test a clip whose entity is removed during its path check is refused."""
    entry = await setup_entry()
    session = live_session(hass)
    checking, unloaded = threading.Event(), threading.Event()

    def slow_check(hass, filename: str) -> str:
        """Allow the path once the entry is unloaded."""
        checking.set()
        unloaded.wait(5)
        return filename

    with patch("custom_components.catlink.entities.camera.writable_path", slow_check):
        clip = asyncio.create_task(record_clip(hass, allowed / "visit.mp4"))
        await until(checking.is_set)
        assert await hass.config_entries.async_unload(entry.entry_id)
        unloaded.set()
        with pytest.raises(HomeAssistantError, match="The Live Session closed$"):
            await clip

    assert fake_cloud.stream_queries == 0
    assert session._runner is None
