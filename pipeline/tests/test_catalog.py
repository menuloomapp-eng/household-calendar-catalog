from pipeline.catalog import Catalog

from .conftest import LATER, NOW, read_json


def test_publish_and_save(repo):
    cat = Catalog(repo / "docs")
    cat.publish("abc", name="A", source_url="https://example.org/a.ics", ics=b"X", content_hash="sha256:1", now=NOW)
    cat.set_request("abc", 5, "available", NOW)
    assert cat.save(NOW)
    index = read_json(repo, "index.json")
    entry = index["sources"][0]
    assert entry == {
        "id": "abc",
        "name": "A",
        "type": "other",
        "region": None,
        "source_url": "https://example.org/a.ics",
        "ics_path": "calendars/abc.ics",
        "content_hash": "sha256:1",
        "last_checked": "2027-01-10T02:00:00Z",
        "last_changed": "2027-01-10T02:00:00Z",
        "status": "ok",
    }
    assert index["version"] == 1 and index["generated_at"] == "2027-01-10T02:00:00Z"
    assert read_json(repo, "requests.json")["requests"] == [
        {"source_id": "abc", "issue": 5, "state": "available", "updated_at": "2027-01-10T02:00:00Z"}
    ]
    assert (repo / "docs" / "calendars" / "abc.ics").read_bytes() == b"X"


def test_save_skips_unchanged_files(repo):
    cat = Catalog(repo / "docs")
    cat.set_request("abc", 5, "open", NOW)
    assert cat.save(NOW)
    again = Catalog(repo / "docs")
    again.set_request("abc", 5, "open", LATER)
    assert not again.save(LATER)
    assert read_json(repo, "requests.json")["generated_at"] == "2027-01-10T02:00:00Z"


def test_mark_stale_keeps_entry_and_file(repo):
    cat = Catalog(repo / "docs")
    cat.publish("abc", name="A", source_url="u", ics=b"GOOD", content_hash="sha256:1", now=NOW)
    cat.mark_stale("abc", LATER)
    cat.save(LATER)
    entry = read_json(repo, "index.json")["sources"][0]
    assert entry["status"] == "stale"
    assert entry["last_checked"] == "2027-01-17T02:00:00Z"
    assert entry["last_changed"] == "2027-01-10T02:00:00Z"
    assert (repo / "docs" / "calendars" / "abc.ics").read_bytes() == b"GOOD"
