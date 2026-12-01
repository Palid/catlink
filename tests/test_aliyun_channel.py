"""Tests for the Aliyun Channel client, entirely against a fake aiohttp session."""

from __future__ import annotations

import asyncio
import base64
from datetime import timedelta
import gc
import hashlib
import hmac
import json
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlparse

from aiohttp import ClientError
from custom_components.catlink.modules import aliyun_channel
from custom_components.catlink.modules.aliyun_channel import (
    AliyunAuthFailed,
    AliyunChannel,
    AliyunError,
    AliyunRequestFailed,
    AliyunSessionExpired,
)
from freezegun import freeze_time
import pytest

REGION_PATH = "/living/account/region/get"
OA_LOGIN_PATH = "/api/prd/loginbyoauth.json"
CREATE_PATH = "/account/createSessionByAuthCode"
REFRESH_PATH = "/account/checkOrRefreshSession"
GET_PATH = "/thing/properties/get"
SET_PATH = "/living/thing/properties/set"
STREAM_QUERY_PATH = "/vision/customer/stream/query"
AUTH_ERROR = {"code": 401, "message": "request auth error."}
REFRESH_REJECTED = {"code": 2401, "message": "refreshToken invalid"}


class FakeResponse:
    """Minimal stand-in for an aiohttp ClientResponse."""

    def __init__(self, payload) -> None:
        """Store the payload to return from json(), or an error to raise."""
        self._payload = payload
        self.status = 200

    async def json(self, **_kwargs) -> dict:
        """Return the recorded payload, or raise a configured decode error."""
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeSession:
    """Records every request and answers from per-path handlers."""

    def __init__(self) -> None:
        """Initialize the request log and handler map."""
        self.requests: list[SimpleNamespace] = []
        self._handlers: dict[str, object] = {}
        self.error: Exception | None = None

    def route(self, path: str, handler) -> None:
        """Register a handler (payload dict or callable) for a path."""
        self._handlers[path] = handler

    def count(self, path: str) -> int:
        """Return how many requests hit a path."""
        return sum(1 for r in self.requests if r.path == path)

    def last(self, path: str) -> SimpleNamespace:
        """Return the most recent request for a path."""
        return next(r for r in reversed(self.requests) if r.path == path)

    async def post(self, url, data=None, headers=None):
        """Record the request and return the routed payload."""
        await asyncio.sleep(0)
        if self.error is not None:
            raise self.error
        path = urlparse(url).path
        if headers["content-type"].startswith("application/x-www-form-urlencoded"):
            body = {key: json.loads(value) for key, value in parse_qsl(data)}
        else:
            body = json.loads(data) if data else {}
        self.requests.append(
            SimpleNamespace(url=url, path=path, headers=headers, body=body, raw=data)
        )
        handler = self._handlers.get(path)
        payload = handler(body) if callable(handler) else handler
        return FakeResponse(payload or {})


def _session_data(iot_expire=86400, refresh_expire=864000, token="tok1", refresh="ref1"):
    """Return a createSession/refresh data body with the given lifetimes."""
    return {
        "code": 200,
        "data": {
            "identityId": "identity-1",
            "iotToken": token,
            "iotTokenExpire": iot_expire,
            "refreshToken": refresh,
            "refreshTokenExpire": refresh_expire,
        },
    }


def _region_ok():
    """Return a region/get success body."""
    return {
        "code": 200,
        "data": {
            "apiGatewayEndpoint": "gw.example.com",
            "oaApiGatewayEndpoint": "oa.example.com",
        },
    }


def _oa_login_ok():
    """Return an OpenAccount loginbyoauth success body."""
    return {
        "data": {
            "code": 1,
            "message": "success",
            "data": {"loginSuccessResult": {"sid": "OASID1", "sidExpireIn": 86400}},
        }
    }


