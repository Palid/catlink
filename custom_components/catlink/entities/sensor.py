"""Sensor entity for CatLink integration."""

from math import isfinite

from homeassistant.components.sensor import SensorEntity
from homeassistant.exceptions import HomeAssistantError

from ..helpers import optional_float
from .base import CatlinkEntity

PRO_ULTRA_DEVICE_TYPE = "VISUAL_PRO_ULTRA"


class CatlinkSensorEntity(CatlinkEntity, SensorEntity):
    """Sensor entity for CatLink."""

    @property
    def native_value(self) -> float | None:
        """Return the value in the native unit."""
        value = optional_float(self._attr_state)
        if value is None or not isfinite(value):
            return None
        return value

    @property
    def state(self):
        """Return the value in the unit of the entity."""
        if self.unit_of_measurement == self.native_unit_of_measurement:
            return self._attr_state
        # CatlinkEntity.state hides the unit conversion of SensorEntity.state.
        return super(CatlinkEntity, self).state

    async def async_add_timing(self, time, **kwargs) -> bool:
        """Add a timed cleaning schedule."""
        return await self._pro_ultra_action("async_add_timing", time)

    async def async_update_timing(self, timing_id, time, **kwargs) -> bool:
        """Update a timed cleaning schedule."""
        return await self._pro_ultra_action("async_update_timing", timing_id, time)

    async def async_remove_timing(self, timing_id, **kwargs) -> bool:
        """Remove a timed cleaning schedule."""
        return await self._pro_ultra_action("async_remove_timing", timing_id)

    async def async_toggle_timing(self, timing_id, enabled, **kwargs) -> bool:
        """Enable or disable a timed cleaning schedule."""
        return await self._pro_ultra_action("async_toggle_timing", timing_id, enabled)

    async def async_correct_visit(self, visit_id, cat, kind=None, **kwargs) -> dict:
        """Relabel a visit with another cat."""
        return await self._pro_ultra_action("async_correct_visit", visit_id, cat, kind)

    async def _pro_ultra_action(self, method: str, *args):
        """Dispatch a Scooper Pro Ultra service to the device, refusing other device types."""
        if getattr(self._device, "type", None) != PRO_ULTRA_DEVICE_TYPE:
            raise HomeAssistantError(
                f"{method} is only supported on {PRO_ULTRA_DEVICE_TYPE} devices"
            )
        return await getattr(self._device, method)(*args)
