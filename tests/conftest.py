import httpx
import pytest
from fastapi.testclient import TestClient
from shortpy_server.app import create_app
from shortpy_server.config import Settings
from shortpy_server.packages import PackageResolver

TOKEN = "test-admin-token"
PYPI = {
    "demo": {
        "project_urls": {
            "Documentation": "https://demo.example/docs",
            "Source Code": "https://git.example/demo",
            "Issues": "javascript:alert(1)",
        }
    }
}


@pytest.fixture
def pypi_calls():
    return []


@pytest.fixture
def app(tmp_path, pypi_calls):
    def pypi(request: httpx.Request) -> httpx.Response:
        name = request.url.path.split("/")[2]
        pypi_calls.append(name)
        if name == "broken":
            return httpx.Response(503)
        if name not in PYPI:
            return httpx.Response(404)
        return httpx.Response(200, json={"info": PYPI[name]})

    settings = Settings("https://sho.rt", str(tmp_path / "test.db"), TOKEN)
    return create_app(
        settings, PackageResolver(httpx.Client(transport=httpx.MockTransport(pypi)))
    )


@pytest.fixture
def anon(app):
    return TestClient(app, follow_redirects=False)


@pytest.fixture
def api(app):
    return TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}, follow_redirects=False)
