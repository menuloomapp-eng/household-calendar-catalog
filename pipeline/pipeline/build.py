"""Build the published .ics file and its content hash (NFR-07).

- VCALENDAR with PRODID "-//Hearth//Catalog//EN", VERSION 2.0 and X-WR-CALNAME.
- Only VEVENT and VTIMEZONE components are kept; time zones are preserved and any
  missing VTIMEZONE for an IANA TZID is added.
- Every VEVENT keeps its UID, or gets a stable one from source id + date + title.
- All-day events stay DATE values.
- content_hash covers the normalized event set only, so a new DTSTAMP alone does
  not count as a change.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime

from icalendar import Calendar

from .adapters.base import AdapterError

PRODID = "-//Hearth//Catalog//EN"
HASH_FIELDS = (
    "UID",
    "RECURRENCE-ID",
    "DTSTART",
    "DTEND",
    "DURATION",
    "SUMMARY",
    "RRULE",
    "EXDATE",
    "LOCATION",
    "DESCRIPTION",
)
_KEEP_CAL_PROPS = ("CALSCALE", "X-WR-TIMEZONE", "X-WR-CALDESC")


@dataclass
class Built:
    ics: bytes
    content_hash: str
    event_count: int


def build_calendar(source: Calendar, source_id: str, name: str, now: datetime | None = None) -> Built:
    now = now or datetime.now(UTC)
    out = Calendar()
    out.add("prodid", PRODID)
    out.add("version", "2.0")
    for prop in _KEEP_CAL_PROPS:
        if prop in source:
            out[prop] = source[prop]
    if "CALSCALE" not in out:
        out.add("calscale", "GREGORIAN")
    out.add("x-wr-calname", name)

    for tz in source.walk("VTIMEZONE"):
        out.add_component(copy.deepcopy(tz))

    used_uids: set[str] = set()
    count = 0
    for original in source.walk("VEVENT"):
        if original.get("DTSTART") is None:
            continue  # not a usable event
        event = copy.deepcopy(original)
        if not str(event.get("UID", "")).strip():
            event["UID"] = _unique(_generated_uid(source_id, event), used_uids)
        used_uids.add(str(event["UID"]))
        if "DTSTAMP" not in event:
            event.add("dtstamp", now)
        out.add_component(event)
        count += 1
    if count == 0:
        raise AdapterError("The calendar has no usable events.")

    try:
        out.add_missing_timezones()
    except Exception:  # unknown TZID names are left as they are
        pass

    data = out.to_ical()
    try:
        Calendar.from_ical(data)
    except Exception:
        raise AdapterError("The calendar could not be rebuilt as a valid .ics file.") from None
    return Built(ics=data, content_hash=content_hash(out), event_count=count)


def _prop_text(event, name: str) -> str:
    value = event.get(name)
    if value is None:
        return ""
    items = value if isinstance(value, list) else [value]
    parts = []
    for item in items:
        params = getattr(item, "params", {}) or {}
        prefix = ";".join(f"{k}={params[k]}" for k in ("TZID", "VALUE") if k in params)
        text = item.to_ical() if hasattr(item, "to_ical") else str(item)
        if isinstance(text, bytes):
            text = text.decode("utf-8")
        parts.append(f"{prefix}:{text}")
    return "\n".join(sorted(parts))


def _generated_uid(source_id: str, event) -> str:
    start = _prop_text(event, "DTSTART")
    title = str(event.get("SUMMARY", ""))
    title_hash = hashlib.sha256(title.encode("utf-8")).hexdigest()[:10]
    day = start.rsplit(":", 1)[-1]
    return f"{source_id}-{day}-{title_hash}@hearth"


def _unique(uid: str, used: set[str]) -> str:
    if uid not in used:
        return uid
    n = 2
    base, _, domain = uid.partition("@")
    while f"{base}-{n}@{domain}" in used:
        n += 1
    return f"{base}-{n}@{domain}"


def content_hash(calendar: Calendar) -> str:
    """sha256 over the sorted, normalized events. Order and DTSTAMP do not matter."""
    rows = sorted(
        json.dumps([_prop_text(e, f) for f in HASH_FIELDS], ensure_ascii=False) for e in calendar.walk("VEVENT")
    )
    return "sha256:" + hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()
