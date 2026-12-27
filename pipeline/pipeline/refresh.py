"""Refresh every catalog source (FR-REQ-04, NFR-08).

Run from the catalog repo root:  python -m pipeline.refresh

- Changed source: rebuild, replace the file, move last_changed.
- Unchanged source: file untouched; only last_checked moves.
- Failed source: last good file kept, status "stale", and one open issue titled
  "Refresh failures" (label refresh-failure) lists every failure. Without a
  GITHUB_TOKEN (a local run) failures are only printed.
Sources added by hand (manual) are skipped. Exit code is 0 even with failures,
so the scheduled job still commits good updates; it is non-zero only on a crash.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

from .adapters import AdapterError, load_source
from .build import build_calendar
from .catalog import Catalog, iso, utcnow
from .fetch import FetchError, fetch_url
from .issues import REFRESH_LABEL, REFRESH_TITLE, RestGitHub, with_marker


def refresh_all(
    catalog: Catalog, fetch=fetch_url, now: datetime | None = None
) -> tuple[list[str], list[tuple[dict, str]]]:
    """Returns (changed source ids, [(entry, reason)] failures)."""
    now = now or utcnow()
    changed, failures = [], []
    for entry in catalog.sources():
        sid = entry["id"]
        if entry.get("manual"):
            print(f"{sid}: added by hand, skipped")
            continue
        try:
            loaded = load_source(entry["source_url"], fetch)
            built = build_calendar(loaded.calendar, sid, entry["name"], now)
        except (AdapterError, FetchError) as exc:
            catalog.mark_stale(sid, now)
            failures.append((entry, str(exc)))
            print(f"{sid}: FAILED, kept the last good file: {exc}")
            continue
        if built.content_hash == entry.get("content_hash") and catalog.calendar_file(sid).exists():
            catalog.mark_checked(sid, now)
            print(f"{sid}: unchanged")
        else:
            catalog.update_file(sid, built.ics, built.content_hash, now)
            changed.append(sid)
            print(f"{sid}: updated ({built.event_count} events)")
    return changed, failures


def failure_report(failures: list[tuple[dict, str]], now: datetime) -> str:
    lines = [f"The refresh on {iso(now)} could not load these sources. Their last good files are still published.", ""]
    for entry, reason in failures:
        lines.append(f"- `{entry['id']}` {entry['name']} ({entry['source_url']}): {reason}")
    return "\n".join(lines)


def report_failures(gh, failures: list[tuple[dict, str]], now: datetime) -> None:
    """Open or update the single "Refresh failures" issue; close it when all is well."""
    existing = [i for i in gh.list_open_issues(REFRESH_LABEL) if i.title == REFRESH_TITLE]
    if failures:
        body = with_marker(failure_report(failures, now))
        if existing:
            gh.edit_body(existing[0].number, body)
            gh.comment(existing[0].number, with_marker(f"Updated on {iso(now)}: {len(failures)} source(s) failing."))
        else:
            gh.create_issue(REFRESH_TITLE, body, [REFRESH_LABEL])
    else:
        for issue in existing:
            gh.close(issue.number, with_marker(f"All sources refreshed fine on {iso(now)}."))


def main(argv=None, *, gh=None, fetch=fetch_url, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.refresh", description="Refresh Hearth catalog sources.")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="catalog repo root (default: current folder)")
    args = parser.parse_args(argv)
    now = now or utcnow()

    catalog = Catalog(args.root / "docs")
    changed, failures = refresh_all(catalog, fetch, now)
    catalog.save(now)
    print(f"Refresh done: {len(changed)} updated, {len(failures)} failed, {len(catalog.sources())} in catalog.")

    if gh is None and os.environ.get("GITHUB_TOKEN"):
        gh = RestGitHub.from_env()
    if gh is None:
        if failures:
            print("\nNo GITHUB_TOKEN set, so no issue was opened. Failures:")
            print(failure_report(failures, now))
        return 0
    report_failures(gh, failures, now)
    return 0


if __name__ == "__main__":
    sys.exit(main())
