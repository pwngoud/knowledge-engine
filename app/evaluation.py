import argparse
import os
from collections.abc import Iterable
from pathlib import Path
from statistics import mean
from typing import Annotated, Self, get_args
from uuid import UUID

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    model_validator,
)

from app.schemas.answer import AnswerRequest, AnswerResponse
from app.schemas.document import (
    DocumentCreate,
    DocumentSearch,
    DocumentSummary,
    QueryText,
    SearchHit,
    SearchMode,
)

API_PATH = "/api/v1"
SEARCH_HITS = TypeAdapter(list[SearchHit])
Phrase = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document: str
    position: int = Field(ge=0)


class EvaluationCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: QueryText
    evidence: list[Evidence]
    required_phrases: list[Phrase] = Field(default_factory=list)


class EvaluationSuite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    documents: dict[str, DocumentCreate | UUID] = Field(default_factory=dict)
    cases: dict[str, EvaluationCase] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_labels(self) -> Self:
        for name, case in self.cases.items():
            if not case.evidence and case.required_phrases:
                raise ValueError(f"Case {name!r} expects abstention and cannot require phrases")
            for item in case.evidence:
                if item.document not in self.documents:
                    raise ValueError(f"Case {name!r} references unknown document {item.document!r}")
        return self


class ChunkReference(BaseModel):
    document_id: UUID
    position: int


class AnswerScore(BaseModel):
    abstained: bool
    citation_precision: float | None
    citation_recall: float | None
    missing_phrases: list[str]
    citations: list[ChunkReference]
    passed: bool


class CaseResult(BaseModel):
    expected_evidence: list[ChunkReference]
    retrieved: list[ChunkReference]
    first_relevant_rank: int | None
    recall: float | None
    reciprocal_rank: float | None
    answer: AnswerScore | None = None


class EvaluationReport(BaseModel):
    mode: SearchMode
    k: int
    metrics: dict[str, int | float | None]
    cases: dict[str, CaseResult]


def score_answer(
    answer: AnswerResponse, expected: set[tuple[UUID, int]], phrases: list[str]
) -> AnswerScore:
    citations = [
        ChunkReference(document_id=item.document_id, position=item.position)
        for item in answer.citations
    ]
    cited = {(item.document_id, item.position) for item in citations}
    normalized_answer = " ".join((answer.answer or "").casefold().split())
    missing = [
        phrase for phrase in phrases if " ".join(phrase.casefold().split()) not in normalized_answer
    ]
    matched = len(expected & cited)
    abstained = answer.answer is None
    return AnswerScore(
        abstained=abstained,
        citation_precision=matched / max(len(cited), 1) if expected else None,
        citation_recall=matched / len(expected) if expected else None,
        missing_phrases=missing,
        citations=citations,
        passed=(bool(normalized_answer) and not missing and cited == expected)
        if expected
        else (abstained and not cited),
    )


def evaluate(
    client: httpx.Client, suite: EvaluationSuite, mode: SearchMode, k: int, *, answers: bool
) -> EvaluationReport:
    documents = {}
    for name, source in suite.documents.items():
        if isinstance(source, UUID):
            response = client.get(f"{API_PATH}/documents/{source}")
        else:
            response = client.post(f"{API_PATH}/documents", json=source.model_dump(mode="json"))
        documents[name] = DocumentSummary.model_validate_json(response.raise_for_status().content)

    references = {}
    for name, case in suite.cases.items():
        evidence = []
        for item in case.evidence:
            document = documents[item.document]
            if item.position >= document.chunk_count:
                raise ValueError(f"Case {name!r} references a missing chunk in {item.document!r}")
            evidence.append(ChunkReference(document_id=document.id, position=item.position))
        references[name] = evidence

    results = {}
    for name, case in suite.cases.items():
        evidence = references[name]
        expected = {(item.document_id, item.position) for item in evidence}
        request = DocumentSearch(query=case.question, mode=mode, limit=k)
        response = client.post(f"{API_PATH}/documents/search", json=request.model_dump(mode="json"))
        hits = SEARCH_HITS.validate_json(response.raise_for_status().content)[:k]
        retrieved = [
            ChunkReference(document_id=hit.document_id, position=hit.position) for hit in hits
        ]
        ranked_matches = [
            (rank, (item.document_id, item.position))
            for rank, item in enumerate(retrieved, 1)
            if (item.document_id, item.position) in expected
        ]
        matched = {chunk for _, chunk in ranked_matches}
        first = ranked_matches[0][0] if ranked_matches else None
        result = CaseResult(
            expected_evidence=evidence,
            retrieved=retrieved,
            first_relevant_rank=first,
            recall=len(matched) / len(expected) if expected else None,
            reciprocal_rank=(1.0 / first if first else 0.0) if expected else None,
        )
        if answers:
            answer_request = AnswerRequest(question=case.question)
            response = client.post(
                f"{API_PATH}/answers", json=answer_request.model_dump(mode="json")
            )
            answer = AnswerResponse.model_validate_json(response.raise_for_status().content)
            result.answer = score_answer(answer, expected, case.required_phrases)
        results[name] = result

    answerable = [case for case in results.values() if case.expected_evidence]
    scored_answers = [case.answer for case in results.values() if case.answer is not None]
    supported = [answer for answer in scored_answers if answer.citation_recall is not None]
    unsupported = [answer for answer in scored_answers if answer.citation_recall is None]
    return EvaluationReport(
        mode=mode,
        k=k,
        metrics={
            "retrieval_cases": len(answerable),
            "hit_rate_at_k": average(case.first_relevant_rank is not None for case in answerable),
            "recall_at_k": average(case.recall for case in answerable),
            "mrr_at_k": average(case.reciprocal_rank for case in answerable),
            "answer_cases": len(scored_answers),
            "citation_precision": average(answer.citation_precision for answer in supported),
            "citation_recall": average(answer.citation_recall for answer in supported),
            "answer_pass_rate": average(answer.passed for answer in scored_answers),
            "abstention_cases": len(unsupported),
            "abstention_accuracy": average(answer.passed for answer in unsupported),
        },
        cases=results,
    )


def average(values: Iterable[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return mean(present) if present else None


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate retrieval and cited answers over HTTP.")
    parser.add_argument("suite", type=Path, help="JSON suite of documents and labeled cases")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--mode", choices=get_args(SearchMode), default="keyword")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--answers", action="store_true", help="Also evaluate generated answers")
    args = parser.parse_args()
    if not 1 <= args.k <= 50:
        parser.error("--k must be between 1 and 50")

    token = os.getenv("KNOWLEDGE_ENGINE_API_KEY")
    headers = {"Authorization": f"Bearer {token}"} if token else None
    try:
        suite = EvaluationSuite.model_validate_json(args.suite.read_bytes())
        with httpx.Client(base_url=args.url, headers=headers, timeout=90) as client:
            report = evaluate(client, suite, args.mode, args.k, answers=args.answers)
    except httpx.HTTPStatusError as exc:
        raise SystemExit(
            f"Evaluation failed: {exc.request.method} {exc.request.url.path} "
            f"returned HTTP {exc.response.status_code}"
        ) from None
    except (OSError, httpx.InvalidURL, httpx.RequestError, ValueError) as exc:
        raise SystemExit(f"Evaluation failed: {exc}") from None

    print(report.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
