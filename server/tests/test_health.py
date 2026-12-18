from fastapi.testclient import TestClient

from enzo import __version__
from enzo.config import Settings
from enzo.gateway.app import create_app


def test_healthz_reports_version_and_env() -> None:
    client = TestClient(create_app(Settings(env="test")))

    resp = client.get("/healthz")

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "version": __version__, "env": "test"}


def test_no_api_docs_page_loads_scripts_from_elsewhere() -> None:
    client = TestClient(create_app(Settings(env="test")))
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
