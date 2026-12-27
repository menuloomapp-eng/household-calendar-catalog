from datetime import UTC, date, datetime

import pytest
from icalendar import Calendar

from pipeline.adapters import ics
from pipeline.build import PRODID, build_calendar

from .conftest import LATER, NOW, fixture_bytes

ICS_FIXTURES = [
    "timed.ics",
    "all_day.ics",
    "recurring_weekly.ics",
    "recurring_monthly.ics",
    "multi_day.ics",
    "timezones.ics",
    "no_uid.ics",
    "shared_holiday_1.ics",
    "shared_holiday_2.ics",
    "shared_holiday_3.ics",
    "overlapping.ics",
    "auspicious_test_region_a.ics",
    "auspicious_test_region_b.ics",
    "school_test_maple.ics",
    "school_test_oak.ics",
    "school_test_pine.ics",
    "large_2000.ics",
]


def build(name: str, sid: str = "abc123def456", now=NOW):
    loaded = ics.from_bytes(fixture_bytes(name))
    return build_calendar(loaded.calendar, sid, "Test name", now)


@pytest.mark.parametrize("name", ICS_FIXTURES)
def test_output_is_valid_ics(name):
    built = build(name)
    cal = Calendar.from_ical(built.ics)
    assert cal["PRODID"] == PRODID
    assert str(cal["VERSION"]) == "2.0"
    assert cal["X-WR-CALNAME"] == "Test name"
    events = list(cal.walk("VEVENT"))
    assert len(events) == built.event_count > 0
    assert all(str(e.get("UID", "")).strip() for e in events)
    assert all("DTSTAMP" in e for e in events)
    assert built.content_hash.startswith("sha256:") and len(built.content_hash) == 71


def test_large_file_keeps_every_event():
    assert build("large_2000.ics").event_count == 2000


def test_existing_uids_are_kept():
    cal = Calendar.from_ical(build("timed.ics").ics)
    assert sorted(str(e["UID"]) for e in cal.walk("VEVENT")) == ["timed-1@test.hearth", "timed-2@test.hearth"]


def test_missing_uids_are_generated_stable_and_unique():
    first = [str(e["UID"]) for e in Calendar.from_ical(build("no_uid.ics").ics).walk("VEVENT")]
    second = [str(e["UID"]) for e in Calendar.from_ical(build("no_uid.ics", now=LATER).ics).walk("VEVENT")]
    assert first == second
    assert len(set(first)) == 3
    assert all(uid.startswith("abc123def456-2027030") and uid.endswith("@hearth") for uid in first)


def test_all_day_events_stay_dates():
    cal = Calendar.from_ical(build("all_day.ics").ics)
    for event in cal.walk("VEVENT"):
        assert type(event["DTSTART"].dt) is date
    assert b"DTSTART;VALUE=DATE:20270118" in build("all_day.ics").ics


def test_recurrence_kept():
    data = build("recurring_weekly.ics").ics
    assert b"RRULE:FREQ=WEEKLY;COUNT=12;BYDAY=TU" in data or b"RRULE:FREQ=WEEKLY;BYDAY=TU;COUNT=12" in data
    assert b"EXDATE;TZID=America/New_York:20270216T153000" in data
    assert b"RECURRENCE-ID;TZID=America/New_York:20270126T153000" in data


def test_time_zones_preserved():
    data = build("timezones.ics").ics
    assert b"DTSTART;TZID=Asia/Kolkata:20270114T063000" in data
    assert b"DTSTART;TZID=Europe/London:20270114T120000" in data
    assert b"DTSTART;TZID=Custom School Time:20270114T090000" in data
    assert b"DTSTART:20270114T170000\r\n" in data  # floating time stays floating
    cal = Calendar.from_ical(data)
    tzids = {str(tz["TZID"]) for tz in cal.walk("VTIMEZONE")}
    assert {"Asia/Kolkata", "Custom School Time", "Europe/London"} <= tzids  # London added
    kolkata = next(e for e in cal.walk("VEVENT") if str(e["UID"]) == "tz-kolkata@test.hearth")
    assert kolkata["DTSTART"].dt.utcoffset().total_seconds() == 5.5 * 3600


def test_hash_ignores_dtstamp_and_order():
    a = fixture_bytes("all_day.ics")
    b = a.replace(b"DTSTAMP:20261201T000000Z", b"DTSTAMP:20270301T120000Z")
    # reverse the event order
    head, *events = b.split(b"BEGIN:VEVENT")
    events[-1] = events[-1].replace(b"END:VCALENDAR\n", b"")
    reordered = head + b"".join(b"BEGIN:VEVENT" + e for e in reversed(events)) + b"END:VCALENDAR\n"
    h1 = build_calendar(ics.from_bytes(a).calendar, "x", "n", NOW).content_hash
    h2 = build_calendar(ics.from_bytes(reordered).calendar, "x", "n", LATER).content_hash
    assert h1 == h2


def test_hash_ignores_name():
    loaded = ics.from_bytes(fixture_bytes("timed.ics"))
    assert (
        build_calendar(loaded.calendar, "x", "One", NOW).content_hash
        == build_calendar(loaded.calendar, "x", "Two", NOW).content_hash
    )


@pytest.mark.parametrize(
    "old,new",
    [
        (b"SUMMARY:Presidents' Day - schools closed", b"SUMMARY:Presidents Day"),
        (b"DTSTART;VALUE=DATE:20270118", b"DTSTART;VALUE=DATE:20270125"),
        (b"UID:allday-1@test.hearth", b"UID:allday-9@test.hearth"),
    ],
)
def test_hash_changes_when_events_change(old, new):
    a = fixture_bytes("all_day.ics")
    h1 = build_calendar(ics.from_bytes(a).calendar, "x", "n", NOW).content_hash
    h2 = build_calendar(ics.from_bytes(a.replace(old, new)).calendar, "x", "n", NOW).content_hash
    assert h1 != h2


def test_same_holiday_in_three_calendars_builds_three_files():
    hashes = {build(f"shared_holiday_{n}.ics").content_hash for n in (1, 2, 3)}
    assert len(hashes) == 3


def test_build_does_not_change_source_calendar():
    loaded = ics.from_bytes(fixture_bytes("no_uid.ics"))
    build_calendar(loaded.calendar, "x", "n", datetime(2027, 1, 1, tzinfo=UTC))
    assert all("UID" not in e for e in loaded.calendar.walk("VEVENT"))
