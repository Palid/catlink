"""Tests for CatLink integration setup."""

from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.catlink import async_setup
from custom_components.catlink.const import (
    ACCOUNT_UNITS_KEEP,
    ACCOUNT_UNITS_METRIC,
    CONF_ACCOUNTS,
    CONF_ACCOUNT_ID,
    CONF_ACCOUNT_UNITS,
    CONF_PHONE,
    CONF_PHONE_IAC,
    DOMAIN,
    SUPPORTED_DOMAINS,
)
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_DEVICES
from homeassistant.core import HomeAssistant


@pytest.fixture
def mock_config_entry():
    """Return a mock config entry."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_PHONE_IAC: "86",
            CONF_PHONE: "13812345678",
            "api_base": "https://app.catlinks.cn/api/",
            "password": "testpass",
        },
        options={},
        entry_id="test-entry-id",
    )


@pytest.fixture
def mock_account():
    """Mock Account class."""
    with patch("custom_components.catlink.Account") as mock:
        instance = mock.return_value
        instance.uid = "86-13812345678"
        instance.account_id = ""
        instance.async_check_auth = AsyncMock()
        instance.async_load_sign_in_paused = AsyncMock()
        instance.async_apply_units = AsyncMock(return_value=False)
        yield mock


@pytest.fixture
def mock_coordinator():
    """Mock DevicesCoordinator class."""
    with patch("custom_components.catlink.DevicesCoordinator") as mock:
        instance = mock.return_value
        instance.name = f"{DOMAIN}-86-13812345678-devices"
        instance.async_refresh = AsyncMock()
        instance.data = {}
        yield mock


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_async_setup(hass: HomeAssistant) -> None:
    """Test async_setup initializes hass.data structure."""
    result = await async_setup(hass, {})

    assert result is True
    assert DOMAIN in hass.data
    assert CONF_ACCOUNTS in hass.data[DOMAIN]
    assert CONF_DEVICES in hass.data[DOMAIN]
    assert "coordinators" in hass.data[DOMAIN]
    assert "add_entities" in hass.data[DOMAIN]
    assert "config" in hass.data[DOMAIN]
    assert "entry_coordinators" in hass.data[DOMAIN]


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_async_setup_entry(
    hass: HomeAssistant,
    mock_config_entry,
    mock_account,
    mock_coordinator,
) -> None:
    """Test async_setup_entry loads config entry and forwards platforms."""
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN].setdefault(CONF_ACCOUNTS, {})
    hass.data[DOMAIN].setdefault(CONF_DEVICES, {})
    hass.data[DOMAIN].setdefault("coordinators", {})
    hass.data[DOMAIN].setdefault("add_entities", {})
    hass.data[DOMAIN].setdefault("config", {})
    hass.data[DOMAIN].setdefault("entry_coordinators", {})

    mock_config_entry.add_to_hass(hass)

    result = await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert result is True
    assert mock_config_entry.state is ConfigEntryState.LOADED
    mock_account.return_value.async_check_auth.assert_called_once()
    mock_coordinator.return_value.async_refresh.assert_called_once()
    assert mock_account.return_value.uid in hass.data[DOMAIN][CONF_ACCOUNTS]
    assert mock_config_entry.entry_id in hass.data[DOMAIN]["entry_coordinators"]


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_async_unload_entry(
    hass: HomeAssistant,
    mock_config_entry,
    mock_account,
    mock_coordinator,
) -> None:
    """Test async_unload_entry cleans up hass.data."""
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN].setdefault(CONF_ACCOUNTS, {})
    hass.data[DOMAIN].setdefault(CONF_DEVICES, {})
    hass.data[DOMAIN].setdefault("coordinators", {})
    hass.data[DOMAIN].setdefault("add_entities", {})
    hass.data[DOMAIN].setdefault("config", {})
    hass.data[DOMAIN].setdefault("entry_coordinators", {})

    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert result is True
    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED
    assert "86-13812345678" not in hass.data[DOMAIN][CONF_ACCOUNTS]
    assert (
        f"{DOMAIN}-86-13812345678-{CONF_DEVICES}"
        not in hass.data[DOMAIN]["coordinators"]
    )
    assert mock_config_entry.entry_id not in hass.data[DOMAIN]["entry_coordinators"]


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_async_setup_entry_adopts_account_id_learned_during_refresh(
    hass: HomeAssistant,
    mock_account,
    mock_coordinator,
) -> None:
    """Test a legacy entry adopts the Account id its refresh re-login teaches it.

    A stored token means async_check_auth does not sign in, so the Account id is
    only known once the refresh's re-login fetches it; adoption must run after
    the refresh.
    """
    mock_account.return_value.account_id = ""
    mock_account.return_value.uid = "86-13812345678"

    async def _learn_account_id() -> None:
        mock_account.return_value.account_id = "acc-1"
        mock_account.return_value.uid = "acc-1"

    mock_coordinator.return_value.async_refresh = AsyncMock(
        side_effect=_learn_account_id
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_PHONE_IAC: "86",
            CONF_PHONE: "13812345678",
            "api_base": "https://app.catlinks.cn/api/",
            "password": "testpass",
        },
        options={},
        unique_id="86-13812345678",
    )

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN].setdefault(CONF_ACCOUNTS, {})
    hass.data[DOMAIN].setdefault(CONF_DEVICES, {})
    hass.data[DOMAIN].setdefault("coordinators", {})
    hass.data[DOMAIN].setdefault("add_entities", {})
    hass.data[DOMAIN].setdefault("config", {})
    hass.data[DOMAIN].setdefault("entry_coordinators", {})

    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.unique_id == "acc-1"
    assert entry.data[CONF_ACCOUNT_ID] == "acc-1"
    assert entry.data[CONF_PHONE] == "13812345678"
    assert "acc-1" in hass.data[DOMAIN][CONF_ACCOUNTS]
    assert f"{DOMAIN}-acc-1-{CONF_DEVICES}" in hass.data[DOMAIN]["coordinators"]


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_async_setup_entry_keeps_unique_id_when_account_id_is_taken(
    hass: HomeAssistant,
    mock_account,
    mock_coordinator,
) -> None:
    """Test adoption is skipped when another entry already holds the Account id."""
    mock_account.return_value.account_id = "acc-1"
    mock_account.return_value.uid = "acc-1"
    other = MockConfigEntry(domain=DOMAIN, data={}, unique_id="acc-1")
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_PHONE_IAC: "86",
            CONF_PHONE: "13812345678",
            "api_base": "https://app.catlinks.cn/api/",
            "password": "testpass",
        },
        options={},
        unique_id="86-13812345678",
    )

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN].setdefault(CONF_ACCOUNTS, {})
    hass.data[DOMAIN].setdefault(CONF_DEVICES, {})
    hass.data[DOMAIN].setdefault("coordinators", {})
    hass.data[DOMAIN].setdefault("add_entities", {})
    hass.data[DOMAIN].setdefault("config", {})
    hass.data[DOMAIN].setdefault("entry_coordinators", {})

    other.add_to_hass(hass)
    entry.add_to_hass(hass)
    result = await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert result is True
    assert entry.state is ConfigEntryState.LOADED
    assert entry.unique_id == "86-13812345678"
    assert CONF_ACCOUNT_ID not in entry.data


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_async_unload_entry_uses_the_account_id_key(
    hass: HomeAssistant,
    mock_account,
    mock_coordinator,
) -> None:
    """Test unloading removes the account registered under the Account id."""
    mock_account.return_value.account_id = "acc-1"
    mock_account.return_value.uid = "acc-1"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_PHONE_IAC: "86",
            CONF_PHONE: "13812345678",
            "api_base": "https://app.catlinks.cn/api/",
            "password": "testpass",
        },
        options={},
        unique_id="86-13812345678",
    )

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN].setdefault(CONF_ACCOUNTS, {})
    hass.data[DOMAIN].setdefault(CONF_DEVICES, {})
    hass.data[DOMAIN].setdefault("coordinators", {})
    hass.data[DOMAIN].setdefault("add_entities", {})
    hass.data[DOMAIN].setdefault("config", {})
    hass.data[DOMAIN].setdefault("entry_coordinators", {})

    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert "acc-1" in hass.data[DOMAIN][CONF_ACCOUNTS]
    assert f"{DOMAIN}-acc-1-{CONF_DEVICES}" in hass.data[DOMAIN]["coordinators"]

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert "acc-1" not in hass.data[DOMAIN][CONF_ACCOUNTS]
    assert f"{DOMAIN}-acc-1-{CONF_DEVICES}" not in hass.data[DOMAIN]["coordinators"]


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_async_setup_entry_forwards_all_platforms(
    hass: HomeAssistant,
    mock_config_entry,
    mock_account,
    mock_coordinator,
) -> None:
    """Test async_setup_entry forwards all supported domains."""
    with patch.object(
        hass.config_entries,
        "async_forward_entry_setups",
        new_callable=AsyncMock,
    ) as mock_forward:
        hass.data.setdefault(DOMAIN, {})
        hass.data[DOMAIN].setdefault(CONF_ACCOUNTS, {})
        hass.data[DOMAIN].setdefault(CONF_DEVICES, {})
        hass.data[DOMAIN].setdefault("coordinators", {})
        hass.data[DOMAIN].setdefault("add_entities", {})
        hass.data[DOMAIN].setdefault("config", {})
        hass.data[DOMAIN].setdefault("entry_coordinators", {})

        mock_config_entry.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

        mock_forward.assert_called_once()
        call_args = mock_forward.call_args
        assert call_args[0][1] == SUPPORTED_DOMAINS


@pytest.fixture
async def setup_with_units(hass, enable_custom_integrations, hass_storage):
    """Set up an entry against a fake cloud set to imperial units; unload after."""
    hass_storage["catlink/auth-86-13812345678.json"] = {
        "version": 1,
        "data": {"phone": "13812345678", "token": "tok-1"},
    }
    calls: list[str] = []
    entries: list[MockConfigEntry] = []
    answers = {
        "token/user/getUnitInfoByUid": {
            "returnCode": 0,
            "data": {"unitInfo": {"unitWeight": 1, "unitTemperature": 1}},
        },
    }

    async def _request(method, url, **kwargs):
        api = url.split("/api/")[1]
        calls.append(api)
        resp = MagicMock()
        resp.json = AsyncMock(
            return_value=answers.get(api, {"returnCode": 0, "data": {}})
        )
        return resp

    async def _setup(units: str, **replaced) -> tuple[MockConfigEntry, list[str]]:
        """Set up the entry with this option and these cloud answers."""
        answers.update(replaced)
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={CONF_PHONE_IAC: "86", CONF_PHONE: "13812345678", "password": "x"},
            options={CONF_ACCOUNT_UNITS: units},
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        entries.append(entry)
        return entry, calls

    with patch(
        "custom_components.catlink.modules.account.aiohttp_client."
        "async_create_clientsession",
        return_value=MagicMock(request=_request),
    ):
        yield _setup
        for entry in entries:
            assert await hass.config_entries.async_unload(entry.entry_id)


DEVICE_LIST = "token/device/union/list/sorted"
UNIT_APIS = ("token/user/getUnitInfoByUid", "token/user/unitSetting")


async def test_setup_writes_the_chosen_units_and_refreshes(setup_with_units) -> None:
    """Test loading an entry sets the Account's units and reads again."""
    _, calls = await setup_with_units(ACCOUNT_UNITS_METRIC)

    assert [api for api in calls if api in UNIT_APIS] == list(UNIT_APIS)
    assert calls.count(DEVICE_LIST) == 2
    assert calls.index(DEVICE_LIST) < calls.index(UNIT_APIS[0])
    assert DEVICE_LIST in calls[calls.index(UNIT_APIS[1]) :]


async def test_setup_leaving_the_units_sends_neither_request(
    setup_with_units,
) -> None:
    """Test the default never touches the Account."""
    _, calls = await setup_with_units(ACCOUNT_UNITS_KEEP)

    assert not set(calls) & set(UNIT_APIS)
    assert calls.count(DEVICE_LIST) == 1


async def test_setup_goes_on_when_the_units_cannot_be_read(
    setup_with_units,
) -> None:
    """Test a failing read leaves the entry loaded and writes nothing."""
    entry, calls = await setup_with_units(
        ACCOUNT_UNITS_METRIC, **{UNIT_APIS[0]: {"returnCode": 1}}
    )

    assert entry.state is ConfigEntryState.LOADED
    assert UNIT_APIS[1] not in calls
    assert calls.count(DEVICE_LIST) == 1
