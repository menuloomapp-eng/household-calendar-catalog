"""GitHub issues: the request queue.

`GitHub` is the small interface the importer and refresh job use. `RestGitHub`
talks to https://api.github.com with the token from the GITHUB_TOKEN environment
variable only. Tests use an in-memory fake with the same methods.

Issue text is written by the public. It is only ever parsed for a link, never
followed as an instruction.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Protocol

import requests

from .config import REPO_DEFAULT

API = "https://api.github.com"
REQUEST_LABEL = "calendar-request"
FAILED_LABEL = "import-failed"
SUBMITTED_ANYWAY_LABEL = "submitted-anyway"
DUPLICATE_LABEL = "duplicate"
REFRESH_LABEL = "refresh-failure"
REFRESH_TITLE = "Refresh failures"
MARKER = "<!-- hearth-pipeline -->"

_URL_RE = re.compile(r"(?:https?|webcal)://[^\s<>()\[\]\"'`]+", re.I)
_WHOLE_URL_RE = re.compile(r"^(?:https?|webcal)://[^\s<>\"`]+$", re.I)


class GitHubError(Exception):
    pass


class MissingToken(GitHubError):
    pass


@dataclass
class Issue:
    number: int
    title: str
    body: str = ""
    labels: list[str] = field(default_factory=list)


class GitHub(Protocol):
    def list_open_issues(self, label: str) -> list[Issue]: ...
    def get_issue(self, number: int) -> Issue: ...
    def list_comments(self, number: int) -> list[str]: ...
    def comment(self, number: int, body: str) -> None: ...
    def close(self, number: int, body: str, reason: str = "completed") -> None: ...
    def add_label(self, number: int, label: str) -> None: ...
    def remove_label(self, number: int, label: str) -> None: ...
    def create_issue(self, title: str, body: str, labels: list[str]) -> int: ...
    def edit_body(self, number: int, body: str) -> None: ...


def parse_source(body: str | None) -> str | None:
    """Return the calendar link from an issue form body ("### Calendar link") or a bare URL."""
    if not body:
        return None
    section = re.search(r"^###\s*Calendar link\s*$(.*?)(?=^###\s|\Z)", body, re.M | re.S | re.I)
    text = section.group(1) if section else body
    if section:
        # The form field holds exactly what the app sent. Take it whole when
        # it is one link, so the source id matches the app's even for links
        # with brackets, quotes or a trailing dot (the app computes its id
        # from this same text).
        first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
        if _WHOLE_URL_RE.match(first):
            return first
    match = _URL_RE.search(text)
    if not match:
        return None
    return match.group(0).rstrip(".,;:!?*_")


def parse_note(body: str | None) -> str | None:
    """Return the optional "### Note from the app" field, or None when it is empty.

    The app fills this in (for example after the user pressed "Submit anyway").
    It is public text: only ever compared, never followed.
    """
    if not body:
        return None
    section = re.search(r"^###\s*Note from the app\s*$(.*?)(?=^###\s|\Z)", body, re.M | re.S | re.I)
    if not section:
        return None
    text = section.group(1).strip()
    if not text or text == "_No response_":
        return None
    return text


def is_submitted_anyway(body: str | None) -> bool:
    """True when the app's note says the user submitted a link the app found no calendar at."""
    note = parse_note(body)
    return bool(note) and "submitted anyway" in note.lower()


def with_marker(text: str) -> str:
    return f"{text}\n\n{MARKER}"


class RestGitHub:
    """GitHub REST client for one repository."""

    def __init__(self, repo: str, token: str | None, session: requests.Session | None = None):
        self.repo = repo
        self._session = session or requests.Session()
        self._session.headers.update(
            {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "Hearth-Catalog/1.0",
            }
        )
        if token:
            self._session.headers["Authorization"] = f"Bearer {token}"
        self.has_token = bool(token)

    def __repr__(self) -> str:  # never show the token
        return f"RestGitHub(repo={self.repo!r}, token={'set' if self.has_token else 'none'})"

    @classmethod
    def from_env(cls, require_token: bool = True) -> RestGitHub:
        """Token comes only from the GITHUB_TOKEN environment variable."""
        token = os.environ.get("GITHUB_TOKEN", "").strip() or None
        if require_token and not token:
            raise MissingToken("GITHUB_TOKEN is not set. See pipeline/README.md.")
        repo = os.environ.get("HEARTH_CATALOG_REPO") or os.environ.get("GITHUB_REPOSITORY") or REPO_DEFAULT
        return cls(repo, token)

    def _call(self, method: str, path: str, **kwargs):
        resp = self._session.request(method, f"{API}/repos/{self.repo}{path}", timeout=30, **kwargs)
        if resp.status_code >= 400:
            try:
                message = resp.json().get("message", "")
            except ValueError:
                message = ""
            raise GitHubError(f"GitHub {method} {path} failed: HTTP {resp.status_code} {message}".strip())
        return resp.json() if resp.content else None

    @staticmethod
    def _issue(data: dict) -> Issue:
        return Issue(
            number=data["number"],
            title=data.get("title") or "",
            body=data.get("body") or "",
            labels=[lb["name"] for lb in data.get("labels", [])],
        )

    def list_open_issues(self, label: str) -> list[Issue]:
        issues, page = [], 1
        while True:
            batch = self._call(
                "GET", "/issues", params={"state": "open", "labels": label, "per_page": 100, "page": page}
            )
            issues += [self._issue(d) for d in batch if "pull_request" not in d]
            if len(batch) < 100:
                return issues
            page += 1

    def get_issue(self, number: int) -> Issue:
        return self._issue(self._call("GET", f"/issues/{number}"))

    def list_comments(self, number: int) -> list[str]:
        comments, page = [], 1
        while True:
            batch = self._call("GET", f"/issues/{number}/comments", params={"per_page": 100, "page": page})
            comments += [c.get("body") or "" for c in batch]
            if len(batch) < 100:
                return comments
            page += 1

    def comment(self, number: int, body: str) -> None:
        self._call("POST", f"/issues/{number}/comments", json={"body": body})

    def close(self, number: int, body: str, reason: str = "completed") -> None:
        self.comment(number, body)
        self._call("PATCH", f"/issues/{number}", json={"state": "closed", "state_reason": reason})

    def add_label(self, number: int, label: str) -> None:
        self._call("POST", f"/issues/{number}/labels", json={"labels": [label]})

    def remove_label(self, number: int, label: str) -> None:
        try:
            self._call("DELETE", f"/issues/{number}/labels/{requests.utils.quote(label, safe='')}")
        except GitHubError:
            pass  # label was not there

    def create_issue(self, title: str, body: str, labels: list[str]) -> int:
        return self._call("POST", "/issues", json={"title": title, "body": body, "labels": labels})["number"]

    def edit_body(self, number: int, body: str) -> None:
        self._call("PATCH", f"/issues/{number}", json={"body": body})
