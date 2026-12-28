"""Turn a school calendar PDF into a DRAFT spreadsheet (CSV) of dates to check by hand.

Run from the catalog repo root:
    python -m pipeline.pdf_to_csv INPUT.pdf OUTPUT.csv --school-year 2026-2027

The PDF's text is read with pypdf. Text in calendar PDFs often comes out in a
mixed-up order, so this only picks out lines that look like events:
  - a month and day, with or without a weekday: "Sep 7 Labor Day", "Monday, September 7: Labor Day"
  - ranges and pairs: "Dec 24 - Jan 1", "Nov 26-27", "October 8 & 9", "Mar 29 through Apr 2"
  - numeric dates: "9/7 Labor Day", "11/26-11/27" (month first; "1/2 day" is not a date)
  - a day number and text under a month heading: "September 2026" then "7 Labor Day"
The year comes from --school-year: August to December is the first year, January
to July the second. A year written in the PDF wins.

The output has the columns date,end_date,title,source_line. source_line is the raw
text each row came from, so every row can be checked against the PDF in Excel.
This is a draft. It is never published directly: the owner fixes it and then runs
`python -m pipeline.importer --add-csv OUTPUT.csv --issue N`.

It reads a local file only. It never downloads anything.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path

HEADER = ["date", "end_date", "title", "source_line"]
MAX_UNPLACED_SHOWN = 15

_MON3 = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_WD3 = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _month(name: str) -> str:
    return (
        rf"(?P<{name}>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
        rf"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?"
    )


def _weekday(name: str) -> str:
    return rf"(?:(?P<{name}>mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)[a-z]*\b\.?,?\s*)?"


_ORD = r"(?:st|nd|rd|th)?"
_TO = r"\s*(?:-|to\b|through\b|thru\b|until\b)\s*"

# "Mon., Sept. 7, 2026", "Dec 24 - Jan 1", "Nov 26-27", "October 8 & 9", "Oct 5, 12 and 19"
_NAMED = re.compile(
    r"(?<![a-z])"
    + _weekday("wd1")
    + _month("m1")
    + rf"\s*(?P<d1>\d{{1,2}}){_ORD}(?!\d)(?:,?\s*(?P<y1>\d{{4}})(?!\d))?"
    + r"(?:"
    + _TO
    + _weekday("wd2")
    + _month("m2")
    + rf"\s*(?P<d2>\d{{1,2}}){_ORD}(?!\d)(?:,?\s*(?P<y2>\d{{4}})(?!\d))?"
    + r"|"
    + _TO
    + rf"(?P<d3>\d{{1,2}}){_ORD}(?![\d/])(?:,?\s*(?P<y3>\d{{4}})(?!\d))?"
    + r"|"
    + rf"(?P<list>(?:\s*(?:,|&|\band\b)\s*\d{{1,2}}{_ORD}(?![\d/]))+)"
    + r")?",
    re.I,
)

# "9/7", "9/7/26", "11/26-11/27", "11/26-27". Not "1/2 day".
_NUMERIC = re.compile(
    r"(?<![\d/])(?P<m1>\d{1,2})/(?P<d1>\d{1,2})(?:/(?P<y1>\d{4}|\d{2}))?(?![\d/])"
    r"(?:\s*-\s*(?:(?P<m2>\d{1,2})/)?(?P<d2>\d{1,2})(?:/(?P<y2>\d{4}|\d{2}))?(?![\d/]))?"
    r"(?!\s*days?\b)",
    re.I,
)

_HEADING = re.compile(
    r"\s*" + _month("m") + r"(?:\s*,?\s*(?P<y>\d{4})(?!\d)(?P<rest>.*)|\s*(?:\([^)\d]*\))?\s*)",
    re.I,
)

# "7 Labor Day", "Mon 7 Labor Day", "7 (Mon) - Labor Day", "26-27 Thanksgiving", "8 & 9 Conferences"
_DAY_LINE = re.compile(
    r"\s*"
    + _weekday("wd1")
    + rf"(?P<d1>\d{{1,2}}){_ORD}(?![\d/])"
    + rf"(?:\s*(?P<sep>-|&|\band\b)\s*(?P<d2>\d{{1,2}}){_ORD}(?![\d/]))?"
    + r"\s*(?:\((?P<wd2>mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?\))?"
    + r"\s*[:.)\-]?\s+(?P<text>.*[a-z]{2,}.*)",
    re.I,
)

_GRID_START = re.compile(r"\s*\d{1,2}\s+\d{1,2}(?:\s|$)")
_TRAILING_NUMBERS = re.compile(r"(?<=[a-z).])\s*\d{1,2}(?:\s+\d{1,2})+\s*$", re.I)
_LEADING_NUMBERS = re.compile(r"^\s*(?:\d{1,2}\s+){2,}(?=[a-z])", re.I)
_WEEK_HEADER = re.compile(
    r"(?<![a-z])(?:(?:s|m|t|w|f|su|mo|tu|we|th|fr|sa|sun|mon|tue|wed|thu|fri|sat)\b\.?\s*){5,7}", re.I
)
_PAREN_WEEKDAY = re.compile(r"\(\s*(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?\s*\)", re.I)
_EDGE = " \t-–—:;,.|/&*•·"
_FORMULA_START = "=+-@\t\r"


class PdfToCsvError(Exception):
    """A problem the owner can fix. The message says what to do."""


@dataclass(frozen=True)
class Row:
    start: date
    end: date | None  # inclusive, None for one day
    title: str
    source_line: str


@dataclass
class Result:
    rows: list[Row]
    unplaced: list[str]
    weekday_mismatches: list[str]
    lines_read: int
    mode: str = "plain"


def parse_school_year(text: str) -> tuple[int, int]:
    m = re.fullmatch(r"\s*(\d{4})\s*[-/–]\s*(\d{4}|\d{2})\s*", text or "")
    if m:
        first = int(m.group(1))
        second = int(m.group(2)) if len(m.group(2)) == 4 else first // 100 * 100 + int(m.group(2))
        if second == first + 1 and 2000 <= first <= 2100:
            return first, second
    raise PdfToCsvError(f"--school-year must look like 2026-2027, not {text!r}.")


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", text)
    return " ".join(text.split())


def _month_no(name: str) -> int:
    return _MON3.index(name[:3].lower()) + 1


def _year(explicit: str | None, month: int, school: tuple[int, int]) -> int:
    if explicit:
        y = int(explicit)
        return y + 2000 if y < 100 else y
    return school[0] if month >= 8 else school[1]


def _clean_title(text: str) -> str:
    text = _WEEK_HEADER.sub(" ", text)
    text = _PAREN_WEEKDAY.sub(" ", text)
    text = _TRAILING_NUMBERS.sub("", text)
    text = _LEADING_NUMBERS.sub("", text)
    text = " ".join(text.split()).strip(_EDGE)
    return text


def safe_cell(text: str) -> str:
    """Keep Excel from reading PDF text as a formula."""
    return text.lstrip(_FORMULA_START + " ")


class _Parser:
    def __init__(self, school: tuple[int, int]):
        self.school = school
        self.month: int | None = None
        self.heading_year: int | None = None
        self.rows: list[Row] = []
        self.unplaced: list[str] = []
        self.mismatches: list[str] = []

    def _date(self, month: int, day: int, year: str | None, line: str) -> date | None:
        try:
            return date(_year(year, month, self.school), month, day)
        except ValueError:
            return None

    def _check_weekday(self, wd: str | None, day: date, line: str) -> None:
        if wd and _WD3.index(wd[:3].lower()) != day.weekday():
            self.mismatches.append(line)

    def _add(self, start: date, end: date | None, title: str, line: str) -> None:
        if end == start:
            end = None
        if end is not None and end < start:
            self.unplaced.append(line)  # e.g. "Jul 30 - Aug 2" across the school-year boundary
            return
        self.rows.append(Row(start, end, title, line))

    def feed(self, lines: list[str]) -> None:
        lines = [clean_text(ln) for ln in lines]
        lines = [ln for ln in lines if ln]
        for i, line in enumerate(lines):
            following = lines[i + 1] if i + 1 < len(lines) else ""
            self._line(line, following)

    def _is_plain_text(self, line: str) -> bool:
        return (
            bool(line)
            and len(re.findall(r"[a-z]", line, re.I)) >= 3
            and not _NAMED.search(line)
            and not _NUMERIC.search(line)
            and not _HEADING.fullmatch(line)
        )

    def _line(self, line: str, following: str) -> None:
        heading = _HEADING.fullmatch(line)
        if heading and not heading.group("m")[0].isupper():
            heading = None
        if heading and not (heading.group("rest") and _NAMED.search(heading.group("rest"))):
            self.month = _month_no(heading.group("m"))
            self.heading_year = int(heading.group("y")) if heading.group("y") else None
            return

        named = [m for m in _NAMED.finditer(line) if m.group("m1")[0].isupper()]  # "May 5", not "may 5"
        matches = sorted(
            [("named", m) for m in named] + [("numeric", m) for m in _NUMERIC.finditer(line)],
            key=lambda km: km[1].start(),
        )
        kept, last_end = [], -1
        for kind, m in matches:
            if m.start() >= last_end:
                kept.append((kind, m))
                last_end = m.end()
        if kept:
            self._dated_line(line, kept, following)
            return

        day_line = _DAY_LINE.fullmatch(line)
        if day_line:
            if self.month is None or _GRID_START.match(line):
                self.unplaced.append(line)
                return
            self._day_line(line, day_line)

    def _title_for(self, line: str, kept, index: int, following: str) -> tuple[str, str]:
        """Text after the date ("Sep 7 Labor Day"), or before it ("Labor Day Sep 7"), or the next line."""
        spans = [m.span() for _, m in kept]
        before = _clean_title(line[: spans[0][0]])
        if len(kept) == 1:
            after = _clean_title(line[spans[0][1] :])
            title = " - ".join(t for t in (before, after) if t)
            if not title and self._is_plain_text(following):
                return _clean_title(following), f"{line} | {following}"
            return title, line
        if before:  # several dates, each after its title
            prev_end = spans[index - 1][1] if index else 0
            return _clean_title(line[prev_end : spans[index][0]]), line
        stop = spans[index + 1][0] if index + 1 < len(spans) else len(line)
        return _clean_title(line[spans[index][1] : stop]), line

    def _dated_line(self, line: str, kept, following: str) -> None:
        for index, (kind, m) in enumerate(kept):
            title, source = self._title_for(line, kept, index, following)
            if kind == "named":
                self._named(m, title, source)
            else:
                self._numeric(m, title, source)

    def _named(self, m: re.Match, title: str, line: str) -> None:
        g = m.groupdict()
        m1 = _month_no(g["m1"])
        start = self._date(m1, int(g["d1"]), g["y1"], line)
        if start is None:
            self.unplaced.append(line)
            return
        self._check_weekday(g["wd1"], start, line)
        if g["list"]:
            days = [int(d) for d in re.findall(r"\d{1,2}", g["list"])]
            dates = [start] + [self._date(m1, d, g["y1"], line) for d in days]
            if any(d is None for d in dates):
                self.unplaced.append(line)
                return
            if all((b - a).days == 1 for a, b in zip(dates, dates[1:], strict=False)):
                self._add(dates[0], dates[-1], title, line)
            else:
                for d in dates:
                    self._add(d, None, title, line)
            return
        end = None
        if g["d2"]:
            end = self._date(_month_no(g["m2"]), int(g["d2"]), g["y2"], line)
            if end is not None:
                self._check_weekday(g["wd2"], end, line)
        elif g["d3"]:
            end = self._date(m1, int(g["d3"]), g["y3"] or g["y1"], line)
        if (g["d2"] or g["d3"]) and end is None:
            self.unplaced.append(line)
            return
        self._add(start, end, title, line)

    def _numeric(self, m: re.Match, title: str, line: str) -> None:
        g = m.groupdict()
        m1 = int(g["m1"])
        start = self._date(m1, int(g["d1"]), g["y1"], line) if 1 <= m1 <= 12 else None
        if start is None:
            self.unplaced.append(line)
            return
        end = None
        if g["d2"]:
            m2 = int(g["m2"]) if g["m2"] else m1
            end = self._date(m2, int(g["d2"]), g["y2"] or g["y1"], line) if 1 <= m2 <= 12 else None
            if end is None:
                self.unplaced.append(line)
                return
        self._add(start, end, title, line)

    def _day_line(self, line: str, m: re.Match) -> None:
        year = str(self.heading_year) if self.heading_year else None
        start = self._date(self.month, int(m.group("d1")), year, line)
        if start is None:
            self.unplaced.append(line)
            return
        self._check_weekday(m.group("wd1") or m.group("wd2"), start, line)
        title = _clean_title(m.group("text"))
        if m.group("d2"):
            second = self._date(self.month, int(m.group("d2")), year, line)
            if second is None:
                self.unplaced.append(line)
                return
            if m.group("sep") == "-" or (second - start).days == 1:
                self._add(start, second, title, line)
            else:
                self._add(start, None, title, line)
                self._add(second, None, title, line)
            return
        self._add(start, None, title, line)


def parse_lines(lines: list[str], school: tuple[int, int]) -> Result:
    """Find event rows in lines of text. Rows come back sorted, duplicates removed."""
    parser = _Parser(school)
    parser.feed(lines)
    seen, rows = set(), []
    for row in sorted(parser.rows, key=lambda r: (r.start, r.end or r.start, r.title.casefold())):
        key = (row.start, row.end, row.title.casefold())
        if key not in seen:
            seen.add(key)
            rows.append(row)
    return Result(
        rows=rows,
        unplaced=list(dict.fromkeys(parser.unplaced)),
        weekday_mismatches=list(dict.fromkeys(parser.mismatches)),
        lines_read=sum(1 for ln in lines if ln.strip()),
    )


def extract_lines(path: Path, mode: str) -> list[str]:
    """Text lines of every page. "layout" keeps the page's columns apart (split on wide gaps)."""
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted and not reader.decrypt(""):
            raise PdfToCsvError("The PDF is password protected. Open it, print it to a new PDF, and try that file.")
        lines: list[str] = []
        for page in reader.pages:
            if mode == "layout":
                text = page.extract_text(extraction_mode="layout") or ""
                for raw in text.splitlines():
                    lines += [chunk for chunk in re.split(r"\s{3,}", raw) if chunk.strip()]
            else:
                lines += (page.extract_text() or "").splitlines()
        return lines
    except PdfToCsvError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, OSError) as exc:
        raise PdfToCsvError(f"The PDF could not be read ({type(exc).__name__}).") from None


