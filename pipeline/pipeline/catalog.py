"""Read and write the catalog files under docs/ (plan appendices A and B).

Never deletes a published calendar file or a catalog entry (NFR-08).
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

TYPES = ("school", "auspicious", "other")
REQUEST_STATES = ("open", "available", "failed")


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def utcnow() -> datetime:
    return datetime.now(UTC)


def _read_json(path: Path, list_key: str) -> dict:
    if not path.exists():
        return {"version": 1, "generated_at": None, list_key: []}
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("version", 1)
    data.setdefault(list_key, [])
    return data


def _write_text(path: Path, text: str | bytes) -> None:
    """Write via a temporary file so a crash never leaves a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    if isinstance(text, bytes):
        tmp.write_bytes(text)
    else:
        tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _body(data: dict) -> str:
    """The JSON without generated_at, to tell whether anything really changed."""
    return json.dumps({k: v for k, v in data.items() if k != "generated_at"}, sort_keys=True)


class Catalog:
    """docs/index.json, docs/requests.json and docs/calendars/*.ics."""

    def __init__(self, docs_dir: Path | str):
        self.docs = Path(docs_dir)
        self.index = _read_json(self.docs / "index.json", "sources")
        self.requests = _read_json(self.docs / "requests.json", "requests")
        self._saved = {"index.json": _body(self.index), "requests.json": _body(self.requests)}
        if not (self.docs / "index.json").exists():
            self._saved["index.json"] = None
        if not (self.docs / "requests.json").exists():
            self._saved["requests.json"] = None

    # --- index.json ---
    def get(self, source_id: str) -> dict | None:
        return next((s for s in self.index["sources"] if s["id"] == source_id), None)

    def sources(self) -> list[dict]:
        return list(self.index["sources"])

    @staticmethod
    def ics_path(source_id: str) -> str:
        return f"calendars/{source_id}.ics"

    def publish(
        self,
        source_id: str,
        *,
        name: str,
        source_url: str,
        ics: bytes,
        content_hash: str,
        now: datetime,
        type_: str = "other",
        region: str | None = None,
        manual: bool = False,
    ) -> dict:
        """Write the calendar file and add or update its entry."""
        if type_ not in TYPES:
            raise ValueError(f"type must be one of {TYPES}")
        _write_text(self.docs / self.ics_path(source_id), ics)
        entry = self.get(source_id)
        if entry is None:
            entry = {"id": source_id}
            self.index["sources"].append(entry)
            self.index["sources"].sort(key=lambda s: s["id"])
        entry.update(
            name=name,
            type=type_,
            region=region,
            source_url=source_url,
            ics_path=self.ics_path(source_id),
            content_hash=content_hash,
            last_checked=iso(now),
            last_changed=iso(now),
            status="ok",
        )
        if manual:
            entry["manual"] = True
        return entry

    def update_file(self, source_id: str, ics: bytes, content_hash: str, now: datetime) -> None:
        """Refresh found a change: replace the file, keep name, type and region."""
        _write_text(self.docs / self.ics_path(source_id), ics)
        entry = self.get(source_id)
        entry.update(content_hash=content_hash, last_checked=iso(now), last_changed=iso(now), status="ok")

    def mark_checked(self, source_id: str, now: datetime) -> None:
        entry = self.get(source_id)
        entry["last_checked"] = iso(now)
        entry["status"] = "ok"

    def mark_stale(self, source_id: str, now: datetime) -> None:
        """A refresh failed: keep the file and entry, flag them stale."""
        entry = self.get(source_id)
        entry["last_checked"] = iso(now)
        entry["status"] = "stale"

    def calendar_file(self, source_id: str) -> Path:
        return self.docs / self.ics_path(source_id)

    # --- requests.json ---
    def set_request(self, source_id: str | None, issue: int, state: str, now: datetime) -> None:
        if state not in REQUEST_STATES:
            raise ValueError(f"state must be one of {REQUEST_STATES}")
        row = next((r for r in self.requests["requests"] if r["issue"] == issue), None)
        if row is None:
            row = {"source_id": source_id, "issue": issue}
            self.requests["requests"].append(row)
            self.requests["requests"].sort(key=lambda r: r["issue"])
        if row.get("source_id") == source_id and row.get("state") == state:
            return  # unchanged: keep updated_at so reruns do not churn the file
        row.update(source_id=source_id, state=state, updated_at=iso(now))

    def get_request(self, issue: int) -> dict | None:
        return next((r for r in self.requests["requests"] if r["issue"] == issue), None)

    # --- save ---
    def save(self, now: datetime) -> bool:
        """Write index.json and requests.json if their content changed. Returns True if written."""
        changed = False
        for filename, data in (("index.json", self.index), ("requests.json", self.requests)):
            body = _body(data)
            if body == self._saved[filename]:
                continue
            data["generated_at"] = iso(now)
            _write_text(self.docs / filename, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            self._saved[filename] = body
            changed = True
        return changed
