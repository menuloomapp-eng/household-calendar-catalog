import csv
from datetime import date

import pytest

from pipeline import pdf_to_csv
from pipeline.csv_import import read_rows
from pipeline.pdf_to_csv import PdfToCsvError, parse_lines, parse_school_year

from .pdfmaker import make_pdf

SCHOOL = (2026, 2027)


def rows_of(lines):
    return [(r.start, r.end, r.title) for r in parse_lines(lines, SCHOOL).rows]


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.reader(fh))


# --- line parsing ---


def test_month_and_day_lines_with_and_without_weekday():
    assert rows_of(["Sep 3 First Day of School", "Monday, September 7: Labor Day - Schools Closed"]) == [
        (date(2026, 9, 3), None, "First Day of School"),
        (date(2026, 9, 7), None, "Labor Day - Schools Closed"),
    ]


def test_school_year_sets_the_year():
    assert rows_of(["Jul 31 Summer", "Aug 31 Back", "Jan 4 School resumes"]) == [
        (date(2026, 8, 31), None, "Back"),
        (date(2027, 1, 4), None, "School resumes"),
        (date(2027, 7, 31), None, "Summer"),
    ]


def test_ranges_and_pairs():
    assert rows_of(
        [
            "Dec 24 - Jan 1 Winter Break",
            "Nov 26-27 Thanksgiving Recess",
            "October 8 & 9 Parent Conferences",
            "March 29 through April 2 Spring Break",
            "Oct 5, 12 and 19 Early Dismissal",
        ]
    ) == [
        (date(2026, 10, 5), None, "Early Dismissal"),
        (date(2026, 10, 8), date(2026, 10, 9), "Parent Conferences"),
        (date(2026, 10, 12), None, "Early Dismissal"),
        (date(2026, 10, 19), None, "Early Dismissal"),
        (date(2026, 11, 26), date(2026, 11, 27), "Thanksgiving Recess"),
        (date(2026, 12, 24), date(2027, 1, 1), "Winter Break"),
        (date(2027, 3, 29), date(2027, 4, 2), "Spring Break"),
    ]


def test_en_dash_and_title_before_date():
    assert rows_of(["Winter Recess \u2013 Dec. 24 \u2013 Jan. 1", "Labor Day Sep 7"]) == [
        (date(2026, 9, 7), None, "Labor Day"),
        (date(2026, 12, 24), date(2027, 1, 1), "Winter Recess"),
    ]


def test_year_written_in_the_pdf_wins():
    assert rows_of(["June 18, 2027 Last Day of School"]) == [(date(2027, 6, 18), None, "Last Day of School")]


def test_numeric_dates_but_not_half_day():
    assert rows_of(["9/7 Labor Day", "11/26-27 Thanksgiving", "1/2 day dismissal for students"]) == [
        (date(2026, 9, 7), None, "Labor Day"),
        (date(2026, 11, 26), date(2026, 11, 27), "Thanksgiving"),
    ]


def test_day_numbers_under_a_month_heading():
    lines = ["October 2026", "8 & 9 Parent Conferences", "12 Columbus Day"]
    lines += ["January", "18 (Mon) MLK Day", "26-29 Exams"]
    assert rows_of(lines) == [
        (date(2026, 10, 8), date(2026, 10, 9), "Parent Conferences"),
        (date(2026, 10, 12), None, "Columbus Day"),
        (date(2027, 1, 18), None, "MLK Day"),
        (date(2027, 1, 26), date(2027, 1, 29), "Exams"),
    ]


def test_day_line_without_heading_and_impossible_dates_are_reported():
    result = parse_lines(["7 Labor Day", "Feb 30 Nothing", "September", "6 7 8 9 Grid with words"], SCHOOL)
    assert result.rows == []
    assert result.unplaced == ["7 Labor Day", "Feb 30 Nothing", "6 7 8 9 Grid with words"]