def _oa_signature(request) -> str:
    """Recompute the OpenAccount HmacSHA1 signature over the x-ca headers and form."""
    headers = request.headers
    signed = headers["x-ca-signature-headers"].split(",")
    form = sorted(parse_qsl(request.raw))
    text = "\n".join(
        [
            "POST",
            headers["accept"],
            "",
            headers["content-type"],
            headers["date"],
            *(f"{key}:{headers[key]}" for key in signed),
            f"{request.path}?" + "&".join(f"{k}={v}" for k, v in form),
        ]
    )
    digest = hmac.new(b"test-secret", text.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def make_channel(session, auth_code_fn, country="SG"):
    """Build a channel wired to the fake session with dummy credentials."""
    return AliyunChannel(
        None,
        session,
        country,
        auth_code_fn,
        app_key="test-key",
        app_secret="test-secret",
    )


async def _counting_auth_code(counter, code="AUTHCODE1"):
    """Return an auth-code callable that bumps a mutable counter."""

    async def _fn():
        counter.append(code)
        return code

    return _fn


def _rejecting(*tokens):
    """Return a properties/get handler that rejects these iotTokens with a 401."""

    def _handler(body):
        if body["request"]["iotToken"] in tokens:
            return AUTH_ERROR
        return {"code": 200, "data": {"CatLitterBalance": {"value": "55"}}}

    return _handler


def _sessions(*tokens, iot_expire=86400):
    """Return a createSessionByAuthCode handler issuing these iotTokens in turn."""
    issued = iter(tokens)
    return lambda _body: _session_data(iot_expire=iot_expire, token=next(issued))


def _gateway(create, refresh, read) -> FakeSession:
    """Return a fake gateway that opens sessions and answers refreshes and reads."""
    session = FakeSession()
    session.route(REGION_PATH, _region_ok())
    session.route(OA_LOGIN_PATH, _oa_login_ok())
    session.route(CREATE_PATH, create)
    session.route(REFRESH_PATH, refresh)
    session.route(GET_PATH, read)
    return session


@pytest.fixture
def no_cooldown(monkeypatch):
    """Let a rejection reopen the session right after the previous open."""
    monkeypatch.setattr(aliyun_channel, "REOPEN_COOLDOWN", 0)


async def test_opens_session_from_auth_code() -> None:
    """A session opens: region lookup, OpenAccount sign-in, then createSessionByAuthCode."""
    session = FakeSession()
    session.route(REGION_PATH, _region_ok())
    session.route(OA_LOGIN_PATH, _oa_login_ok())
    session.route(CREATE_PATH, _session_data())
    calls: list[str] = []

    async def auth_code():
        calls.append("code")
        return "AUTHCODE1"

    channel = make_channel(session, auth_code)
    await channel.async_open()

    assert calls == ["code"]
    assert [r.path for r in session.requests] == [
        REGION_PATH,
        OA_LOGIN_PATH,
        CREATE_PATH,
    ]
    region = session.last(REGION_PATH)
    assert region.body["params"] == {
        "authCode": "AUTHCODE1",
        "type": "THIRD_AUTHCODE",
        "countryCode": "SG",
    }
    login = session.last(OA_LOGIN_PATH)
    assert urlparse(login.url).hostname == "oa.example.com"
    assert login.body == {
        "loginByOauthRequest": {
            "oauthPlateform": 23,
            "oauthAppKey": "test-key",
            "authCode": "AUTHCODE1",
            "country": "SG",
            "riskControlInfo": {
                "platformName": "android",
                "USE_OA_PWD_ENCRYPT": "true",
                "USE_H5_NC": "true",
                "signType": "RSA",
            },
        }
    }
    assert login.headers["x-ca-key"] == "test-key"
    assert login.headers["x-ca-signature-method"] == "HmacSHA1"
    assert login.headers["x-ca-signature-headers"] == (
        "x-ca-key,x-ca-nonce,x-ca-signature-method,x-ca-timestamp"
    )
    assert login.headers["x-ca-signature"] == _oa_signature(login)
    create = session.last(CREATE_PATH)
    assert urlparse(create.url).hostname == "gw.example.com"
    assert create.body["request"]["apiVer"] == "1.0.4"
    assert create.body["params"]["request"] == {
        "authCode": "OASID1",
        "accountType": "OA_SESSION",
        "appKey": "test-key",
    }
    assert create.headers["x-ca-key"] == "test-key"


async def test_get_properties_for_iot_id() -> None:
    """Reading properties hits /thing/properties/get and flattens data.<id>.value."""
    session = FakeSession()
    session.route(REGION_PATH, _region_ok())
    session.route(OA_LOGIN_PATH, _oa_login_ok())
    session.route(CREATE_PATH, _session_data())
    session.route(
        GET_PATH,
        {
            "code": 200,
            "data": {
                "RunStatus": {"value": "runStatus=0&biz=0"},
                "CatLitterBalance": {"value": "55"},
            },
        },
    )
    channel = make_channel(session, (await _counting_auth_code([])))
    await channel.async_open()

    result = await channel.async_get_properties("IOTID26CHAR")

    assert result == {
        "RunStatus": "runStatus=0&biz=0",
        "CatLitterBalance": "55",
    }
    req = session.last(GET_PATH)
    assert req.body["request"]["apiVer"] == "1.0.0"
    assert req.body["request"]["iotToken"] == "tok1"
    assert req.body["params"] == {"iotId": "IOTID26CHAR"}
    expected_md5 = base64.b64encode(
        hashlib.md5(json.dumps(req.body).encode()).digest()
    ).decode()
    assert req.headers["content-md5"] == expected_md5


async def test_set_properties_for_iot_id() -> None:
    """Writing properties hits /living/thing/properties/set with iotId and items."""
    session = FakeSession()
    session.route(REGION_PATH, _region_ok())
    session.route(OA_LOGIN_PATH, _oa_login_ok())
    session.route(CREATE_PATH, _session_data())
    session.route(SET_PATH, {"code": 200, "data": {}})
    channel = make_channel(session, (await _counting_auth_code([])))
    await channel.async_open()

    await channel.async_set_properties(
        "IOTID26CHAR", {"RunStatus": "runStatus=1&biz=1"}
    )

    req = session.last(SET_PATH)
    assert req.body["request"]["apiVer"] == "1.0.0"
    assert req.body["params"] == {
        "iotId": "IOTID26CHAR",
        "items": {"RunStatus": "runStatus=1&biz=1"},
    }


async def test_signed_request_for_a_gateway_path() -> None:
    """A signed call posts the path, apiVer, iotToken and params, and returns data."""
    session = FakeSession()
    session.route(REGION_PATH, _region_ok())
    session.route(OA_LOGIN_PATH, _oa_login_ok())
    session.route(CREATE_PATH, _session_data())
    session.route(
        STREAM_QUERY_PATH,
        {"code": 200, "data": {"p2pInfo": {"signalUrl": "wss://signal"}}},
    )
    channel = make_channel(session, (await _counting_auth_code([])))
    await channel.async_open()

    data = await channel.async_request(
        STREAM_QUERY_PATH, "2.2.0", {"iotId": "IOTID26CHAR", "streamType": 0}
    )

    assert data == {"p2pInfo": {"signalUrl": "wss://signal"}}
    req = session.last(STREAM_QUERY_PATH)
    assert urlparse(req.url).hostname == "gw.example.com"
    assert req.body["request"] == {
        "apiVer": "2.2.0",
        "language": "en-US",
        "iotToken": "tok1",
    }
    assert req.body["params"] == {"iotId": "IOTID26CHAR", "streamType": 0}
    assert req.headers["x-ca-key"] == "test-key"
    assert req.headers["x-ca-signature"]


async def test_signed_request_refreshes_and_classifies() -> None:
    """A signed call refreshes a token near expiry and raises a gateway error."""
    session = FakeSession()
    session.route(REGION_PATH, _region_ok())
    session.route(OA_LOGIN_PATH, _oa_login_ok())
    session.route(CREATE_PATH, _session_data(iot_expire=100, refresh_expire=864000))
    session.route(REFRESH_PATH, _session_data(iot_expire=86400, token="tok2"))
    session.route(STREAM_QUERY_PATH, {"code": 9201, "message": "device offline"})
    channel = make_channel(session, (await _counting_auth_code([])))
    await channel.async_open()

    with pytest.raises(AliyunRequestFailed) as err:
        await channel.async_request(STREAM_QUERY_PATH, "2.2.0", {"iotId": "IOT"})

    assert err.value.code == 9201
    assert session.count(REFRESH_PATH) == 1
    assert session.last(STREAM_QUERY_PATH).body["request"]["iotToken"] == "tok2"


async def test_refreshes_ahead_of_expiry() -> None:
    """A token inside the hour margin triggers exactly one checkOrRefreshSession."""
    session = FakeSession()
    session.route(REGION_PATH, _region_ok())
    session.route(OA_LOGIN_PATH, _oa_login_ok())
    session.route(CREATE_PATH, _session_data(iot_expire=100, refresh_expire=864000))
    session.route(REFRESH_PATH, _session_data(iot_expire=86400, token="tok2"))
    session.route(GET_PATH, {"code": 200, "data": {}})
    channel = make_channel(session, (await _counting_auth_code([])))
    await channel.async_open()

    await channel.async_get_properties("IOTID26CHAR")

    assert session.count(REFRESH_PATH) == 1
    assert session.count(CREATE_PATH) == 1
    assert session.last(GET_PATH).body["request"]["iotToken"] == "tok2"


async def test_refresh_happens_once_under_concurrency() -> None:
    """Ten concurrent reads refresh the session exactly once."""
    session = FakeSession()
    session.route(REGION_PATH, _region_ok())
    session.route(OA_LOGIN_PATH, _oa_login_ok())
    session.route(CREATE_PATH, _session_data(iot_expire=100, refresh_expire=864000))
    session.route(REFRESH_PATH, _session_data(iot_expire=86400, token="tok2"))
    session.route(GET_PATH, {"code": 200, "data": {}})
    channel = make_channel(session, (await _counting_auth_code([])))
    await channel.async_open()

    await asyncio.gather(
        *(channel.async_get_properties("IOTID26CHAR") for _ in range(10))
    )

    assert session.count(REFRESH_PATH) == 1
    assert session.count(GET_PATH) == 10


async def test_refresh_failure_falls_back_to_new_auth_code() -> None:
    """A rejected refresh (2401) falls back to a fresh auth code and createSession."""
    session = FakeSession()
    session.route(REGION_PATH, _region_ok())
    session.route(OA_LOGIN_PATH, _oa_login_ok())
    session.route(CREATE_PATH, _session_data(iot_expire=100, refresh_expire=864000))
    session.route(REFRESH_PATH, {"code": 2401, "message": "session expired"})
    session.route(GET_PATH, {"code": 200, "data": {}})
    calls: list[str] = []

    async def auth_code():
        calls.append("code")
        return "AUTHCODE1"

    channel = make_channel(session, auth_code)
    await channel.async_open()

    await channel.async_get_properties("IOTID26CHAR")

    assert len(calls) == 2
    assert session.count(OA_LOGIN_PATH) == 2
    assert session.count(CREATE_PATH) == 2
    assert session.count(REFRESH_PATH) == 1


async def test_rejected_token_is_refreshed_and_resent() -> None:
    """A 401 refreshes without the CatLink Cloud and resends a rebuilt request."""
    session = _gateway(_session_data(), _session_data(token="tok2"), _rejecting("tok1"))
    calls: list[str] = []
    channel = make_channel(session, (await _counting_auth_code(calls)))
    await channel.async_open()

    result = await channel.async_get_properties("IOTID26CHAR")

    assert result == {"CatLitterBalance": "55"}
    first, refresh, resend = session.requests[3:]
    assert [first.path, refresh.path, resend.path] == [GET_PATH, REFRESH_PATH, GET_PATH]
    assert refresh.body["params"]["request"] == {
        "refreshToken": "ref1",
        "identityId": "identity-1",
    }
    assert first.body["request"]["iotToken"] == "tok1"
    assert resend.body["request"]["iotToken"] == "tok2"
    assert resend.body["id"] != first.body["id"]
    assert resend.headers["x-ca-nonce"] != first.headers["x-ca-nonce"]
    assert resend.headers["x-ca-signature"] != first.headers["x-ca-signature"]
    assert calls == ["AUTHCODE1"]


@pytest.mark.usefixtures("no_cooldown")
async def test_rejected_refresh_reopens_and_resends() -> None:
    """A 401 whose refresh is rejected reopens the session once and resends."""
    session = _gateway(_sessions("tok1", "tok2"), REFRESH_REJECTED, _rejecting("tok1"))
    calls: list[str] = []
    channel = make_channel(session, (await _counting_auth_code(calls)))
    await channel.async_open()

    result = await channel.async_get_properties("IOTID26CHAR")

    assert result == {"CatLitterBalance": "55"}
    assert [r.path for r in session.requests[3:]] == [
        GET_PATH,
        REFRESH_PATH,
        REGION_PATH,
        OA_LOGIN_PATH,
        CREATE_PATH,
        GET_PATH,
    ]
    assert session.last(GET_PATH).body["request"]["iotToken"] == "tok2"
    assert len(calls) == 2


async def test_second_rejection_raises_without_looping() -> None:
    """A resend rejected again raises instead of renewing a second time."""
    session = _gateway(_session_data(), _session_data(token="tok2"), AUTH_ERROR)
    channel = make_channel(session, (await _counting_auth_code([])))
    await channel.async_open()

    with pytest.raises(AliyunSessionExpired) as err:
        await channel.async_get_properties("IOTID26CHAR")

    assert err.value.code == 401
    assert session.count(GET_PATH) == 2
    assert session.count(REFRESH_PATH) == 1
    assert session.count(CREATE_PATH) == 1


async def test_concurrent_rejections_refresh_once() -> None:
    """Ten reads rejected together refresh the session once and each resend once."""
    session = _gateway(_session_data(), _session_data(token="tok2"), _rejecting("tok1"))
    channel = make_channel(session, (await _counting_auth_code([])))
    await channel.async_open()

    results = await asyncio.gather(
        *(channel.async_get_properties("IOTID26CHAR") for _ in range(10))
    )

    assert results == [{"CatLitterBalance": "55"}] * 10
    assert session.count(REFRESH_PATH) == 1
    assert session.count(GET_PATH) == 20


@pytest.mark.usefixtures("no_cooldown")
async def test_concurrent_rejections_reopen_once() -> None:
    """Ten reads rejected together with a rejected refresh ask for one auth code."""
    session = _gateway(_sessions("tok1", "tok2"), REFRESH_REJECTED, _rejecting("tok1"))
    calls: list[str] = []
    channel = make_channel(session, (await _counting_auth_code(calls)))
    await channel.async_open()

    await asyncio.gather(
        *(channel.async_get_properties("IOTID26CHAR") for _ in range(10))
    )

    assert len(calls) == 2
    assert session.count(REFRESH_PATH) == 1
    assert session.count(CREATE_PATH) == 2


async def test_reopen_cooldown_limits_auth_code_requests() -> None:
    """Within 15 minutes of any open, a rejection raises its 401 without an auth code."""
    session = _gateway(_sessions("tok1", "tok2"), REFRESH_REJECTED, AUTH_ERROR)
    calls: list[str] = []
    with freeze_time("2026-12-01 10:00:00") as frozen:
        channel = make_channel(session, (await _counting_auth_code(calls)))
        await channel.async_open()

        with pytest.raises(AliyunSessionExpired) as after_open:
            await channel.async_get_properties("IOTID26CHAR")
        assert len(calls) == 1

        frozen.tick(timedelta(minutes=15))
        with pytest.raises(AliyunSessionExpired):
            await channel.async_get_properties("IOTID26CHAR")
        assert len(calls) == 2

        frozen.tick(timedelta(minutes=14))
        with pytest.raises(AliyunSessionExpired) as after_reopen:
            await channel.async_get_properties("IOTID26CHAR")

    assert after_open.value.code == 401
    assert after_reopen.value.code == 401
    assert len(calls) == 2
    assert session.count(REFRESH_PATH) == 3


async def test_clock_driven_reopen_arms_the_cooldown() -> None:
    """A rejection right after a clock-driven reopen raises instead of reopening."""
    session = _gateway(
        _sessions("tok1", "tok2", "tok3", iot_expire=100), REFRESH_REJECTED, AUTH_ERROR
    )
    calls: list[str] = []
    channel = make_channel(session, (await _counting_auth_code(calls)))
    await channel.async_open()

    with pytest.raises(AliyunSessionExpired) as err:
        await channel.async_get_properties("IOTID26CHAR")

    assert err.value.code == 401
    assert len(calls) == 2
    assert [r.path for r in session.requests[3:]] == [
        REFRESH_PATH,
        REGION_PATH,
        OA_LOGIN_PATH,
        CREATE_PATH,
        GET_PATH,
        REFRESH_PATH,
    ]


async def test_failed_reopen_raises_the_rejection() -> None:
    """A reopen whose auth-code request times out raises the 401 and still counts."""
    session = _gateway(_session_data(), REFRESH_REJECTED, AUTH_ERROR)
    calls: list[str] = []

    async def auth_code():
        calls.append("code")
        if len(calls) > 1:
            raise TimeoutError
        return "AUTHCODE1"

    with freeze_time("2026-12-01 10:00:00") as frozen:
        channel = make_channel(session, auth_code)
        await channel.async_open()
        frozen.tick(timedelta(minutes=15))

        with pytest.raises(AliyunSessionExpired) as err:
            await channel.async_get_properties("IOTID26CHAR")

        frozen.tick(timedelta(minutes=14))
        with pytest.raises(AliyunSessionExpired):
            await channel.async_get_properties("IOTID26CHAR")

    assert err.value.code == 401
    assert isinstance(err.value.__cause__, AliyunAuthFailed)
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("answer", "text"),
    [
        (None, "refresh returned no response code"),
        (ClientError("boom"), "transport error: boom"),
    ],
    ids=["no code", "transport error"],
)
async def test_unanswered_refresh_fails_without_a_reopen(answer, text) -> None:
    """A refresh answered without a code, or not at all, is a request failure."""
    session = _gateway(_sessions("tok1", "tok2"), answer, _rejecting("tok1"))
    calls: list[str] = []
    with freeze_time("2026-12-01 10:00:00") as frozen:
        channel = make_channel(session, (await _counting_auth_code(calls)))
        await channel.async_open()
        frozen.tick(timedelta(minutes=15))

        with pytest.raises(AliyunRequestFailed) as err:
            await channel.async_get_properties("IOTID26CHAR")
        assert len(calls) == 1

        session.route(REFRESH_PATH, REFRESH_REJECTED)
        await channel.async_get_properties("IOTID26CHAR")

    assert not isinstance(err.value, AliyunSessionExpired)
    assert str(err.value) == text
    assert len(calls) == 2


