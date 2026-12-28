from datetime import date

import pytest

from pipeline.build import build_calendar
from pipeline.csv_import import CsvError, calendar_from_rows, load, parse_date, read_rows


@pytest.mark.parametrize(
    "text",
    ["2026-09-03", "9/3/2026", "09/03/2026", "9/3/26", "Sep 3, 2026", "Sept. 3 2026", "September 3, 2026",
     "Thu, Sep 3, 2026", "3-Sep-2026", "3-Sep-26", " 2026-09-03 "],
)
def test_accepted_date_formats(text):
    assert parse_date(text) == date(2026, 9, 3)


@pytest.mark.parametrize("text", ["2026-13-01", "13/1/2026", "Sep 31, 2026", "tomorrow", "1899-01-01", "9/3"])
def test_rejected_dates(text):
    with pytest.raises(ValueError):
        parse_date(text)


def test_reads_rows_and_skips_empty_and_extra_columns():
    data = (
        b"date,end_date,title,source_line\r\n"
        b"2026-09-03,,First Day of School,Sep 3 First Day of School\r\n"
        b",,,\r\n"
        b"11/26/2026,11/27/2026,Thanksgiving Recess,Nov 26-27\r\n"
        b",,,\r\n"
    )
    rows = read_rows(data)
    assert [(r.row, r.start, r.end, r.title) for r in rows] == [
        (2, date(2026, 9, 3), date(2026, 9, 3), "First Day of School"),
        (4, date(2026, 11, 26), date(2026, 11, 27), "Thanksgiving Recess"),
    ]


def test_header_is_case_and_space_insensitive_and_end_date_optional():
    rows = read_rows(b"Date , Title\n2026-09-03,Day one\n")
    assert rows[0].title == "Day one" and rows[0].end == rows[0].start
    assert read_rows(b"DATE,END DATE,TITLE\n2026-09-03,2026-09-04,Two days\n")[0].end == date(2026, 9, 4)


def test_excel_utf8_bom():
    rows = read_rows("\ufeffdate,end_date,title\n2026-09-03,,Fête de rentrée\n".encode())
    assert rows[0].title == "Fête de rentrée"


def test_excel_cp1252():
    rows = read_rows("date,end_date,title\n2026-09-03,,Café night – staff\n".encode("cp1252"))
    assert rows[0].title == "Café night – staff"


def test_excel_utf16_and_semicolons():
    assert read_rows("date;title\n2026-09-03;Day one\n".encode("utf-16"))[0].title == "Day one"


def test_every_bad_row_is_named():
    data = (
        b"date,end_date,title\n"
        b"2026-09-03,,Good\n"
        b"2026-02-30,,Bad day\n"
        b"2026-09-07,,\n"
        b",,Title without date\n"
        b"2026-09-10,2026-09-08,Ends before it starts\n"
        b"2026-09-10,2028-09-08,Too long\n"
        b"2026-09-10,someday,Bad end\n"
    )
    with pytest.raises(CsvError) as info:
        read_rows(data)
    message = str(info.value)
    assert "Nothing was published" in message
    for number in range(3, 9):
        assert f"Row {number}:" in message
    assert "Row 2:" not in message
    assert "end_date is before date" in message and "longer than a year" in message


@pytest.mark.parametrize(
    "data, words",
    [(b"", "empty"), (b"when,what\n2026-09-03,x\n", "header"), (b"date,end_date,title\n,,\n", "no events")],
)
def test_bad_files(data, words):
    with pytest.raises(CsvError, match=words):
        read_rows(data)


def test_calendar_is_all_day_with_stable_uids_and_no_duplicates():
    rows = read_rows(
        b"date,end_date,title\n2026-12-24,2027-01-01,Winter Break\n2026-09-03,,First Day\n2026-09-03,,first day\n"
    )
    cal = calendar_from_rows(rows)
    events = list(cal.walk("VEVENT"))
    assert len(events) == 2
    first = build_calendar(cal, "abc123", "Oak School")
    second = build_calendar(calendar_from_rows(rows), "abc123", "Oak School")
    assert first.content_hash == second.content_hash
    assert b"X-WR-CALNAME:Oak School" in first.ics
    assert b"DTSTART;VALUE=DATE:20261224" in first.ics and b"DTEND;VALUE=DATE:20270102" in first.ics
    assert b"UID:abc123-" in first.ics


def test_load_from_file(tmp_path):
    path = tmp_path / "dates.csv"
    path.write_bytes(b"date,title\n2026-09-03,Day one\n")
    loaded = load(path)
    assert loaded.name is None and len(list(loaded.calendar.walk("VEVENT"))) == 1
