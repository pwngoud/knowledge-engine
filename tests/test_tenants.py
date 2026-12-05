import asyncio
import hashlib
import json
import os
from secrets import token_urlsafe
from uuid import uuid4

import httpx2
import psycopg
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from psycopg import sql
from psycopg.conninfo import make_conninfo
from pydantic import SecretStr

from app.core.config import Settings, get_settings
from app.db.migrate import migrate
from app.documents import answer_workflow
from app.documents.embeddings import EMBEDDING_DIMENSIONS, OpenAIEmbeddings
from app.documents.repository import DocumentRepository
from app.main import create_app
from app.mcp import server
from app.schemas.answer import AnswerResponse, Citation
from app.schemas.document import DocumentCreate, DocumentSearch


@pytest.mark.parametrize("keys_configured", [False, True])
def test_protected_routes_fail_closed(monkeypatch, keys_configured):
    keys = {"alpha": SecretStr(token_urlsafe(32))} if keys_configured else {}
    settings = Settings(app_env="production", tenant_api_keys=keys)
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setattr(server, "get_settings", lambda: settings)

    expected = 401 if keys_configured else 503
    with TestClient(app) as client:
        assert client.get("/api/v1/health").status_code == 200
        for headers in ({}, {"Authorization": "Bearer invalid"}):
            document = client.get(f"/api/v1/documents/{uuid4()}", headers=headers)
            mcp = client.post("/mcp", json={}, headers=headers)
            assert document.status_code == mcp.status_code == expected
            if keys_configured:
                assert document.headers["WWW-Authenticate"] == mcp.headers["WWW-Authenticate"]
                assert mcp.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="PostgreSQL test database not set")
def test_rest_and_mcp_isolate_document_access(monkeypatch):
    url = os.environ["TEST_DATABASE_URL"]
    migrate(url)
    suffix = uuid4().hex
    tenants = [f"alpha-{suffix}", f"beta-{suffix}"]
    keys = {tenant: SecretStr(token_urlsafe(32)) for tenant in tenants}
    headers = [{"Authorization": f"Bearer {keys[tenant].get_secret_value()}"} for tenant in tenants]
    settings = Settings(
        app_env="production",
        database_url=SecretStr(url),
        openai_api_key=SecretStr("mock"),
        tenant_api_keys=keys,
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setattr(server, "get_settings", lambda: settings)
    monkeypatch.setattr(
        OpenAIEmbeddings,
        "embed",
        lambda self, texts: [[1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 1) for _ in texts],
    )

    def answer_from_hits(question, hits, **kwargs):
        assert len(hits) == 1
        return AnswerResponse(
            answer="Details are available. [1]",
            citations=[Citation(id=1, **hits[0].model_dump(exclude={"score"}))],
        )

    monkeypatch.setattr(answer_workflow, "answer_question", answer_from_hits)
    payload = {"title": f"Shared title {suffix}", "content": "Engineering handbook"}
    documents = "/api/v1/documents"
    try:
        with TestClient(app) as client:
            first = client.post(documents, json=payload, headers=headers[0])
            second = client.post(documents, json=payload, headers=headers[1])
            assert first.status_code == second.status_code == 201
            alpha_id, beta_id = first.json()["id"], second.json()["id"]
            assert alpha_id != beta_id
            duplicate = client.post(documents, json=payload, headers=headers[0])
            assert duplicate.status_code == 200
            assert duplicate.json()["id"] == alpha_id
            assert client.get(f"{documents}/{alpha_id}", headers=headers[0]).status_code == 200
            assert client.get(f"{documents}/{beta_id}", headers=headers[0]).status_code == 404
            for mode in ("keyword", "semantic", "hybrid"):
                search = client.post(
                    f"{documents}/search",
                    json={"query": "handbook", "mode": mode},
                    headers=headers[0],
                )
                assert search.status_code == 200, search.text
                assert [hit["document_id"] for hit in search.json()] == [alpha_id]
            answer = client.post(
                "/api/v1/answers", json={"question": "handbook"}, headers=headers[0]
            )
            assert answer.status_code == 200, answer.text
            assert [citation["document_id"] for citation in answer.json()["citations"]] == [
                alpha_id
            ]

        async def exercise_mcp():
            async with (
                app.router.lifespan_context(app),
                httpx2.AsyncClient(
                    transport=httpx2.ASGITransport(app=app), headers=headers[1]
                ) as http_client,
                Client(
                    streamable_http_client("http://127.0.0.1:8000/mcp", http_client=http_client)
                ) as client,
            ):
                search = await client.call_tool("search_documents", {"query": "handbook"})
                assert not search.is_error
                assert [hit["document_id"] for hit in search.structured_content["hits"]] == [
                    beta_id
                ]
                answer = await client.call_tool("ask_question", {"question": "handbook"})
                assert not answer.is_error
                assert [
                    citation["document_id"] for citation in answer.structured_content["citations"]
                ] == [beta_id]

        asyncio.run(exercise_mcp())
    finally:
        with psycopg.connect(url) as connection:
            connection.execute("DELETE FROM documents WHERE tenant_id = ANY(%s)", (tenants,))


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="PostgreSQL test database not set")
def test_tenant_migration_preserves_legacy_data_and_scopes_backfill(monkeypatch):
    url = os.environ["TEST_DATABASE_URL"]
    migrate(url)
    schema = f"migration_{uuid4().hex}"
    scoped_url = make_conninfo(url, options=f"-c search_path={schema},public")
    document_id = uuid4()
    document = DocumentCreate(title="Handbook", content="Legacy handbook")
    identity = json.dumps([document.title, document.content], ensure_ascii=False)
    fingerprint = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    with psycopg.connect(url) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        with psycopg.connect(scoped_url) as connection:
            connection.execute(
                """
                CREATE TABLE documents (
                    id uuid PRIMARY KEY,
                    fingerprint char(64) NOT NULL UNIQUE,
                    title varchar(200) NOT NULL,
                    content text NOT NULL,
                    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE document_chunks (
                    document_id uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
                    position integer NOT NULL,
                    content text NOT NULL,
                    PRIMARY KEY (document_id, position)
                )
                """
            )
            connection.execute(
                "INSERT INTO documents (id, fingerprint, title, content) VALUES (%s, %s, %s, %s)",
                (document_id, fingerprint, document.title, document.content),
            )
            connection.execute(
                "INSERT INTO document_chunks VALUES (%s, 0, %s)", (document_id, document.content)
            )

        migrate(scoped_url)
        migrate(scoped_url)
        default_store = DocumentRepository(scoped_url)
        assert default_store.get(document_id).chunk_count == 1
        assert default_store.ingest(document)[1] is False
        other_store = DocumentRepository(scoped_url, tenant_id="other")
        _, created = other_store.ingest(document)
        assert created
        assert other_store.get(document_id) is None

        monkeypatch.setattr(
            OpenAIEmbeddings,
            "embed",
            lambda self, texts: [[1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 1) for _ in texts],
        )
        embedder = OpenAIEmbeddings("mock")
        assert DocumentRepository(scoped_url, embedder).backfill_batch() == 1
        search = DocumentSearch(query="handbook")
        assert DocumentRepository(scoped_url, embedder, tenant_id="other").search(search) == []
    finally:
        with psycopg.connect(url) as connection:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