def test_grid_noise_is_ignored_and_stripped():
    lines = ["September 2026", "S M T W T F S", "1 2 3 4 5", "Dec 24 - Jan 1 Winter Break6 7 8 9 10 11 12"]
    assert rows_of(lines) == [(date(2026, 12, 24), date(2027, 1, 1), "Winter Break")]
    assert rows_of(["S M T W T F S Sep 7 Labor Day"]) == [(date(2026, 9, 7), None, "Labor Day")]


def test_title_on_the_next_line():
    result = parse_lines(["Sep 7", "Labor Day"], SCHOOL)
    assert [(r.start, r.title, r.source_line) for r in result.rows] == [
        (date(2026, 9, 7), "Labor Day", "Sep 7 | Labor Day")
    ]


def test_words_that_look_like_months_are_not_dates():
    assert rows_of(["Students may 5 times", "Marathon 5 miles", "Summary 3 points"]) == []


def test_weekday_mismatch_is_reported():
    result = parse_lines(["Tuesday, September 7 Labor Day", "Mon., Sept. 7 Labor Day"], SCHOOL)
    assert result.weekday_mismatches == ["Tuesday, September 7 Labor Day"]


def test_duplicates_removed_and_sorted():
    assert rows_of(["Sep 7 Labor Day", "Labor Day Sep 7", "Sep 3 First Day"]) == [
        (date(2026, 9, 3), None, "First Day"),
        (date(2026, 9, 7), None, "Labor Day"),
    ]


@pytest.mark.parametrize("text, expected", [("2026-2027", SCHOOL), ("2026-27", SCHOOL), ("2026/2027", SCHOOL)])
def test_school_year(text, expected):
    assert parse_school_year(text) == expected


@pytest.mark.parametrize("text", ["2026", "2026-2028", "26-27", "next year"])
def test_bad_school_year(text):
    with pytest.raises(PdfToCsvError):
        parse_school_year(text)


# --- whole PDFs ---

# A one-page calendar: a month grid on the left, a list of dates on the right.
# The text is drawn in a scrambled order, like many real calendar PDFs.
SCRAMBLED = [
    (330, 640, "Dec 24 - Jan 1 Winter Break"),
    (50, 700, "September 2026"),
    (330, 660, "Nov 26-27 Thanksgiving Recess"),
    (50, 680, "S M T W T F S"),
    (330, 600, "Jun 17 Last Day of School"),
    (330, 680, "Monday, September 7 Labor Day"),
    (50, 660, "1 2 3 4 5"),
    (330, 700, "Important Dates 2026-2027"),
    (50, 640, "6 7 8 9 10 11 12"),
    (330, 620, "October 8 & 9 Parent Conferences"),
    (330, 580, "Sep 3 First Day of School"),
]

MONTH_LIST = [
    (50, 740, "STUDENT CALENDAR 2026-2027"),
    (50, 700, "October 2026"),
    (50, 680, "8 & 9 Parent Conferences"),
    (50, 660, "12 Columbus Day - No School"),
    (50, 620, "February 2027"),
    (50, 600, "15-19 Mid-Winter Recess"),
]


def write_pdf(tmp_path, items, name="calendar.pdf"):
    path = tmp_path / name
    path.write_bytes(make_pdf(items))
    return path


def test_scrambled_pdf_gives_sorted_draft(tmp_path, capsys):
    pdf = write_pdf(tmp_path, SCRAMBLED)
    out = tmp_path / "draft.csv"
    assert pdf_to_csv.main([str(pdf), str(out), "--school-year", "2026-2027"]) == 0
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")  # Excel reads UTF-8 with a BOM
    table = read_csv(out)
    assert table[0] == ["date", "end_date", "title", "source_line"]
    assert [row[:3] for row in table[1:]] == [
        ["2026-09-03", "", "First Day of School"],
        ["2026-09-07", "", "Labor Day"],
        ["2026-10-08", "2026-10-09", "Parent Conferences"],
        ["2026-11-26", "2026-11-27", "Thanksgiving Recess"],
        ["2026-12-24", "2027-01-01", "Winter Break"],
        ["2027-06-17", "", "Last Day of School"],
    ]
    assert table[5][3] == "Dec 24 - Jan 1 Winter Break"
    printed = capsys.readouterr().out
    assert "Found 6 dated rows" in printed and "DRAFT" in printed

    # The draft is a valid input for the importer's --add-csv.
    assert len(read_rows(out.read_bytes())) == 6


