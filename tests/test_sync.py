import sqlite3

import pytest
from shortpy import ShortpyError
from shortpy.linkfile import read_links
from shortpy_server.store import MIGRATIONS, Store


def sync(api, links, **options):
    return api.post("/api/sync", json={"source": "repo", "links": links, **options})


def test_sync_lifecycle(api, anon):
    first = {"a": "https://example.com/a", "b": "https://example.com/b"}
    assert sync(api, first, dry_run=True).json()["created"] == ["a", "b"]
    assert api.get("/api/links").json() == []
    assert sync(api, first).json()["created"] == ["a", "b"]
    anon.get("/a")
    second = {"a": "https://example.com/new"}
    result = sync(api, second).json()
    assert (result["updated"], result["orphaned"], result["deleted"]) == (["a"], ["b"], [])
    assert api.get("/api/links/a").json()["clicks"] == 1
    assert anon.get("/b").status_code == 302
    assert sync(api, second, prune=True).json()["deleted"] == ["b"]
    assert anon.get("/b").status_code == 404


def test_sync_conflicts_change_nothing(api, anon):
    api.put("/api/links/manual", json={"url": "https://example.com/1"})
    links = {"new": "https://example.com", "manual": "https://example.com/2"}
    response = sync(api, links)
    assert response.status_code == 409
    assert "manual" in response.json()["detail"]
    assert anon.get("/new").status_code == 404
    # The same destination is adopted, and then belongs to this source only.
    assert sync(api, {"manual": "https://example.com/1"}).json()["unchanged"] == ["manual"]
    other = {"source": "other", "links": {"manual": "https://example.com/1"}}
    assert api.post("/api/sync", json=other).status_code == 409


def test_sync_prune_leaves_other_links(api):
    api.put("/api/links/manual", json={"url": "https://example.com/1"})
    sync(api, {"a": "https://example.com"})
    assert sync(api, {}, prune=True).json()["deleted"] == ["a"]
    assert [link["slug"] for link in api.get("/api/links").json()] == ["manual"]


def test_sync_rejects_bad_entries(api, anon):
    response = sync(api, {"ok": "https://example.com", "api": "https://example.com", "x": "nope"})
    assert response.status_code == 422
    assert "api:" in response.json()["detail"] and "x:" in response.json()["detail"]
    assert anon.post("/api/sync", json={"source": "a", "links": {}}).status_code == 401


def test_read_links(tmp_path):
    path = tmp_path / "links.yaml"
    path.write_text("links:\n  on: https://example.com\n  2024: https://example.org\n")
    assert read_links(str(path)) == {"on": "https://example.com", "2024": "https://example.org"}
    path.write_text("links:\n")
    assert read_links(str(path)) == {}


@pytest.mark.parametrize(
    "text", ["", "a: b", "links: [a]", "links: {a: {b: c}}", "links: {a: x, a: y}", "links: {"]
)
def test_read_links_rejects(tmp_path, text):
    path = tmp_path / "links.yaml"
    path.write_text(text)
    with pytest.raises(ShortpyError):
        read_links(str(path))


def test_upgrade_from_first_schema(tmp_path):
    path = str(tmp_path / "old.db")
    db = sqlite3.connect(path)
    for statement in MIGRATIONS[0]:
        db.execute(statement)
    db.execute("INSERT INTO links (slug, url, created_at) VALUES ('a', 'https://e.com', '2026')")
    db.commit()
    db.close()
    assert Store(path).get_link("a")["url"] == "https://e.com"
    assert Store(path).get_link("a")["clicks"] == 0