def convert(path: Path, school: tuple[int, int], mode: str = "auto") -> Result:
    """Read the PDF and return the draft rows.

    In auto mode, keep the reading that finds more rows; on a tie, the layout reading,
    which keeps side-by-side columns (a month grid next to a list of events) apart.
    """
    modes = ["layout", "plain"] if mode == "auto" else [mode]
    best: Result | None = None
    for m in modes:
        result = parse_lines(extract_lines(path, m), school)
        result.mode = m
        if best is None or len(result.rows) > len(best.rows):
            best = result
    return best


def write_csv(rows: list[Row], output: Path) -> None:
    """UTF-8 with a BOM, so Excel on Windows shows accents correctly."""
    with open(output, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(HEADER)
        for r in rows:
            writer.writerow(
                [
                    r.start.isoformat(),
                    r.end.isoformat() if r.end else "",
                    safe_cell(r.title),
                    safe_cell(r.source_line),
                ]
            )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m pipeline.pdf_to_csv",
        description="Make a DRAFT spreadsheet of dates from a calendar PDF, to check by hand.",
    )
    p.add_argument("input", help="the PDF file on this computer")
    p.add_argument("output", help="the CSV file to write (it must not exist yet, unless --force)")
    p.add_argument("--school-year", required=True, help="for example 2026-2027")
    p.add_argument("--mode", choices=["auto", "plain", "layout"], default="auto", help="how to read the text")
    p.add_argument("--force", action="store_true", help="replace the output file if it exists")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        school = parse_school_year(args.school_year)
        if re.match(r"^[a-z][a-z0-9+.-]*://", args.input, re.I):
            raise PdfToCsvError("Give the path of a PDF saved on this computer, not a web link. Download it first.")
        source, output = Path(args.input), Path(args.output)
        if not source.is_file():
            raise PdfToCsvError(f"There is no file at {source}.")
        with open(source, "rb") as fh:
            if not fh.read(1024).lstrip().startswith(b"%PDF-"):
                raise PdfToCsvError(f"{source} is not a PDF file.")
        if output.exists() and not args.force:
            raise PdfToCsvError(
                f"{output} already exists. Pick a new name, or add --force to replace it (your edits in it are lost)."
            )
        result = convert(source, school, args.mode)
        write_csv(result.rows, output)
    except PdfToCsvError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Read {result.lines_read} lines of text ({result.mode} reading).")
    print(f"Found {len(result.rows)} dated rows. Draft written to {output}")
    if not result.rows:
        print("No dates were found. The PDF may be a scanned picture. Type the dates into the CSV by hand.")
    if result.unplaced:
        print(f"Could not place {len(result.unplaced)} lines (they look like events but have no clear date):")
        for line in result.unplaced[:MAX_UNPLACED_SHOWN]:
            print(f"  - {line}")
        if len(result.unplaced) > MAX_UNPLACED_SHOWN:
            print(f"  ...and {len(result.unplaced) - MAX_UNPLACED_SHOWN} more.")
    if result.weekday_mismatches:
        print(f"{len(result.weekday_mismatches)} lines name a weekday that does not match the date. Check them:")
        for line in result.weekday_mismatches[:MAX_UNPLACED_SHOWN]:
            print(f"  - {line}")
    print("This is a DRAFT. Open it in Excel, check every row against the PDF, fix or delete rows, save as CSV.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
