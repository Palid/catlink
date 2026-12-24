"""Support for camera."""

import voluptuous as vol

from homeassistant.components.camera import DOMAIN as ENTITY_DOMAIN
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, entity_platform

from .helpers import Helper, async_setup_domain_platform

# By default, Home Assistant 2026.11 runs the entity services of this platform one at a
# time, and a clip would wait for the one before it to end.
PARALLEL_UPDATES = 0

RECORD_CLIP_SERVICE = "record_clip"
RECORD_CLIP_SCHEMA = {
    vol.Required("filename"): cv.string,
    vol.Optional("duration", default=30): vol.All(vol.Coerce(int), vol.Range(min=1)),
    vol.Optional("lookback", default=0): vol.All(vol.Coerce(int), vol.Range(min=0)),
}

_async_setup_entities = Helper.async_setup_entry_for(ENTITY_DOMAIN)


async def async_setup_entry(
    hass: HomeAssistant, config_entry: ConfigEntry, async_add_entities
) -> None:
    """Set up the cameras of a config entry and the record_clip service."""
    entity_platform.async_get_current_platform().async_register_entity_service(
        RECORD_CLIP_SERVICE, RECORD_CLIP_SCHEMA, "async_record_clip"
    )
    await _async_setup_entities(hass, config_entry, async_add_entities)


async def async_setup_platform(
    hass: HomeAssistant, config, async_add_entities, discovery_info=None
):
    """Set up the Catlink camera platform."""
    await async_setup_domain_platform(hass, ENTITY_DOMAIN, async_add_entities)
