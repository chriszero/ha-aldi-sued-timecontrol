"""Shared entity base."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import TimeControlCoordinator


class TimeControlEntity(CoordinatorEntity[TimeControlCoordinator]):
    """Base entity, grouped under one service device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: TimeControlCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.unique_id or entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.unique_id or entry.entry_id)},
            name="ALDI SÜD TimeControl",
            manufacturer="ALDI SÜD",
            model="TimeControl (aldiGO)",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        """A failed refresh does not invalidate the plan already read: keep showing it."""
        return self.coordinator.data is not None
