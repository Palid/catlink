"""Account module for CatLink."""

from asyncio import TimeoutError
import base64
import datetime
import hashlib
import logging
import time

from aiohttp import ClientConnectorError
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding

from homeassistant.const import CONF_DEVICES, CONF_PASSWORD, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import aiohttp_client, issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from ..const import (
    _LOGGER,
    ACCOUNT_ID_PATH,
    ACCOUNT_UNIT_VALUES,
    CONF_ACCOUNT_ID,
    CONF_ACCOUNT_UNITS,
    CONF_ALIYUN_CLOUD_KEY,
    CONF_ALIYUN_CLOUD_SECRET,
    CONF_API_BASE,
    CONF_CLIENT_SERVER,
    CONF_COUNTRY_CODE,
    CONF_EMAIL,
    CONF_LANGUAGE,
    CONF_PHONE,
    CONF_PHONE_IAC,
    CONF_SCAN_INTERVAL,
    CONF_UPDATE_INTERVAL,
    DEFAULT_API_BASE,
    DOMAIN,
    RSA_PUBLIC_KEY,
    SCAN_INTERVAL,
    SIGN_KEY,
)
from ..helpers import Helper, SignInPausedError, account_uid, format_api_error
from .aliyun_channel import AliyunAuthFailed, AliyunChannel, AliyunRequestFailed

API_ALIYUN_AUTH_CODE = "token/user/auth/aliLive/authCode"

_SENSITIVE_LOG_KEYS = frozenset({"token", "email", "mobile", "phone", "password"})

EVICTION_REPAIR_THRESHOLD = 3
EVICTION_WINDOW = datetime.timedelta(minutes=60)
EVICTION_QUIET_PERIOD = datetime.timedelta(hours=24)
EVICTION_LEARN_MORE_URL = (
    "https://github.com/Palid/catlink#one-session-per-account"
)


def _redact_for_log(value):
    """Blank credential and identifier fields so a response is safe to log."""
    if isinstance(value, dict):
        return {
            key: "***" if key in _SENSITIVE_LOG_KEYS else _redact_for_log(sub)
            for key, sub in value.items()
        }
    if isinstance(value, list):
        return [_redact_for_log(item) for item in value]
    return value


