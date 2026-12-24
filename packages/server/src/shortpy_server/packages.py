"""Smart links to Python packages, resolved from PyPI metadata."""

import re
import threading
import time

import httpx

from . import __version__

# Labels are compared after removing punctuation, spaces and case.
LABELS = {
    "home": ("homepage", "home"),
    "docs": ("documentation", "docs", "doc"),
    "source": ("source", "repository", "sourcecode", "github", "code"),
    "changelog": ("changelog", "changes", "releasenotes", "whatsnew", "history"),
    "issues": ("issues", "bugs", "issue", "tracker", "issuetracker", "bugtracker"),
}
CACHE_SECONDS = 3600
CACHE_SIZE = 5000


class PackageNotFound(Exception):
    pass


class PyPIUnavailable(Exception):
    pass


def normalize_name(name: str) -> str:
    """Normalize a project name the way PyPI does."""
    if not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9._-]{0,126}[A-Za-z0-9])?", name):
        raise PackageNotFound(name)
    return re.sub(r"[-_.]+", "-", name).lower()


def pypi_url(name: str) -> str:
    return f"https://pypi.org/project/{normalize_name(name)}/"


def extract_links(info: dict) -> dict[str, str]:
    urls = {
        re.sub(r"[^a-z0-9]", "", label.lower()): url
        for label, url in (info.get("project_urls") or {}).items()
    }
    if info.get("home_page"):
        urls.setdefault("homepage", info["home_page"])
    if info.get("docs_url"):
        urls.setdefault("documentation", info["docs_url"])
    found = {}
    for target, labels in LABELS.items():
        url = next((urls[label] for label in labels if urls.get(label)), None)
        if url:
            found[target] = url
    return found


class PackageResolver:
    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(
            timeout=5, headers={"User-Agent": f"shortpy-server/{__version__}"}
        )
        self._cache: dict[str, tuple[float, dict[str, str] | None]] = {}
        self._lock = threading.Lock()

    def links(self, name: str) -> dict[str, str]:
        name = normalize_name(name)
        with self._lock:
            cached = self._cache.get(name)
        if cached and cached[0] > time.monotonic():
            links = cached[1]
        else:
            links = self._fetch(name)
            with self._lock:
                if len(self._cache) >= CACHE_SIZE:
                    self._cache.clear()
                self._cache[name] = (time.monotonic() + CACHE_SECONDS, links)
        if links is None:
            raise PackageNotFound(name)
        return links

    def _fetch(self, name: str) -> dict[str, str] | None:
        try:
            response = self._client.get(f"https://pypi.org/pypi/{name}/json")
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return extract_links(response.json()["info"])
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise PyPIUnavailable(name) from exc
