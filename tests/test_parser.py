"""Tests for the TimeControl HTML parser."""

import base64
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

TZ = ZoneInfo("Europe/Berlin")


def _token(claims: dict) -> str:
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJub25lIn0.{body}.sig"


def test_schedule(parser, schedule_html):
    s = parser.parse_schedule(schedule_html, TZ)
    assert s.data_as_of == datetime(2026, 12, 13, 7, 0, tzinfo=TZ)
    assert len(s.shifts) == 5
    first = s.shifts[0]
    assert first.start == datetime(2026, 12, 14, 6, 0, tzinfo=TZ)
    assert first.end == datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
    assert first.location == "Filiale 12"
    assert first.pause == timedelta(minutes=30)
    assert [n.text for n in s.notes] == ["Arbeitsfrei"]


def test_overnight_shift(parser, schedule_html):
    s = parser.parse_schedule(schedule_html, TZ)
    night = next(x for x in s.shifts if x.start.day == 30)
    assert night.end == datetime(2026, 12, 31, 6, 0, tzinfo=TZ)


def test_shift_kinds(parser, schedule_html):
    s = parser.parse_schedule(schedule_html, TZ)
    assert [x.kind for x in s.shifts] == [
        "Frühschicht",
        "Spätschicht",
        "Frühschicht",
        "Mittagsschicht",
        "Frühschicht",
    ]
    assert parser.shift_kind("Beige") == "Sonderzeit"
    assert parser.shift_kind("Lila") is None


def test_no_days_raises(parser):
    with pytest.raises(parser.ParseError):
        parser.parse_schedule("<html><title>TCMApp</title></html>", TZ)


def test_extract_token(parser, schedule_html):
    assert parser.extract_token(schedule_html).startswith("eyJ")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("07:00, 14:00, 21:00", [(7, 0), (14, 0), (21, 0)]),
        ("21:15;7:15 14:15, 25:00, x", [(7, 15), (14, 15), (21, 15)]),
        ("", []),
    ],
)
def test_parse_times(parser, text, expected):
    assert parser.parse_times(text) == expected


def test_person_from_token(parser):
    tok = _token({"given_name": "Erika", "family_name": "Muster", "name": "Erika Muster"})
    assert parser.person_from_token(tok) == {
        "vorname": "Erika",
        "nachname": "Muster",
        "name": "Erika Muster",
    }
    assert parser.person_from_token(_token({})) == {}
    assert parser.person_from_token(None) == {}


def test_parse_forms_unescapes(parser):
    page = (
        '<form action="https://idp.example/sso" method="post">'
        '<input type="hidden" name="SAMLRequest" value="a&#43;b">'
        '<input type="submit" value="Go"></form>'
    )
    form = parser.find_form(page, with_field="SAMLRequest")
    assert form.fields == {"SAMLRequest": "a+b"}
