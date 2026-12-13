"""Sensors: next shift start/end, data timestamp and last fetch."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.util import dt as dt_util

from .coordinator import TimeControlConfigEntry, TimeControlCoordinator
from .entity import TimeControlEntity
from .parser import Schedule, Shift


def _next_shift(schedule: Schedule | None, now: datetime) -> Shift | None:
    """The next shift that has not started yet."""
    if schedule is None:
        return None
    return next((s for s in schedule.shifts if s.start > now), None)


def _current_or_next(schedule: Schedule | None, now: datetime) -> Shift | None:
    """The running shift, else the next one."""
    if schedule is None:
        return None
    return next((s for s in schedule.shifts if s.end > now), None)


SHIFT_ICONS = {
    "Frühschicht": "mdi:weather-sunset-up",
    "Mittagsschicht": "mdi:weather-sunny",
    "Spätschicht": "mdi:weather-night",
    "Sonderzeit": "mdi:school",
}


@dataclass(frozen=True, kw_only=True)
class TimeControlSensorDescription(SensorEntityDescription):
    """Describes a TimeControl sensor."""

    value_fn: Callable[[TimeControlCoordinator, datetime], datetime | None]
    shift_fn: Callable[[Schedule | None, datetime], Shift | None] | None = None


SENSORS: tuple[TimeControlSensorDescription, ...] = (
    TimeControlSensorDescription(
        key="next_shift_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda c, now: (sh := _next_shift(c.data, now)) and sh.start,
        shift_fn=_next_shift,
    ),
    TimeControlSensorDescription(
        key="next_shift_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda c, now: (sh := _current_or_next(c.data, now)) and sh.end,
        shift_fn=_current_or_next,
    ),
    TimeControlSensorDescription(
        key="data_as_of",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c, now: c.data.data_as_of if c.data else None,
    ),
    TimeControlSensorDescription(
        key="last_fetch",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c, now: c.last_fetch,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TimeControlConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add sensors."""
    async_add_entities(TimeControlSensor(entry.runtime_data, d) for d in SENSORS)


class TimeControlSensor(TimeControlEntity, SensorEntity):
    """A timestamp derived from the schedule."""

    entity_description: TimeControlSensorDescription

    def __init__(
        self, coordinator: TimeControlCoordinator, description: TimeControlSensorDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._unsub_timer: Callable[[], None] | None = None

    @property
    def native_value(self) -> datetime | None:
        return self.entity_description.value_fn(self.coordinator, dt_util.now())

    @property
    def icon(self) -> str | None:
        """Show the kind of the next shift; otherwise the icon from icons.json."""
        if not self.entity_description.shift_fn:
            return None
        shift = self.entity_description.shift_fn(self.coordinator.data, dt_util.now())
        return SHIFT_ICONS.get(shift.kind) if shift else None

    @property
    def extra_state_attributes(self) -> dict | None:
        if not self.entity_description.shift_fn:
            return None
        shift = self.entity_description.shift_fn(self.coordinator.data, dt_util.now())
        if shift is None:
            return None
        return {
            "start": shift.start.isoformat(),
            "end": shift.end.isoformat(),
            "location": shift.location,
            "schicht": shift.kind,
            "farbe": shift.color,
            "pause_minutes": int(shift.pause.total_seconds() // 60) if shift.pause else None,
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._schedule_rollover()
        self.async_on_remove(self._cancel_timer)

    @callback
    def _cancel_timer(self) -> None:
        if self._unsub_timer:
            self._unsub_timer()
            self._unsub_timer = None

    @callback
    def _schedule_rollover(self) -> None:
        """Re-evaluate exactly when the current value passes (shift starts/ends)."""
        self._cancel_timer()
        value = self.native_value
        if self.entity_description.shift_fn and isinstance(value, datetime):
            self._unsub_timer = async_track_point_in_time(self.hass, self._rollover, value)

    @callback
    def _rollover(self, _now: datetime) -> None:
        self._unsub_timer = None
        self.async_write_ha_state()
        self._schedule_rollover()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._schedule_rollover()
        super()._handle_coordinator_update()
