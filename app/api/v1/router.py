from fastapi import APIRouter

from app.api.v1.answers import router as answers_router
from app.api.v1.documents import router as documents_router
from app.schemas.health import HealthResponse

router = APIRouter()
router.include_router(documents_router)
router.include_router(answers_router)


@router.get("/health", response_model=HealthResponse, tags=["health"])
async def health() -> HealthResponse:
    """Report application liveness (not external dependency readiness)."""
    return HealthResponse()
