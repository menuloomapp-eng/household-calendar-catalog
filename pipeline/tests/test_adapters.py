import pytest
import responses

from pipeline import fetch as fetch_module
from pipeline.adapters import AdapterError, google, html_table, ics, load_source
from pipeline.fetch import FetchError, fetch_url

from .conftest import fixture_bytes


# --- ics adapter ---
def test_ics_valid_file(web):
    web.serve("https://example.org/a.ics", fixture_bytes("all_day.ics"))
    loaded = load_source("https://example.org/a.ics", web)
    assert loaded.name == "Test all-day events"
    assert len(list(loaded.calendar.walk("VEVENT"))) == 3


def test_ics_detected_by_content_even_with_wrong_type(web):
    web.serve("https://example.org/cal", fixture_bytes("timed.ics"), content_type="text/plain")
    assert load_source("https://example.org/cal", web).name == "Test timed events"


def test_ics_invalid_file_fails(web):
    web.serve("https://example.org/bad.ics", fixture_bytes("invalid.ics"))
    with pytest.raises(AdapterError):
        load_source("https://example.org/bad.ics", web)


def test_ics_with_no_events_fails():
    data = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\nEND:VCALENDAR\r\n"
    with pytest.raises(AdapterError, match="no events"):
        ics.from_bytes(data)


def test_large_file_loads(web):
    web.serve("https://example.org/big.ics", fixture_bytes("large_2000.ics"))
    loaded = load_source("https://example.org/big.ics", web)
    assert len(list(loaded.calendar.walk("VEVENT"))) == 2000


# --- google adapter ---
@pytest.mark.parametrize(
    "link",
    [
        "https://calendar.google.com/calendar/embed?src=abc%40group.calendar.google.com&ctz=America%2FNew_York",
        "https://calendar.google.com/calendar/u/0?cid=YWJjQGdyb3VwLmNhbGVuZGFyLmdvb2dsZS5jb20",
        "https://calendar.google.com/calendar/r?cid=abc@group.calendar.google.com",
        "https://calendar.google.com/calendar/ical/abc%40group.calendar.google.com/public/basic.ics",
    ],
)
def test_google_links_become_public_ics(link):
    assert google.public_ics_url(link) == (
        "https://calendar.google.com/calendar/ical/abc%40group.calendar.google.com/public/basic.ics"
    )


def test_google_private_address_refused():
    with pytest.raises(AdapterError, match="private"):
        google.public_ics_url("https://calendar.google.com/calendar/ical/me%40gmail.com/private-abc123/basic.ics")


def test_google_several_calendars_refused():
    with pytest.raises(AdapterError, match="several"):
        google.public_ics_url("https://calendar.google.com/calendar/embed?src=a%40x.com&src=b%40x.com")


def test_google_link_without_calendar_refused():
    with pytest.raises(AdapterError):
        google.public_ics_url("https://calendar.google.com/calendar/u/0/r")


def test_google_load_uses_ics_adapter(web):
    web.serve(
        "https://calendar.google.com/calendar/ical/abc%40group.calendar.google.com/public/basic.ics",
        fixture_bytes("school_test_maple.ics"),
    )
    loaded = load_source("https://calendar.google.com/calendar/embed?src=abc%40group.calendar.google.com", web)
    assert loaded.name.startswith("Maple Test Elementary")


def test_google_not_public_gives_hint(web):
    web.serve("https://calendar.google.com/calendar/ical/x%40y.com/public/basic.ics", b"", status=404)
    with pytest.raises(FetchError, match="public"):
        load_source("https://calendar.google.com/calendar/embed?src=x%40y.com", web)


# --- html table adapter ---
def test_html_table_page(web):
    web.serve("https://example.org/calendar", fixture_bytes("html_table.html"), content_type="text/html")
    loaded = load_source("https://example.org/calendar", web)
    assert loaded.name == "Birch Test Academy 2027-28 Calendar"
    events = {str(e["SUMMARY"]): e for e in loaded.calendar.walk("VEVENT")}
    assert len(events) == 5
    first = events["First day of school"]
    assert first["DTSTART"].dt.isoformat() == "2027-09-07"
    assert first["DTEND"].dt.isoformat() == "2027-09-08"
    assert events["Thanksgiving"]["DTSTART"].dt.isoformat() == "2027-11-25"  # 11/25/2027, month first
    recess = events["Winter recess"]
    assert recess["DTSTART"].dt.isoformat() == "2027-12-23"
    assert recess["DTEND"].dt.isoformat() == "2028-01-03"  # inclusive end + 1 day


