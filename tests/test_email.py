import dataclasses
import re
import sqlite3

import pytest
from fastapi.testclient import TestClient
from pytn_server import mail
from pytn_server import store as store_module
from pytn_server.app import create_app
from pytn_server.cli import main
from pytn_server.config import Settings
from pytn_server.store import MIGRATIONS, Store

BASE = "https://sho.rt"
FORM = {"Origin": BASE}


class Outbox:
    def __init__(self):
        self.sent = []

    def send(self, to, subject, body):
        self.sent.append((to, subject, body))


@pytest.fixture
def outbox():
    return Outbox()


@pytest.fixture
def settings(tmp_path):
    return Settings(
        BASE,
        str(tmp_path / "test.db"),
        smtp_host="smtp.example",
        smtp_user="user",
        smtp_password="test-password",
        mail_from="sho.rt <login@sho.rt>",
    )


@pytest.fixture
def app(settings, outbox):
    return create_app(settings, mailer=outbox)


@pytest.fixture
def store(app, settings):
    return Store(settings.db_path)


@pytest.fixture
def browser(app):
    return TestClient(app, base_url=BASE, follow_redirects=False)


def ask(browser, email, **data):
    return browser.post("/app/email", data={"email": email, **data}, headers=FORM)


def token_in(outbox):
    return re.search(r"confirm\?token=([\w-]+)", outbox.sent[-1][2])[1]


def confirm(browser, token):
    return browser.post("/app/email/confirm", data={"token": token}, headers=FORM)


def test_invited_person_signs_up(browser, app, store, outbox):
    store.invite("Ana@Example.com")
    page = browser.get("/app").text
    assert "Email me a sign-in link" in page and "GitHub</a></p>\n" not in page
    assert ask(browser, " ANA@example.com ", url="https://example.com/a?b=1").status_code == 200
    assert outbox.sent[0][0] == "ana@example.com"
    token = token_in(outbox)
    # Opening the link, as a mail scanner would, doesn't use it up.
    for _ in range(2):
        opened = browser.get("/app/email/confirm", params={"token": token})
        assert "ana@example.com" in opened.text
        assert "pytn_session" not in browser.cookies
    response = confirm(browser, token)
    assert response.headers["location"] == "/app?url=https%3A%2F%2Fexample.com%2Fa%3Fb%3D1"
    assert "Your links" in browser.get("/app").text
    # It works once, and the invite is used up but the account stays.
    other = TestClient(app, base_url=BASE, follow_redirects=False)
    assert confirm(other, token).status_code == 400
    assert "pytn_session" not in other.cookies
    assert store.list_invites() == []
    ask(other, "ana@example.com")
    assert confirm(other, token_in(outbox)).status_code == 303
    assert len(store.list_accounts()) == 1


def test_uninvited_people_see_the_same_page(browser, store, outbox):
    store.invite("ana@example.com")
    known = ask(browser, "ana@example.com").text
    unknown = ask(browser, "eve@example.com").text
    assert unknown == known.replace("ana@", "eve@")
    assert [to for to, _, _ in outbox.sent] == ["ana@example.com"]


def test_withdrawn_invite(browser, store, outbox):
    store.invite("ana@example.com")
    ask(browser, "ana@example.com")
    store.uninvite("ana@example.com")
    assert confirm(browser, token_in(outbox)).status_code == 400
    assert store.list_accounts() == []


def test_open_signups(settings, outbox):
    app = create_app(dataclasses.replace(settings, signups="open"), mailer=outbox)
    browser = TestClient(app, base_url=BASE, follow_redirects=False)
    ask(browser, "new@example.com")
    assert confirm(browser, token_in(outbox)).status_code == 303


def test_links_expire(browser, store, outbox, monkeypatch):
    monkeypatch.setattr(store_module, "EMAIL_LINK_MINUTES", -1)
    store.invite("ana@example.com")
    ask(browser, "ana@example.com")
    token = token_in(outbox)
    assert browser.get("/app/email/confirm", params={"token": token}).status_code == 400
    assert confirm(browser, token).status_code == 400


