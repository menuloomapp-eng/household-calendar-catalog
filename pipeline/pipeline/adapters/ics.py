"""Direct .ics links: validate that the file is a VCALENDAR with at least one VEVENT."""

from __future__ import annotations

from icalendar import Calendar

from ..fetch import FetchResult
from .base import AdapterError, Loaded


def looks_like_ics(result: FetchResult) -> bool:
    head = result.body.lstrip(b"\xef\xbb\xbf \t\r\n")[:15].upper()
    if head.startswith(b"BEGIN:VCALENDAR"):
        return True
    return result.content_type in ("text/calendar", "application/ics", "text/x-vcalendar")


def from_bytes(data: bytes) -> Loaded:
    """Parse and validate calendar bytes. Raises AdapterError with a clear reason."""
    try:
        calendar = Calendar.from_ical(data.decode("utf-8-sig", errors="replace"))
    except Exception:  # icalendar raises several types for malformed input
        raise AdapterError("The file is not a valid calendar (.ics) file.") from None
    if getattr(calendar, "name", None) != "VCALENDAR":
        raise AdapterError("The file is not a valid calendar (.ics) file.")
    if not any(True for _ in calendar.walk("VEVENT")):
        raise AdapterError("The calendar file has no events.")
    name = calendar.get("X-WR-CALNAME")
    return Loaded(calendar=calendar, name=str(name).strip() if name else None)


def load(url: str, fetch) -> Loaded:
    result = fetch(url)
    if not looks_like_ics(result):
        raise AdapterError("The link did not return a calendar (.ics) file.")
    return from_bytes(result.body)
