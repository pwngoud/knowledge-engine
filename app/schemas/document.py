from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

MAX_CONTENT_LENGTH = 100_000
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Content = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_CONTENT_LENGTH)
]


class DocumentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title
    content: Content

    @field_validator("title", "content")
    @classmethod
    def check_postgres_text(cls, value: str) -> str:
        if "\0" in value:
            raise ValueError("NUL characters are not supported")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("Text must be valid UTF-8") from exc
        return value


class DocumentSummary(BaseModel):
    id: UUID
    title: str
    chunk_count: int
    created_at: datetime
