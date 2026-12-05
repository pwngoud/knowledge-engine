from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, HTTPException

from app.api.v1.documents import Repository, storage_unavailable
from app.core.config import Settings, get_settings
from app.documents.answer_workflow import run_answer_workflow
from app.documents.answers import AnswerServiceUnavailable, InvalidAnswer
from app.documents.embeddings import EmbeddingError
from app.schemas.answer import AnswerRequest, AnswerResponse

router = APIRouter(prefix="/answers", tags=["answers"])


@router.post("")
def create_answer(
    request: AnswerRequest, store: Repository, settings: Annotated[Settings, Depends(get_settings)]
) -> AnswerResponse:
    """Answer a question using retrieved chunks and return its citations."""
    try:
        return run_answer_workflow(request.question, store, settings)
    except psycopg.Error as exc:
        raise storage_unavailable(exc) from exc
    except EmbeddingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except AnswerServiceUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except InvalidAnswer as exc:
        raise HTTPException(
            status_code=502, detail="Answer service returned an invalid answer"
        ) from exc
