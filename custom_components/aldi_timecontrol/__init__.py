"""ALDI SÜD TimeControl: planned working times as a calendar."""

from __future__ import annotations

import logging

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_VERSION
from .coordinator import TimeControlConfigEntry, TimeControlCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BUTTON, Platform.CALENDAR, Platform.SENSOR]


async def async_migrate_entry(hass: HomeAssistant, entry: TimeControlConfigEntry) -> bool:
    """Migrate old config entries.

    Version 1 (early test builds) stored a pasted TimeControl link instead of the
    aldiGO credentials. Keep the credentials if present, drop the old keys; without
    credentials the entry cannot log in and has to be set up again.
    """
    if entry.version > 2:
        _LOGGER.error(
            "Config entry version %s is newer than this integration supports; "
            "please update ALDI SÜD TimeControl",
            entry.version,
        )
        return False
    if entry.version == 1:
        data = {
            key: entry.data[key] for key in (CONF_USERNAME, CONF_PASSWORD) if key in entry.data
        }
        if len(data) != 2:
            _LOGGER.error(
                "This ALDI SÜD TimeControl entry is from an early test version without "
                "aldiGO credentials; please remove it and add the integration again"
            )
            return False
        hass.config_entries.async_update_entry(entry, data=data, version=2)
        _LOGGER.debug("Migrated config entry to version 2")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: TimeControlConfigEntry) -> bool:
    """Set up from a config entry."""
    coordinator = TimeControlCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    coordinator.async_start_schedule()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: TimeControlConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: TimeControlConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: TimeControlConfigEntry) -> None:
    """Remove the stored token chain together with the entry."""
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()
