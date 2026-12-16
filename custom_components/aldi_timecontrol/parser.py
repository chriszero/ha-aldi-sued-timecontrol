"""Parser for the ALDI SÜD TimeControl (TCMApp) HTML pages.

Kept free of Home Assistant imports so it can be tested on its own.
"""

from __future__ import annotations

import base64
import html
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo
from html.parser import HTMLParser

JWT_RE = re.compile(r"(eyJ[\w-]+\.[\w-]+\.[\w-]+)")
JWT_PARAM_RE = re.compile(r"jwt=(eyJ[\w-]+\.[\w-]+\.[\w-]+)")
STAND_RE = re.compile(r"zum Stand(?:&nbsp;|\s| )+(\d{2}\.\d{2}\.\d{4})\s+(\d{1,2}:\d{2})")
TAB_RE = re.compile(
    r'<div class="tab[^"]*">\s*<div class="day">\s*(\d{2}\.\d{2}\.\d{4})'
    r"(.*?)(?=<div class=\"tab[ \"]|<div class=\"menu\"|</body>|\Z)",
    re.DOTALL,
)
DESC_RE = re.compile(r'<div class="desc[^"]*">(.*?)</div>', re.DOTALL)
COLOR_RE = re.compile(r'<div class="color\s+([^"]*)"')
SPAN_RE = re.compile(r"<span>(.*?)</span>", re.DOTALL)
RANGE_RE = re.compile(r"(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})")
PAUSE_RE = re.compile(r"Pause:\s*(\d{1,2}):(\d{2})")
LOCATION_RE = re.compile(r"\bin\s+([^\n]+)")
TAG_RE = re.compile(r"<[^>]+>")
BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.DOTALL)


# Colour coding as explained on the TimeControl help page ("Hilfe - Verplanung").
SHIFT_KINDS: dict[str, str] = {
    "blue": "Frühschicht",
    "yellow": "Mittagsschicht",
    "green": "Spätschicht",
    # Vertretungszeit, Dienstgang, Berufsschule, innerbetrieblicher Unterricht, Abwesenheiten
    "beige": "Sonderzeit",
}


def shift_kind(color: str | None) -> str | None:
    """Kind of shift for a TimeControl colour class."""
    return SHIFT_KINDS.get((color or "").strip().lower())


class ParseError(Exception):
    """The page did not look like a TimeControl schedule."""


@dataclass(slots=True)
class HtmlForm:
    """A <form> with its fields (later fields win, as a browser would send them)."""

    action: str
    method: str
    attrs: dict[str, str]
    fields: dict[str, str] = field(default_factory=dict)
    field_types: dict[str, str] = field(default_factory=dict)


class _FormCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.forms: list[HtmlForm] = []
        self._current: HtmlForm | None = None
        self._by_id: dict[str, HtmlForm] = {}
        self._orphans: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        attrs = {k: (v or "") for k, v in attrs_list}
        if tag == "form":
            self._current = HtmlForm(
                action=attrs.get("action", ""),
                method=attrs.get("method", "get").lower(),
                attrs=attrs,
            )
            self.forms.append(self._current)
            if attrs.get("id"):
                self._by_id[attrs["id"]] = self._current
        elif tag in ("input", "button", "select", "textarea"):
            name = attrs.get("name")
            if not name:
                return
            if tag == "button" or attrs.get("type", "").lower() in ("submit", "button", "image"):
                return
            if attrs.get("type", "").lower() in ("checkbox", "radio") and "checked" not in attrs:
                return
            target = self._by_id.get(attrs.get("form", "")) or self._current
            if target is None:
                self._orphans.append(attrs)
                return
            target.fields[name] = attrs.get("value", "")
            target.field_types[name] = attrs.get("type", "text").lower()

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._current = None


def parse_forms(page: str) -> list[HtmlForm]:
    """Return all forms of a page with their current field values."""
    collector = _FormCollector()
    collector.feed(page)
    collector.close()
    return collector.forms


def find_form(page: str, *, with_field: str | None = None, form_id: str | None = None) -> HtmlForm | None:
    """First form that has the given field or id."""
    for form in parse_forms(page):
        if form_id and form.attrs.get("id") == form_id:
            return form
        if with_field and with_field in form.fields:
            return form
    return None


@dataclass(slots=True)
class Shift:
    """One planned working period."""

    start: datetime
    end: datetime
    location: str | None
    pause: timedelta | None
    color: str | None
    raw: str

    @property
    def kind(self) -> str | None:
        """Frühschicht / Mittagsschicht / Spätschicht / Sonderzeit."""
        return shift_kind(self.color)


@dataclass(slots=True)
class DayNote:
    """A day with a text but no working time (Arbeitsfrei, Urlaub, ...)."""

    day: date
    text: str
    color: str | None


