import shortpy
import shortpy_server
from shortpy.client import DEFAULT_SERVER, Client


def test_versions_match():
    assert shortpy.__version__ == shortpy_server.__version__


def test_client_defaults_to_pytn(monkeypatch):
    monkeypatch.delenv("SHORTPY_URL", raising=False)
    assert Client().server == DEFAULT_SERVER == "https://py.tn"
