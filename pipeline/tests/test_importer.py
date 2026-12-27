from icalendar import Calendar

from pipeline import importer
from pipeline.normalize import source_id

from .conftest import FIXTURES, NOW, fixture_bytes, read_json
from .fakes import FakeGit, FakeGitHub

LINK = "https://example.org/maple.ics"
SID = source_id(LINK)
PAGES = "https://menuloomapp-eng.github.io/household-calendar-catalog/"


def run(repo, gh, web, *extra, git=None):
    return importer.main(["--root", str(repo), *extra], gh=gh, fetch=web, git=git or FakeGit(), now=NOW)


def test_tc07_import_publishes_and_closes(repo, web):
    gh = FakeGitHub()
    n = gh.add_request(LINK)
    web.serve(LINK, fixture_bytes("school_test_maple.ics"))
    git = FakeGit()
    assert run(repo, gh, web, git=git) == 0

    published = repo / "docs" / "calendars" / f"{SID}.ics"
    cal = Calendar.from_ical(published.read_bytes())
    assert len(list(cal.walk("VEVENT"))) == 4
    entry = read_json(repo, "index.json")["sources"][0]
    assert entry["id"] == SID and entry["name"] == "Maple Test Elementary 2027-28 (TEST DATA)"
    assert entry["source_url"] == LINK and entry["status"] == "ok" and entry["type"] == "other"
    assert read_json(repo, "requests.json")["requests"] == [
        {"source_id": SID, "issue": n, "state": "available", "updated_at": "2027-01-10T02:00:00Z"}
    ]
    assert gh.state(n) == "closed"
    assert f"{PAGES}calendars/{SID}.ics" in gh.comments[n][-1]
    assert ["pull", "--rebase", "--autostash"] in git.calls
    assert ["push"] in git.calls and git.commits == 1


def test_downloads_the_link_as_submitted_not_the_normalized_form(repo, web):
    # Some sites answer only on "www." (no record for the bare host). The
    # normalized form is for duplicate detection only.
    link = "webcal://www.example.org/School/cal.ics?utm_source=app&id=7#top"
    served = "https://www.example.org/School/cal.ics?utm_source=app&id=7"
    gh = FakeGitHub()
    n = gh.add_request(link)
    web.serve(served, fixture_bytes("school_test_maple.ics"))
    assert run(repo, gh, web) == 0
    assert web.calls == [served]
    sid = source_id(link)
    entry = read_json(repo, "index.json")["sources"][0]
    assert entry["id"] == sid and entry["source_url"] == served
    assert gh.state(n) == "closed"


def test_source_id_matches_the_app_for_a_link_with_brackets(repo, web):
    link = "https://example.org/cal(1).ics"
    gh = FakeGitHub()
    gh.add_request(link)
    web.serve(link, fixture_bytes("school_test_maple.ics"))
    run(repo, gh, web)
    assert read_json(repo, "index.json")["sources"][0]["id"] == source_id(link)


def test_tc08_unreadable_source_stays_open(repo, web):
    gh = FakeGitHub()
    n = gh.add_request("https://example.org/broken.ics")
    web.serve("https://example.org/broken.ics", fixture_bytes("invalid.ics"))
    assert run(repo, gh, web) == 0
    assert gh.state(n) == "open"
    assert "import-failed" in gh.labels(n)
    assert "not a valid calendar" in gh.comments[n][-1]
    assert read_json(repo, "index.json")["sources"] == []
    assert read_json(repo, "requests.json")["requests"][0]["state"] == "failed"
    assert list((repo / "docs" / "calendars").glob("*.ics")) == []


def test_404_and_no_dates_pages_fail(repo, web):
    gh = FakeGitHub()
    a = gh.add_request("https://example.org/gone")
    b = gh.add_request("https://example.org/welcome")
    web.serve("https://example.org/gone", fixture_bytes("not_found.html"), "text/html", status=404)
    web.serve("https://example.org/welcome", fixture_bytes("no_dates.html"), "text/html")
    run(repo, gh, web)
    assert "HTTP 404" in gh.comments[a][-1]
    assert "no clear list of dates" in gh.comments[b][-1]
    assert gh.state(a) == gh.state(b) == "open"


