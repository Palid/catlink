"""Event entity for CatLink integration."""

from homeassistant.components.event import EventEntity
from homeassistant.core import callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from ..const import SIGNAL_CAMERA_ACTIVITY
from .base import CatlinkEntity

EVENT_ACTIVITY = "activity"


class CatlinkEventEntity(EventEntity, CatlinkEntity):
    """Fires when a Device's camera shows a sudden change of its picture."""

    _attr_event_types = [EVENT_ACTIVITY]

    async def async_added_to_hass(self) -> None:
        """Follow the Device's activity signal."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_CAMERA_ACTIVITY.format(self._device.registry_id),
                self._async_fire,
            )
        )

    @callback
    def _async_fire(self, baseline: float, fast: float) -> None:
        """Fire with the QP the picture stepped from and to."""
        self._trigger_event(
            EVENT_ACTIVITY,
            {"baseline_qp": round(baseline, 1), "fast_qp": round(fast, 1)},
        )
        self.async_write_ha_state()