class Account:
    """Account class for CatLink integration."""

    def __init__(self, hass: HomeAssistant, config: dict) -> None:
        """Initialize the account."""
        self._config = config
        self.hass = hass
        self.http = aiohttp_client.async_create_clientsession(hass, auto_cleanup=False)
        self._aliyun: AliyunChannel | None = None
        self._eviction_times: list[datetime.datetime] = []
        self._eviction_repair_active = False
        self.sign_in_paused = False
        self._pause_store: Store | None = None
        self._expect_ended_session = False

    async def async_load_sign_in_paused(self, entry_id: str) -> None:
        """Read the persisted pause flag, which setup must know before any sign-in."""
        self._pause_store = Store(self.hass, 1, f"{DOMAIN}/sign_in-{entry_id}.json")
        stored = await self._pause_store.async_load() or {}
        self.sign_in_paused = isinstance(stored, dict) and bool(stored.get("paused"))

    async def async_set_sign_in_paused(self, paused: bool) -> None:
        """Pause or resume signing in, and persist the choice."""
        self.sign_in_paused = paused
        self._expect_ended_session = not paused
        if self._pause_store is not None:
            await self._pause_store.async_save({"paused": paused})

    def get_config(self, key, default=None) -> str:
        """Return the config of the account."""
        val = self._config.get(key)
        if val is not None:
            return val
        domain_data = self.hass.data.get(DOMAIN) or {}
        global_config = domain_data.get("config") or {}
        return global_config.get(key, default)

    @property
    def phone(self) -> str:
        """Return the phone of the account."""
        return self._config.get(CONF_PHONE)

    @property
    def email(self) -> str:
        """Return the email of the account."""
        return self._config.get(CONF_EMAIL)

    @property
    def password(self) -> str:
        """Return the encrypted password of the account."""
        return self.encrypt_password(self._config.get(CONF_PASSWORD))

    @property
    def account_id(self) -> str:
        """Return the stable cloud id of the account."""
        return self._config.get(CONF_ACCOUNT_ID) or ""

    @property
    def client_server(self) -> str | None:
        """Return the profile's clientServer market code, if the profile named one."""
        return self._config.get(CONF_CLIENT_SERVER)

    @property
    def country_code(self) -> str | None:
        """Return the profile's country code, if the profile named one."""
        return self._config.get(CONF_COUNTRY_CODE)

    @property
    def uid(self):
        """Return the unique id of the account."""
        return account_uid(self._config)

    @property
    def token(self) -> str:
        """Return the token of the account."""
        return self._config.get(CONF_TOKEN) or ""

    @property
    def update_interval(self) -> datetime.timedelta:
        """Return the update interval of the account. Default is 1 minute."""
        interval = (
            self.get_config(CONF_UPDATE_INTERVAL)
            or self.get_config(CONF_SCAN_INTERVAL)
            or SCAN_INTERVAL
        )
        return Helper.calculate_update_interval(interval)

    def api_url(self, api="") -> str:
        """Return the full url of the api."""
        if api[:6] == "https:" or api[:5] == "http:":
            return api
        bas = self.get_config(CONF_API_BASE) or DEFAULT_API_BASE
        return f"{bas.rstrip('/')}/{api.lstrip('/')}"

    async def request(self, api, pms=None, method="GET", **kwargs) -> dict:
        """Request the api."""
        retried = kwargs.pop("_retried", False)
        method = method.upper()
        url = self.api_url(api)
        kws = {
            "timeout": 60,
            "headers": {
                "language": self.get_config(CONF_LANGUAGE, "en_US"),
                "User-Agent": "CATLINK/4.1.5 (iPhone; iOS 26.2.1; Scale/3.00)",
                "app_version": "4.1.5",
                "system_version": "26.2.1",
                "token": self.token,
            },
        }
        kws.update(kwargs)
        redact_response = kws.pop("_redact_response", False)
        if pms is None:
            pms = {}
        signed = dict(pms)
        signed["noncestr"] = int(time.time() * 1000)
        if self.token:
            signed[CONF_TOKEN] = self.token
        signed["sign"] = self.params_sign(signed)
        if method in ["GET"]:
            kws["params"] = signed
        elif method in ["POST_GET"]:
            method = "POST"
            kws["params"] = signed
        else:
            kws["data"] = signed
        try:
            req = await self.http.request(method, url, **kws)
            result = await req.json() or {}
            if _LOGGER.isEnabledFor(logging.DEBUG):
                if redact_response:
                    _LOGGER.debug("API response %s %s: <redacted>", method, api)
                else:
                    _LOGGER.debug(
                        "API response %s %s: %s", method, api, _redact_for_log(result)
                    )

            if result.get("returnCode") == 1002 and not retried:
                if self.sign_in_paused:
                    _LOGGER.debug("Session ended (1002) while sign-in is paused")
                    raise SignInPausedError("CatLink sign-in is paused")
                if self._expect_ended_session:
                    self._expect_ended_session = False
                    _LOGGER.debug("Session ended while paused (1002); signing in")
                else:
                    self._note_eviction()
                    _LOGGER.info("Session evicted (1002); reclaiming the Session")
                if await self.async_login():
                    return await self.request(api, pms, method, _retried=True, **kwargs)
                self._start_reauth()
            else:
                if result.get("returnCode") != 1002:
                    self._expect_ended_session = False
                self._clear_eviction_repair_if_quiet()

            return result
        except (ClientConnectorError, TimeoutError) as exc:  # noqa: UP041
            _LOGGER.error("Request api failed: %s", [method, url, api, exc])
        return {}

    def _note_eviction(self) -> None:
        """Record an Eviction and raise the repair once they cluster."""
        now = dt_util.utcnow()
        self._eviction_times = [
            t for t in self._eviction_times if now - t < EVICTION_QUIET_PERIOD
        ]
        self._eviction_times.append(now)
        recent = [t for t in self._eviction_times if now - t < EVICTION_WINDOW]
        if len(recent) >= EVICTION_REPAIR_THRESHOLD:
            self._raise_eviction_repair()

    def _clear_eviction_repair_if_quiet(self) -> None:
        """Drop the repair once the Account has gone quiet for the quiet period."""
        if not self._eviction_repair_active:
            return
        now = dt_util.utcnow()
        self._eviction_times = [
            t for t in self._eviction_times if now - t < EVICTION_QUIET_PERIOD
        ]
        if not self._eviction_times:
            self._clear_eviction_repair()

    def _config_entry(self):
        """Return the config entry this Account belongs to, if it is set up."""
        if not self.uid:
            return None
        return self.hass.config_entries.async_entry_for_domain_unique_id(
            DOMAIN, self.uid
        )

    def _raise_eviction_repair(self) -> None:
        """Explain the one-Session-per-Account rule through a repair issue."""
        entry = self._config_entry()
        if entry is None or self._eviction_repair_active:
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"repeated_eviction_{entry.entry_id}",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="repeated_eviction",
            learn_more_url=EVICTION_LEARN_MORE_URL,
        )
        self._eviction_repair_active = True

    def _clear_eviction_repair(self) -> None:
        """Withdraw the repair issue."""
        entry = self._config_entry()
        if entry is not None:
            ir.async_delete_issue(
                self.hass, DOMAIN, f"repeated_eviction_{entry.entry_id}"
            )
        self._eviction_repair_active = False

    def _start_reauth(self) -> None:
        """Route a failed reclaim to re-authentication for the entry."""
        entry = self._config_entry()
        if entry is not None:
            entry.async_start_reauth(self.hass)

    async def async_login(self) -> bool:
        """Sign in with the account identifier the entry holds."""
        if self.sign_in_paused:
            raise SignInPausedError("CatLink sign-in is paused")
        if self.email:
            api = "login/email/v2"
            pms = {
                "email": self.email,
                "platform": "ANDROID",
                "os": "HomeAssistant-catlink",
                "password": self.password,
            }
        else:
            api = "login/password"
            pms = {
                "platform": "ANDROID",
                "internationalCode": self._config.get(CONF_PHONE_IAC),
                "mobile": str(self.phone),
                "password": self.password,
            }
        self._config.update(
            {
                CONF_TOKEN: None,
            }
        )
        rsp = await self.request(api, pms, "POST")
        tok = rsp.get("data", {}).get("token")
        if not tok:
            _LOGGER.error("Sign-in failed: %s", format_api_error(rsp))
            return False
        self._config.update(
            {
                CONF_TOKEN: tok,
            }
        )
        await self.async_fetch_account_id()
        await self.async_check_auth(True)
        return True

    async def async_fetch_account_id(self) -> str:
        """Read the stable cloud id of the account from its profile."""
        rsp = await self.request("token/user/info", _retried=True)
        account_id = rsp.get("data")
        for key in ACCOUNT_ID_PATH:
            account_id = (account_id or {}).get(key)
        app_user = (rsp.get("data") or {}).get("appUser") or {}
        client_server = app_user.get("clientServer")
        if client_server is not None:
            self._config[CONF_CLIENT_SERVER] = str(client_server)
        country_code = app_user.get("countryCode")
        if country_code is not None:
            self._config[CONF_COUNTRY_CODE] = country_code
        if account_id:
            self._config.update(
                {
                    CONF_ACCOUNT_ID: str(account_id),
                }
            )
        else:
            _LOGGER.warning(
                "Account profile has no %s (returnCode: %s)",
                ".".join(ACCOUNT_ID_PATH),
                rsp.get("returnCode"),
            )
        return self.account_id

    async def async_check_auth(self, save=False) -> dict:
        """Check the auth of the account."""
        uid = self.uid
        if not uid:
            if not save and not self.sign_in_paused:
                await self.async_login()
            return {}
        fnm = f"{DOMAIN}/auth-{uid}.json"
        sto = Store(self.hass, 1, fnm)
        old = await sto.async_load() or {}
        if save:
            cfg = {
                CONF_PHONE: self.phone,
                CONF_TOKEN: self.token,
            }
            if cfg.get(CONF_TOKEN) == old.get(CONF_TOKEN):
                cfg["update_at"] = old.get("update_at")
            else:
                cfg["update_at"] = f"{datetime.datetime.today()}"
            await sto.async_save(cfg)
            return cfg
        if old.get(CONF_TOKEN):
            self._config.update(
                {
                    CONF_TOKEN: old.get(CONF_TOKEN),
                }
            )
        elif not self.sign_in_paused:
            await self.async_login()
        return old

    async def get_devices(self) -> list:
        """Get the devices of the account."""
        if not self.token:
            if not await self.async_login():
                return []
        api = "token/device/union/list/sorted"
        rsp = await self.request(api, {"type": "NONE"})
        dls = rsp.get("data", {}).get(CONF_DEVICES) or []
        if not dls:
            _LOGGER.warning("Got devices for %s failed: %s", self.phone, rsp)
        return dls

    async def get_cats(self, timezone_id: str | None = None) -> list:
        """Get the cats of the account."""
        if not self.token:
            if not await self.async_login():
                return []
        api = "token/pet/health/v3/cats"
        params: dict[str, str] = {}
        if timezone_id:
            params["timezoneId"] = timezone_id
        rsp = await self.request(api, params)
        cats = rsp.get("data", {}).get("cats") or []
        if not cats:
            _LOGGER.warning("Got cats for %s failed: %s", self.phone, rsp)
        return cats

    async def get_cat_summary_simple(
        self,
        pet_id: str,
        date: str,
        timezone_id: str | None,
        sport: int = 1,
    ) -> dict:
        """Get a cat summary for a given date."""
        if not self.token:
            if not await self.async_login():
                return {}
        api = "token/pet/health/v3/summarySimple"
        params = {
            "petId": pet_id,
            "date": date,
            "sport": sport,
        }
        if timezone_id:
            params["timezoneId"] = timezone_id
        rsp = await self.request(api, params)
        return rsp.get("data") or {}

    async def get_unit_info(self) -> dict:
        """Get the units set on the account."""
        rsp = await self.request(
            "token/user/getUnitInfoByUid", method="POST", _retried=True
        )
        if rsp.get("returnCode") != 0:
            return {}
        return (rsp.get("data") or {}).get("unitInfo") or {}

    async def set_units(self, value: int) -> bool:
        """Set the weight and temperature units of the account."""
        params = {"unitWeight": str(value), "unitTemperature": str(value)}
        rsp = await self.request(
            "token/user/unitSetting", params, "POST", _retried=True
        )
        return rsp.get("returnCode") == 0

    async def async_apply_units(self) -> bool:
        """Set the units chosen in the options; return whether they were written."""
        try:
            target = ACCOUNT_UNIT_VALUES.get(self.get_config(CONF_ACCOUNT_UNITS))
            if target is None or not self.token:
                return False
            info = await self.get_unit_info()
            current = [info.get("unitWeight"), info.get("unitTemperature")]
            if not all(isinstance(value, int) for value in current):
                _LOGGER.warning(
                    "Setting the units of the CatLink Account failed: the current"
                    " units could not be read"
                )
                return False
            if current == [target, target]:
                return False
            if not await self.set_units(target):
                _LOGGER.warning(
                    "Setting the units of the CatLink Account failed: the CatLink"
                    " Cloud did not accept them"
                )
                return False
        except Exception as exc:  # setup must go on whatever the cloud does
            _LOGGER.warning("Setting the units of the CatLink Account failed: %s", exc)
            return False
        return True

    async def async_aliyun_channel(self) -> AliyunChannel:
        """Return the Aliyun Channel, opening it lazily on first request."""
        if self._aliyun is None:
            app_key = self.get_config(CONF_ALIYUN_CLOUD_KEY)
            app_secret = self.get_config(CONF_ALIYUN_CLOUD_SECRET)
            if not app_key or not app_secret:
                raise AliyunAuthFailed("Aliyun credentials are not configured")
            self._aliyun = AliyunChannel(
                self.hass,
                self.http,
                self._aliyun_country(),
                self._async_aliyun_auth_code,
                app_key=app_key,
                app_secret=app_secret,
            )
        return self._aliyun

    async def async_check_aliyun_credentials(
        self, app_key: str, app_secret: str
    ) -> None:
        """Open a throwaway Aliyun session with these credentials, then drop it.

        The Account's own Aliyun Channel is left alone. The authorisation code is
        fetched first so that a CatLink Cloud without one raises
        AliyunRequestFailed rather than passing for rejected credentials.
        """
        code = await self._async_aliyun_auth_code()
        if not code:
            raise AliyunRequestFailed("CatLink Cloud returned no authorisation code")

        async def issued_code() -> str:
            return code

        channel = AliyunChannel(
            self.hass,
            self.http,
            self._aliyun_country(),
            issued_code,
            app_key=app_key,
            app_secret=app_secret,
        )
        try:
            await channel.async_open()
        finally:
            await channel.async_close()

    async def _async_aliyun_auth_code(self) -> str:
        """Fetch a fresh Aliyun authorisation code from the CatLink Cloud.

        The code arrives as a bare ``data`` string, so the response is kept out
        of the shared debug line rather than logged in clear.
        """
        rsp = await self.request(
            API_ALIYUN_AUTH_CODE, {}, "POST", _redact_response=True
        )
        code = rsp.get("data")
        if not code:
            _LOGGER.error("Aliyun auth code request failed for %s", self.phone)
            return ""
        return code

    def _aliyun_country(self) -> str:
        """Derive the two-letter Aliyun country from the CatLink Cloud host."""
        base = self.get_config(CONF_API_BASE) or DEFAULT_API_BASE
        if "sgp" in base:
            return "SG"
        if "usa" in base:
            return "US"
        return "CN"

    @staticmethod
    def params_sign(pms: dict) -> str:
        """Sign the params."""
        lst = list(pms.items())
        lst.sort()
        pms = [f"{k}={v}" for k, v in lst]
        pms.append(f"key={SIGN_KEY}")
        pms = "&".join(pms)
        return hashlib.md5(pms.encode()).hexdigest().upper()

    @staticmethod
    def encrypt_password(pwd) -> str:
        """Encrypt the password."""
        pwd = f"{pwd}"
        md5 = hashlib.md5(pwd.encode()).hexdigest().lower()
        sha = hashlib.sha1(md5.encode()).hexdigest().upper()
        pub = serialization.load_der_public_key(
            base64.b64decode(RSA_PUBLIC_KEY), default_backend()
        )
        pad = padding.PKCS1v15()
        return base64.b64encode(pub.encrypt(sha.encode(), pad)).decode()