def test_issue_without_link_fails(repo, web):
    gh = FakeGitHub()
    n = gh.add_request("", body="### Calendar link\n\n_No response_\n")
    run(repo, gh, web)
    assert gh.state(n) == "open" and "No calendar link" in gh.comments[n][-1]


def test_tc04_two_issues_same_source_one_entry(repo, web):
    gh = FakeGitHub()
    first = gh.add_request(LINK)
    second = gh.add_request("webcal://www.example.org/maple.ics?utm_source=app")
    web.serve(LINK, fixture_bytes("school_test_maple.ics"))
    run(repo, gh, web)
    assert len(read_json(repo, "index.json")["sources"]) == 1
    assert web.calls == [LINK]  # built once
    assert gh.state(first) == gh.state(second) == "closed"
    assert "duplicate" in gh.labels(second)
    assert "already in the Hearth catalog" in gh.comments[second][-1]
    states = {r["issue"]: r["state"] for r in read_json(repo, "requests.json")["requests"]}
    assert states == {first: "available", second: "available"}


def test_duplicate_of_older_open_issue(repo, web):
    gh = FakeGitHub()
    older = gh.add_request("https://example.org/school.pdf")
    newer = gh.add_request("https://www.example.org/school.pdf/")
    run(repo, gh, web)
    assert gh.state(older) == "open"
    assert gh.state(newer) == "closed"
    assert f"#{older}" in gh.comments[newer][-1]
    assert gh.issues[newer]["reason"] == "not_planned"


def test_already_in_catalog_closed_with_link(repo, web):
    gh = FakeGitHub()
    gh.add_request(LINK)
    web.serve(LINK, fixture_bytes("school_test_maple.ics"))
    run(repo, gh, web)
    later = gh.add_request("https://example.org/maple.ics#top")
    git = FakeGit()
    run(repo, gh, web, git=git)
    assert gh.state(later) == "closed"
    assert f"{PAGES}calendars/{SID}.ics" in gh.comments[later][-1]


def test_idempotent_second_run(repo, web):
    gh = FakeGitHub()
    ok = gh.add_request(LINK)
    bad = gh.add_request("https://example.org/broken.ics")
    web.serve(LINK, fixture_bytes("school_test_maple.ics"))
    web.serve("https://example.org/broken.ics", fixture_bytes("invalid.ics"))
    run(repo, gh, web)
    snapshot = {p.name: p.read_bytes() for p in (repo / "docs").rglob("*") if p.is_file()}
    comments = {n: list(c) for n, c in gh.comments.items()}

    git = FakeGit()
    assert run(repo, gh, web, git=git) == 0
    assert {p.name: p.read_bytes() for p in (repo / "docs").rglob("*") if p.is_file()} == snapshot
    assert gh.comments == comments  # no repeated failure comment
    assert gh.state(ok) == "closed" and gh.state(bad) == "open"
    assert git.commits == 0


def test_push_failure_leaves_issues_open(repo, web):
    gh = FakeGitHub()
    n = gh.add_request(LINK)
    web.serve(LINK, fixture_bytes("school_test_maple.ics"))
    assert run(repo, gh, web, git=FakeGit(fail_push=True)) == 1
    assert gh.state(n) == "open"
    # Next run (push works): the calendar is found in the catalog and the issue is closed.
    assert run(repo, gh, web) == 0
    assert gh.state(n) == "closed"


def test_dry_run_changes_nothing(repo, web, capsys):
    gh = FakeGitHub()
    n = gh.add_request(LINK)
    web.serve(LINK, fixture_bytes("school_test_maple.ics"))
    before = {p.name: p.read_bytes() for p in (repo / "docs").rglob("*") if p.is_file()}
    git = FakeGit()
    assert run(repo, gh, web, "--dry-run", git=git) == 0
    assert {p.name: p.read_bytes() for p in (repo / "docs").rglob("*") if p.is_file()} == before
    assert gh.state(n) == "open" and gh.comments[n] == []
    assert git.calls == []
    assert "would publish" in capsys.readouterr().out


