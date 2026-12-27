"""Simple HTML pages that clearly list dates in a table or a list.

Each row with one date (or a start and end date) and a title becomes an all-day
event. Dates must include a year, so nothing is guessed. Numeric dates like
03/04/2027 are read month first (US style). Anything less clear fails with a reason.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from bs4 import BeautifulSoup
from icalendar import Calendar, Event

from ..fetch import FetchResult
from .base import AdapterError, Loaded

MIN_ROWS = 3
MIN_SHARE = 0.6  # share of candidate rows that must hold a date
NO_DATES_REASON = "The page has no clear list of dates. The owner can add this calendar by hand."

_MON3 = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_MONTH = (
    r"(?P<mon>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
_WEEKDAY = r"(?:(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)[a-z]*\.?,?\s+)?"
_PATTERNS = [
    re.compile(r"(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})"),
    re.compile(r"(?P<m>\d{1,2})/(?P<d>\d{1,2})/(?P<y>\d{4})"),
    re.compile(_WEEKDAY + _MONTH + r"\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<y>\d{4})", re.I),
    re.compile(_WEEKDAY + r"(?P<d>\d{1,2})(?:st|nd|rd|th)?\s+" + _MONTH + r",?\s+(?P<y>\d{4})", re.I),
]
_SEPARATORS = " \t\r\n-–—:|,;"


def looks_like_html(result: FetchResult) -> bool:
    if result.content_type in ("text/html", "application/xhtml+xml"):
        return True
    return result.body.lstrip()[:1] == b"<"


def find_dates(text: str) -> list[tuple[date, int, int]]:
    """Return (date, start, end) for each valid date in the text, in order."""
    found = []
    for pattern in _PATTERNS:
        for m in pattern.finditer(text):
            if any(m.start() < e and s < m.end() for _, s, e in found):
                continue
            groups = m.groupdict()
            month = int(groups["m"]) if groups.get("m") else _MON3.index(groups["mon"][:3].lower()) + 1
            try:
                found.append((date(int(m.group("y")), month, int(m.group("d"))), m.start(), m.end()))
            except ValueError:
                continue
    return sorted(found, key=lambda f: f[1])


def _row_from_cells(cells: list[str]) -> tuple[date, date, str] | None:
    dates, titles = [], []
    for cell in cells:
        found = find_dates(cell)
        rest = cell
        for _, s, e in reversed(found):
            rest = rest[:s] + " " + rest[e:]
        dates.extend(d for d, _, _ in found)
        rest = " ".join(rest.split()).strip(_SEPARATORS)
        if rest and not re.fullmatch(r"(to|through|thru|until|and|\W+)", rest, re.I):
            titles.append(rest)
    if not dates or not titles or len(dates) > 2:
        return None
    start, end = dates[0], dates[-1]
    if end < start:
        return None
    return start, end, " - ".join(titles)


def _rows_from_table(table) -> tuple[list, int]:
    rows, candidates = [], 0
    for tr in table.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
        if len([c for c in cells if c]) < 2 or tr.find("th") and not tr.find("td"):
            continue  # header or empty row
        candidates += 1
        row = _row_from_cells(cells)
        if row:
            rows.append(row)
    return rows, candidates


def _rows_from_list(lst) -> tuple[list, int]:
    rows, candidates = [], 0
    for li in lst.find_all("li", recursive=False):
        text = li.get_text(" ", strip=True)
        if not text:
            continue
        candidates += 1
        row = _row_from_cells([text])
        if row:
            rows.append(row)
    return rows, candidates


def from_html(body: bytes) -> Loaded:
    soup = BeautifulSoup(body, "html.parser")
    best: list = []
    blocks = [(_rows_from_table, t) for t in soup.find_all("table")]
    blocks += [(_rows_from_list, lst) for lst in soup.find_all(["ul", "ol"])]
    for reader, block in blocks:
        rows, candidates = reader(block)
        if len(rows) >= MIN_ROWS and len(rows) >= MIN_SHARE * candidates and len(rows) > len(best):
            best = rows
    if not best:
        raise AdapterError(NO_DATES_REASON)

    calendar = Calendar()
    calendar.add("prodid", "-//Hearth//HTML import//EN")
    calendar.add("version", "2.0")
    for start, end, title in best:
        event = Event()
        event.add("summary", title)
        event.add("dtstart", start)
        event.add("dtend", end + timedelta(days=1))
        calendar.add_component(event)

    name = None
    heading = soup.find("h1") or soup.find("title")
    if heading and heading.get_text(strip=True):
        name = " ".join(heading.get_text(" ", strip=True).split())
    return Loaded(calendar=calendar, name=name)
