import pytest
from fastapi.testclient import TestClient
from pytn_server.brands import BRANDS
from pytn_server.cli import main
from pytn_server.config import Settings
from pytn_server.validation import check_slug
from test_accounts import app, post, settings, sign_in, store, token_client  # noqa: F401

URL = "https://example.com/"


@pytest.fixture
def alice(sign_in):  # noqa: F811
    return sign_in("alice")


@pytest.fixture
def cli(settings, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYTN_DB", settings.db_path)
    return lambda *args: main(["brand", *args])


def test_every_built_in_name_could_be_a_link():
    assert len(BRANDS) > 2500
    for name in BRANDS.values():
        assert check_slug(name) == name


@pytest.mark.parametrize("slug", ["openai", "OpenAI", "open-ai", "Open_AI", "0penai", "openal"])
def test_accounts_cannot_take_brand_names(app, alice, slug):  # noqa: F811
    api = token_client(app, alice)
    for response in (
        api.post("/api/links", json={"url": URL, "slug": slug}),
        api.put(f"/api/links/{slug}", json={"url": URL}),
        api.post("/api/sync", json={"source": "s", "links": {"mine": URL, slug: URL}}),
    ):
        assert response.status_code == 403
        assert "https://sho.rt/brands" in response.json()["detail"]
    assert api.get("/api/links").json() == []
    page = post(alice, "/app/links", url=URL, slug=slug)
    assert page.status_code == 422
    assert "reserved for the brand" in page.text and 'href="/brands">Is it' in page.text


def test_similar_names_are_fine(app, alice):  # noqa: F811
    api = token_client(app, alice)
    for slug in ("openai-talk", "my-github", "docs", "json", "make", "poetry"):
        assert api.post("/api/links", json={"url": URL, "slug": slug}).status_code == 201


def test_operator_can_use_any_name(app):  # noqa: F811
    api = TestClient(app, headers={"Authorization": "Bearer test-admin-token"})
    assert api.post("/api/links", json={"url": URL, "slug": "openai"}).status_code == 201


def test_owner_gets_the_name(app, alice, sign_in, cli, capsys):  # noqa: F811
    bob = token_client(app, sign_in("bob"))
    owner = token_client(app, alice)
    assert cli("grant", "OpenAI", "nobody") == 1
    assert "have them sign in first" in capsys.readouterr().err
    assert cli("grant", "OpenAI", "@Alice") == 0
    assert bob.post("/api/links", json={"url": URL, "slug": "openai"}).status_code == 403
    assert owner.post("/api/links", json={"url": URL, "slug": "openai"}).status_code == 201
    assert owner.put("/api/links/Open-AI", json={"url": URL}).status_code == 200
    cli("list")
    assert "openai\talice" in capsys.readouterr().out

    # Taking the name back stops new links, and existing ones stay editable.
    assert cli("reserve", "openai") == 0
    assert owner.put("/api/links/openai", json={"url": URL + "new"}).status_code == 200
    assert owner.put("/api/links/OPENAI", json={"url": URL}).status_code == 403


def test_deleting_the_owner_keeps_the_name_reserved(app, alice, sign_in, cli):  # noqa: F811
    cli("grant", "openai", "alice")
    assert post(alice, "/app/delete-account", confirm="alice").status_code == 303
    again = token_client(app, sign_in("alice"))
    assert again.post("/api/links", json={"url": URL, "slug": "openai"}).status_code == 403


def test_reserve_and_release(app, alice, cli):  # noqa: F811
    api = token_client(app, alice)
    assert cli("reserve", "Acme") == 0
    assert cli("release", "medium") == 0
    assert cli("reserve", "not a slug") == 1
    assert api.post("/api/links", json={"url": URL, "slug": "ac-me"}).status_code == 403
    assert api.post("/api/links", json={"url": URL, "slug": "medium"}).status_code == 201
    names = alice.get("/brands").text.split('names">')[1].split("<")[0].split(", ")
    assert "acme" in names and "openai" in names and "medium" not in names


def test_random_slugs_skip_brand_names(alice, store, monkeypatch):  # noqa: F811
    letters = iter("githubabcdef")
    monkeypatch.setattr("pytn_server.store.secrets.choice", lambda _: next(letters))
    assert store.create_link(URL, None, 1)["slug"] == "abcdef"


def test_brands_page(app, settings):  # noqa: F811
    from dataclasses import replace

    from pytn_server.app import create_app

    page = TestClient(app).get("/brands")
    assert page.status_code == 200 and "whoever runs this server" in page.text
    shown = TestClient(create_app(replace(settings, abuse_contact="abuse@sho.rt"))).get("/brands")
    assert "mailto:abuse@sho.rt?" in shown.text
    both = replace(settings, abuse_contact="abuse@sho.rt", brand_contact="brands@sho.rt")
    assert "mailto:brands@sho.rt?" in TestClient(create_app(both)).get("/brands").text
    plain = Settings("https://sho.rt", settings.db_path)
    site = TestClient(create_app(plain))
    assert site.get("/brands").status_code == 404 and 'href="/brands"' not in site.get("/").text