@pytest.mark.parametrize("mode", ["plain", "layout"])
def test_month_heading_list_pdf(tmp_path, mode):
    pdf = write_pdf(tmp_path, MONTH_LIST)
    result = pdf_to_csv.convert(pdf, SCHOOL, mode)
    assert [(r.start, r.end, r.title) for r in result.rows] == [
        (date(2026, 10, 8), date(2026, 10, 9), "Parent Conferences"),
        (date(2026, 10, 12), None, "Columbus Day - No School"),
        (date(2027, 2, 15), date(2027, 2, 19), "Mid-Winter Recess"),
    ]


def test_unplaced_lines_are_printed(tmp_path, capsys):
    pdf = write_pdf(tmp_path, [(50, 700, "7 Teacher Workday"), (50, 680, "Sep 3 First Day")])
    assert pdf_to_csv.main([str(pdf), str(tmp_path / "d.csv"), "--school-year", "2026-2027"]) == 0
    printed = capsys.readouterr().out
    assert "Could not place 1 lines" in printed and "7 Teacher Workday" in printed


def test_no_text_pdf_writes_header_only(tmp_path, capsys):
    pdf = write_pdf(tmp_path, [])
    out = tmp_path / "d.csv"
    assert pdf_to_csv.main([str(pdf), str(out), "--school-year", "2026-2027"]) == 0
    assert read_csv(out) == [["date", "end_date", "title", "source_line"]]
    assert "No dates were found" in capsys.readouterr().out


def test_formula_like_text_is_made_safe_for_excel(tmp_path):
    pdf = write_pdf(tmp_path, [(50, 700, "=HYPERLINK(1) Sep 7 Labor Day")])
    out = tmp_path / "d.csv"
    pdf_to_csv.main([str(pdf), str(out), "--school-year", "2026-2027"])
    row = read_csv(out)[1]
    assert not row[2].startswith("=") and not row[3].startswith("=")


def test_refuses_links_missing_files_non_pdfs_and_overwrites(tmp_path, capsys):
    args = ["--school-year", "2026-2027"]
    assert pdf_to_csv.main(["https://example.org/cal.pdf", str(tmp_path / "a.csv"), *args]) == 1
    assert "not a web link" in capsys.readouterr().err
    assert pdf_to_csv.main([str(tmp_path / "missing.pdf"), str(tmp_path / "a.csv"), *args]) == 1
    assert "There is no file" in capsys.readouterr().err
    text = tmp_path / "notes.pdf"
    text.write_text("hello")
    assert pdf_to_csv.main([str(text), str(tmp_path / "a.csv"), *args]) == 1
    assert "not a PDF" in capsys.readouterr().err

    pdf = write_pdf(tmp_path, SCRAMBLED)
    existing = tmp_path / "mine.csv"
    existing.write_text("date,end_date,title\n2026-09-03,,My edits\n")
    assert pdf_to_csv.main([str(pdf), str(existing), *args]) == 1
    assert "already exists" in capsys.readouterr().err
    assert "My edits" in existing.read_text()
    assert pdf_to_csv.main([str(pdf), str(existing), *args, "--force"]) == 0
    assert "My edits" not in existing.read_text()
    assert pdf_to_csv.main([str(pdf), str(tmp_path / "b.csv"), "--school-year", "2026"]) == 1


def test_broken_pdf(tmp_path, capsys):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.4\nthis is not really a pdf")
    assert pdf_to_csv.main([str(bad), str(tmp_path / "a.csv"), "--school-year", "2026-2027"]) == 1
    assert "could not be read" in capsys.readouterr().err