async def test_clock_driven_refresh_without_a_code_reopens() -> None:
    """A refresh due by the clock and answered without a code falls back to a reopen."""
    session = _gateway(
        _sessions("tok1", "tok2", iot_expire=100), None, {"code": 200, "data": {}}
    )
    calls: list[str] = []
    channel = make_channel(session, (await _counting_auth_code(calls)))
    await channel.async_open()

    assert await channel.async_get_properties("IOTID26CHAR") == {}

    assert len(calls) == 2
    assert session.count(CREATE_PATH) == 2
    assert session.last(GET_PATH).body["request"]["iotToken"] == "tok2"


async def test_clock_driven_codeless_refresh_recovers_on_the_first_request() -> None:
    """A code-less refresh near expiry reopens at once, not when the refresh expires."""
    session = _gateway(
        _sessions("tok1", "tok2", iot_expire=72000), None, {"code": 200, "data": {}}
    )
    calls: list[str] = []
    with freeze_time("2026-12-01 10:00:00") as frozen:
        channel = make_channel(session, (await _counting_auth_code(calls)))
        await channel.async_open()
        frozen.tick(timedelta(seconds=72000 - 3600 + 1))

        await channel.async_get_properties("IOTID26CHAR")
        frozen.tick(timedelta(hours=1))
        await channel.async_get_properties("IOTID26CHAR")

    assert len(calls) == 2
    assert session.count(REFRESH_PATH) == 1
    assert [
        r.body["request"]["iotToken"] for r in session.requests if r.path == GET_PATH
    ] == ["tok2", "tok2"]


