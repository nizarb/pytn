"""The dashboard for hosted accounts: sign-in, links, tokens and billing."""

import hmac
import json
import logging
import secrets
from collections.abc import Callable
from typing import Annotated
from urllib.parse import quote, unquote, urlencode, urlsplit

import httpx
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Cookie,
    Depends,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse

from . import __version__
from .billing import parse_event, verify_signature
from .config import Settings
from .mail import Mailer, clean_address
from .pages import Pages
from .store import EMAIL_LINK_MINUTES, SESSION_DAYS, BrandReserved, Conflict, NotAllowed, Store
from .validation import check_slug

log = logging.getLogger("uvicorn.error")
PAGE_SIZE = 100
SESSION_COOKIE = "pytn_session"
STATE_COOKIE = "pytn_state"
URL_COOKIE = "pytn_url"
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}
# Paddle's checkout loads its own scripts and frames.
CHECKOUT_CSP = "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"




def create_router(
    settings: Settings,
    store: Store,
    site: Pages,
    check_destination: Callable[[str], str],
    limit: Callable[[Request], None],
    limit_email: Callable[[Request], None],
    http: httpx.Client | None,
    mailer: Mailer,
) -> APIRouter:
    http = http or httpx.Client(
        timeout=10, headers={"User-Agent": f"pytn-server/{__version__}"}
    )
    base = urlsplit(settings.base_url)
    origin = f"{base.scheme}://{base.netloc}"
    secure = base.scheme == "https"
    callback_url = f"{settings.base_url}/app/callback"

    def check_origin(request: Request) -> None:
        if request.method == "POST" and request.headers.get("origin") != origin:
            raise HTTPException(403, "this form was sent from another site")

    router = APIRouter(include_in_schema=False)
    pages = APIRouter(prefix="/app", dependencies=[Depends(limit), Depends(check_origin)])

    def current_account(
        session: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    ) -> dict:
        account = store.session_account(session) if session else None
        if account is None:
            raise HTTPException(303, headers={"Location": "/app"})
        if account["suspended"]:
            raise HTTPException(403, "this account is suspended")
        return account

    Account = Annotated[dict, Depends(current_account)]

    def set_cookie(response: Response, name: str, value: str, max_age: int) -> None:
        response.set_cookie(
            name, value, max_age=max_age, path="/app", secure=secure, httponly=True, samesite="lax"
        )

    def pending(url: str) -> str:
        """A link to offer in the form. It is only checked when submitted."""
        return url if url.startswith(("https://", "http://")) and len(url) <= 2048 else ""

    def back() -> RedirectResponse:
        return RedirectResponse("/app", status_code=303, headers=HEADERS)

    def dashboard(
        request: Request, account: dict, status: int = 200, offset: int = 0, **extra: object
    ) -> Response:
        links = store.list_links(PAGE_SIZE + 1, offset, account["id"])
        context = {
            "account": account,
            "plan": store.plan_of(account["id"]),
            "links": links[:PAGE_SIZE],
            "link_count": store.count_links(account["id"]),
            "tokens": store.list_tokens(account["id"]),
            "billing": settings.billing_enabled,
            "portal_url": settings.paddle_portal_url,
            "previous": max(offset - PAGE_SIZE, 0) if offset else None,
            "next": offset + PAGE_SIZE if len(links) > PAGE_SIZE else None,
            **extra,
        }
        return site.render(request, "dashboard.html", context, status, HEADERS)

    def login_page(
        request: Request, status: int = 200, url: str = "", **extra: object
    ) -> Response:
        return site.render(request, "login.html", {"url": url, **extra}, status, HEADERS)

    @pages.get("")
    def home(
        request: Request,
        session: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
        offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
        upgraded: bool = False,
        created: str = "",
        url: str = "",
    ) -> Response:
        if not session or store.session_account(session) is None:
            return login_page(request, url=pending(url))
        account = current_account(session)
        link = store.get_link(created) if created else None
        if link is None or link["account_id"] != account["id"]:
            created = ""
        notice = "Payment received. Your plan updates within a minute." if upgraded else None
        return dashboard(
            request, account, offset=offset, notice=notice, created=created, form_url=pending(url)
        )

    @pages.get("/login")
    def login(url: str = "") -> Response:
        if not settings.github_enabled:
            return back()
        state = secrets.token_urlsafe(32)
        query = {
            "client_id": settings.github_client_id,
            "redirect_uri": callback_url,
            "state": state,
        }
        response = RedirectResponse(
            "https://github.com/login/oauth/authorize?" + urlencode(query),
            status_code=303,
            headers=HEADERS,
        )
        set_cookie(response, STATE_COOKIE, state, 600)
        # Kept through sign-in, so a link pasted on the home page isn't lost.
        if pending(url):
            set_cookie(response, URL_COOKIE, quote(url, safe=""), 600)
        else:
            response.delete_cookie(URL_COOKIE, path="/app")
        return response

    @pages.get("/callback")
    def callback(
        request: Request,
        code: str = "",
        state: str = "",
        expected: Annotated[str | None, Cookie(alias=STATE_COOKIE)] = None,
        saved: Annotated[str, Cookie(alias=URL_COOKIE)] = "",
    ) -> Response:
        if not expected or not hmac.compare_digest(state.encode(), expected.encode()):
            raise HTTPException(400, "sign-in expired, please try again")
        if not code:  # The person pressed Cancel on GitHub.
            return back()
        try:
            github_id, name = fetch_github_user(code)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            log.warning("GitHub sign-in failed: %s", type(exc).__name__)
            raise HTTPException(502, "GitHub sign-in failed, please try again") from exc
        account_id = store.sign_in(github_id, name, settings.signups == "invite")
        if account_id is None:
            return login_page(request, 403, refused=name)
        response = signed_in(account_id, unquote(saved))
        response.delete_cookie(URL_COOKIE, path="/app")
        response.delete_cookie(STATE_COOKIE, path="/app")
        return response

    def signed_in(account_id: int, url: str) -> Response:
        response = back()
        if pending(url):
            response.headers["location"] = "/app?" + urlencode({"url": url})
        session = store.create_session(account_id)
        set_cookie(response, SESSION_COOKIE, session, SESSION_DAYS * 86400)
        return response

    if settings.email_enabled:

        @pages.post("/email", dependencies=[Depends(limit_email)])
        def request_email(
            request: Request,
            tasks: BackgroundTasks,
            email: Annotated[str, Form()] = "",
            url: Annotated[str, Form()] = "",
        ) -> Response:
            address = clean_address(email)
            if address is None:
                error = "That doesn't look like an email address."
                return login_page(request, 422, pending(url), error=error, typed=email[:254])
            token = store.create_email_link(address, pending(url), settings.signups == "invite")
            if token:
                # Sent afterwards, so the wait doesn't reveal who has an account.
                tasks.add_task(
                    mailer.send,
                    address,
                    f"Sign in to {site.site}",
                    f"Open this link to sign in to {site.site}:\n\n"
                    f"{settings.base_url}/app/email/confirm?token={token}\n\n"
                    f"It works once, for {EMAIL_LINK_MINUTES} minutes. "
                    "If you didn't ask for it, you can ignore this email.\n",
                )
            context = {"email": address, "minutes": EMAIL_LINK_MINUTES}
            response = site.render(request, "email.html", context, headers=HEADERS)
            response.background = tasks
            return response

        # Mail scanners open links, so opening one only shows a button.
        @pages.get("/email/confirm")
        def confirm_email(request: Request, token: str = "") -> Response:
            address = store.email_of_link(token)
            if address is None:
                return expired(request)
            return site.render(
                request, "email.html", {"email": address, "token": token}, headers=HEADERS
            )

        @pages.post("/email/confirm")
        def finish_email(request: Request, token: Annotated[str, Form()] = "") -> Response:
            result = store.use_email_link(token, settings.signups == "invite")
            return signed_in(*result) if result else expired(request)

        def expired(request: Request) -> Response:
            error = "That sign-in link has expired or was already used. Ask for a new one."
            return login_page(request, 400, error=error)

    def fetch_github_user(code: str) -> tuple[int, str]:
        token = http.post(
            "https://github.com/login/oauth/access_token",
            headers={"Accept": "application/json"},
            data={
                "client_id": settings.github_client_id,
                "client_secret": settings.github_client_secret,
                "code": code,
                "redirect_uri": callback_url,
            },
        )
        token.raise_for_status()
        user = http.get(
            "https://api.github.com/user",
            headers={"Authorization": f"Bearer {token.json()['access_token']}"},
        )
        user.raise_for_status()
        data = user.json()
        return int(data["id"]), str(data["login"])

    @pages.post("/logout")
    def logout(session: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None) -> Response:
        if session:
            store.delete_session(session)
        response = back()
        response.delete_cookie(SESSION_COOKIE, path="/app")
        return response

    @pages.post("/links")
    def create_link(
        request: Request,
        account: Account,
        url: Annotated[str, Form()] = "",
        slug: Annotated[str, Form()] = "",
    ) -> Response:
        url, slug = url.strip(), slug.strip()
        # Shown again after a mistake, so nothing has to be retyped.
        form = {"form_url": url, "form_slug": slug}
        try:
            check_destination(url)
            link = store.create_link(url, check_slug(slug) if slug else None, account["id"])
        except Conflict:
            return dashboard(request, account, 409, error=f"'{slug}' is already in use", **form)
        except (ValueError, NotAllowed) as exc:
            brand = isinstance(exc, BrandReserved)
            return dashboard(request, account, 422, error=str(exc), brand=brand, **form)
        return RedirectResponse(f"/app?created={link['slug']}", status_code=303, headers=HEADERS)

    @pages.post("/links/update")
    def update_link(
        request: Request,
        account: Account,
        slug: Annotated[str, Form()] = "",
        url: Annotated[str, Form()] = "",
    ) -> Response:
        link = store.get_link(slug)
        if link is None or link["account_id"] != account["id"]:
            return dashboard(request, account, 404, error="that link no longer exists")
        try:
            store.put_link(slug, check_destination(url.strip()), account["id"])
        except (ValueError, Conflict, NotAllowed) as exc:
            return dashboard(request, account, 422, error=str(exc))
        return dashboard(request, account, notice=f"{site.site}/{slug} has a new destination.")

    @pages.post("/links/delete")
    def delete_link(
        request: Request, account: Account, slug: Annotated[str, Form()] = ""
    ) -> Response:
        try:
            store.delete_link(slug, account["id"])
        except Conflict:
            return dashboard(request, account, 409, error=f"'{slug}' was disabled by the admin")
        return back()

    @pages.post("/tokens")
    def create_token(
        request: Request,
        account: Account,
        name: Annotated[str, Form(max_length=100)] = "",
        scope: Annotated[str, Form(pattern="^(read|write)$")] = "write",
    ) -> Response:
        if not name.strip():
            return dashboard(request, account, 422, error="give the token a name")
        try:
            token = store.create_token(name.strip(), scope, account["id"])
        except Conflict:
            return dashboard(request, account, 409, error="you already have a token with that name")
        except NotAllowed as exc:
            return dashboard(request, account, 422, error=str(exc))
        return dashboard(request, account, new_token=token)

    @pages.post("/tokens/delete")
    def delete_token(account: Account, name: Annotated[str, Form()] = "") -> Response:
        store.revoke_token(name, account["id"])
        return back()

    @pages.post("/delete-account")
    def delete_account(
        request: Request, account: Account, confirm: Annotated[str, Form()] = ""
    ) -> Response:
        if confirm.strip().lower() != account["login"].lower():
            error = f"to delete your account, type {account['login']} exactly"
            return dashboard(request, account, 422, error=error)
        try:
            store.delete_account(account["id"])
        except Conflict:
            return dashboard(request, account, 409, error="cancel your subscription first")
        response = back()
        response.delete_cookie(SESSION_COOKIE, path="/app")
        return response

    if settings.billing_enabled:

        @pages.get("/upgrade")
        def upgrade(request: Request, account: Account) -> Response:
            if store.has_paid_subscription(account["id"]):
                return back()
            checkout = {
                "sandbox": str(settings.paddle_client_token.startswith("test_")).lower(),
                "token": settings.paddle_client_token,
                "price": settings.paddle_price_id,
                "account": str(account["id"]),
                "success": f"{settings.base_url}/app?upgraded=true",
            }
            headers = {**HEADERS, "Content-Security-Policy": CHECKOUT_CSP}
            return site.render(request, "upgrade.html", {"checkout": checkout}, headers=headers)

        # Paddle calls this, so it has a signature check instead of the page checks.
        @router.post("/app/webhooks/paddle")
        async def paddle_webhook(request: Request) -> dict:
            body = await request.body()
            signature = request.headers.get("paddle-signature", "")
            if not verify_signature(signature, body, settings.paddle_webhook_secret):
                raise HTTPException(401, "invalid signature")
            try:
                event = parse_event(json.loads(body), settings.paddle_price_id)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                log.error("Could not read a Paddle webhook: %r", exc)
                raise HTTPException(422, "unexpected event format") from exc
            if event and not await run_in_threadpool(store.record_subscription, event):
                log.warning("No account for Paddle subscription %s", event.subscription_id)
            return {"status": "ok"}

    router.include_router(pages)
    return router