def test_html_list_page(web):
    web.serve("https://example.org/pool", fixture_bytes("html_list.html"), content_type="text/html")
    loaded = load_source("https://example.org/pool", web)
    titles = sorted(str(e["SUMMARY"]) for e in loaded.calendar.walk("VEVENT"))
    assert titles == ["Closed for Independence Day", "Last day of the season", "Lifeguard training", "Pool opens"]


def test_html_without_dates_fails(web):
    web.serve("https://example.org/home", fixture_bytes("no_dates.html"), content_type="text/html")
    with pytest.raises(AdapterError, match="no clear list of dates"):
        load_source("https://example.org/home", web)


def test_find_dates_requires_a_year():
    assert html_table.find_dates("Party on March 5") == []
    assert [d.isoformat() for d, _, _ in html_table.find_dates("Party on 5th March 2027")] == ["2027-03-05"]
    assert html_table.find_dates("2027-02-30") == []  # not a real date


# --- other kinds of source ---
def test_pdf_link_fails_without_fetching(web):
    with pytest.raises(AdapterError, match="PDF"):
        load_source("https://example.org/calendar.pdf", web)
    assert web.calls == []


def test_pdf_content_fails(web):
    web.serve("https://example.org/cal", b"%PDF-1.7 ...", content_type="application/pdf")
    with pytest.raises(AdapterError, match="PDF"):
        load_source("https://example.org/cal", web)


def test_other_content_fails(web):
    web.serve("https://example.org/pic", b"\x89PNG....", content_type="image/png")
    with pytest.raises(AdapterError, match="image/png"):
        load_source("https://example.org/pic", web)


# --- real fetch function, with the network mocked by `responses` ---
@responses.activate
def test_fetch_url_success():
    responses.get(
        "https://example.org/a.ics", body=fixture_bytes("timed.ics"), content_type="text/calendar; charset=utf-8"
    )
    result = fetch_url("https://example.org/a.ics")
    assert result.status == 200
    assert result.content_type == "text/calendar"


@responses.activate
def test_fetch_url_404():
    responses.get("https://example.org/gone.ics", body=fixture_bytes("not_found.html"), status=404)
    with pytest.raises(FetchError, match="HTTP 404"):
        fetch_url("https://example.org/gone.ics")


@responses.activate
def test_fetch_follows_redirects():
    responses.get("https://example.org/old", status=301, headers={"Location": "/new.ics"})
    responses.get("https://example.org/new.ics", body=fixture_bytes("timed.ics"))
    assert fetch_url("https://example.org/old").url == "https://example.org/new.ics"


@responses.activate
def test_fetch_falls_back_to_http():
    responses.get("http://old-school.example/cal.ics", body=fixture_bytes("timed.ics"))
    # https is not registered, so `responses` raises a ConnectionError for it
    assert fetch_url("https://old-school.example/cal.ics").url == "http://old-school.example/cal.ics"


@pytest.mark.parametrize("address", ["127.0.0.1", "192.168.1.1", "10.0.0.5", "169.254.169.254", "::1"])
def test_fetch_refuses_private_addresses(monkeypatch, address):
    monkeypatch.setattr(fetch_module, "_resolve", lambda host: [address])
    with pytest.raises(FetchError, match="private or local"):
        fetch_url("https://router.example/cal.ics")


@responses.activate
def test_fetch_refuses_redirect_to_private(monkeypatch):
    monkeypatch.setattr(
        fetch_module, "_resolve", lambda host: ["127.0.0.1"] if host == "localhost" else ["93.184.215.14"]
    )
    responses.get("https://example.org/sneaky", status=302, headers={"Location": "http://localhost/admin"})
    with pytest.raises(FetchError, match="private or local"):
        fetch_url("https://example.org/sneaky")