@pytest.mark.usefixtures("no_cooldown")
async def test_renewal_outlives_a_cancelled_caller() -> None:
    """A caller cancelled mid-reopen leaves the new session to the next request."""
    session = _gateway(_sessions("tok1", "tok2"), REFRESH_REJECTED, _rejecting("tok1"))
    calls: list[str] = []
    requested = asyncio.Event()
    release = asyncio.Event()

    async def auth_code():
        calls.append("code")
        if len(calls) > 1:
            requested.set()
            await release.wait()
        return "AUTHCODE1"

    channel = make_channel(session, auth_code)
    await channel.async_open()
    caller = asyncio.create_task(channel.async_get_properties("IOTID26CHAR"))
    await requested.wait()
    caller.cancel()
    with pytest.raises(asyncio.CancelledError):
        await caller
    release.set()

    result = await channel.async_get_properties("IOTID26CHAR")

    assert result == {"CatLitterBalance": "55"}
    assert len(calls) == 2
    assert session.count(CREATE_PATH) == 2
    assert session.last(GET_PATH).body["request"]["iotToken"] == "tok2"


async def test_renewal_failing_after_its_caller_left_is_retrieved(caplog) -> None:
    """A renewal that fails with nobody awaiting it logs no unretrieved exception."""
    session = _gateway(_session_data(), REFRESH_REJECTED, AUTH_ERROR)
    calls: list[str] = []
    requested = asyncio.Event()
    release = asyncio.Event()

    async def auth_code():
        calls.append("code")
        if len(calls) > 1:
            requested.set()
            await release.wait()
            raise TimeoutError
        return "AUTHCODE1"

    with freeze_time("2026-12-01 10:00:00") as frozen:
        channel = make_channel(session, auth_code)
        await channel.async_open()
        frozen.tick(timedelta(minutes=15))
        caller = asyncio.create_task(channel.async_get_properties("IOTID26CHAR"))
        await requested.wait()
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller
        release.set()

        with pytest.raises(AliyunSessionExpired):
            await channel.async_get_properties("IOTID26CHAR")
    del caller
    gc.collect()

    assert len(calls) == 2
    assert "never retrieved" not in caplog.text


