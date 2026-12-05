import json
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from app.evaluation import EvaluationSuite, evaluate


def test_evaluation_scores_partial_retrieval_citations_and_abstention():
    archive, backup, unrelated = (str(uuid4()) for _ in range(3))
    positive = "Compare retention periods."
    unsupported = "What is unsupported?"
    suite = EvaluationSuite.model_validate(
        {
            "documents": {
                "archive": archive,
                "backup": {"title": "Backup", "content": "Backup retention is 14 days."},
            },
            "cases": {
                "comparison": {
                    "question": positive,
                    "evidence": [
                        {"document": "archive", "position": 0},
                        {"document": "backup", "position": 0},
                    ],
                    "required_phrases": ["30 days", "14 days"],
                },
                "unsupported": {"question": unsupported, "evidence": []},
            },
        }
    )
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        assert request.headers["Authorization"] == "Bearer test-key"
        path = request.url.path
        if request.method == "GET" or path == "/api/v1/documents":
            return httpx.Response(
                200 if request.method == "GET" else 201,
                json={
                    "id": archive if request.method == "GET" else backup,
                    "title": "Source",
                    "chunk_count": 1,
                    "created_at": "2026-12-05T00:00:00Z",
                },
            )
        payload = json.loads(request.content)
        if path.endswith("/search"):
            assert payload["limit"] == 2
            assert payload["mode"] == "keyword"
            return httpx.Response(
                200,
                json=[
                    {
                        "document_id": document_id,
                        "position": 0,
                        "title": "Source",
                        "content": "Test",
                        "score": 1.0,
                    }
                    for document_id in (unrelated, archive)
                ],
            )
        if payload["question"] == unsupported:
            return httpx.Response(200, json={"answer": None, "citations": []})
        return httpx.Response(
            200,
            json={
                "answer": "Archive retention lasts 30 DAYS. [1] [2]",
                "citations": [
                    {
                        "id": index,
                        "document_id": document_id,
                        "position": 0,
                        "title": "Source",
                        "content": "Test",
                    }
                    for index, document_id in enumerate((archive, unrelated), 1)
                ],
            },
        )

    with httpx.Client(
        base_url="http://test",
        headers={"Authorization": "Bearer test-key"},
        transport=httpx.MockTransport(handler),
    ) as client:
        report = evaluate(client, suite, "keyword", 2, answers=True)
    assert calls == [
        ("GET", f"/api/v1/documents/{archive}"),
        ("POST", "/api/v1/documents"),
        ("POST", "/api/v1/documents/search"),
        ("POST", "/api/v1/answers"),
        ("POST", "/api/v1/documents/search"),
        ("POST", "/api/v1/answers"),
    ]
    assert report.metrics == {
        "retrieval_cases": 1,
        "hit_rate_at_k": 1.0,
        "recall_at_k": 0.5,
        "mrr_at_k": 0.5,
        "answer_cases": 2,
        "citation_precision": 0.5,
        "citation_recall": 0.5,
        "answer_pass_rate": 0.5,
        "abstention_cases": 1,
        "abstention_accuracy": 1.0,
    }
    comparison = report.cases["comparison"]
    assert comparison.first_relevant_rank == 2
    assert comparison.answer.missing_phrases == ["14 days"]
    assert report.cases["unsupported"].recall is None


def test_evaluation_rejects_unknown_document_label():
    with pytest.raises(ValidationError, match="unknown document"):
        EvaluationSuite.model_validate(
            {
                "cases": {
                    "question": {
                        "question": "Test query",
                        "evidence": [{"document": "missing", "position": 0}],
                    }
                }
            }
        )
