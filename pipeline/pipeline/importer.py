"""Import calendar requests from GitHub issues (FR-REQ-02, FR-SRC-05).

Run from the catalog repo root:  python -m pipeline.importer [--dry-run] [--issue N]
Manual path for a hand-made file: python -m pipeline.importer --add-file PATH --issue N
Manual path for a spreadsheet:    python -m pipeline.importer --add-csv PATH --issue N

For each open issue labeled calendar-request:
  - already in the catalog: comment with the published link, close as duplicate;
  - same source as an older open issue: close the newer one pointing to the older;
  - otherwise build the .ics, publish it under docs/, commit and push, then close
    the issue with the link;
  - on failure: comment the reason, add label import-failed, keep the issue open.
    When the app's note says the user pressed "Submit anyway", also add label
    submitted-anyway and say how to add the calendar by hand from a spreadsheet.
Running it again is safe: published requests are closed, nothing is rebuilt twice.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import csv_import
from .adapters import AdapterError, Loaded, load_source
from .adapters import ics as ics_adapter
from .build import build_calendar
from .catalog import TYPES, Catalog, utcnow
from .config import PAGES_BASE_DEFAULT
from .fetch import FetchError, fetch_url
from .gitops import GitError, commit_and_push, make_runner
from .issues import (
    DUPLICATE_LABEL,
    FAILED_LABEL,
    MARKER,
    REQUEST_LABEL,
    SUBMITTED_ANYWAY_LABEL,
    Issue,
    RestGitHub,
    is_submitted_anyway,
    parse_source,
    with_marker,
)
from .normalize import normalize_source_url, source_id


@dataclass
class Action:
    """A GitHub write, done after the catalog is published."""

    issue: Issue
    body: str
    close: bool = False
    reason: str = "completed"
    add_labels: list[str] = field(default_factory=list)
    remove_labels: list[str] = field(default_factory=list)


def pages_link(ics_path: str) -> str:
    base = os.environ.get("HEARTH_PAGES_BASE") or PAGES_BASE_DEFAULT
    return base.rstrip("/") + "/" + ics_path


def default_name(url: str) -> str:
    parts = urlsplit(url)
    return (parts.hostname or "") + (parts.path or "")


def fetch_link(link: str) -> str:
    """The address to download: the link as submitted, as https, without a fragment.

    The normalized form is only for telling sources apart (FR-SRC-05 AC2). It drops
    "www.", trailing slashes and tracking parameters, and some sites only answer
    on the address exactly as given (a host with no record without "www.").
    fetch_url falls back to http:// if https cannot connect.
    """
    scheme, _, rest = link.strip().partition("://")
    if scheme.lower() not in ("https", "http", "webcal"):
        raise ValueError("The link must start with https://, http:// or webcal://.")
    return "https://" + rest.split("#", 1)[0]


def _parse(issue: Issue) -> tuple[str, str] | str:
    """(address to download, source id) or a failure reason."""
    link = parse_source(issue.body)
    if not link:
        return "No calendar link was found in the request."
    try:
        normalized = normalize_source_url(link)
        url = fetch_link(link)
    except ValueError as exc:
        return f"The link is not valid: {exc}"
    return url, source_id(normalized)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m pipeline.importer", description="Import Hearth calendar requests.")
    p.add_argument("--dry-run", action="store_true", help="show what would happen; change nothing")
    p.add_argument("--issue", type=int, help="only handle this issue number")
    manual = p.add_mutually_exclusive_group()
    manual.add_argument("--add-file", type=Path, help="publish this hand-made .ics for --issue")
    manual.add_argument("--add-csv", type=Path, help="publish this spreadsheet (date,end_date,title) for --issue")
    p.add_argument("--name", help="calendar name (with --issue)")
    p.add_argument("--type", choices=TYPES, help="calendar type (with --issue)")
    p.add_argument("--region", help="region code, for auspicious days (with --issue)")
    p.add_argument("--no-git", action="store_true", help="do not pull, commit or push")
    p.add_argument("--root", type=Path, default=Path.cwd(), help="catalog repo root (default: current folder)")
    return p


def main(argv=None, *, gh=None, fetch=fetch_url, git=None, now: datetime | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if (args.add_file or args.add_csv or args.name or args.type or args.region) and args.issue is None:
        parser.error("--add-file, --add-csv, --name, --type and --region need --issue N")
    manual_path = args.add_file or args.add_csv
    now = now or utcnow()
    root = args.root.resolve()
    use_git = not (args.dry_run or args.no_git)
    git = git or make_runner(root)

    try:
        gh = gh or RestGitHub.from_env(require_token=not args.dry_run)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if use_git:
        try:
            git(["pull", "--rebase", "--autostash"])
        except GitError as exc:
            print(f"Error: could not update the repo first. {exc}", file=sys.stderr)
            return 1

    catalog = Catalog(root / "docs")
    open_issues = sorted(gh.list_open_issues(REQUEST_LABEL), key=lambda i: i.number)
    parsed = {i.number: _parse(i) for i in open_issues}
    oldest_open: dict[str, int] = {}
    for i in open_issues:
        if isinstance(parsed[i.number], tuple):
            oldest_open.setdefault(parsed[i.number][1], i.number)

    targets = open_issues
    if args.issue is not None:
        targets = [i for i in open_issues if i.number == args.issue]
        if not targets:
            issue = gh.get_issue(args.issue)
            parsed[issue.number] = _parse(issue)
            targets = [issue]

    actions: list[Action] = []
    published: list[str] = []
    planned: set[str] = set()

    for issue in targets:
        info = parsed[issue.number]
        if isinstance(info, str):
            actions.append(_failure(issue, info))
            continue
        url, sid = info
        entry = catalog.get(sid)

        if manual_path:
            try:
                if args.add_csv:
                    loaded = csv_import.load(args.add_csv)
                else:
                    loaded = ics_adapter.from_bytes(args.add_file.read_bytes())
            except (OSError, AdapterError) as exc:
                print(f"#{issue.number}: cannot use {manual_path}: {exc}", file=sys.stderr)
                return 1
            name = args.name or (entry or {}).get("name") or loaded.name or default_name(url)
            if args.dry_run:
                count = sum(1 for _ in loaded.calendar.walk("VEVENT"))
                print(
                    f"#{issue.number}: would publish {manual_path} ({count} events)"
                    f" as calendars/{sid}.ics named {name!r}"
                )
                continue
            if not _publish(catalog, issue, url, sid, loaded, name, args, now, actions, published, manual=True):
                return 1
        elif entry or sid in planned:
            link = pages_link(Catalog.ics_path(sid))
            print(f"#{issue.number}: already in the catalog ({sid})")
            if not args.dry_run:
                catalog.set_request(sid, issue.number, "available", now)
            actions.append(
                Action(
                    issue,
                    f"This calendar is already in the Hearth catalog: {link}\n\n"
                    "Closing this request as a duplicate. The app uses the existing calendar.",
                    close=True,
                    add_labels=[DUPLICATE_LABEL],
                    remove_labels=[FAILED_LABEL],
                )
            )
        elif oldest_open.get(sid, issue.number) < issue.number:
            older = oldest_open[sid]
            print(f"#{issue.number}: duplicate of open request #{older}")
            if not args.dry_run:
                older_row = catalog.get_request(older)
                catalog.set_request(sid, issue.number, (older_row or {}).get("state", "open"), now)
            actions.append(
                Action(
                    issue,
                    f"The same calendar was already requested in #{older}. Closing this one as a duplicate.",
                    close=True,
                    reason="not_planned",
                    add_labels=[DUPLICATE_LABEL],
                )
            )
        else:
            try:
                loaded = load_source(url, fetch)
                name = args.name or loaded.name or default_name(url)
                if args.dry_run:
                    built = build_calendar(loaded.calendar, sid, name, now)
                    print(
                        f"#{issue.number}: would publish calendars/{sid}.ics ({built.event_count} events) as {name!r}"
                    )
                    planned.add(sid)
                    continue
            except (AdapterError, FetchError) as exc:
                actions.append(_failure(issue, str(exc)))
                if not args.dry_run:
                    catalog.set_request(sid, issue.number, "failed", now)
                continue
            if not _publish(catalog, issue, url, sid, loaded, name, args, now, actions, published):
                catalog.set_request(sid, issue.number, "failed", now)

    if args.dry_run:
        for a in actions:
            print(f"#{a.issue.number}: would {'close' if a.close else 'comment'}: {a.body.splitlines()[0]}")
        return 0

    changed = catalog.save(now) or bool(published)
    pushed_ok = True
    if changed and use_git:
        message = "Import calendars: " + ", ".join(published) if published else "Update request status"
        try:
            commit_and_push(git, ["docs"], message)
        except GitError as exc:
            pushed_ok = False
            print(f"Error: {exc}\nNothing was closed. Fix the problem and run the importer again.", file=sys.stderr)

    for a in actions:
        if a.close and not pushed_ok:
            continue
        _apply(gh, a)
    return 0 if pushed_ok else 1


def _publish(catalog, issue, url, sid, loaded: Loaded, name, args, now, actions, published, manual=False) -> bool:
    try:
        built = build_calendar(loaded.calendar, sid, name, now)
    except AdapterError as exc:
        actions.append(_failure(issue, str(exc)))
        return False
    entry = catalog.get(sid) or {}
    catalog.publish(
        sid,
        name=name,
        source_url=url,
        ics=built.ics,
        content_hash=built.content_hash,
        now=now,
        type_=args.type or entry.get("type", "other"),
        region=args.region if args.region is not None else entry.get("region"),
        manual=manual or bool(entry.get("manual")),
    )
    catalog.set_request(sid, issue.number, "available", now)
    published.append(sid)
    link = pages_link(Catalog.ics_path(sid))
    print(f"#{issue.number}: published calendars/{sid}.ics ({built.event_count} events) as {name!r}")
    actions.append(
        Action(
            issue,
            f"Thanks! This calendar is now in the Hearth catalog: {link}\n\n"
            "The app picks it up the next time it syncs.",
            close=True,
            remove_labels=[FAILED_LABEL],
        )
    )
    return True


def _failure(issue: Issue, reason: str) -> Action:
    print(f"#{issue.number}: failed: {reason}")
    body = (
        "Hearth could not import this calendar automatically.\n\n"
        f"Reason: {reason}\n\nThis request stays open. The owner can add the calendar by hand."
    )
    labels = [FAILED_LABEL]
    if is_submitted_anyway(issue.body):
        labels.append(SUBMITTED_ANYWAY_LABEL)
        body += (
            "\n\nThe app user submitted this link anyway. To add it by hand: put the dates in a spreadsheet "
            "(see pipeline/README.md), then run "
            f"`py -m pipeline.importer --add-csv C:\\path\\to\\dates.csv --issue {issue.number}`."
        )
    return Action(issue, body, add_labels=labels)


def _apply(gh, a: Action) -> None:
    body = with_marker(a.body)
    for label in a.add_labels:
        if label not in a.issue.labels:
            gh.add_label(a.issue.number, label)
    for label in a.remove_labels:
        if label in a.issue.labels:
            gh.remove_label(a.issue.number, label)
    if a.close:
        gh.close(a.issue.number, body, a.reason)
        return
    ours = [c for c in gh.list_comments(a.issue.number) if MARKER in c]
    if not ours or ours[-1].strip() != body.strip():
        gh.comment(a.issue.number, body)


if __name__ == "__main__":
    sys.exit(main())
