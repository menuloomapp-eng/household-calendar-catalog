"""Download a source over the web, refusing private network addresses.

Request issues are public, so anyone can submit a link. The importer runs on the
owner's computer, so links that point at her home network (router, printer,
localhost) are refused before any request is made, including after redirects.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import requests

USER_AGENT = "Hearth-Catalog/1.0"
TIMEOUT_SECONDS = 30
MAX_BYTES = 20 * 1024 * 1024
MAX_REDIRECTS = 5


class FetchError(Exception):
    """The source could not be downloaded. The message is safe to post on the issue."""


@dataclass
class FetchResult:
    url: str
    status: int
    content_type: str
    body: bytes


def _resolve(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None)
    return [info[4][0] for info in infos]


def _check_public_host(url: str) -> None:
    host = urlsplit(url).hostname
    if not host:
        raise FetchError("The link has no web address.")
    try:
        addresses = _resolve(host)
    except OSError:
        raise FetchError(f"Could not find the website {host}.") from None
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
        if not ip.is_global:
            raise FetchError("The link points to a private or local network address, which is not allowed.")


def _get(url: str, session: requests.Session) -> FetchResult:
    for _ in range(MAX_REDIRECTS + 1):
        if urlsplit(url).scheme not in ("http", "https"):
            raise FetchError("The link redirected to an address that is not a web page.")
        _check_public_host(url)
        try:
            resp = session.get(
                url,
                headers={"User-Agent": USER_AGENT},
                timeout=TIMEOUT_SECONDS,
                allow_redirects=False,
                stream=True,
            )
        except requests.exceptions.RequestException as exc:
            raise _ConnectFailed(type(exc).__name__) from None
        if resp.is_redirect and resp.headers.get("Location"):
            url = urljoin(url, resp.headers["Location"])
            resp.close()
            continue
        body = _read_limited(resp)
        return FetchResult(
            url=url,
            status=resp.status_code,
            content_type=resp.headers.get("Content-Type", "").split(";")[0].strip().lower(),
            body=body,
        )
    raise FetchError("The link redirected too many times.")


class _ConnectFailed(FetchError):
    pass


def _read_limited(resp: requests.Response) -> bytes:
    chunks, total = [], 0
    for chunk in resp.iter_content(64 * 1024):
        total += len(chunk)
        if total > MAX_BYTES:
            resp.close()
            raise FetchError("The file is too large (over 20 MB).")
        chunks.append(chunk)
    return b"".join(chunks)


def fetch_url(url: str, session: requests.Session | None = None) -> FetchResult:
    """Fetch a normalized (https) link. Falls back to http:// if https cannot connect."""
    session = session or requests.Session()
    try:
        result = _get(url, session)
    except _ConnectFailed as exc:
        if not url.startswith("https://"):
            raise FetchError(f"Could not reach the link ({exc}).") from None
        try:
            result = _get("http://" + url[len("https://") :], session)
        except _ConnectFailed as exc2:
            raise FetchError(f"Could not reach the link ({exc2}).") from None
    if result.status != 200:
        raise FetchError(f"The link returned HTTP {result.status}.")
    return result
