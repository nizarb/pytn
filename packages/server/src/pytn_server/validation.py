"""Checks on slugs and destination URLs."""

import ipaddress
import re
import socket
from urllib.parse import urlsplit

import idna

SLUG_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"
RESERVED_SLUGS = {"api", "app", "p", "healthz", "privacy", "terms", "brands"}
MAX_URL_LENGTH = 2048


def check_slug(slug: str) -> str:
    if not re.fullmatch(SLUG_PATTERN, slug):
        raise ValueError("slug must be 1-64 letters, digits, '-' or '_'")
    if slug.lower() in RESERVED_SLUGS:
        raise ValueError(f"slug '{slug}' is reserved")
    return slug


def normalize_host(host: str) -> str:
    """Reduce a host to the form browsers use, so lookalike spellings compare equal."""
    if "%" in host:
        raise ValueError("url host must not contain percent-encoding")
    if not host.isascii():
        try:
            host = idna.encode(host, uts46=True).decode()
        except idna.IDNAError as exc:
            raise ValueError("url host is not valid") from exc
    host = host.lower().removesuffix(".")
    if ":" in host:
        return ipaddress.ip_address(host).compressed
    if re.fullmatch(r"\d+|0x[0-9a-f]*", host.rpartition(".")[2]):
        # Browsers read 2130706433 and 0x7f.1 as 127.0.0.1.
        try:
            return socket.inet_ntoa(socket.inet_aton(host))
        except OSError as exc:
            raise ValueError("url host is not valid") from exc
    if not host or ".." in host or host.startswith("."):
        raise ValueError("url host is not valid")
    return host


def host_of(url: str) -> str:
    return normalize_host(urlsplit(url).hostname or "")


def _origin(url: str) -> tuple[str, int]:
    parts = urlsplit(url)
    return host_of(url), parts.port or (443 if parts.scheme == "https" else 80)


def parse_domain(text: str) -> str:
    """Read a domain or IP address for the blocklist."""
    if not re.fullmatch(r"[^\s/@?#%\\]+", text):
        raise ValueError(f"not a domain: {text}")
    domain = normalize_host(text)
    if "." not in domain and ":" not in domain:
        raise ValueError(f"not a full domain: {text}")
    return domain


def parse_domain_list(text: str) -> set[str]:
    """Read one domain per line, in plain or hosts-file format. Skips anything else."""
    domains = set()
    for line in text.splitlines():
        words = line.partition("#")[0].split()
        if len(words) == 2 and words[0] in ("0.0.0.0", "127.0.0.1", "::", "::1"):
            words = words[1:]
        if len(words) == 1:
            try:
                domains.add(parse_domain(words[0]))
            except ValueError:
                continue
    return domains - {"0.0.0.0", "127.0.0.1", "localhost.localdomain"}


def check_url(url: str, base_url: str) -> str:
    if len(url) > MAX_URL_LENGTH:
        raise ValueError(f"url must be at most {MAX_URL_LENGTH} characters")
    if re.search(r"[\s\x00-\x1f\x7f\\]", url):
        raise ValueError("url must not contain spaces, control characters or backslashes")
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise ValueError("url is not valid") from exc
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("url must be a full http:// or https:// address")
    if "@" in parts.netloc:
        # https://bank.com@evil.example is a common phishing trick.
        raise ValueError("url must not contain a username or password")
    try:
        origin = _origin(url)
    except ValueError as exc:
        raise ValueError("url host or port is not valid") from exc
    if origin == _origin(base_url):
        raise ValueError("url must not point back at this server")
    return url
