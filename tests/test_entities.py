"""Tests for CatLink entity classes."""

from datetime import time
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.catlink.cats import Cat
from custom_components.catlink.const import (
    CONF_DEVICE_IDS,
    CONF_PHONE,
    CONF_PHONE_IAC,
    DOMAIN,
)
from custom_components.catlink.devices.base import Device
from custom_components.catlink.devices.litterbox import LitterBox
from custom_components.catlink.devices.scooper_pro_ultra import ScooperProUltraDevice
from custom_components.catlink.entities.base import CatlinkEntity
from custom_components.catlink.entities.binary import CatlinkBinarySensorEntity
from custom_components.catlink.entities.button import CatlinkButtonEntity
from custom_components.catlink.entities.select import CatlinkSelectEntity
from custom_components.catlink.entities.sensor import CatlinkSensorEntity
from custom_components.catlink.entities.switch import CatlinkSwitchEntity
from custom_components.catlink.entities.time import CatlinkTimeEntity
from custom_components.catlink.modules.account import Account
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNKNOWN
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM


@pytest.fixture
def mock_device():
    """Create a mock device with required attributes."""
    device = MagicMock(spec=Device)
    device.id = "dev123"
    device.mac = "AABBCCDDEEFF"
    device.type = "LITTER_BOX_599"
    device.name = "Test Litter Box"
    device.model = "LB599"
    device.detail = {"firmwareVersion": "1.0.0"}
    device.listeners = {}
    device.registry_id = "LITTER_BOX_599_AABBCCDDEEFF"
    device.object_id_prefix = "LITTER_BOX_599_EEFF"
    device.device_info = DeviceInfo(
        identifiers={("catlink", device.registry_id)},
        name=device.name,
        model=device.model,
        manufacturer="CatLink",
        sw_version="1.0.0",
    )
    return device


@pytest.fixture
def mock_coordinator():
    """Create a mock coordinator."""
    coordinator = MagicMock()
    coordinator.account = MagicMock()
    return coordinator


@pytest.fixture
def real_device(mock_coordinator):
    """Create a real LitterBox device for entity tests."""
    data = {
        "id": "dev123",
        "mac": "AA:BB:CC:DD:EE:FF",
        "model": "LB599",
        "deviceName": "Test Litter Box",
        "deviceType": "LITTER_BOX_599",
    }
    device = LitterBox(data, mock_coordinator)
    device.detail = {"firmwareVersion": "1.0.0", "currentError": "Normal"}
    device.coordinator = mock_coordinator
    return device


