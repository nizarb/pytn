import pytest
from shortpy_server.store import Store


def test_create_follow_and_count(api, anon):
    created = api.post("/api/links", json={"url": "https://example.com/a?b=1", "slug": "hi"})
    assert created.status_code == 201
    assert created.json()["short_url"] == "https://sho.rt/hi"
    response = anon.get("/hi")
    assert response.status_code == 302
    assert response.headers["location"] == "https://example.com/a?b=1"
    assert anon.head("/hi").status_code == 302
    assert api.get("/api/links/hi").json()["clicks"] == 1


def test_random_slug_and_list(api):
    slug = api.post("/api/links", json={"url": "https://example.com"}).json()["slug"]
    assert len(slug) == 6
    assert [link["slug"] for link in api.get("/api/links").json()] == [slug]


def test_conflict_update_delete(api, anon):
    body = {"url": "https://example.com", "slug": "x"}
    api.post("/api/links", json=body)
    assert api.post("/api/links", json=body).status_code == 409
    assert api.put("/api/links/x", json={"url": "https://example.org"}).status_code == 200
    assert anon.get("/x").headers["location"] == "https://example.org"
    assert api.delete("/api/links/x").status_code == 204
    assert api.delete("/api/links/x").status_code == 404
    assert anon.get("/x").status_code == 404


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "example.com",
        "https://",
        "https://bank.example@evil.example",
        "https://example.com/a b",
        "https://example.com:notaport",
        "https://[broken",
        "https://sho.rt/loop",
        "https://SHO.RT:443/loop",
        "https://example.com/" + "a" * 2048,
    ],
)
def test_bad_urls(api, url):
    assert api.post("/api/links", json={"url": url}).status_code == 422


@pytest.mark.parametrize("slug", ["api", "P", "healthz", "", "-x", "a/b", "a.b", "a" * 65, "x\n"])
def test_bad_slugs(api, slug):
    body = {"url": "https://example.com", "slug": slug}
    assert api.post("/api/links", json=body).status_code == 422


def test_auth_and_scopes(app, anon, tmp_path):
    store = Store(str(tmp_path / "test.db"))
    headers = {"Authorization": f"Bearer {store.create_token('ci', 'read')}"}
    body = {"url": "https://example.com"}
    assert anon.get("/api/links").status_code == 401
    assert anon.post("/api/links", json=body).status_code == 401
    assert anon.get("/api/links", headers={"Authorization": "Bearer no"}).status_code == 401
    assert anon.get("/api/links", headers=headers).status_code == 200
    assert anon.post("/api/links", json=body, headers=headers).status_code == 403
    assert store.revoke_token("ci")
    assert anon.get("/api/links", headers=headers).status_code == 401


def test_package_links(anon, pypi_calls):
    assert anon.get("/p/My_Pkg").headers["location"] == "https://pypi.org/project/my-pkg/"
    assert pypi_calls == []
    assert anon.get("/p/demo/docs").headers["location"] == "https://demo.example/docs"
    assert anon.get("/p/Demo/source").headers["location"] == "https://git.example/demo"
    assert pypi_calls == ["demo"]


@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("/p/demo/changelog", 404),
        ("/p/demo/issues", 404),
        ("/p/demo/nonsense", 404),
        ("/p/missing/docs", 404),
        ("/p/-bad-/docs", 404),
        ("/p/broken/docs", 502),
    ],
)
def test_package_link_failures(anon, path, status):
    assert anon.get(path).status_code == status


def test_public_pages(anon):
    for path in ("/", "/healthz", "/api/docs", "/api/openapi.json"):
        assert anon.get(path).status_code == 200


def test_head_for_uptime_monitors(anon):
    assert anon.head("/healthz").status_code == 200
    assert anon.head("/").status_code == 200
