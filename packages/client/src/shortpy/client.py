import json
import os
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import quote, urlencode

DEFAULT_SERVER = "http://localhost:8000"


class ShortpyError(Exception):
    """The server refused a request or could not be reached."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # Following a redirect could send the token to another host.
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class Client:
    """Defaults come from the SHORTPY_URL and SHORTPY_TOKEN environment variables."""

    def __init__(
        self, server: str | None = None, token: str | None = None, timeout: float = 10
    ) -> None:
        self.server = (server or os.environ.get("SHORTPY_URL") or DEFAULT_SERVER).rstrip("/")
        self.token = token or os.environ.get("SHORTPY_TOKEN")
        self.timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirect)

    def shorten(self, url: str, slug: str | None = None) -> dict:
        return self._request("POST", "/api/links", {"url": url, "slug": slug})

    def get(self, slug: str) -> dict:
        return self._request("GET", self._path(slug))

    def put(self, slug: str, url: str) -> dict:
        """Create a link, or point an existing one at a new URL."""
        return self._request("PUT", self._path(slug), {"url": url})

    def list(self, limit: int = 100, offset: int = 0) -> "list[dict]":
        return self._request("GET", "/api/links?" + urlencode({"limit": limit, "offset": offset}))

    def delete(self, slug: str) -> None:
        self._request("DELETE", self._path(slug))

    def sync(
        self, source: str, links: dict[str, str], prune: bool = False, dry_run: bool = False
    ) -> dict:
        """Make the links managed by `source` match `links`, all or nothing."""
        body = {"source": source, "links": links, "prune": prune, "dry_run": dry_run}
        return self._request("POST", "/api/sync", body)

    @staticmethod
    def _path(slug: str) -> str:
        return "/api/links/" + quote(slug, safe="")

    def _request(self, method: str, path: str, body: dict | None = None) -> Any:
        headers = {"Accept": "application/json", "User-Agent": "shortpy"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        try:
            request = urllib.request.Request(
                self.server + path, data=data, headers=headers, method=method
            )
            with self._opener.open(request, timeout=self.timeout) as response:
                content = response.read()
                return json.loads(content) if content else None
        except urllib.error.HTTPError as exc:
            raise ShortpyError(_detail(exc), exc.code) from exc
        except (OSError, ValueError) as exc:
            raise ShortpyError(f"could not use {self.server}: {exc}") from exc


def _detail(exc: urllib.error.HTTPError) -> str:
    try:
        return str(json.loads(exc.read())["detail"])
    except (ValueError, KeyError, TypeError):
        return f"server returned HTTP {exc.code}"


def shorten(url: str, slug: str | None = None) -> str:
    """Shorten a URL with the default client and return the short URL."""
    return Client().shorten(url, slug)["short_url"]
