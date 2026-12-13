"""Calendar with the planned working times."""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import CONF_EVENT_TITLE, CONF_INCLUDE_NOTES, DEFAULT_EVENT_TITLE
from .coordinator import TimeControlConfigEntry, TimeControlCoordinator
from .entity import TimeControlEntity
from .parser import Shift


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TimeControlConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the calendar."""
    async_add_entities([TimeControlCalendar(entry.runtime_data)])


def _pause_text(shift: Shift) -> str:
    if shift.pause is None:
        return ""
    minutes = int(shift.pause.total_seconds() // 60)
    return f"{minutes // 60}:{minutes % 60:02d}"


class _Blank(dict):
    def __missing__(self, key: str) -> str:
        return ""


def render_title(template: str, shift: Shift, person: dict[str, str] | None = None) -> str:
    """Fill {vorname}, {nachname}, {name}, {ort}, {pause}, {beginn}, {ende} into the title."""
    values = _Blank(
        **(person or {}),
        ort=shift.location or "",
        schicht=shift.kind or "Arbeit",
        pause=_pause_text(shift),
        beginn=shift.start.strftime("%H:%M"),
        ende=shift.end.strftime("%H:%M"),
    )
    try:
        text = template.format_map(values)
    except (ValueError, IndexError):
        return template
    # tidy separators/spaces left over when a value is empty, e.g. "Arbeit · "
    text = " ".join(text.split()).strip(" ·-–,:")
    return text or "Arbeit"


def _description(shift: Shift) -> str | None:
    parts = []
    if shift.kind:
        parts.append(f"Schicht: {shift.kind}")
    if shift.location:
        parts.append(f"Ort: {shift.location}")
    if shift.pause is not None:
        parts.append(f"Pause: {_pause_text(shift)}")
    return "\n".join(parts) or None


class TimeControlCalendar(TimeControlEntity, CalendarEntity):
    """Planned shifts from TimeControl ('Meine Verplanungen')."""

    def __init__(self, coordinator: TimeControlCoordinator) -> None:
        super().__init__(coordinator, "schedule")
        options = coordinator.config_entry.options
        self._title = options.get(CONF_EVENT_TITLE) or DEFAULT_EVENT_TITLE
        self._include_notes = bool(options.get(CONF_INCLUDE_NOTES, False))

    def _events(self) -> list[CalendarEvent]:
        schedule = self.coordinator.data
        if schedule is None:
            return []
        events = [
            CalendarEvent(
                start=shift.start,
                end=shift.end,
                summary=render_title(self._title, shift, self.coordinator.person),
                location=shift.location,
                description=_description(shift),
                uid=f"tc-{shift.start.isoformat()}",
            )
            for shift in schedule.shifts
        ]
        if self._include_notes:
            events.extend(
                CalendarEvent(
                    start=note.day,
                    end=note.day + timedelta(days=1),
                    summary=note.text,
                    uid=f"tc-note-{note.day.isoformat()}",
                )
                for note in schedule.notes
            )
        events.sort(key=lambda e: e.start_datetime_local)
        return events

    @property
    def event(self) -> CalendarEvent | None:
        """Current or next event."""
        now = dt_util.now()
        for event in self._events():
            if event.end_datetime_local > now:
                return event
        return None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Events in a time range."""
        return [
            event
            for event in self._events()
            if event.start_datetime_local < end_date and event.end_datetime_local > start_date
        ]
