import dataclasses

import pytest
from fastapi.testclient import TestClient
from shortpy_server.app import create_app
from shortpy_server.cli import main
from shortpy_server.config import Settings
from shortpy_server.ratelimit import RateLimiter, client_key
from shortpy_server.store import Store
from shortpy_server.validation import normalize_host, parse_domain_list
from starlette.requests import Request


@pytest.fixture
def store(app, tmp_path):
    return Store(str(tmp_path / "test.db"))


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/x",
        "https://a.b.EVIL.example./x",
        "https://ｅvil.example",
        "https://evil。example",
        "http://3221226219/",
        "http://0xc0.0.2.0353/",
        "http://192.0.2.235",
    ],
)
def test_blocked_destinations(api, store, url):
    store.block_domain("evil.example")
    store.block_domain("192.0.2.235")
    response = api.post("/api/links", json={"url": url})
    assert response.status_code == 422
    assert "blocked" in response.json()["detail"]
    assert api.put("/api/links/x", json={"url": url}).status_code == 422
    body = {"source": "s", "links": {"x": url}}
    assert api.post("/api/sync", json=body).status_code == 422


def test_similar_domains_are_allowed(api, store):
    store.block_domain("evil.example")
    assert api.post("/api/links", json={"url": "https://notevil.example"}).status_code == 201


@pytest.mark.parametrize("url", ["https://%65vil.example", "https://a..b", "http://1.2.3.4.5"])
def test_bad_hosts(api, url):
    assert api.post("/api/links", json={"url": url}).status_code == 422


def test_normalize_host():
    assert normalize_host("Bücher.example") == "xn--bcher-kva.example"
    assert normalize_host("0:0::1") == "::1"
    assert normalize_host("under_score.example") == "under_score.example"


def test_blocking_stops_existing_links(api, anon, store):
    api.put("/api/links/x", json={"url": "https://www.later.example"})
    assert anon.get("/x").status_code == 302
    store.block_domain("later.example")
    assert anon.get("/x").status_code == 410
    store.unblock_domain("later.example")
    assert anon.get("/x").status_code == 302


def test_blocked_package_target(anon, store):
    store.block_domain("demo.example")
    assert anon.get("/p/demo/docs").status_code == 404
    assert anon.get("/p/demo/source").status_code == 302


def test_disabled_link_cannot_be_reused(api, anon, store):
    body = {"source": "s", "links": {"x": "https://example.com"}}
    api.post("/api/sync", json=body)
    assert store.set_disabled("x", True)
    assert anon.get("/x").status_code == 410
    assert api.delete("/api/links/x").status_code == 409
    pruned = api.post("/api/sync", json={"source": "s", "links": {}, "prune": True}).json()
    assert (pruned["deleted"], pruned["orphaned"]) == ([], ["x"])
    api.put("/api/links/x", json={"url": "https://example.org"})
    assert anon.get("/x").status_code == 410
    store.set_disabled("x", False)
    assert anon.get("/x").status_code == 302


def test_parse_domain_list():
    text = "# c\n0.0.0.0 a.example # x\n127.0.0.1 localhost\nb.example\nhttps://c.example/x\ncom\n"
    assert parse_domain_list(text) == {"a.example", "b.example"}


def test_blocklist_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SHORTPY_DB", str(tmp_path / "cli.db"))
    feed = tmp_path / "feed.txt"
    feed.write_text("a.example\nb.example\n")
    load = ["blocklist", "import", str(feed), "--source", "feed"]
    assert main(["blocklist", "add", "Manual.example"]) == 0
    assert main(load) == 0
    feed.write_text("<html>error</html>")
    assert main(load) == 1
    capsys.readouterr()
    assert main(["blocklist", "list"]) == 0
    assert capsys.readouterr().out == "manual.example\n# feed: 2 domains\n"
    assert main(["blocklist", "remove", "manual.example"]) == 0
    assert main(["blocklist", "remove", "manual.example"]) == 1
    assert main(["blocklist", "add", "https://x.example/"]) == 1
    assert main(["link", "disable", "nope"]) == 1


def test_rate_limits(tmp_path):
    settings = Settings(db_path=str(tmp_path / "r.db"), rate_redirects=2, rate_api=1)
    anon = TestClient(create_app(settings), follow_redirects=False)
    assert [anon.get("/x").status_code for _ in range(3)] == [404, 404, 429]
    assert int(anon.get("/x").headers["retry-after"]) in range(1, 31)
    assert [anon.get("/api/links").status_code for _ in range(2)] == [401, 429]
    off = dataclasses.replace(settings, rate_redirects=0)
    anon = TestClient(create_app(off), follow_redirects=False)
    assert {anon.get("/x").status_code for _ in range(400)} == {404}


def test_limiter_refills(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("shortpy_server.ratelimit.time.monotonic", lambda: now[0])
    limiter = RateLimiter()
    limiter.check("g", "a", 1)
    with pytest.raises(Exception, match="too many"):
        limiter.check("g", "a", 1)
    limiter.check("g", "b", 1)
    now[0] += 60
    limiter.check("g", "a", 1)


def test_client_key():
    def key(host):
        return client_key(Request({"type": "http", "client": (host, 1)}))

    assert key("2001:db8::1") == key("2001:db8::ffff") != key("2001:db8:0:1::1")
    assert key("::ffff:192.0.2.1") == key("192.0.2.1") == "192.0.2.1"


def test_allow_list(store):
    store.replace_blocklist("feed", {"good.example", "bad.host.example", "x.tld.example"})
    store.allow_domain("good.example")
    store.allow_domain("host.example")
    assert not store.is_blocked("good.example")
    assert not store.is_blocked("www.good.example")
    assert not store.is_blocked("host.example")
    # The most specific entry wins.
    assert store.is_blocked("bad.host.example")
    store.block_domain("evil.good.example")
    assert store.is_blocked("evil.good.example")
    store.replace_blocklist("feed", {"good.example"})
    assert not store.is_blocked("good.example")
    # The latest decision made by hand replaces the earlier one.
    store.block_domain("good.example")
    assert store.is_blocked("good.example")
    store.allow_domain("good.example")
    assert not store.is_blocked("good.example")
    assert store.disallow_domain("good.example")
    assert store.is_blocked("good.example")


def test_allow_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SHORTPY_DB", str(tmp_path / "cli.db"))
    feed = tmp_path / "feed.txt"
    feed.write_text("good.example\n")
    assert main(["blocklist", "import", str(feed), "--source", "feed"]) == 0
    assert main(["blocklist", "remove", "good.example"]) == 1
    assert "use 'allow'" in capsys.readouterr().err
    assert main(["blocklist", "allow", "good.example"]) == 0
    main(["blocklist", "list"])
    assert capsys.readouterr().out == "# feed: 1 domains\n# allowed: good.example\n"
    assert main(["blocklist", "disallow", "good.example"]) == 0
    assert main(["blocklist", "disallow", "good.example"]) == 1
    assert main(["blocklist", "add", "parent.example"]) == 0
    assert main(["blocklist", "allow", "parent.example"]) == 0
    assert main(["blocklist", "add", "parent.example"]) == 0
    assert main(["blocklist", "allow", "sub.parent.example"]) == 0