async def test_failure_text_carries_the_code() -> None:
    """A rejected request's failure text ends with the gateway's numeric code."""
    session = _gateway(_session_data(), _session_data(token="tok2"), AUTH_ERROR)
    session.route(STREAM_QUERY_PATH, {"code": 9201, "message": "device offline"})
    channel = make_channel(session, (await _counting_auth_code([])))
    await channel.async_open()

    with pytest.raises(AliyunRequestFailed) as rejected:
        await channel.async_get_properties("IOTID26CHAR")
    with pytest.raises(AliyunRequestFailed) as failed:
        await channel.async_request(STREAM_QUERY_PATH, "2.2.0", {"iotId": "IOT"})

    assert str(rejected.value) == "request auth error. (code 401)"
    assert str(failed.value) == "device offline (code 9201)"
    assert str(AliyunRequestFailed("transport error: boom")) == "transport error: boom"


async def test_total_failure_starts_reauth() -> None:
    """When the auth-code callable raises, AliyunAuthFailed propagates."""
    session = FakeSession()

    async def auth_code():
        raise RuntimeError("catlink cloud down")

    channel = make_channel(session, auth_code)

    with pytest.raises(AliyunAuthFailed):
        await channel.async_open()


async def test_transport_error_becomes_request_failed() -> None:
    """An aiohttp transport error surfaces as AliyunRequestFailed, never a raw client error."""
    session = FakeSession()
    session.route(REGION_PATH, _region_ok())
    session.route(OA_LOGIN_PATH, _oa_login_ok())
    session.route(CREATE_PATH, _session_data())
    channel = make_channel(session, (await _counting_auth_code([])))
    await channel.async_open()
    session.error = ClientError("boom")

    with pytest.raises(AliyunRequestFailed):
        await channel.async_get_properties("IOTID26CHAR")


