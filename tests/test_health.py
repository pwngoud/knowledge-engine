import psycopg
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings, get_settings
from app.main import create_app


def test_health() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


def test_openapi_includes_health() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/openapi.json")
        assert response.status_code == 200
        assert "/api/v1/health" in response.json()["paths"]
        assert "/api/v1/ready" in response.json()["paths"]


def test_readiness_requires_storage_configuration() -> None:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(database_url=None)
    with TestClient(app) as client:
        assert client.get("/api/v1/ready").status_code == 503
        assert client.get("/api/v1/health").status_code == 200


def test_readiness_handles_database_failure(monkeypatch) -> None:
    def unavailable(*args, **kwargs):
        raise psycopg.OperationalError("private connection details")

    monkeypatch.setattr(psycopg, "connect", unavailable)
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(database_url=SecretStr("mock"))
    with TestClient(app) as client:
        response = client.get("/api/v1/ready")
        assert response.status_code == 503
        assert response.json() == {"detail": "Document storage is not ready"}
