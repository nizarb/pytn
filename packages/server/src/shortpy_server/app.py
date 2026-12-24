"""The HTTP API and redirects."""

import hmac
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from . import __version__
from .config import Settings
from .packages import LABELS, PackageNotFound, PackageResolver, PyPIUnavailable, pypi_url
from .store import Conflict, Store
from .validation import check_slug, check_url

HOME = """<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>shortpy</title>
<style>body{font:16px/1.6 system-ui;max-width:36rem;margin:4rem auto;padding:0 1rem}</style>
<h1>shortpy</h1>
<p>Short links for developers.</p>
<ul>
<li><a href="/p/fastapi">/p/fastapi</a>: PyPI page</li>
<li><a href="/p/fastapi/docs">/p/fastapi/docs</a>: documentation</li>
<li><a href="/p/fastapi/source">/p/fastapi/source</a>: source code</li>
</ul>
<p><a href="/api/docs">API docs</a></p>
</html>"""


class LinkCreate(BaseModel):
    url: str
    slug: str | None = None


class LinkUpdate(BaseModel):
    url: str


class Link(BaseModel):
    slug: str
    url: str
    short_url: str
    created_at: str
    clicks: int
    last_clicked_at: str | None


def redirect(url: str) -> RedirectResponse:
    # Temporary and uncached, so edits take effect and clicks are counted.
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store"})


def create_app(
    settings: Settings | None = None, resolver: PackageResolver | None = None
) -> FastAPI:
    settings = settings or Settings.from_env()
    store = Store(settings.db_path)
    resolver = resolver or PackageResolver()
    bearer = HTTPBearer(auto_error=False)
    app = FastAPI(
        title="shortpy",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )

    def scope_of(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> str:
        token = credentials.credentials if credentials else ""
        scope = None
        if token and settings.admin_token and hmac.compare_digest(
            token.encode(), settings.admin_token.encode()
        ):
            scope = "write"
        elif token:
            scope = store.token_scope(token)
        if scope is None:
            raise HTTPException(
                401, "missing or invalid token", headers={"WWW-Authenticate": "Bearer"}
            )
        return scope

    def require_write(scope: Annotated[str, Depends(scope_of)]) -> None:
        if scope != "write":
            raise HTTPException(403, "this token is read-only")

    can_read = [Depends(scope_of)]
    can_write = [Depends(require_write)]

    def valid_url(url: str) -> str:
        try:
            return check_url(url, settings.base_url)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    def valid_slug(slug: str) -> str:
        try:
            return check_slug(slug)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    def present(link: dict) -> dict:
        return {**link, "short_url": f"{settings.base_url}/{link['slug']}"}

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def home() -> str:
        return HOME

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict:
        return {"status": "ok"}

    @app.post("/api/links", status_code=201, response_model=Link, dependencies=can_write)
    def create_link(body: LinkCreate) -> dict:
        slug = valid_slug(body.slug) if body.slug is not None else None
        try:
            return present(store.create_link(valid_url(body.url), slug))
        except Conflict as exc:
            raise HTTPException(409, f"slug '{exc}' is already in use") from exc

    @app.get("/api/links", response_model=list[Link], dependencies=can_read)
    def list_links(
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[dict]:
        return [present(link) for link in store.list_links(limit, offset)]

    @app.get("/api/links/{slug}", response_model=Link, dependencies=can_read)
    def get_link(slug: str) -> dict:
        link = store.get_link(slug)
        if link is None:
            raise HTTPException(404, "link not found")
        return present(link)

    @app.put("/api/links/{slug}", response_model=Link, dependencies=can_write)
    def put_link(slug: str, body: LinkUpdate) -> dict:
        return present(store.put_link(valid_slug(slug), valid_url(body.url)))

    @app.delete("/api/links/{slug}", status_code=204, dependencies=can_write)
    def delete_link(slug: str) -> Response:
        if not store.delete_link(slug):
            raise HTTPException(404, "link not found")
        return Response(status_code=204)

    @app.api_route("/p/{name}", methods=["GET", "HEAD"], include_in_schema=False)
    def package(name: str) -> RedirectResponse:
        try:
            return redirect(pypi_url(name))
        except PackageNotFound as exc:
            raise HTTPException(404, "not a valid package name") from exc

    @app.api_route("/p/{name}/{target}", methods=["GET", "HEAD"], include_in_schema=False)
    def package_target(name: str, target: str) -> RedirectResponse:
        if target not in LABELS:
            raise HTTPException(404, f"unknown target, use one of: {', '.join(LABELS)}")
        try:
            url = resolver.links(name).get(target)
        except PackageNotFound as exc:
            raise HTTPException(404, "package not found on PyPI") from exc
        except PyPIUnavailable as exc:
            raise HTTPException(502, "could not reach PyPI, try again shortly") from exc
        if url is None:
            raise HTTPException(404, f"this package does not list a {target} link on PyPI")
        try:
            # Package authors control these URLs, so check them like any other.
            return redirect(check_url(url, settings.base_url))
        except ValueError as exc:
            raise HTTPException(404, f"this package lists an unusable {target} link") from exc

    @app.api_route("/{slug}", methods=["GET", "HEAD"], include_in_schema=False)
    def follow(slug: str, request: Request) -> RedirectResponse:
        link = store.get_link(slug)
        if link is None:
            raise HTTPException(404, "link not found")
        if request.method == "GET":
            store.record_click(slug)
        return redirect(link["url"])

    return app
