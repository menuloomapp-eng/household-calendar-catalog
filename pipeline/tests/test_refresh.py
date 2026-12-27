from pipeline import importer, refresh
from pipeline.normalize import source_id

from .conftest import LATER, NOW, fixture_bytes, read_json
from .fakes import FakeGit, FakeGitHub

LINK = "https://example.org/oak.ics"
SID = source_id(LINK)


def seed(repo, web, gh=None):
    gh = gh or FakeGitHub()
    gh.add_request(LINK)
    web.serve(LINK, fixture_bytes("school_test_oak.ics"))
    importer.main(["--root", str(repo)], gh=gh, fetch=web, git=FakeGit(), now=NOW)
    return repo / "docs" / "calendars" / f"{SID}.ics"


def entry(repo):
    return read_json(repo, "index.json")["sources"][0]


def test_tc09_unchanged_source_not_rewritten(repo, web):
    path = seed(repo, web)
    before, mtime = path.read_bytes(), path.stat().st_mtime_ns
    # only DTSTAMP differs: still "unchanged"
    web.serve(LINK, fixture_bytes("school_test_oak.ics").replace(b"20261201T000000Z", b"20270115T000000Z"))
    assert refresh.main(["--root", str(repo)], fetch=web, now=LATER) == 0
    assert path.read_bytes() == before and path.stat().st_mtime_ns == mtime
    e = entry(repo)
    assert e["last_checked"] == "2027-01-17T02:00:00Z"
    assert e["last_changed"] == "2027-01-10T02:00:00Z"
    assert e["status"] == "ok"


def test_tc09_changed_source_republished(repo, web):
    path = seed(repo, web)
    old_hash = entry(repo)["content_hash"]
    web.serve(LINK, fixture_bytes("school_test_oak.ics").replace(b"Early dismissal", b"Early dismissal (noon)"))
    refresh.main(["--root", str(repo)], fetch=web, now=LATER)
    assert b"Early dismissal (noon)" in path.read_bytes()
    e = entry(repo)
    assert e["last_changed"] == "2027-01-17T02:00:00Z" and e["content_hash"] != old_hash
    assert e["name"] == "Oak Test Middle School 2027-28 (TEST DATA)"


def test_tc09_broken_source_keeps_last_good_file(repo, web):
    gh = FakeGitHub()
    path = seed(repo, web, gh)
    good = path.read_bytes()
    web.serve(LINK, fixture_bytes("invalid.ics"))
    assert refresh.main(["--root", str(repo)], gh=gh, fetch=web, now=LATER) == 0
    assert path.read_bytes() == good
    assert entry(repo)["status"] == "stale"
    flagged = [n for n, d in gh.issues.items() if d["title"] == "Refresh failures"]
    assert len(flagged) == 1
    assert SID in gh.issues[flagged[0]]["body"] and "refresh-failure" in gh.labels(flagged[0])

    # A second failing run updates the same issue rather than opening another.
    web.serve(LINK, b"", status=404)
    refresh.main(["--root", str(repo)], gh=gh, fetch=web, now=LATER)
    assert [n for n, d in gh.issues.items() if d["title"] == "Refresh failures"] == flagged
    assert "HTTP 404" in gh.issues[flagged[0]]["body"]

    # Source fixed: status ok again and the issue is closed.
    web.serve(LINK, fixture_bytes("school_test_oak.ics"))
    refresh.main(["--root", str(repo)], gh=gh, fetch=web, now=LATER)
    assert entry(repo)["status"] == "ok"
    assert gh.state(flagged[0]) == "closed"


def test_failures_printed_without_token(repo, web, capsys):
    seed(repo, web)
    web.serve(LINK, b"", status=500)
    assert refresh.main(["--root", str(repo)], fetch=web, now=LATER) == 0
    out = capsys.readouterr().out
    assert "No GITHUB_TOKEN" in out and "HTTP 500" in out


def test_manual_sources_are_skipped(repo, web):
    gh = FakeGitHub()
    n = gh.add_request("https://example.org/cal.pdf")
    importer.main(["--root", str(repo)], gh=gh, fetch=web, git=FakeGit(), now=NOW)
    from .conftest import FIXTURES

    importer.main(
        ["--root", str(repo), "--add-file", str(FIXTURES / "school_test_pine.ics"), "--issue", str(n)],
        gh=gh,
        fetch=web,
        git=FakeGit(),
        now=NOW,
    )
    web.calls.clear()
    refresh.main(["--root", str(repo)], gh=gh, fetch=web, now=LATER)
    assert web.calls == []
    assert entry(repo)["status"] == "ok"
    assert not [d for d in gh.issues.values() if d["title"] == "Refresh failures"]


def test_empty_catalog(repo, web):
    assert refresh.main(["--root", str(repo)], fetch=web, now=LATER) == 0
