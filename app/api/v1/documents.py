import logging
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.security import HTTPAuthorizationCredentials

from app.core.auth import authenticated_tenant, bearer_auth
from app.core.config import Settings, get_settings
from app.documents.embeddings import EmbeddingError
from app.documents.repository import DocumentRepository, StorageNotConfigured
from app.schemas.document import DocumentCreate, DocumentSearch, DocumentSummary, SearchHit

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["documents"])


def repository(
    settings: Annotated[Settings, Depends(get_settings)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_auth)],
) -> DocumentRepository:
    tenant_id = authenticated_tenant(settings, credentials)
    try:
        return DocumentRepository.from_settings(settings, tenant_id)
    except StorageNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


Repository = Annotated[DocumentRepository, Depends(repository)]


def storage_unavailable(error: psycopg.Error) -> HTTPException:
    logger.warning("Document storage failure: %s", type(error).__name__)
    return HTTPException(status_code=503, detail="Document storage is unavailable")


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={200: {"model": DocumentSummary, "description": "Document already ingested"}},
)
def ingest_document(
    document: DocumentCreate, response: Response, store: Repository
) -> DocumentSummary:
    """Store a plain-text document and its chunks; identical submissions reuse the same ID."""
    try:
        summary, created = store.ingest(document)
    except psycopg.Error as exc:
        raise storage_unavailable(exc) from exc
    except EmbeddingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not created:
        response.status_code = status.HTTP_200_OK
    return summary


@router.post("/search")
def search_documents(request: DocumentSearch, store: Repository) -> list[SearchHit]:
    """Search chunks by meaning, keywords, or both."""
    try:
        return store.search(request)
    except psycopg.Error as exc:
        raise storage_unavailable(exc) from exc
    except EmbeddingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/{document_id}")
def get_document(document_id: UUID, store: Repository) -> DocumentSummary:
    """Return document metadata and chunk count without returning source text."""
    try:
        summary = store.get(document_id)
    except psycopg.Error as exc:
        raise storage_unavailable(exc) from exc
    if summary is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return summary
