import math

import httpx
from pydantic import BaseModel, ValidationError

EMBEDDING_DIMENSIONS = 1536
EMBEDDING_MODEL = "text-embedding-3-small"


class EmbeddingError(Exception):
    """The embedding service could not produce usable vectors."""


class EmbeddingItem(BaseModel):
    index: int
    embedding: list[float]


class EmbeddingResponse(BaseModel):
    data: list[EmbeddingItem]


class OpenAIEmbeddings:
    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            response = httpx.post(
                "https://api.openai.com/v1/embeddings",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": EMBEDDING_MODEL,
                    "dimensions": EMBEDDING_DIMENSIONS,
                    "encoding_format": "float",
                    "input": texts,
                },
                timeout=30.0,
            )
            response.raise_for_status()
            items = EmbeddingResponse.model_validate_json(response.content).data
        except (httpx.HTTPError, ValidationError) as exc:
            raise EmbeddingError("Embedding service is unavailable") from exc

        items.sort(key=lambda item: item.index)
        if [item.index for item in items] != list(range(len(texts))):
            raise EmbeddingError("Embedding service returned unexpected result indexes")
        for item in items:
            if (
                len(item.embedding) != EMBEDDING_DIMENSIONS
                or not all(math.isfinite(value) for value in item.embedding)
                or not any(item.embedding)
            ):
                raise EmbeddingError("Embedding service returned an invalid vector")
        return [item.embedding for item in items]