class TestCatlinkEntity:
    """Tests for CatlinkEntity base class."""

    def test_entity_initialization(
        self, hass, real_device, mock_coordinator
    ) -> None:
        """Test CatlinkEntity initializes with correct attributes."""
        entity = CatlinkEntity("error", real_device, {"icon": "mdi:alert"})
        entity.coordinator = mock_coordinator
        entity.hass = hass

        assert entity._name == "error"
        assert entity._device == real_device
        assert entity._attr_icon == "mdi:alert"
        assert "Test Litter Box" in entity._attr_name
        assert "error" in entity._attr_name
        assert entity._attr_device_id == "LITTER_BOX_599_AA:BB:CC:DD:EE:FF"
        assert entity._attr_unique_id == "LITTER_BOX_599_AA:BB:CC:DD:EE:FF-error"

    def test_entity_device_info(
        self, hass, real_device, mock_coordinator
    ) -> None:
        """Test CatlinkEntity device_info."""
        entity = CatlinkEntity("state", real_device)
        entity.coordinator = mock_coordinator
        entity.hass = hass

        info = entity._attr_device_info
        assert info["identifiers"] == {
            ("catlink", "LITTER_BOX_599_AA:BB:CC:DD:EE:FF")
        }
        assert info["name"] == "Test Litter Box"
        assert info["model"] == "LB599"
        assert info["manufacturer"] == "CatLink"
        assert info["sw_version"] == "1.0.0"

    def test_entity_update_from_device(
        self, hass, real_device, mock_coordinator
    ) -> None:
        """Test entity update reads state from device."""
        real_device.coordinator = mock_coordinator
        entity = CatlinkSensorEntity("error", real_device)
        entity.coordinator = mock_coordinator
        entity.hass = hass

        entity.update()
        assert entity._attr_state == "Normal"

    def test_entity_unique_id_format(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test entity unique_id format."""
        mock_device.coordinator = mock_coordinator
        mock_device.id = "dev456"
        entity = CatlinkEntity("litter_weight", mock_device)
        entity.coordinator = mock_coordinator
        entity.hass = hass

        assert entity._attr_unique_id.endswith("-litter_weight")
        assert "LITTER_BOX_599" in entity._attr_unique_id

    def test_entity_picture_static(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test entity picture supports static value."""
        mock_device.coordinator = mock_coordinator
        entity = CatlinkEntity(
            "status", mock_device, {"entity_picture": "https://example.com/cat.jpg"}
        )
        entity.coordinator = mock_coordinator
        entity.hass = hass

        assert entity._attr_entity_picture == "https://example.com/cat.jpg"

    def test_entity_picture_callable_updates(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test entity picture supports callable updates."""
        mock_device.coordinator = mock_coordinator
        mock_device.avatar_url = "https://example.com/cat1.jpg"
        entity = CatlinkEntity(
            "status", mock_device, {"entity_picture": lambda: mock_device.avatar_url}
        )
        entity.coordinator = mock_coordinator
        entity.hass = hass

        assert entity._attr_entity_picture == "https://example.com/cat1.jpg"

        mock_device.avatar_url = "https://example.com/cat2.jpg"
        entity.update()
        assert entity._attr_entity_picture == "https://example.com/cat2.jpg"


class TestCatlinkEntityListeners:
    """Tests for the Device listener map an entity registers itself in."""

    async def test_listener_keyed_by_unique_id(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test the entity registers its listener under its unique id."""
        mock_device.coordinator = mock_coordinator
        entity = CatlinkSensorEntity("error", mock_device)
        entity.coordinator = mock_coordinator
        entity.hass = hass
        entity.entity_id = "sensor.litter_box_599_eeff_error"

        await entity.async_added_to_hass()

        assert list(mock_device.listeners) == [entity.unique_id]

    async def test_listener_not_duplicated_after_entity_id_rewrite(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test a rewritten entity ID leaves a single listener behind."""
        mock_device.coordinator = mock_coordinator
        entity = CatlinkSensorEntity("error", mock_device)
        entity.coordinator = mock_coordinator
        entity.hass = hass
        entity.entity_id = "sensor.litter_box_599_eeff_error"
        await entity.async_added_to_hass()

        entity.entity_id = "sensor.renamed_by_the_person"
        await entity.async_added_to_hass()

        assert list(mock_device.listeners) == [entity.unique_id]


class TestCatlinkBinarySensorEntity:
    """Tests for CatlinkBinarySensorEntity."""

    def test_binary_sensor_initialization(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test CatlinkBinarySensorEntity initializes with is_on False."""
        mock_device.coordinator = mock_coordinator
        entity = CatlinkBinarySensorEntity("occupied", mock_device)
        entity.coordinator = mock_coordinator
        entity.hass = hass

        assert entity._attr_is_on is False

    def test_binary_sensor_update_from_device(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test binary sensor update sets is_on from device attribute."""
        mock_device.coordinator = mock_coordinator
        mock_device.occupied = True
        entity = CatlinkBinarySensorEntity("occupied", mock_device)
        entity.coordinator = mock_coordinator
        entity.hass = hass

        entity.update()
        assert entity._attr_is_on is True
        assert entity.state == STATE_ON

    def test_binary_sensor_update_off(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test binary sensor state is OFF when device attribute is falsy."""
        mock_device.coordinator = mock_coordinator
        mock_device.occupied = False
        entity = CatlinkBinarySensorEntity("occupied", mock_device)
        entity.coordinator = mock_coordinator
        entity.hass = hass

        entity.update()
        assert entity._attr_is_on is False
        assert entity.state == STATE_OFF


class TestCatlinkButtonEntity:
    """Tests for CatlinkButtonEntity."""

    async def test_button_press_calls_option(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test async_press calls option's async_press when callable."""
        mock_device.coordinator = mock_coordinator
        mock_press = AsyncMock(return_value=True)
        entity = CatlinkButtonEntity(
            "action",
            mock_device,
            {"async_press": mock_press},
        )
        entity.coordinator = mock_coordinator
        entity.hass = hass

        result = await entity.async_press()
        assert result is True
        mock_press.assert_called_once()

    async def test_button_press_no_option_returns_false(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test async_press returns False when option has no async_press."""
        mock_device.coordinator = mock_coordinator
        entity = CatlinkButtonEntity("action", mock_device, {})
        entity.coordinator = mock_coordinator
        entity.hass = hass

        result = await entity.async_press()
        assert result is False


class TestCatlinkSelectEntity:
    """Tests for CatlinkSelectEntity."""

    def test_select_initialization(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test CatlinkSelectEntity initializes with options from config."""
        mock_device.coordinator = mock_coordinator
        entity = CatlinkSelectEntity(
            "mode",
            mock_device,
            {"options": ["auto", "manual"]},
        )
        entity.coordinator = mock_coordinator
        entity.hass = hass

        assert entity._attr_options == ["auto", "manual"]
        assert entity._attr_current_option is None

    def test_select_update_sets_current_option(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test select update sets current_option from state."""
        mock_device.coordinator = mock_coordinator
        mock_device.mode = "auto"
        entity = CatlinkSelectEntity(
            "mode",
            mock_device,
            {"options": ["auto", "manual"]},
        )
        entity.coordinator = mock_coordinator
        entity.hass = hass

        entity.update()
        assert entity._attr_current_option == "auto"

    async def test_select_option_calls_async_select(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test async_select_option calls option's async_select."""
        mock_device.coordinator = mock_coordinator
        mock_device.mode = "manual"
        mock_select = AsyncMock(return_value=True)
        entity = CatlinkSelectEntity(
            "mode",
            mock_device,
            {"options": ["auto", "manual"], "async_select": mock_select},
        )
        entity.coordinator = mock_coordinator
        entity.hass = hass
        entity.entity_id = "select.litter_box_599_eeff_mode"

        result = await entity.async_select_option("manual")
        assert result is True
        mock_select.assert_called_once_with("manual", entity=entity)
        assert entity._attr_current_option == "manual"


class TestCatlinkTimeEntity:
    """Tests for CatlinkTimeEntity."""

    def test_time_update_sets_native_value(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test time update reads its value from the device property."""
        mock_device.coordinator = mock_coordinator
        mock_device.quiet_start = time(23, 0)
        entity = CatlinkTimeEntity("quiet_start", mock_device, {})
        entity.coordinator = mock_coordinator
        entity.hass = hass

        entity.update()
        assert entity.native_value == time(23, 0)
        assert entity.state == "23:00:00"

    def test_time_state_none_when_unset(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test the time entity reports no state when the device value is None."""
        mock_device.coordinator = mock_coordinator
        mock_device.quiet_start = None
        entity = CatlinkTimeEntity("quiet_start", mock_device, {})
        entity.coordinator = mock_coordinator
        entity.hass = hass

        entity.update()
        assert entity.native_value is None
        assert entity.state is None

    async def test_time_set_value_calls_async_set_time(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test async_set_value dispatches to the option's async_set_time callable."""
        mock_device.coordinator = mock_coordinator
        mock_device.quiet_start = time(22, 30)
        mock_set = AsyncMock(return_value=True)
        entity = CatlinkTimeEntity(
            "quiet_start", mock_device, {"async_set_time": mock_set}
        )
        entity.coordinator = mock_coordinator
        entity.hass = hass
        entity.entity_id = "time.litter_box_599_eeff_quiet_start"

        result = await entity.async_set_value(time(22, 30))
        assert result is True
        mock_set.assert_called_once_with(time(22, 30), entity=entity)
        assert entity.native_value == time(22, 30)


class TestCatlinkSensorEntity:
    """Tests for CatlinkSensorEntity."""

    def test_sensor_initialization(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test CatlinkSensorEntity initializes with sensor config."""
        mock_device.coordinator = mock_coordinator
        mock_device.error = "Normal"
        entity = CatlinkSensorEntity(
            "error",
            mock_device,
            {"icon": "mdi:alert", "state_attrs": lambda: {"key": "val"}},
        )
        entity.coordinator = mock_coordinator
        entity.hass = hass

        assert entity._name == "error"
        assert entity._attr_icon == "mdi:alert"

    def test_sensor_update_sets_state_and_attrs(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test sensor update sets state and extra_state_attributes."""
        mock_device.coordinator = mock_coordinator
        mock_device.litter_remaining_days = 5
        state_attrs = {"days_left": 5}

        def get_attrs():
            return state_attrs

        entity = CatlinkSensorEntity(
            "litter_remaining_days",
            mock_device,
            {"unit": "days", "state_attrs": get_attrs},
        )
        entity.coordinator = mock_coordinator
        entity.hass = hass

        entity.update()
        assert entity._attr_state == 5
        assert entity._attr_extra_state_attributes == {"days_left": 5}
        assert entity._attr_native_unit_of_measurement == "days"

    def test_sensor_update_without_state_attrs(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test sensor update when option has no state_attrs."""
        mock_device.coordinator = mock_coordinator
        mock_device.litter_weight = 2.5
        entity = CatlinkSensorEntity(
            "litter_weight",
            mock_device,
            {"unit": "kg"},
        )
        entity.coordinator = mock_coordinator
        entity.hass = hass

        entity.update()
        assert entity._attr_state == 2.5
        assert entity._attr_native_unit_of_measurement == "kg"

    async def test_schedule_service_delegates_to_device(
        self, hass, mock_coordinator
    ) -> None:
        """Test the sensor schedule service dispatches to the Pro Ultra device method."""
        data = {
            "id": "ultra1",
            "mac": "44:72:AC:0D:89:37",
            "model": "ScooperPROUltra",
            "deviceName": "ScooperPROUltra",
            "deviceType": "VISUAL_PRO_ULTRA",
        }
        device = ScooperProUltraDevice(data, mock_coordinator)
        device.coordinator = mock_coordinator
        device.async_add_timing = AsyncMock(return_value=True)
        entity = CatlinkSensorEntity("schedules", device, {})
        entity.coordinator = mock_coordinator
        entity.hass = hass

        result = await entity.async_add_timing("09:30")
        assert result is True
        device.async_add_timing.assert_called_once_with("09:30")

    async def test_schedule_service_rejects_other_device_type(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test the schedule service refuses a non-Pro-Ultra device."""
        mock_device.coordinator = mock_coordinator
        entity = CatlinkSensorEntity("last_log", mock_device, {})
        entity.coordinator = mock_coordinator
        entity.hass = hass

        with pytest.raises(HomeAssistantError):
            await entity.async_add_timing("09:30")

    async def test_schedule_service_rejects_cat(
        self, hass, mock_coordinator
    ) -> None:
        """Test the schedule service refuses a Cat sensor with the clean error."""
        cat = Cat({"id": "7"}, {}, mock_coordinator)
        entity = CatlinkSensorEntity("weight", cat, {})
        entity.coordinator = mock_coordinator
        entity.hass = hass

        with pytest.raises(HomeAssistantError, match="only supported on"):
            await entity.async_add_timing("09:30")

    async def test_correct_visit_delegates_to_device(
        self, hass, mock_coordinator
    ) -> None:
        """Test correct_visit dispatches to the Pro Ultra and returns its result."""
        data = {"id": "ultra1", "deviceType": "VISUAL_PRO_ULTRA"}
        device = ScooperProUltraDevice(data, mock_coordinator)
        device.async_correct_visit = AsyncMock(return_value={"confirmed": True})
        entity = CatlinkSensorEntity("last_log", device, {})

        result = await entity.async_correct_visit("555", "Pixel", "pee")

        assert result == {"confirmed": True}
        device.async_correct_visit.assert_called_once_with("555", "Pixel", "pee")

    @pytest.mark.parametrize("target", ["device", "cat"])
    async def test_correct_visit_rejects_other_targets(
        self, hass, mock_device, mock_coordinator, target
    ) -> None:
        """Test correct_visit refuses other device types and Cat sensors."""
        mock_device.coordinator = mock_coordinator
        owner = (
            mock_device
            if target == "device"
            else Cat({"id": "7"}, {}, mock_coordinator)
        )
        entity = CatlinkSensorEntity("state", owner, {})

        with pytest.raises(HomeAssistantError, match="only supported on"):
            await entity.async_correct_visit("555", "Pixel", "pee")


class TestCatlinkSwitchEntity:
    """Tests for CatlinkSwitchEntity."""

    def test_switch_initialization(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test CatlinkSwitchEntity initializes."""
        mock_device.coordinator = mock_coordinator
        entity = CatlinkSwitchEntity(
            "key_lock",
            mock_device,
            {"async_turn_on": None, "async_turn_off": None},
        )
        entity.coordinator = mock_coordinator
        entity.hass = hass

        assert entity._attr_is_on is False

    async def test_switch_turn_on_calls_option(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test async_turn_on calls option's async_turn_on."""
        mock_device.coordinator = mock_coordinator
        mock_device.key_lock = True
        mock_turn_on = AsyncMock(return_value=True)
        entity = CatlinkSwitchEntity(
            "key_lock",
            mock_device,
            {"async_turn_on": mock_turn_on, "async_turn_off": MagicMock()},
        )
        entity.coordinator = mock_coordinator
        entity.hass = hass
        entity.entity_id = "switch.litter_box_599_eeff_key_lock"

        await entity.async_turn_on()
        assert entity._attr_is_on is True
        mock_turn_on.assert_called_once()

    async def test_switch_turn_off_calls_option(
        self, hass, mock_device, mock_coordinator
    ) -> None:
        """Test async_turn_off calls option's async_turn_off."""
        mock_device.coordinator = mock_coordinator
        mock_turn_off = AsyncMock(return_value=True)
        entity = CatlinkSwitchEntity(
            "key_lock",
            mock_device,
            {"async_turn_on": MagicMock(), "async_turn_off": mock_turn_off},
        )
        entity.coordinator = mock_coordinator
        entity.hass = hass
        entity.entity_id = "switch.litter_box_599_eeff_key_lock"
        entity._attr_is_on = True

        await entity.async_turn_off()
        assert entity._attr_is_on is False
        mock_turn_off.assert_called_once()


@pytest.fixture
async def setup_sensors(hass, enable_custom_integrations):
    """Set up an entry with one Cat and one Scooper; unload it afterwards."""
    entries: list[MockConfigEntry] = []

    async def _setup(toilet: dict, temperature: str = "20") -> None:
        """Set up the entry with this toilet summary and Scooper temperature."""
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={CONF_PHONE_IAC: "86", CONF_PHONE: "13812345678", "password": "x"},
            options={CONF_DEVICE_IDS: ["scooper1"]},
        )
        entry.add_to_hass(hass)
        scooper = {
            "id": "scooper1",
            "mac": "FF:EE:DD:CC:BB:AA",
            "deviceName": "Scooper",
            "deviceType": "SCOOPER",
        }
        cat = {"id": "1", "petName": "Mochi", "weight": 4.5, "birthday": 1609459200000}
        with patch.multiple(
            Account,
            async_check_auth=AsyncMock(),
            get_devices=AsyncMock(return_value=[scooper]),
            get_cats=AsyncMock(return_value=[cat]),
            get_cat_summary_simple=AsyncMock(return_value={"toilet": toilet}),
            request=AsyncMock(
                return_value={"data": {"deviceInfo": {"temperature": temperature}}}
            ),
        ):
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()
        entries.append(entry)

    with patch(
        "custom_components.catlink.modules.account.aiohttp_client."
        "async_create_clientsession"
    ):
        yield _setup
        for entry in entries:
            assert await hass.config_entries.async_unload(entry.entry_id)


def _entity_id(hass, unique_id: str) -> str:
    return er.async_get(hass).async_get_entity_id("sensor", DOMAIN, unique_id)


def _value_and_unit(hass, unique_id: str) -> tuple:
    state = hass.states.get(_entity_id(hass, unique_id))
    return state.state, state.attributes.get("unit_of_measurement")


async def _choose_unit(hass, unique_id: str, unit: str) -> None:
    """Choose a unit in the sensor's own settings."""
    er.async_get(hass).async_update_entity_options(
        _entity_id(hass, unique_id), "sensor", {"unit_of_measurement": unit}
    )
    await hass.async_block_till_done()


TOILET_WEIGHT = "CAT_cat-1-toilet_weight_avg"
CAT_WEIGHT = "CAT_cat-1-weight"
TEMPERATURE = "SCOOPER_FF:EE:DD:CC:BB:AA-temperature"


class TestSensorUnits:
    """Tests for the unit chosen for a sensor, through a real entity platform."""

    async def test_toilet_weight_avg_is_in_kilograms(
        self, hass, setup_sensors
    ) -> None:
        await setup_sensors({"weightAvg": 10.0, "weightUnitTip": "lb"})
        assert _value_and_unit(hass, TOILET_WEIGHT) == ("4.536", "kg")

    async def test_chosen_pounds_convert_the_weights(
        self, hass, setup_sensors
    ) -> None:
        await setup_sensors({"weightAvg": 10.0, "weightUnitTip": "lb"})
        await _choose_unit(hass, TOILET_WEIGHT, "lb")
        await _choose_unit(hass, CAT_WEIGHT, "lb")

        value, unit = _value_and_unit(hass, TOILET_WEIGHT)
        assert (float(value), unit) == (pytest.approx(10.0, abs=0.001), "lb")
        value, unit = _value_and_unit(hass, CAT_WEIGHT)
        assert (float(value), unit) == (pytest.approx(9.921, abs=0.001), "lb")

    async def test_missing_toilet_weight_avg_is_unknown(
        self, hass, setup_sensors
    ) -> None:
        await setup_sensors({})
        assert _value_and_unit(hass, TOILET_WEIGHT) == (STATE_UNKNOWN, "kg")
        await _choose_unit(hass, TOILET_WEIGHT, "lb")
        assert _value_and_unit(hass, TOILET_WEIGHT) == (STATE_UNKNOWN, "lb")

    @pytest.mark.parametrize(
        ("temperature", "expected"),
        [
            ("20", "68.0"),
            ("-", STATE_UNKNOWN),
            ("nan", STATE_UNKNOWN),
            ("inf", STATE_UNKNOWN),
        ],
    )
    async def test_temperature_in_a_fahrenheit_installation(
        self, hass, setup_sensors, temperature, expected
    ) -> None:
        hass.config.units = US_CUSTOMARY_SYSTEM
        await setup_sensors({}, temperature)
        assert _value_and_unit(hass, TEMPERATURE) == (expected, "°F")

    @pytest.mark.parametrize("temperature", ["20", "-"])
    async def test_temperature_in_the_native_unit_is_the_cloud_value(
        self, hass, setup_sensors, temperature
    ) -> None:
        await setup_sensors({}, temperature)
        assert _value_and_unit(hass, TEMPERATURE) == (temperature, "°C")

    async def test_birthday_is_unchanged(self, hass, setup_sensors) -> None:
        await setup_sensors({})
        assert _value_and_unit(hass, "CAT_cat-1-birthday") == ("2021-01-01", None)
