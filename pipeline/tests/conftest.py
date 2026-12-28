from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from pipeline import fetch as fetch_module
from pipeline.fetch import FetchError, FetchResult

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2027, 1, 10, 2, 0, 0, tzinfo=UTC)
LATER = datetime(2027, 1, 17, 2, 0, 0, tzinfo=UTC)


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    """No real DNS in tests: every host resolves to a public address."""
    monkeypatch.setattr(fetch_module, "_resolve", lambda host: ["93.184.215.14"])


@pytest.fixture(autouse=True)
def no_token(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("HEARTH_PAGES_BASE", raising=False)


@pytest.fixture
def repo(tmp_path) -> Path:
    """A fresh catalog repo root with the starting docs/ files."""
    docs = tmp_path / "docs"
    (docs / "calendars").mkdir(parents=True)
    # Start from empty catalog files, not the live ones: the real docs/index.json
    # gains entries as calendars are published.
    empty = {"version": 1, "generated_at": "2026-12-27T00:00:00Z"}
    (docs / "index.json").write_text(json.dumps({**empty, "sources": []}, indent=2) + "\n", encoding="utf-8")
    (docs / "requests.json").write_text(json.dumps({**empty, "requests": []}, indent=2) + "\n", encoding="utf-8")
    return tmp_path


class FakeWeb:
    """A fetch function backed by a dict: url -> (status, content_type, body)."""

    def __init__(self):
        self.pages: dict[str, tuple[int, str, bytes]] = {}
        self.calls: list[str] = []

    def serve(self, url: str, body: bytes, content_type: str = "text/calendar", status: int = 200):
        self.pages[url] = (status, content_type, body)

    def __call__(self, url: str) -> FetchResult:
        self.calls.append(url)
        if url not in self.pages:
            raise FetchError("Could not reach the link (ConnectionError).")
        status, ctype, body = self.pages[url]
        if status != 200:
            raise FetchError(f"The link returned HTTP {status}.")
        return FetchResult(url=url, status=status, content_type=ctype, body=body)


@pytest.fixture
def web() -> FakeWeb:
    return FakeWeb()


def read_json(repo: Path, name: str) -> dict:
    return json.loads((repo / "docs" / name).read_text(encoding="utf-8"))
