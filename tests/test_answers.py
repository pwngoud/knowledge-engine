import json
import os
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.v1.documents import repository
from app.core.config import Settings, get_settings
from app.db.migrate import migrate
from app.documents.embeddings import EMBEDDING_DIMENSIONS, OpenAIEmbeddings
from app.documents.repository import DocumentRepository
from app.main import create_app
from app.schemas.document import DocumentCreate, SearchHit


def answer_response(url, statements):
    return httpx.Response(
        200,
        request=httpx.Request("POST", url),
        json={
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [
                        {
                            "type": "output_text",
                            "text": json.dumps({"statements": statements}),
                        }
                    ],
                }
            ],
        },
    )


def test_answers_skip_generation_when_retrieval_is_empty(monkeypatch):
    modes = []

    class EmptyRepository:
        def search(self, request):
            modes.append(request.mode)
            return []

    def unexpected_request(*args, **kwargs):
        pytest.fail("No model request is needed without source chunks")

    monkeypatch.setattr(httpx, "post", unexpected_request)
    app = create_app()
    app.dependency_overrides[repository] = EmptyRepository
    app.dependency_overrides[get_settings] = lambda: Settings(openai_api_key=SecretStr("test"))
    with TestClient(app) as client:
        response = client.post("/api/v1/answers", json={"question": "What is known?"})
        assert response.status_code == 200
        assert response.json() == {"answer": None, "citations": []}
    assert modes == ["hybrid", "keyword"]


def test_answers_broaden_retrieval_and_keep_original_question(monkeypatch):
    question = "Does installation include support?"
    document_id = uuid4()
    requests = []

    class KeywordFallback:
        def search(self, request):
            requests.append((request.mode, request.query))
            if request.mode == "hybrid":
                return []
            return [
                SearchHit(
                    document_id=document_id,
                    title="Service terms",
                    position=0,
                    content="Installation comes with phone support.",
                    score=0.01,
                )
            ]

    def fake_post(url, **kwargs):
        context = json.loads(kwargs["json"]["input"])
        assert context["question"] == question
        assert context["sources"][0]["content"] == "Installation comes with phone support."
        return answer_response(url, [{"text": "Phone support is included.", "source_ids": [1]}])

    monkeypatch.setattr(httpx, "post", fake_post)
    app = create_app()
    app.dependency_overrides[repository] = KeywordFallback
    app.dependency_overrides[get_settings] = lambda: Settings(openai_api_key=SecretStr("test"))
    with TestClient(app) as client:
        response = client.post("/api/v1/answers", json={"question": question})
        assert response.status_code == 200, response.text
        assert response.json()["answer"] == "Phone support is included. [1]"
        assert response.json()["citations"][0]["document_id"] == str(document_id)
    assert requests == [
        ("hybrid", question),
        ("keyword", '"does" OR "installation" OR "include" OR "support"'),
    ]


@pytest.mark.parametrize("source_ids", [[], [0], [2]])
def test_answers_reject_missing_and_unknown_citations(monkeypatch, source_ids):
    class OneSource:
        def search(self, request):
            return [
                SearchHit(document_id=uuid4(), title="Source", position=0, content="Text", score=1)
            ]

    def fake_post(url, **kwargs):
        return answer_response(url, [{"text": "Claim.", "source_ids": source_ids}])

    monkeypatch.setattr(httpx, "post", fake_post)
    app = create_app()
    app.dependency_overrides[repository] = OneSource
    app.dependency_overrides[get_settings] = lambda: Settings(openai_api_key=SecretStr("test"))
    with TestClient(app) as client:
        response = client.post("/api/v1/answers", json={"question": "What is known?"})
        assert response.status_code == 502


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="PostgreSQL test database not set")
def test_hybrid_search_and_cited_answers_end_to_end(monkeypatch):
    url = os.environ["TEST_DATABASE_URL"]
    migrate(url)
    suffix = uuid4()
    titles = [f"Legacy {suffix}", f"Combined {suffix}", f"Semantic {suffix}"]
    texts = [
        "The xylophone has wooden bars.",
        "The xylophone service covers setup.",
        "Percussion instruments can be serviced.",
    ]
    model_calls = []

    def embed(self, inputs):
        return [
            ([0.0, 1.0] if item == texts[2] else [1.0, 0.0]) + [0.0] * (EMBEDDING_DIMENSIONS - 2)
            for item in inputs
        ]

    def fake_post(model_url, **kwargs):
        assert model_url == "https://api.openai.com/v1/responses"
        payload = kwargs["json"]
        assert payload["store"] is False
        assert payload["model"] == "test-model"
        assert payload["text"]["format"]["strict"] is True
        context = json.loads(payload["input"])
        model_calls.append(context)
        assert context["question"] == "xylophone"
        assert context["sources"][0]["content"] == texts[1]
        return answer_response(
            model_url, [{"text": "The service covers setup.", "source_ids": [1, 1]}]
        )

    monkeypatch.setattr(OpenAIEmbeddings, "embed", embed)
    monkeypatch.setattr(httpx, "post", fake_post)
    legacy_store = DocumentRepository(url)
    embedded_store = DocumentRepository(url, OpenAIEmbeddings("test"))
    try:
        legacy, _ = legacy_store.ingest(DocumentCreate(title=titles[0], content=texts[0]))
        both, _ = embedded_store.ingest(DocumentCreate(title=titles[1], content=texts[1]))
        semantic, _ = embedded_store.ingest(DocumentCreate(title=titles[2], content=texts[2]))

        app = create_app()
        app.dependency_overrides[get_settings] = lambda: Settings(
            database_url=SecretStr(url), openai_api_key=SecretStr("")
        )
        with TestClient(app) as client:
            search_path = "/api/v1/documents/search"
            keywords = client.post(search_path, json={"query": "xylophone", "mode": "keyword"})
            assert keywords.status_code == 200, keywords.text
            assert {hit["document_id"] for hit in keywords.json()} == {str(legacy.id), str(both.id)}
            assert client.post("/api/v1/answers", json={"question": "xylophone"}).status_code == 503
        assert model_calls == []

        app.dependency_overrides[get_settings] = lambda: Settings(
            database_url=SecretStr(url),
            openai_api_key=SecretStr("test"),
            openai_answer_model="test-model",
        )
        with TestClient(app) as client:
            hybrid = client.post(search_path, json={"query": "xylophone", "mode": "hybrid"})
            assert hybrid.status_code == 200, hybrid.text
            hits = hybrid.json()
            assert hits[0]["document_id"] == str(both.id)
            assert {hit["document_id"] for hit in hits} == {
                str(legacy.id),
                str(both.id),
                str(semantic.id),
            }
            answer = client.post("/api/v1/answers", json={"question": "xylophone"})
            assert answer.status_code == 200, answer.text
            assert answer.json() == {
                "answer": "The service covers setup. [1]",
                "citations": [
                    {
                        "id": 1,
                        "document_id": str(both.id),
                        "title": titles[1],
                        "position": 0,
                        "content": texts[1],
                    }
                ],
            }
        assert len(model_calls) == 1
    finally:
        with psycopg.connect(url) as connection:
            connection.execute("DELETE FROM documents WHERE title = ANY(%s)", (titles,))
