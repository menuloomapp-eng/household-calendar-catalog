"""Public Google Calendar links.

Share and embed links (embed?src=..., ?cid=..., ical/.../public/basic.ics) are turned
into the calendar's public .ics address, then read with the ics adapter. Private
addresses (ical/.../private-.../basic.ics) are refused so they are never published.
"""

from __future__ import annotations

import base64
import binascii
import re
from urllib.parse import parse_qs, quote, unquote, urlsplit

from ..fetch import FetchError
from . import ics
from .base import AdapterError, Loaded

HOST = "calendar.google.com"
ICAL_RE = re.compile(r"^/calendar/ical/([^/]+)/([^/]+)/basic\.ics$")


def is_google_calendar_link(url: str) -> bool:
    return (urlsplit(url).hostname or "").lower() == HOST


def public_ics_url(url: str) -> str:
    """Return https://calendar.google.com/calendar/ical/<id>/public/basic.ics for a Google link."""
    parts = urlsplit(url)
    match = ICAL_RE.match(parts.path)
    if match:
        if match.group(2) != "public":
            raise AdapterError("This is a private Google Calendar address. Only public calendars can be added.")
        calendar_id = unquote(match.group(1))
    else:
        query = parse_qs(parts.query)
        if query.get("src"):
            ids = query["src"]
        elif query.get("cid"):
            ids = [_decode_cid(c) for c in query["cid"]]
        else:
            raise AdapterError(
                "This Google Calendar link does not name a calendar. Use the calendar's public share link."
            )
        if len(set(ids)) > 1:
            raise AdapterError("This Google Calendar link shows several calendars. Send one link per calendar.")
        calendar_id = ids[0]
    calendar_id = calendar_id.strip()
    if not calendar_id:
        raise AdapterError("This Google Calendar link does not name a calendar.")
    return f"https://{HOST}/calendar/ical/{quote(calendar_id, safe='')}/public/basic.ics"


def _decode_cid(cid: str) -> str:
    """cid is usually the calendar ID in base64 (no padding); sometimes it is the plain ID."""
    if "@" in cid:
        return cid
    try:
        decoded = base64.urlsafe_b64decode(cid + "=" * (-len(cid) % 4)).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return cid
    return decoded if "@" in decoded else cid


def load(url: str, fetch) -> Loaded:
    ics_url = public_ics_url(url)
    try:
        return ics.load(ics_url, fetch)
    except AdapterError as exc:
        raise AdapterError(f"{exc} (Is the Google Calendar public?)") from None
    except FetchError as exc:
        raise FetchError(f"{exc} (Is the Google Calendar public?)") from None