async def test_create_session_failure_is_auth_failed() -> None:
    """A rejected createSessionByAuthCode raises AliyunAuthFailed for reauth."""
    session = FakeSession()
    session.route(REGION_PATH, _region_ok())
    session.route(OA_LOGIN_PATH, _oa_login_ok())
    session.route(CREATE_PATH, {"code": 29020, "message": "bad auth code"})
    channel = make_channel(session, (await _counting_auth_code([])))

    with pytest.raises(AliyunAuthFailed):
        await channel.async_open()


async def test_oa_login_failure_is_auth_failed() -> None:
    """A rejected OpenAccount sign-in raises AliyunAuthFailed and opens no session."""
    session = FakeSession()
    session.route(REGION_PATH, _region_ok())
    session.route(OA_LOGIN_PATH, {"data": {"code": 2, "message": "auth code invalid"}})
    channel = make_channel(session, (await _counting_auth_code([])))

    with pytest.raises(AliyunAuthFailed):
        await channel.async_open()
    assert session.count(CREATE_PATH) == 0


async def test_region_without_oa_endpoint_is_request_failed() -> None:
    """A region answer naming no OpenAccount endpoint stops before signing in."""
    session = FakeSession()
    session.route(
        REGION_PATH, {"code": 200, "data": {"apiGatewayEndpoint": "gw.example.com"}}
    )
    channel = make_channel(session, (await _counting_auth_code([])))

    with pytest.raises(AliyunRequestFailed):
        await channel.async_open()
    assert session.count(OA_LOGIN_PATH) == 0


async def test_non_json_body_becomes_request_failed() -> None:
    """A non-JSON body (a decode error) surfaces as AliyunRequestFailed, not ValueError."""
    session = FakeSession()
    session.route(REGION_PATH, _region_ok())
    session.route(OA_LOGIN_PATH, _oa_login_ok())
    session.route(CREATE_PATH, _session_data())
    session.route(GET_PATH, json.JSONDecodeError("Expecting value", "<html>", 0))
    channel = make_channel(session, (await _counting_auth_code([])))
    await channel.async_open()

    with pytest.raises(AliyunRequestFailed):
        await channel.async_get_properties("IOTID26CHAR")


async def test_incomplete_session_is_request_failed() -> None:
    """A 200 missing a session field raises an AliyunError, never a bare KeyError."""
    session = FakeSession()
    session.route(REGION_PATH, _region_ok())
    session.route(OA_LOGIN_PATH, _oa_login_ok())
    session.route(
        CREATE_PATH,
        {
            "code": 200,
            "data": {
                "identityId": "identity-1",
                "iotToken": "tok1",
                "iotTokenExpire": 86400,
            },
        },
    )
    channel = make_channel(session, (await _counting_auth_code([])))

    with pytest.raises(AliyunError):
        await channel.async_open()