def test_issue_option_handles_one_issue(repo, web):
    gh = FakeGitHub()
    a = gh.add_request(LINK)
    b = gh.add_request("https://example.org/oak.ics")
    web.serve(LINK, fixture_bytes("school_test_maple.ics"))
    web.serve("https://example.org/oak.ics", fixture_bytes("school_test_oak.ics"))
    run(repo, gh, web, "--issue", str(b), "--name", "Oak School", "--type", "school")
    assert gh.state(a) == "open" and gh.state(b) == "closed"
    entry = read_json(repo, "index.json")["sources"][0]
    assert entry["name"] == "Oak School" and entry["type"] == "school"


def test_add_file_manual_path(repo, web):
    gh = FakeGitHub()
    n = gh.add_request("https://example.org/calendar.pdf")
    run(repo, gh, web)
    assert gh.state(n) == "open" and "PDF" in gh.comments[n][-1]

    path = FIXTURES / "school_test_pine.ics"
    assert run(repo, gh, web, "--add-file", str(path), "--issue", str(n), "--type", "school") == 0
    assert gh.state(n) == "closed"
    assert "import-failed" not in gh.labels(n)
    sid = source_id("https://example.org/calendar.pdf")
    entry = read_json(repo, "index.json")["sources"][0]
    assert entry["id"] == sid and entry["manual"] is True and entry["type"] == "school"
    assert (repo / "docs" / "calendars" / f"{sid}.ics").exists()
    assert read_json(repo, "requests.json")["requests"][0]["state"] == "available"


def test_add_file_rejects_bad_file(repo, web):
    gh = FakeGitHub()
    n = gh.add_request("https://example.org/calendar.pdf")
    assert run(repo, gh, web, "--add-file", str(FIXTURES / "invalid.ics"), "--issue", str(n)) == 1
    assert gh.state(n) == "open"


def test_auspicious_region_variants(repo, web):
    gh = FakeGitHub()
    a = gh.add_request("https://example.org/ausp-a.ics")
    b = gh.add_request("https://example.org/ausp-b.ics")
    web.serve("https://example.org/ausp-a.ics", fixture_bytes("auspicious_test_region_a.ics"))
    web.serve("https://example.org/ausp-b.ics", fixture_bytes("auspicious_test_region_b.ics"))
    run(repo, gh, web, "--issue", str(a), "--type", "auspicious", "--region", "test-a")
    run(repo, gh, web, "--issue", str(b), "--type", "auspicious", "--region", "test-b")
    regions = sorted((s["type"], s["region"]) for s in read_json(repo, "index.json")["sources"])
    assert regions == [("auspicious", "test-a"), ("auspicious", "test-b")]


def test_no_git_flag(repo, web):
    gh = FakeGitHub()
    gh.add_request(LINK)
    web.serve(LINK, fixture_bytes("school_test_maple.ics"))
    git = FakeGit()
    run(repo, gh, web, "--no-git", git=git)
    assert git.calls == []


def test_pages_base_from_env(repo, web, monkeypatch):
    monkeypatch.setenv("HEARTH_PAGES_BASE", "https://test.example/catalog")
    gh = FakeGitHub()
    n = gh.add_request(LINK)
    web.serve(LINK, fixture_bytes("school_test_maple.ics"))
    run(repo, gh, web)
    assert f"https://test.example/catalog/calendars/{SID}.ics" in gh.comments[n][-1]


def test_missing_token_stops_before_anything(repo, web, capsys):
    assert importer.main(["--root", str(repo)], fetch=web, git=FakeGit(), now=NOW) == 1
    assert "GITHUB_TOKEN" in capsys.readouterr().err