def test_mailbox_flooding_is_limited(browser, store, outbox):
    store.invite("ana@example.com")
    statuses = [ask(browser, "ana@example.com").status_code for _ in range(6)]
    assert statuses == [200] * 5 + [429]
    assert len(outbox.sent) == 3


@pytest.mark.parametrize(
    "email",
    ["", "ana", "a@b", "a@b.com\nBcc: x@y.com", "a b@c.com", "<a@b.com>", "a@b.com,c@d.com"],
)
def test_bad_addresses(browser, outbox, email):
    assert ask(browser, email).status_code == 422
    assert outbox.sent == []


def test_other_sites_cannot_ask_or_confirm(browser, store, outbox):
    store.invite("ana@example.com")
    evil = {"Origin": "https://evil.example"}
    data = {"email": "ana@example.com"}
    assert browser.post("/app/email", data=data, headers=evil).status_code == 403
    ask(browser, "ana@example.com")
    data = {"token": token_in(outbox)}
    assert browser.post("/app/email/confirm", data=data, headers=evil).status_code == 403


def test_github_login_needs_github(browser):
    assert browser.get("/app/login").headers["location"] == "/app"


def test_cli(settings, store, monkeypatch, capsys):
    monkeypatch.setenv("PYTN_DB", settings.db_path)
    assert main(["account", "invite", "Ana@Example.com"]) == 0
    assert store.list_invites() == ["ana@example.com"]
    assert main(["account", "invite", "ana@"]) == 1


def test_settings_go_together():
    with pytest.raises(ValueError, match="PYTN_SMTP"):
        Settings(smtp_host="smtp.example")


def test_existing_accounts_are_kept(tmp_path):
    path = str(tmp_path / "old.db")
    db = sqlite3.connect(path)
    for statements in MIGRATIONS[:6]:
        for statement in statements:
            db.execute(statement)
    db.execute("INSERT INTO accounts VALUES (3, 30, 'ana', '2026-01-01', 1)")
    db.execute("INSERT INTO accounts VALUES (9, 90, 'gone', '2026-01-01', 0)")
    db.execute("DELETE FROM accounts WHERE id = 9")
    db.execute("PRAGMA user_version = 6")
    db.commit()
    db.close()
    store = Store(path)
    assert store.list_accounts()[0]["suspended"] == 1
    assert store.sign_in(30, "ana", invite_only=True) == 3
    # IDs of deleted accounts are never reused.
    assert store.sign_in(40, "bob") == 10


@pytest.mark.parametrize("port", [587, 465])
def test_mailer(settings, monkeypatch, port):
    calls = []

    class Server:
        def __init__(self, host, port, timeout, context=None):
            calls.append((host, port, context is not None))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def starttls(self, context):
            calls.append("starttls")

        def login(self, user, password):
            calls.append((user, password))

        def send_message(self, message):
            calls.append((message["To"], message["From"], message.get_content()))

    monkeypatch.setattr(mail.smtplib, "SMTP_SSL" if port == 465 else "SMTP", Server)
    mail.Mailer(dataclasses.replace(settings, smtp_port=port)).send("a@b.com", "Hi", "Body\n")
    encrypted = [("smtp.example", 465, True)] if port == 465 else [
        ("smtp.example", 587, False), "starttls"]
    assert calls == [
        *encrypted, ("user", "test-password"), ("a@b.com", '"sho.rt" <login@sho.rt>', "Body\n")]


def test_mail_failures_are_logged_without_details(settings, monkeypatch, caplog):
    def refuse(*args, **kwargs):
        raise OSError("secret detail")

    monkeypatch.setattr(mail.smtplib, "SMTP", refuse)
    mail.Mailer(settings).send("a@b.com", "Hi", "Body")
    assert "could not send" in caplog.text and "secret detail" not in caplog.text


def test_delete_account_asks_for_the_address(browser, store, outbox):
    store.invite("ana@example.com")
    ask(browser, "ana@example.com")
    confirm(browser, token_in(outbox))
    page = browser.post("/app/delete-account", data={"confirm": "ana"}, headers=FORM)
    assert page.status_code == 422
    assert "type ana@example.com exactly" in page.text and "GitHub username" not in page.text
    browser.post("/app/delete-account", data={"confirm": "Ana@example.com"}, headers=FORM)
    assert store.list_accounts() == []
