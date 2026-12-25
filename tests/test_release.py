import pytn_cli
import pytn_server
from pytn_cli.client import DEFAULT_SERVER, Client


def test_versions_match():
    assert pytn_cli.__version__ == pytn_server.__version__


def test_client_defaults_to_pytn(monkeypatch):
    monkeypatch.delenv("PYTN_URL", raising=False)
    assert Client().server == DEFAULT_SERVER == "https://py.tn"
