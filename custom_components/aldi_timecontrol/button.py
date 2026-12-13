"""Button: refresh the schedule now."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import TimeControlConfigEntry, TimeControlCoordinator
from .entity import TimeControlEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TimeControlConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the refresh button."""
    async_add_entities([TimeControlRefreshButton(entry.runtime_data)])


class TimeControlRefreshButton(TimeControlEntity, ButtonEntity):
    """Log in and read the schedule now."""

    def __init__(self, coordinator: TimeControlCoordinator) -> None:
        super().__init__(coordinator, "refresh")

    @property
    def available(self) -> bool:
        # stay pressable after a failed refresh, that is when it is needed most
        return True

    async def async_press(self) -> None:
        await self.coordinator.async_refresh_now()
