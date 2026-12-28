"""Read a hand-checked spreadsheet (CSV) of dates and turn it into a calendar.

Used by `python -m pipeline.importer --add-csv PATH --issue N` when a request
could not be imported automatically (a PDF, or a page the script can't read).

The CSV needs a header row with the columns `date`, `title` and, optionally,
`end_date` (inclusive). Other columns, such as `source_line` from pdf_to_csv,
are ignored. Every row becomes an all-day event. Row numbers in error messages
match the row numbers Excel shows (the header is row 1).

Dates may be written as 2026-09-03, 9/3/2026 (month first, US style), 9/3/26,
"Sep 3, 2026", "September 3 2026", "Thu, Sep 3, 2026" or 3-Sep-2026, because
Excel on Windows often rewrites dates when it saves.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from icalendar import Calendar, Event

from .adapters.base import AdapterError, Loaded

MAX_DAYS = 366  # one event longer than a year is almost certainly a typo
MAX_TITLE = 200

_MON3 = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_MONTH = (
    r"(?P<mon>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
_WEEKDAY = r"(?:(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)[a-z]*\.?,?\s+)?"
_DATE_FORMATS = [
    re.compile(r"(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})"),
    re.compile(r"(?P<m>\d{1,2})/(?P<d>\d{1,2})/(?P<y>\d{4}|\d{2})"),
    re.compile(_WEEKDAY + _MONTH + r"\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<y>\d{4})", re.I),
    re.compile(r"(?P<d>\d{1,2})[- ]" + _MONTH + r"[- ](?P<y>\d{4}|\d{2})", re.I),
]


class CsvError(AdapterError):
    """The spreadsheet has a problem. The message names the row."""


@dataclass
class CsvRow:
    row: int  # Excel row number (header is row 1)
    start: date
    end: date  # inclusive
    title: str


def parse_date(text: str) -> date:
    """Read one date in any of the accepted formats. Raises ValueError."""
    text = " ".join(text.split())
    for pattern in _DATE_FORMATS:
        m = pattern.fullmatch(text)
        if not m:
            continue
        g = m.groupdict()
        month = int(g["m"]) if g.get("m") else _MON3.index(g["mon"][:3].lower()) + 1
        year = int(g["y"])
        if year < 100:
            year += 2000
        if not 2000 <= year <= 2100:
            raise ValueError(f"the year {year} looks wrong")
        return date(year, month, int(g["d"]))
    raise ValueError(f"cannot read the date {text!r} (write it like 2026-09-03 or 9/3/2026)")


def decode(data: bytes) -> str:
    """Excel on Windows saves CSV as UTF-8 with a BOM, plain UTF-8, UTF-16 or cp1252."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def read_rows(data: bytes) -> list[CsvRow]:
    """Parse and check every row. Raises CsvError listing the bad rows; returns nothing partial."""
    text = decode(data)
    first_line = text.split("\n", 1)[0]
    delimiter = ";" if ";" in first_line and "," not in first_line else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        header = next(reader)
    except StopIteration:
        raise CsvError("The spreadsheet is empty. Row 1 must be the header: date,end_date,title") from None
    columns = [h.strip().lower().replace(" ", "_") for h in header]
    if "date" not in columns or "title" not in columns:
        raise CsvError("Row 1 must be the header with the columns date,end_date,title (end_date may be left out).")
    i_date, i_title = columns.index("date"), columns.index("title")
    i_end = columns.index("end_date") if "end_date" in columns else None

    rows: list[CsvRow] = []
    errors: list[str] = []
    try:
        for number, cells in enumerate(reader, start=2):
            row = _read_row(number, cells, i_date, i_end, i_title, errors)
            if row:
                rows.append(row)
    except csv.Error as exc:
        errors.append(f"Row {reader.line_num}: the line cannot be read as CSV ({exc}).")
    if errors:
        shown = errors[:20]
        more = f"\n...and {len(errors) - 20} more." if len(errors) > 20 else ""
        raise CsvError("Nothing was published. Fix these rows and try again:\n" + "\n".join(shown) + more)
    if not rows:
        raise CsvError("The spreadsheet has no events (only a header row).")
    return rows


def _cell(cells: list[str], index: int | None) -> str:
    if index is None or index >= len(cells):
        return ""
    return " ".join(cells[index].split())


def _read_row(number, cells, i_date, i_end, i_title, errors) -> CsvRow | None:
    raw_date, raw_end, title = _cell(cells, i_date), _cell(cells, i_end), _cell(cells, i_title)
    if not raw_date and not raw_end and not title:
        return None  # empty row, Excel often leaves some at the end
    problems = []
    start = end = None
    if not raw_date:
        problems.append("the date is empty")
    else:
        try:
            start = parse_date(raw_date)
        except ValueError as exc:
            problems.append(str(exc))
    if raw_end:
        try:
            end = parse_date(raw_end)
        except ValueError as exc:
            problems.append("end_date: " + str(exc))
    if not title:
        problems.append("the title is empty")
    elif len(title) > MAX_TITLE:
        problems.append(f"the title is longer than {MAX_TITLE} characters")
    if start and end:
        if end < start:
            problems.append("end_date is before date")
        elif (end - start).days >= MAX_DAYS:
            problems.append("the event is longer than a year")
    if problems:
        errors.append(f"Row {number}: " + "; ".join(problems) + ".")
        return None
    return CsvRow(row=number, start=start, end=end or start, title=title)


def calendar_from_rows(rows: list[CsvRow]) -> Calendar:
    """All-day events, exact duplicates dropped. UIDs are added later by build_calendar."""
    calendar = Calendar()
    calendar.add("prodid", "-//Hearth//CSV import//EN")
    calendar.add("version", "2.0")
    seen = set()
    for r in sorted(rows, key=lambda r: (r.start, r.end, r.title)):
        key = (r.start, r.end, r.title.casefold())
        if key in seen:
            continue
        seen.add(key)
        event = Event()
        event.add("summary", r.title)
        event.add("dtstart", r.start)
        event.add("dtend", r.end + timedelta(days=1))
        calendar.add_component(event)
    return calendar


def load(path: Path) -> Loaded:
    """Read the CSV file at `path`. Raises CsvError (or OSError) with a clear reason."""
    rows = read_rows(Path(path).read_bytes())
    return Loaded(calendar=calendar_from_rows(rows), name=None)
