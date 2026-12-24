import threading
import time

import pytest
import uvicorn
from conftest import TOKEN
from shortpy import Client, ShortpyError
from shortpy.cli import main


@pytest.fixture
def server(app):
    instance = uvicorn.Server(uvicorn.Config(app, port=0, log_level="warning"))
    thread = threading.Thread(target=instance.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not instance.started:
        assert time.monotonic() < deadline, "server did not start"
        time.sleep(0.01)
    port = instance.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    instance.should_exit = True
    thread.join(10)


def test_client(server):
    client = Client(server, TOKEN)
    assert client.shorten("https://example.com", "a")["short_url"] == "https://sho.rt/a"
    assert client.put("a", "https://example.org")["url"] == "https://example.org"
    assert client.get("a")["clicks"] == 0
    assert len(client.list()) == 1
    client.delete("a")
    with pytest.raises(ShortpyError, match="not found") as error:
        client.get("a")
    assert error.value.status == 404


def test_cli(server, monkeypatch, capsys):
    monkeypatch.setenv("SHORTPY_URL", server)
    monkeypatch.setenv("SHORTPY_TOKEN", TOKEN)
    assert main(["shorten", "https://example.com", "--slug", "docs"]) == 0
    assert capsys.readouterr().out == "https://sho.rt/docs\n"
    assert main(["list"]) == 0
    assert "https://example.com" in capsys.readouterr().out
    assert main(["shorten", "nope"]) == 1
    assert "http://" in capsys.readouterr().err


def test_unreachable():
    with pytest.raises(ShortpyError, match="could not use"):
        Client("http://127.0.0.1:1", timeout=1).list()


def test_cli_sync(server, monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("SHORTPY_URL", server)
    monkeypatch.setenv("SHORTPY_TOKEN", TOKEN)
    path = tmp_path / "links.yaml"
    path.write_text("links:\n  a: https://example.com\n")
    assert main(["sync", str(path), "--dry-run"]) == 0
    assert "would be created: a" in capsys.readouterr().out
    assert main(["sync", str(path)]) == 0
    assert "created: a" in capsys.readouterr().out
    path.write_text("links:\n")
    assert main(["sync", str(path), "--prune"]) == 0
    assert "deleted: a" in capsys.readouterr().out
