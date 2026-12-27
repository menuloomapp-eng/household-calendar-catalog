"""Pick the right adapter for a source link and return its parsed calendar.

Order (plan Phase 1): public Google Calendar link, direct .ics file, simple HTML
page with a table or list of dates. PDFs and anything else fail with a reason
(FR-REQ-02 AC4) so the owner can add the file by hand.
"""

from __future__ import annotations

from collections.abc import Callable
from urllib.parse import urlsplit

from ..fetch import FetchResult, fetch_url
from . import google, html_table, ics
from .base import AdapterError, Loaded

Fetcher = Callable[[str], FetchResult]

__all__ = ["AdapterError", "Loaded", "load_source"]

PDF_REASON = "PDF calendars cannot be imported automatically. The owner can add this calendar by hand."


def load_source(url: str, fetch: Fetcher = fetch_url) -> Loaded:
    """Load a normalized source link. Raises AdapterError or FetchError with a clear reason."""
    if google.is_google_calendar_link(url):
        return google.load(url, fetch)
    if urlsplit(url).path.lower().endswith(".pdf"):
        raise AdapterError(PDF_REASON)

    result = fetch(url)
    if ics.looks_like_ics(result):
        return ics.from_bytes(result.body)
    if result.content_type == "application/pdf" or result.body.lstrip()[:5] == b"%PDF-":
        raise AdapterError(PDF_REASON)
    if html_table.looks_like_html(result):
        return html_table.from_html(result.body)
    kind = result.content_type or "unknown"
    raise AdapterError(f"The link is not a calendar file or a page with a list of dates (content type: {kind}).")
