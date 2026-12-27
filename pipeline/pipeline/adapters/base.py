from __future__ import annotations

from dataclasses import dataclass

from icalendar import Calendar


class AdapterError(Exception):
    """The source could not be turned into a calendar. The message is safe to post on the issue."""


@dataclass
class Loaded:
    calendar: Calendar
    name: str | None = None
