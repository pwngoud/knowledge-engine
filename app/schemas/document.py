from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

MAX_CONTENT_LENGTH = 100_000
MAX_QUERY_LENGTH = 1000


def check_postgres_text(value: str) -> str:
    if "\0" in value:
        raise ValueError("NUL characters are not supported")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("Text must be valid UTF-8") from exc
    return value


Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(check_postgres_text),
]
Content = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_CONTENT_LENGTH),
    AfterValidator(check_postgres_text),
]
QueryText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUERY_LENGTH),
    AfterValidator(check_postgres_text),
]
SearchLimit = Annotated[int, Field(ge=1, le=50)]
SearchMode = Literal["semantic", "keyword", "hybrid"]


class DocumentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title
    content: Content


class DocumentSummary(BaseModel):
    id: UUID
    title: str
    chunk_count: int
    created_at: datetime


class DocumentSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: QueryText
    limit: SearchLimit = 5
    mode: SearchMode = "semantic"


class SearchHit(BaseModel):
    document_id: UUID
    title: str
    position: int
    content: str
    score: float