@dataclass(slots=True)
class Schedule:
    """Everything read from the start page."""

    shifts: list[Shift] = field(default_factory=list)
    notes: list[DayNote] = field(default_factory=list)
    days: list[date] = field(default_factory=list)
    data_as_of: datetime | None = None


def _text(fragment: str) -> str:
    fragment = BR_RE.sub("\n", fragment)
    fragment = TAG_RE.sub("", fragment)
    fragment = html.unescape(fragment).replace(" ", " ")
    lines = [" ".join(line.split()) for line in fragment.splitlines()]
    return "\n".join(line for line in lines if line)


def _parse_day(value: str) -> date:
    return datetime.strptime(value, "%d.%m.%Y").date()


def page_title(page: str) -> str | None:
    """Return the <title> of a page."""
    match = TITLE_RE.search(page)
    return match.group(1).strip() if match else None


def is_no_data_page(page: str) -> bool:
    """TCMApp answers an invalid or expired token with this page."""
    title = page_title(page) or ""
    return "Keine Daten" in title


def extract_token(page_or_url: str) -> str | None:
    """Return the first JWT found as jwt= parameter, else any JWT."""
    match = JWT_PARAM_RE.search(page_or_url) or JWT_RE.search(page_or_url)
    return match.group(1) if match else None


def jwt_claims(token: str) -> dict:
    """Decode the payload of a JWT without verifying it."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload))
    except (IndexError, ValueError):
        return {}


def parse_schedule(page: str, tz: tzinfo) -> Schedule:
    """Parse the TimeControl start page ('Verplante Arbeitszeiten')."""
    schedule = Schedule()

    if stand := STAND_RE.search(page):
        schedule.data_as_of = datetime.strptime(
            f"{stand.group(1)} {stand.group(2)}", "%d.%m.%Y %H:%M"
        ).replace(tzinfo=tz)

    for tab in TAB_RE.finditer(page):
        day = _parse_day(tab.group(1))
        block = tab.group(2)
        schedule.days.append(day)
        color_match = COLOR_RE.search(block)
        color = color_match.group(1).strip() if color_match else None

        for desc_html in DESC_RE.findall(block):
            text = _text(desc_html)
            if not text:
                continue
            pause_match = PAUSE_RE.search(text)
            pause = (
                timedelta(hours=int(pause_match.group(1)), minutes=int(pause_match.group(2)))
                if pause_match
                else None
            )
            loc_match = LOCATION_RE.search(text)
            location = loc_match.group(1).strip() if loc_match else None

            found_range = False
            for span in SPAN_RE.findall(desc_html) or [desc_html]:
                rng = RANGE_RE.search(_text(span))
                if not rng:
                    continue
                found_range = True
                h1, m1, h2, m2 = (int(x) for x in rng.groups())
                start = datetime.combine(day, time(h1 % 24, m1), tz)
                end = datetime.combine(day, time(h2 % 24, m2), tz)
                if h2 == 24 or end <= start:
                    end += timedelta(days=1)
                schedule.shifts.append(
                    Shift(start=start, end=end, location=location, pause=pause, color=color, raw=text)
                )
            if not found_range:
                schedule.notes.append(DayNote(day=day, text=text.splitlines()[0], color=color))

    if not schedule.days:
        raise ParseError("no days found on TimeControl page")

    # TimeControl can list a day twice (e.g. today); keep each shift once.
    unique: dict[tuple, Shift] = {}
    for shift in schedule.shifts:
        unique.setdefault((shift.start, shift.end, shift.location), shift)
    schedule.shifts = sorted(unique.values(), key=lambda s: s.start)
    seen_notes: set[tuple] = set()
    schedule.notes = [
        n for n in schedule.notes
        if (k := (n.day, n.text)) not in seen_notes and not seen_notes.add(k)
    ]
    return schedule


TIME_OF_DAY_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*$")


def parse_times(value: str) -> list[tuple[int, int]]:
    """'14:15, 21:15' -> [(14, 15), (21, 15)]; invalid parts are skipped."""
    result: list[tuple[int, int]] = []
    for part in re.split(r"[,;\s]+", value or ""):
        if not part:
            continue
        match = TIME_OF_DAY_RE.match(part)
        if match and int(match.group(1)) < 24 and int(match.group(2)) < 60:
            item = (int(match.group(1)), int(match.group(2)))
            if item not in result:
                result.append(item)
    return sorted(result)


def person_from_token(token: str | None) -> dict[str, str]:
    """Name claims of the aldiGO (Staffbase) token: vorname, nachname, name."""
    claims = jwt_claims(token) if token else {}
    given = str(claims.get("given_name") or "").strip()
    family = str(claims.get("family_name") or "").strip()
    full = str(claims.get("name") or f"{given} {family}").strip()
    return {"vorname": given, "nachname": family, "name": full} if (given or full) else {}
