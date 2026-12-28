"""The HTTP API and redirects."""

import hmac
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .config import Settings
from .mail import Mailer
from .packages import LABELS, PackageNotFound, PackageResolver, PyPIUnavailable, pypi_url
from .pages import DOCS_CSP, Pages
from .ratelimit import RateLimiter, client_key
from .store import BrandReserved, Conflict, NotAllowed, Store
from .validation import check_slug, check_url, host_of
from .web import create_router

HEADINGS = {
    400: "That didn't work",
    403: "You can't do that",
    404: "Nothing here",
    405: "Nothing here",
    410: "This link has been disabled",
    429: "Too many requests",
    502: "Something isn't answering",
}


@dataclass(frozen=True)
class Identity:
    """Who is calling the API. An account_id of None is the server's operator."""

    scope: str
    account_id: int | None = None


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
    source: str | None
    disabled: bool


class SyncRequest(BaseModel):
    source: str = Field(min_length=1, max_length=200)
    links: dict[str, str] = Field(max_length=5000)
    prune: bool = False
    dry_run: bool = False


class SyncResult(BaseModel):
    created: list[str]
    updated: list[str]
    unchanged: list[str]
    deleted: list[str]
    orphaned: list[str]


def redirect(url: str) -> RedirectResponse:
    # Temporary and uncached, so edits take effect and clicks are counted.
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store"})


