import os
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings, get_settings
from app.db.migrate import migrate
from app.documents.embeddings import EMBEDDING_DIMENSIONS, EmbeddingError, OpenAIEmbeddings
from app.documents.repository import DocumentRepository
from app.main import create_app
from app.schemas.document import DocumentCreate


def vector(first: float, second: float) -> list[float]:
    return [first, second] + [0.0] * (EMBEDDING_DIMENSIONS - 2)


def test_embedding_results_follow_input_order(monkeypatch):
    first = vector(1, 0)
    second = vector(0, 1)

    def post(url, *, headers, json, timeout):
        assert url == "https://api.openai.com/v1/embeddings"
        assert json["input"] == ["first", "second"]
        assert json["dimensions"] == EMBEDDING_DIMENSIONS
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"data": [{"index": 1, "embedding": second}, {"index": 0, "embedding": first}]},
        )

    monkeypatch.setattr(httpx, "post", post)
    assert OpenAIEmbeddings("test-key").embed(["first", "second"]) == [first, second]


def test_search_requires_configuration_and_valid_input():
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        database_url=SecretStr("unused"), openai_api_key=SecretStr("")
    )
    with TestClient(app) as client:
        path = "/api/v1/documents/search"
        assert client.post(path, json={"query": " "}).status_code == 422
        assert client.post(path, json={"query": "test", "limit": 51}).status_code == 422
        response = client.post(path, json={"query": "test"})
        assert response.status_code == 503
        assert response.json()["detail"] == "Semantic search is not configured"


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="PostgreSQL test database not set")
def test_search_ingestion_rollback_and_backfill(monkeypatch):
    url = os.environ["TEST_DATABASE_URL"]
    migrate(url)
    suffix = uuid4()
    legacy_title = f"Legacy {suffix}"
    new_title = f"New {suffix}"
    failed_title = f"Failed {suffix}"
    calls = []

    def embed(self, texts):
        calls.extend(texts)
        if "unavailable" in texts:
            raise EmbeddingError("Embedding service is unavailable")
        return [vector(0, 1) if text == "FastAPI" else vector(1, 0) for text in texts]

    monkeypatch.setattr(OpenAIEmbeddings, "embed", embed)
    legacy, _ = DocumentRepository(url).ingest(
        DocumentCreate(title=legacy_title, content="FastAPI")
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        database_url=SecretStr(url), openai_api_key=SecretStr("test-key")
    )
    try:
        with TestClient(app) as client:
            documents = "/api/v1/documents"
            search = f"{documents}/search"
            payload = {"title": new_title, "content": "PostgreSQL"}
            result = client.post(documents, json=payload)
            assert result.status_code == 201, result.text
            new_id = result.json()["id"]
            assert client.post(documents, json=payload).status_code == 200
            assert calls == ["PostgreSQL"]

            failed = client.post(documents, json={"title": failed_title, "content": "unavailable"})
            assert failed.status_code == 503
            with psycopg.connect(url) as connection:
                assert (
                    connection.execute(
                        "SELECT 1 FROM documents WHERE title = %s", (failed_title,)
                    ).fetchone()
                    is None
                )

            query = {"query": "FastAPI", "limit": 2}
            assert [hit["document_id"] for hit in client.post(search, json=query).json()] == [
                new_id
            ]

            store = DocumentRepository(url, OpenAIEmbeddings("test-key"))
            assert store.backfill_batch() == 1
            assert store.backfill_batch() == 0
            found = client.post(search, json=query)
            assert found.status_code == 200, found.text
            assert found.json() == [
                {
                    "document_id": str(legacy.id),
                    "title": legacy_title,
                    "position": 0,
                    "content": "FastAPI",
                    "score": 1.0,
                },
                {
                    "document_id": new_id,
                    "title": new_title,
                    "position": 0,
                    "content": "PostgreSQL",
                    "score": 0.0,
                },
            ]
    finally:
        with psycopg.connect(url) as connection:
            connection.execute(
                "DELETE FROM documents WHERE title = ANY(%s)",
                ([legacy_title, new_title, failed_title],),
            )
