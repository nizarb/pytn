import re

import pytest
from fastapi.testclient import TestClient
from pytn_server.app import create_app
from pytn_server.config import Settings

HTML = {"Accept": "text/html,*/*"}


def test_site_uses_its_own_name(anon):
    home = anon.get("/").text
    assert "<title>sho.rt: short links" in home
    assert anon.get("/api/openapi.json").json()["info"]["title"] == "sho.rt API"


def test_assets(anon):
    home = anon.get("/")
    paths = set(re.findall(r'(?:src|href)="(/-/[^"]+)"', home.text))
    assert len(paths) == 3
    for path in paths:
        response = anon.get(path)
        assert response.status_code == 200
        assert "immutable" in response.headers["cache-control"]
    assert anon.get("/-/../app.py").status_code == 404
    assert "script-src 'self'" in home.headers["content-security-policy"]
    # The policy would block these.
    assert " style=" not in home.text and "<script>" not in home.text


@pytest.mark.parametrize(
    ("path", "status", "text"),
    [
        ("/nope", 404, "This link doesn&#39;t exist"),
        ("/a/b/c", 404, "This link doesn&#39;t exist"),
        ("/p/demo/changelog", 404, "See demo on PyPI"),
        ("/p/missing/docs", 404, "Package not found on PyPI."),
        ("/p/broken/docs", 502, "Could not reach PyPI"),
    ],
)
def test_error_pages(anon, path, status, text):
    page = anon.get(path, headers=HTML)
    assert page.status_code == status
    assert page.headers["content-type"].startswith("text/html")
    assert text in page.text
    # Programs still get JSON.
    assert "detail" in anon.get(path).json()


def test_api_errors_stay_json(anon):
    response = anon.get("/api/links", headers=HTML)
    assert response.json()["detail"] == "missing or invalid token"
    assert response.headers["www-authenticate"] == "Bearer"


def test_disabled_link_page(api, anon, app, tmp_path):
    from pytn_server.store import Store

    api.put("/api/links/x", json={"url": "https://example.com"})
    Store(str(tmp_path / "test.db")).set_disabled("x", True)
    page = anon.get("/x", headers=HTML)
    assert page.status_code == 410
    assert "example.com" not in page.text


def test_api_docs_use_no_other_sites(anon):
    page = anon.get("/api/docs")
    assert page.status_code == 200
    assert "http" not in re.sub(r"<!doctype html>", "", page.text)
    paths = re.findall(r'(?:src|href)="(/-/[^"]+)"', page.text)
    assert len(paths) == 4
    assert all(anon.get(path).status_code == 200 for path in paths)
    policy = page.headers["content-security-policy"]
    assert "default-src 'none'" in policy and "http" not in policy


def test_privacy_and_terms(tmp_path):
    table = "| A | B |\n|---|---|\n| é | <script>x</script> |\n"
    (tmp_path / "p.md").write_text(f"# Privacy\n\n{table}", encoding="utf-8")
    (tmp_path / "t.md").write_text("# Terms\n")
    settings = Settings(
        "https://sho.rt",
        str(tmp_path / "test.db"),
        privacy_file=str(tmp_path / "p.md"),
        terms_file=str(tmp_path / "t.md"),
        github_client_id="id",
        github_client_secret="secret",
    )
    client = TestClient(create_app(settings))
    page = client.get("/privacy").text
    assert "<td>é</td>" in page and "<script>x" not in page
    assert "<title>Terms of use - sho.rt</title>" in client.get("/terms").text
    for path in ("/", "/app"):
        assert 'href="/privacy"' in client.get(path).text
        assert 'href="/terms"' in client.get(path).text


def test_no_privacy_or_terms_by_default(anon, api):
    assert anon.get("/privacy").status_code == 404
    assert "/privacy" not in anon.get("/").text
    # Reserved, so nobody can pose as the site's own pages.
    body = {"url": "https://example.com"}
    assert api.put("/api/links/privacy", json=body).status_code == 422


def test_missing_document_stops_the_server(tmp_path):
    with pytest.raises(FileNotFoundError):
        create_app(Settings(db_path=str(tmp_path / "t.db"), terms_file=str(tmp_path / "no.md")))
