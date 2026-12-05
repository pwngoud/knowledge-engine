import os
from datetime import UTC, datetime
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.v1.documents import repository
from app.core.config import Settings, get_settings
from app.db.migrate import migrate
from app.documents.chunking import chunk_text
from app.main import create_app
from app.schemas.document import DocumentCreate, DocumentSummary


class MemoryRepository:
    def __init__(self):
        self.documents = {}

    def ingest(self, document: DocumentCreate):
        key = (document.title, document.content)
        if key in self.documents:
            return self.documents[key], False
        summary = DocumentSummary(
            id=uuid4(), title=document.title, chunk_count=1, created_at=datetime.now(UTC)
        )
        self.documents[key] = summary
        return summary, True

    def get(self, document_id):
        return next((item for item in self.documents.values() if item.id == document_id), None)


def test_chunk_overlap_and_boundaries():
    assert chunk_text("") == []
    assert chunk_text("12345", size=5, overlap=2) == ["12345"]
    assert chunk_text("12345678", size=5, overlap=2) == ["12345", "45678"]
    with pytest.raises(ValueError):
        chunk_text("text", size=5, overlap=5)


def test_document_http_contract():
    app = create_app()
    store = MemoryRepository()
    app.dependency_overrides[repository] = lambda: store
    with TestClient(app) as client:
        first = client.post("/api/v1/documents", json={"title": "  Test  ", "content": "Hello"})
        assert first.status_code == 201
        item = first.json()
        assert item["title"] == "Test"
        duplicate = client.post("/api/v1/documents", json={"title": "Test", "content": " Hello "})
        assert duplicate.status_code == 200
        assert duplicate.json() == item
        assert client.get(f"/api/v1/documents/{item['id']}").json() == item
        assert client.get(f"/api/v1/documents/{uuid4()}").status_code == 404
        assert client.get("/api/v1/documents/not-a-uuid").status_code == 422


@pytest.mark.parametrize("content", ["   ", "a" * 100_001, "bad\0text"])
def test_invalid_text_is_rejected(content):
    app = create_app()
    app.dependency_overrides[repository] = MemoryRepository
    with TestClient(app) as client:
        response = client.post("/api/v1/documents", json={"title": "Test", "content": content})
    assert response.status_code == 422


def test_missing_database_does_not_break_liveness():
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(database_url=None)
    with TestClient(app) as client:
        response = client.post("/api/v1/documents", json={"title": "Test", "content": "Valid"})
        assert response.status_code == 503
        assert client.get("/api/v1/health").status_code == 200


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="PostgreSQL test database not set")
def test_postgres_ingestion_end_to_end():
    url = os.environ["TEST_DATABASE_URL"]
    migrate(url)
    migrate(url)

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        database_url=SecretStr(url), openai_api_key=SecretStr("")
    )
    title = f"Integration {uuid4()}"
    content = "FastAPI enables stable HTTP integrations. " * 50 + "End."
    payload = {"title": title, "content": content}
    with TestClient(app) as client:
        assert client.get("/api/v1/ready").json() == {"status": "ok"}
        first = client.post("/api/v1/documents", json=payload)
        assert first.status_code == 201, first.text
        item = first.json()
        try:
            assert item["chunk_count"] == len(chunk_text(content))
            duplicate = client.post("/api/v1/documents", json=payload)
            assert duplicate.status_code == 200
            assert duplicate.json() == item
            assert client.get(f"/api/v1/documents/{item['id']}").json() == item
            with psycopg.connect(url) as connection:
                assert connection.execute(
                    "SELECT 1 FROM pg_extension WHERE extname = 'vector'"
                ).fetchone() == (1,)
                chunks = connection.execute(
                    """
                    SELECT content FROM document_chunks
                    WHERE document_id = %s ORDER BY position
                    """,
                    (item["id"],),
                ).fetchall()
                assert chunks == [(chunk,) for chunk in chunk_text(content)]
        finally:
            with psycopg.connect(url) as connection:
                connection.execute("DELETE FROM documents WHERE id = %s", (item["id"],))
