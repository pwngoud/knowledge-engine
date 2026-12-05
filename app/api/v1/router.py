from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, HTTPException

from app.api.v1.answers import router as answers_router
from app.api.v1.documents import router as documents_router
from app.core.config import Settings, get_settings
from app.schemas.health import HealthResponse

router = APIRouter()
router.include_router(documents_router)
router.include_router(answers_router)


@router.get("/health", response_model=HealthResponse, tags=["health"])
async def health() -> HealthResponse:
    """Report application liveness (not external dependency readiness)."""
    return HealthResponse()


@router.get("/ready", response_model=HealthResponse, tags=["health"])
def ready(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Report readiness for document operations."""
    if settings.app_env == "production" and not settings.tenant_api_keys:
        raise HTTPException(status_code=503, detail="Tenant authentication is not configured")
    if settings.database_url is None:
        raise HTTPException(status_code=503, detail="Document storage is not configured")
    try:
        with psycopg.connect(settings.database_url.get_secret_value(), connect_timeout=3) as db:
            db.execute("SET LOCAL statement_timeout = '2s'")
            db.execute("SELECT tenant_id FROM documents LIMIT 0")
            db.execute("SELECT embedding, search_terms FROM document_chunks LIMIT 0")
    except psycopg.Error:
        raise HTTPException(status_code=503, detail="Document storage is not ready") from None
    return HealthResponse()
