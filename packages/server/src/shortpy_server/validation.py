"""Checks on slugs and destination URLs."""

import re
from urllib.parse import urlsplit

SLUG_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"
RESERVED_SLUGS = {"api", "p", "healthz"}
MAX_URL_LENGTH = 2048


def check_slug(slug: str) -> str:
    if not re.fullmatch(SLUG_PATTERN, slug):
        raise ValueError("slug must be 1-64 letters, digits, '-' or '_'")
    if slug.lower() in RESERVED_SLUGS:
        raise ValueError(f"slug '{slug}' is reserved")
    return slug


def _origin(url: str) -> tuple[str | None, int]:
    parts = urlsplit(url)
    return parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)


def check_url(url: str, base_url: str) -> str:
    if len(url) > MAX_URL_LENGTH:
        raise ValueError(f"url must be at most {MAX_URL_LENGTH} characters")
    if re.search(r"[\s\x00-\x1f\x7f\\]", url):
        raise ValueError("url must not contain spaces, control characters or backslashes")
    try:
        parts = urlsplit(url)
        origin = _origin(url)
    except ValueError as exc:
        raise ValueError("url is not valid") from exc
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("url must be a full http:// or https:// address")
    if "@" in parts.netloc:
        # https://bank.com@evil.example is a common phishing trick.
        raise ValueError("url must not contain a username or password")
    if origin[0] == _origin(base_url)[0] and origin[1] == _origin(base_url)[1]:
        raise ValueError("url must not point back at this server")
    return url
