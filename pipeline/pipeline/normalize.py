"""Source address normalization and source IDs (plan appendix C).

The same rule and the same test vectors live in the Dart app. See
tests/fixtures/normalize_vectors.json for the exact spec.
"""

from __future__ import annotations

import hashlib
from urllib.parse import parse_qsl, quote

_SCHEMES = {"https", "http", "webcal"}
_DROP_KEYS = {"fbclid", "gclid"}


def normalize_source_url(url: str) -> str:
    """Return the normalized form of a calendar link. Raises ValueError if it is not a web link."""
    if not isinstance(url, str):
        raise ValueError("The link must be text.")
    text = url.strip()
    scheme, sep, rest = text.partition("://")
    if not sep or scheme.lower() not in _SCHEMES:
        raise ValueError("The link must start with https://, http:// or webcal://.")

    # Fragment first, then query, then the path.
    rest = rest.split("#", 1)[0]
    rest, _, query = rest.partition("?")
    slash = rest.find("/")
    netloc, path = (rest, "") if slash == -1 else (rest[:slash], rest[slash:])

    host, port = _split_host_port(netloc)
    if not host:
        raise ValueError("The link has no web address.")

    path = path.rstrip("/")
    pairs = [
        (k, v)
        for k, v in parse_qsl(query, keep_blank_values=True)
        if not (k.lower().startswith("utm_") or k.lower() in _DROP_KEYS)
    ]
    pairs.sort()
    query_out = "&".join(f"{quote(k, safe='')}={quote(v, safe='')}" for k, v in pairs)

    authority = host if not port or port == "443" else f"{host}:{port}"
    return "https://" + authority + path + ("?" + query_out if query_out else "")


def _split_host_port(netloc: str) -> tuple[str, str]:
    netloc = netloc.rsplit("@", 1)[-1]  # drop any user:password@
    if netloc.startswith("["):  # IPv6 literal
        end = netloc.find("]")
        host, after = netloc[: end + 1], netloc[end + 1 :]
        port = after[1:] if after.startswith(":") else ""
    else:
        host, _, port = netloc.partition(":")
    host = host.lower()
    if host.startswith("www."):
        host = host[4:]
    if port and not port.isdigit():
        raise ValueError("The link has an invalid port.")
    return host, port


def source_id(url: str) -> str:
    """First 12 hex characters of SHA-256 of the normalized address."""
    normalized = normalize_source_url(url)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]
