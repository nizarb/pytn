import dataclasses
import hashlib
import hmac
import json
import re
import time
from html import escape, unescape
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from shortpy_server import store as store_module
from shortpy_server.app import create_app
from shortpy_server.cli import main
from shortpy_server.config import Settings
from shortpy_server.plans import Plan
from shortpy_server.store import MIGRATIONS, Store

BASE = "https://sho.rt"
SECRET = "test-webhook-secret"
FORM = {"Origin": BASE}
USERS = {"alice": 1, "bob": 2}


def github(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/login/oauth/access_token":
        code = parse_qs(request.content.decode())["code"][0]
        body = {"access_token": code} if code in USERS else {"error": "bad_verification_code"}
        return httpx.Response(200, json=body)
    login = request.headers["authorization"].removeprefix("Bearer ")
    return httpx.Response(200, json={"id": USERS[login], "login": login})


@pytest.fixture
def settings(tmp_path):
    return Settings(
        BASE,
        str(tmp_path / "test.db"),
        "test-admin-token",
        github_client_id="id",
        github_client_secret="secret",
        signups="open",
        paddle_client_token="test_token",
        paddle_price_id="pri_pro",
        paddle_webhook_secret=SECRET,
        paddle_portal_url="https://portal.example",
    )


@pytest.fixture
def app(settings):
    return create_app(settings, http=httpx.Client(transport=httpx.MockTransport(github)))


@pytest.fixture
def store(app, settings):
    return Store(settings.db_path)


@pytest.fixture
def sign_in(app):
    def sign_in(login):
        browser = TestClient(app, base_url=BASE, follow_redirects=False)
        location = browser.get("/app/login").headers["location"]
        state = parse_qs(urlsplit(location).query)["state"][0]
        response = browser.get("/app/callback", params={"code": login, "state": state})
        assert response.status_code == 303
        return browser

    return sign_in


@pytest.fixture
def alice(sign_in):
    return sign_in("alice")


def post(browser, path, **data):
    return browser.post(path, data=data, headers=FORM)


def token_client(app, browser, name="t", scope="write"):
    page = post(browser, "/app/tokens", name=name, scope=scope).text
    token = re.search(r"sp_[\w-]+", page)[0]
    return TestClient(app, headers={"Authorization": f"Bearer {token}"}, follow_redirects=False)


def webhook(client, status="active", at="2026-01-01T00:00:00Z", **changes):
    data = {
        "id": "sub_1",
        "status": status,
        "custom_data": {"account_id": "1"},
        "items": [{"price": {"id": "pri_pro"}}],
        **changes.pop("data", {}),
    }
    event = {"event_type": "subscription.updated", "occurred_at": at, "data": data}
    body = json.dumps(event).encode()
    ts = str(changes.get("ts", int(time.time())))
    digest = hmac.new(SECRET.encode(), f"{ts}:".encode() + body, hashlib.sha256).hexdigest()
    header = changes.get("header", f"ts={ts};h1=old;h1={digest}")
    return client.post(
        "/app/webhooks/paddle", content=body, headers={"Paddle-Signature": header}
    )


def test_sign_in_and_out(app, alice, store):
    assert "alice" in alice.get("/app").text
    cookie = alice.cookies.get("shortpy_session")
    assert post(alice, "/app/logout").status_code == 303
    assert store.session_account(cookie) is None
    assert "Sign in with GitHub" in alice.get("/app").text
    assert post(alice, "/app/links", url="https://example.com").status_code == 303
    assert store.count_links(1) == 0


def test_session_cookie_flags(app):
    browser = TestClient(app, base_url=BASE, follow_redirects=False)
    cookie = browser.get("/app/login").headers["set-cookie"].lower()
    assert all(flag in cookie for flag in ("httponly", "secure", "samesite=lax", "path=/app"))


def test_sign_in_rejects_bad_state_and_code(app):
    browser = TestClient(app, base_url=BASE, follow_redirects=False)
    assert browser.get("/app/callback?code=alice&state=x").status_code == 400
    state = parse_qs(urlsplit(browser.get("/app/login").headers["location"]).query)["state"][0]
    assert browser.get("/app/callback?code=alice&state=wrong").status_code == 400
    assert browser.get(f"/app/callback?code=bad&state={state}").status_code == 502
    assert browser.get(f"/app/callback?error=denied&state={state}").status_code == 303


def test_expired_session(alice, monkeypatch):
    monkeypatch.setattr(store_module, "_now", lambda: "2999-01-01T00:00:00+00:00")
    assert "Sign in with GitHub" in alice.get("/app").text


def test_forms_need_same_origin(alice):
    data = {"url": "https://example.com"}
    assert alice.post("/app/links", data=data).status_code == 403
    headers = {"Origin": "https://evil.example"}
    assert alice.post("/app/links", data=data, headers=headers).status_code == 403


def test_dashboard_links(alice, anon):
    url = "https://example.com/?q=<script>"
    created = post(alice, "/app/links", url=url, slug="mine")
    assert created.headers["location"] == "/app?created=mine"
    assert "Your link is ready" in alice.get("/app?created=mine").text
    assert "Your link is ready" not in alice.get("/app?created=other").text
    page = alice.get("/app")
    assert "&lt;script&gt;" in page.text and "?q=<script>" not in page.text
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert anon.get("/mine").status_code == 302
    assert post(alice, "/app/links", url=url, slug="mine").status_code == 409
    assert post(alice, "/app/links", url="javascript:1").status_code == 422
    assert post(alice, "/app/links", url=url, slug="app").status_code == 422
    assert post(alice, "/app/links/delete", slug="mine").status_code == 303
    assert anon.get("/mine").status_code == 404


def test_accounts_are_isolated(app, alice, sign_in, api):
    bob = sign_in("bob")
    a, b = token_client(app, alice), token_client(app, bob)
    a.put("/api/links/x", json={"url": "https://example.com"})
    other = {"url": "https://evil.example"}
    for client in (b, api):
        assert client.get("/api/links").json() == []
        assert client.get("/api/links/x").status_code == 404
        assert client.put("/api/links/x", json=other).status_code == 409
        assert client.delete("/api/links/x").status_code == 404
        body = {"source": "s", "links": {"x": "https://example.com"}}
        assert client.post("/api/sync", json=body).status_code == 409
    post(bob, "/app/links/delete", slug="x")
    post(bob, "/app/tokens/delete", name="missing")
    assert a.get("/api/links/x").json()["url"] == "https://example.com"


def test_sync_sources_are_per_account(app, alice, sign_in):
    a, b = token_client(app, alice), token_client(app, sign_in("bob"))
    a.post("/api/sync", json={"source": "s", "links": {"a": "https://example.com"}})
    result = b.post("/api/sync", json={"source": "s", "links": {}, "prune": True}).json()
    assert result["deleted"] == []
    assert len(a.get("/api/links").json()) == 1


def test_token_scope_and_revoke(app, alice):
    reader = token_client(app, alice, "r", "read")
    assert reader.get("/api/links").status_code == 200
    assert reader.post("/api/links", json={"url": "https://example.com"}).status_code == 403
    assert post(alice, "/app/tokens", name="r").status_code == 409
    post(alice, "/app/tokens/delete", name="r")
    assert reader.get("/api/links").status_code == 401


def test_quotas_and_upgrade(app, alice, anon, monkeypatch):
    monkeypatch.setattr(store_module, "FREE", Plan("Free", 1, 1, 60))
    client = token_client(app, alice)
    assert post(alice, "/app/tokens", name="second").status_code == 422
    links = {"a": "https://example.com", "b": "https://example.com"}
    assert client.post("/api/sync", json={"source": "s", "links": links}).status_code == 403
    assert client.get("/api/links").json() == []
    assert client.put("/api/links/a", json={"url": links["a"]}).status_code == 200
    assert client.put("/api/links/a", json={"url": links["b"]}).status_code == 200
    assert client.put("/api/links/b", json={"url": links["b"]}).status_code == 403
    assert client.post("/api/links", json={"url": links["b"]}).status_code == 403
    assert webhook(anon).status_code == 200
    assert client.put("/api/links/b", json={"url": links["b"]}).status_code == 200
    # Downgrading keeps existing links but allows no new ones.
    webhook(anon, "canceled", "2026-02-01T00:00:00Z")
    assert anon.get("/b").status_code == 302
    assert client.post("/api/links", json={"url": links["b"]}).status_code == 403


def test_account_rate_limit(app, alice, monkeypatch):
    monkeypatch.setattr(store_module, "FREE", Plan("Free", 1, 1, 2))
    client = token_client(app, alice)
    assert [client.get("/api/links").status_code for _ in range(3)] == [200, 200, 429]


def test_webhook_order_and_status(alice, anon, store):
    webhook(anon, "active", "2026-01-01T00:00:00.5Z")
    assert store.has_paid_subscription(1)
    webhook(anon, "canceled", "2026-01-01T00:00:00.123456Z")
    assert store.has_paid_subscription(1)
    webhook(anon, "past_due", "2026-01-02T00:00:00Z", data={"custom_data": None})
    assert store.has_paid_subscription(1)
    webhook(anon, "paused", "2026-01-03T00:00:00Z")
    assert not store.has_paid_subscription(1)
    webhook(anon, "active", "2026-01-04T00:00:00Z", data={"items": [{"price": {"id": "other"}}]})
    assert not store.has_paid_subscription(1)
    assert webhook(anon, data={"id": "sub_2", "custom_data": {"account_id": "99"}}).is_success


def test_webhook_rejects_forgeries(alice, anon, store):
    now = int(time.time())
    assert webhook(anon, ts=now - 60).status_code == 401
    for header in ("", "ts=1", f"ts={now};h1=00", f"ts={now};h1=é".encode(), "h1=00"):
        assert webhook(anon, header=header).status_code == 401
    assert not store.has_paid_subscription(1)


def test_upgrade_page(alice, anon):
    page = alice.get("/app/upgrade")
    assert 'data-price="pri_pro"' in page.text and 'data-sandbox="true"' in page.text
    webhook(anon)
    assert alice.get("/app/upgrade").status_code == 303
    assert "https://portal.example" in alice.get("/app").text


def test_suspension(app, alice, anon, store, settings, monkeypatch, capsys):
    client = token_client(app, alice)
    client.put("/api/links/x", json={"url": "https://example.com"})
    monkeypatch.setenv("SHORTPY_DB", settings.db_path)
    assert main(["account", "suspend", "Alice"]) == 0
    assert anon.get("/x").status_code == 410
    assert client.get("/api/links").status_code == 403
    assert alice.get("/app").status_code == 403
    assert post(alice, "/app/delete-account", confirm="alice").status_code == 403
    capsys.readouterr()
    main(["account", "list"])
    assert capsys.readouterr().out == "alice\tfree\tsuspended\t1 links\n"
    main(["account", "unsuspend", "alice"])
    assert anon.get("/x").status_code == 302


def test_delete_account(app, alice, anon, store):
    client = token_client(app, alice)
    for slug in ("x", "bad"):
        client.put(f"/api/links/{slug}", json={"url": "https://example.com"})
    store.set_disabled("bad", True)
    webhook(anon)
    assert post(alice, "/app/delete-account", confirm="alice").status_code == 409
    webhook(anon, "canceled", "2026-02-01T00:00:00Z")
    assert post(alice, "/app/delete-account", confirm="no").status_code == 422
    assert post(alice, "/app/delete-account", confirm="alice").status_code == 303
    assert anon.get("/x").status_code == 404
    assert anon.get("/bad").status_code == 410
    assert client.get("/api/links").status_code == 401
    assert store.list_accounts() == []


def test_settings_must_be_complete():
    with pytest.raises(ValueError, match="GITHUB"):
        Settings(github_client_id="x")
    with pytest.raises(ValueError, match="PADDLE"):
        Settings(github_client_id="x", github_client_secret="x", paddle_price_id="x")


def test_accounts_are_off_by_default(tmp_path):
    client = TestClient(create_app(Settings(db_path=str(tmp_path / "o.db"))))
    assert client.get("/app").status_code == 404
    assert "/app" not in client.get("/").text


def test_token_survives_upgrade(tmp_path):
    import sqlite3

    path = str(tmp_path / "old.db")
    db = sqlite3.connect(path)
    for statements in MIGRATIONS[:3]:
        for statement in statements:
            db.execute(statement)
    db.execute("PRAGMA user_version = 3")
    digest = hashlib.sha256(b"sp_old").hexdigest()
    db.execute("INSERT INTO tokens VALUES ('ci', ?, 'read', '2026')", (digest,))
    db.commit()
    db.close()
    found = Store(path).find_token("sp_old")
    assert found == {"scope": "read", "account_id": None, "suspended": 0}


def test_invite_only(settings, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SHORTPY_DB", settings.db_path)
    settings = dataclasses.replace(settings, signups="invite")
    app = create_app(settings, http=httpx.Client(transport=httpx.MockTransport(github)))
    store = Store(settings.db_path)

    def sign_in(login):
        browser = TestClient(app, base_url=BASE, follow_redirects=False)
        location = browser.get("/app/login").headers["location"]
        state = parse_qs(urlsplit(location).query)["state"][0]
        return browser, browser.get("/app/callback", params={"code": login, "state": state})

    browser, response = sign_in("alice")
    assert response.status_code == 403
    assert "alice hasn't been invited" in response.text
    assert "shortpy_session" not in browser.cookies
    assert store.list_accounts() == []

    assert main(["account", "invite", "@Alice"]) == 0
    assert main(["account", "list"]) == 0
    assert capsys.readouterr().out == "alice\tinvited\n"
    browser, response = sign_in("alice")
    assert response.status_code == 303
    assert "Your links" in browser.get("/app").text
    # The invite is used up, but the account can still sign in.
    assert store.list_invites() == []
    assert sign_in("alice")[1].status_code == 303
    # Taking over the username doesn't give access.
    assert store.sign_in(99, "alice", invite_only=True) is None

    assert main(["account", "invite", "bob"]) == 0
    assert main(["account", "uninvite", "bob"]) == 0
    assert main(["account", "uninvite", "bob"]) == 1
    assert main(["account", "invite", "not a name"]) == 1
    assert sign_in("bob")[1].status_code == 403


def test_signups_setting(monkeypatch):
    assert Settings().signups == "invite"
    monkeypatch.setenv("SHORTPY_SIGNUPS", "open")
    assert Settings.from_env().signups == "open"
    with pytest.raises(ValueError, match="SIGNUPS"):
        Settings(signups="everyone")


def test_change_destination(app, alice, sign_in, anon):
    post(alice, "/app/links", url="https://example.com", slug="mine")
    new = {"slug": "mine", "url": "https://example.org"}
    assert post(sign_in("bob"), "/app/links/update", **new).status_code == 404
    assert anon.get("/mine").headers["location"] == "https://example.com"
    assert post(alice, "/app/links/update", slug="mine", url="nope").status_code == 422
    assert post(alice, "/app/links/update", slug="new", url=new["url"]).status_code == 404
    assert post(alice, "/app/links/update", **new).status_code == 200
    assert anon.get("/mine").headers["location"] == "https://example.org"


def test_mistakes_keep_what_was_typed(alice):
    page = post(alice, "/app/links", url="https://example.com/x", slug="api").text
    assert 'value="https://example.com/x"' in page and 'value="api"' in page


def test_pasted_link_survives_sign_in(app):
    url = "https://example.com/talk?a=1&b=é"
    browser = TestClient(app, base_url=BASE, follow_redirects=False)
    assert 'action="/app"' in browser.get("/").text
    page = browser.get("/app", params={"url": url}).text
    login = unescape(re.search(r'href="(/app/login[^"]*)"', page)[1])
    state = parse_qs(urlsplit(browser.get(login).headers["location"]).query)["state"][0]
    response = browser.get("/app/callback", params={"code": "alice", "state": state})
    location = response.headers["location"]
    assert location.startswith("/app?url=")
    assert f'value="{escape(url)}"' in browser.get(location).text
    # Nothing is created until the form is sent.
    assert "No links yet" in browser.get("/app").text


@pytest.mark.parametrize(
    "url", ["javascript:alert(1)", "//evil.example", "https://x/" + "a" * 2048]
)
def test_unusable_pasted_links_are_dropped(app, alice, url):
    browser = TestClient(app, base_url=BASE, follow_redirects=False)
    assert "/app/login?url" not in browser.get("/app", params={"url": url}).text
    assert url not in alice.get("/app", params={"url": url}).text
