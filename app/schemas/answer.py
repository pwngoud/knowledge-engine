from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.document import QueryText


class AnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: QueryText


class Citation(BaseModel):
    id: int
    document_id: UUID
    title: str
    position: int
    content: str


class AnswerResponse(BaseModel):
    answer: str | None = None
    citations: list[Citation] = Field(default_factory=list)