def create_app(
    settings: Settings | None = None,
    resolver: PackageResolver | None = None,
    http: httpx.Client | None = None,
    mailer: Mailer | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    store = Store(settings.db_path)
    resolver = resolver or PackageResolver()
    pages = Pages(settings)
    limiter = RateLimiter()
    bearer = HTTPBearer(auto_error=False)
    app = FastAPI(
        title=f"{pages.site} API",
        version=__version__,
        docs_url=None,  # Served below, without files from other sites.
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )

    app.mount("/-", pages.assets)

    def add_document(name: str) -> None:
        title, content = pages.documents[name]

        @app.api_route(f"/{name}", methods=["GET", "HEAD"], include_in_schema=False)
        def document(request: Request) -> Response:
            return pages.render(request, "document.html", {"title": title, "content": content})

    for name in pages.documents:
        add_document(name)

    @app.api_route("/api/docs", methods=["GET", "HEAD"], include_in_schema=False)
    def api_docs(request: Request) -> Response:
        return pages.render(request, "docs.html", headers={"Content-Security-Policy": DOCS_CSP})

    @app.exception_handler(StarletteHTTPException)
    async def show_error(request: Request, exc: StarletteHTTPException) -> Response:
        """Give people a page and programs JSON."""
        path = request.url.path
        wants_page = "text/html" in request.headers.get("accept", "")
        if exc.status_code < 400 or not wants_page or path.startswith("/api/"):
            return await http_exception_handler(request, exc)
        heading = HEADINGS.get(exc.status_code, "Something went wrong")
        message = str(exc.detail)
        package = None
        if path.startswith("/p/"):
            # The package exists, but doesn't list this link.
            if message.startswith("this package"):
                package = path.split("/")[2]
        elif exc.status_code == 404:
            heading = "This link doesn't exist"
            message = "check the address for typos, or ask whoever shared it"
        message = message[:1].upper() + message[1:].rstrip(".") + "."
        return pages.render(
            request,
            "error.html",
            {"heading": heading, "message": message, "package": package},
            exc.status_code,
            {"Cache-Control": "no-store", **(exc.headers or {})},
        )

    def limit(group: str, per_minute: int) -> Callable[[Request], None]:
        def check(request: Request) -> None:
            limiter.check(group, client_key(request), per_minute)

        return check

    # Listed before the token check, so guessing tokens is limited too.
    limit_api = Depends(limit("api", settings.rate_api))
    limit_redirects = [Depends(limit("redirects", settings.rate_redirects))]
    limit_packages = [Depends(limit("packages", settings.rate_packages))]

    def identify(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> Identity:
        token = credentials.credentials if credentials else ""
        if token and settings.admin_token and hmac.compare_digest(
            token.encode(), settings.admin_token.encode()
        ):
            return Identity("write")
        found = store.find_token(token) if token else None
        if found is None:
            raise HTTPException(
                401, "missing or invalid token", headers={"WWW-Authenticate": "Bearer"}
            )
        if found["suspended"]:
            raise HTTPException(403, "this account is suspended")
        account_id = found["account_id"]
        if account_id is not None:
            limiter.check("account", str(account_id), store.plan_of(account_id).api_per_minute)
        return Identity(found["scope"], account_id)

    Reader = Annotated[Identity, Depends(identify)]

    def require_write(identity: Reader) -> Identity:
        if identity.scope != "write":
            raise HTTPException(403, "this token is read-only")
        return identity

    Writer = Annotated[Identity, Depends(require_write)]
    api = APIRouter(prefix="/api", dependencies=[limit_api])

    def check_destination(url: str) -> str:
        check_url(url, settings.base_url)
        if store.is_blocked(host_of(url)):
            raise ValueError("this destination is blocked")
        return url

    def valid_url(url: str) -> str:
        try:
            return check_destination(url)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    def valid_slug(slug: str) -> str:
        try:
            return check_slug(slug)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    def present(link: dict) -> dict:
        return {**link, "short_url": f"{settings.base_url}/{link['slug']}"}

    def not_allowed(exc: NotAllowed) -> HTTPException:
        where = f", see {settings.base_url}/brands" if isinstance(exc, BrandReserved) else ""
        return HTTPException(403, f"{exc}{where}")

    @app.api_route(
        "/", methods=["GET", "HEAD"], response_class=HTMLResponse, include_in_schema=False
    )
    def home(request: Request) -> Response:
        return pages.render(request, "home.html")

    @app.api_route("/healthz", methods=["GET", "HEAD"], include_in_schema=False)
    def healthz() -> dict:
        return {"status": "ok"}

    @api.post("/links", status_code=201, response_model=Link)
    def create_link(body: LinkCreate, who: Writer) -> dict:
        slug = valid_slug(body.slug) if body.slug is not None else None
        try:
            return present(store.create_link(valid_url(body.url), slug, who.account_id))
        except Conflict as exc:
            raise HTTPException(409, f"slug '{exc}' is already in use") from exc
        except NotAllowed as exc:
            raise not_allowed(exc) from exc

    @api.get("/links", response_model=list[Link])
    def list_links(
        who: Reader,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[dict]:
        return [present(link) for link in store.list_links(limit, offset, who.account_id)]

    @api.get("/links/{slug}", response_model=Link)
    def get_link(slug: str, who: Reader) -> dict:
        link = store.get_link(slug)
        if link is None or link["account_id"] != who.account_id:
            raise HTTPException(404, "link not found")
        return present(link)

    @api.put("/links/{slug}", response_model=Link)
    def put_link(slug: str, body: LinkUpdate, who: Writer) -> dict:
        try:
            link = store.put_link(valid_slug(slug), valid_url(body.url), who.account_id)
        except Conflict as exc:
            raise HTTPException(409, f"slug '{slug}' is already in use") from exc
        except NotAllowed as exc:
            raise not_allowed(exc) from exc
        return present(link)

    @api.delete("/links/{slug}", status_code=204)
    def delete_link(slug: str, who: Writer) -> Response:
        try:
            deleted = store.delete_link(slug, who.account_id)
        except Conflict as exc:
            raise HTTPException(409, "this link was disabled by the server admin") from exc
        if not deleted:
            raise HTTPException(404, "link not found")
        return Response(status_code=204)

    @api.post("/sync", response_model=SyncResult)
    def sync(body: SyncRequest, who: Writer) -> dict:
        problems = []
        for slug, url in body.links.items():
            try:
                check_slug(slug)
                check_destination(url)
            except ValueError as exc:
                problems.append(f"{slug}: {exc}")
        if problems:
            raise HTTPException(422, "; ".join(problems[:20]))
        try:
            return store.sync_links(
                body.source, body.links, body.prune, body.dry_run, who.account_id
            )
        except Conflict as exc:
            raise HTTPException(409, f"already in use outside '{body.source}': {exc}") from exc
        except NotAllowed as exc:
            raise not_allowed(exc) from exc

    app.include_router(api)
    if settings.accounts_enabled:

        @app.api_route("/brands", methods=["GET", "HEAD"], include_in_schema=False)
        def brands(request: Request) -> Response:
            contact = settings.brand_contact or settings.abuse_contact
            context = {"names": store.list_brands(), "contact": contact}
            return pages.render(request, "brands.html", context)

        app.include_router(
            create_router(
                settings,
                store,
                pages,
                check_destination,
                limit("app", settings.rate_api),
                # Sending email to strangers is worth abusing, so this is much stricter.
                limit("email", 5),
                http,
                mailer or Mailer(settings),
            )
        )

    @app.api_route(
        "/p/{name}",
        methods=["GET", "HEAD"],
        include_in_schema=False,
        dependencies=limit_redirects,
    )
    def package(name: str) -> RedirectResponse:
        try:
            return redirect(pypi_url(name))
        except PackageNotFound as exc:
            raise HTTPException(404, "not a valid package name") from exc

    @app.api_route(
        "/p/{name}/{target}",
        methods=["GET", "HEAD"],
        include_in_schema=False,
        dependencies=limit_packages,
    )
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
            return redirect(check_destination(url))
        except ValueError as exc:
            raise HTTPException(404, f"this package lists an unusable {target} link") from exc

    @app.api_route(
        "/{slug}",
        methods=["GET", "HEAD"],
        include_in_schema=False,
        dependencies=limit_redirects,
    )
    def follow(slug: str, request: Request) -> RedirectResponse:
        link = store.get_link(slug)
        if link is None:
            raise HTTPException(404, "link not found")
        # Checked on every visit, so blocking a domain also stops existing links.
        if link["disabled"] or link["suspended"] or store.is_blocked(host_of(link["url"])):
            contact = f" Contact: {settings.abuse_contact}" if settings.abuse_contact else ""
            raise HTTPException(410, f"this link has been disabled.{contact}")
        if request.method == "GET":
            store.record_click(slug)
        return redirect(link["url"])

    return app
