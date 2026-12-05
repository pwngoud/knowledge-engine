import hashlib
import json
from typing import Self
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row

from app.core.config import DEFAULT_TENANT, Settings
from app.documents.chunking import chunk_text
from app.documents.embeddings import EmbeddingError, OpenAIEmbeddings
from app.schemas.document import DocumentCreate, DocumentSearch, DocumentSummary, SearchHit

SELECT_SUMMARY = """
    SELECT id, title, created_at,
        (SELECT count(*) FROM document_chunks WHERE document_id = documents.id) AS chunk_count
    FROM documents
"""

RANKED_SEARCH = """
    WITH tenant_documents AS (
        SELECT id, title FROM documents WHERE tenant_id = %(tenant)s
    ), keywords AS (
        SELECT document_id, position, ts_rank_cd(search_terms, query) AS score
        FROM document_chunks
        JOIN tenant_documents ON tenant_documents.id = document_id
        CROSS JOIN websearch_to_tsquery('english', %(query)s) AS keywords_query(query)
        WHERE search_terms @@ query
        ORDER BY score DESC, document_id, position
        LIMIT %(candidates)s
    ), semantic AS (
        SELECT document_id, position, 1 - (embedding <=> %(embedding)s::vector) AS score
        FROM document_chunks
        JOIN tenant_documents ON tenant_documents.id = document_id
        WHERE embedding IS NOT NULL AND %(embedding)s::vector IS NOT NULL
        ORDER BY score DESC, document_id, position
        LIMIT %(candidates)s
    ), ranks AS (
        SELECT document_id, position,
               row_number() OVER (ORDER BY score DESC, document_id, position) AS rank
        FROM keywords
        UNION ALL
        SELECT document_id, position,
               row_number() OVER (ORDER BY score DESC, document_id, position) AS rank
        FROM semantic
    ), fused AS (
        SELECT document_id, position, sum(1.0::double precision / (60 + rank)) AS score
        FROM ranks
        GROUP BY document_id, position
    )
    SELECT fused.document_id, tenant_documents.title, fused.position,
           document_chunks.content, fused.score
    FROM fused
    JOIN tenant_documents ON tenant_documents.id = fused.document_id
    JOIN document_chunks USING (document_id, position)
    ORDER BY fused.score DESC, fused.document_id, fused.position
    LIMIT %(limit)s
"""


class StorageNotConfigured(Exception):
    """Document storage requires a database connection string."""


class DocumentRepository:
    def __init__(
        self,
        database_url: str,
        embedder: OpenAIEmbeddings | None = None,
        *,
        tenant_id: str = DEFAULT_TENANT,
    ) -> None:
        self.database_url = database_url
        self.embedder = embedder
        self.tenant_id = tenant_id

    @classmethod
    def from_settings(cls, settings: Settings, tenant_id: str) -> Self:
        if settings.database_url is None:
            raise StorageNotConfigured("Document storage is not configured")
        key = settings.openai_api_key.get_secret_value()
        return cls(
            settings.database_url.get_secret_value(),
            OpenAIEmbeddings(key) if key else None,
            tenant_id=tenant_id,
        )

    def ingest(self, document: DocumentCreate) -> tuple[DocumentSummary, bool]:
        identity = json.dumps([document.title, document.content], ensure_ascii=False)
        fingerprint = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        document_id = uuid4()
        chunks = chunk_text(document.content)

        with psycopg.connect(
            self.database_url, row_factory=dict_row, connect_timeout=5
        ) as connection:
            row = connection.execute(
                """
                INSERT INTO documents (id, tenant_id, fingerprint, title, content)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (tenant_id, fingerprint) DO NOTHING
                RETURNING id, title, created_at
                """,
                (document_id, self.tenant_id, fingerprint, document.title, document.content),
            ).fetchone()
            if row is not None:
                embeddings = (
                    [json.dumps(vector) for vector in self.embedder.embed(chunks)]
                    if self.embedder is not None
                    else [None] * len(chunks)
                )
                with connection.cursor() as cursor:
                    cursor.executemany(
                        """
                        INSERT INTO document_chunks (document_id, position, content, embedding)
                        VALUES (%s, %s, %s, %s::vector)
                        """,
                        [
                            (document_id, position, chunk, embedding)
                            for position, (chunk, embedding) in enumerate(
                                zip(chunks, embeddings, strict=True)
                            )
                        ],
                    )
                return DocumentSummary(**row, chunk_count=len(chunks)), True

            existing = connection.execute(
                SELECT_SUMMARY + " WHERE tenant_id = %s AND fingerprint = %s",
                (self.tenant_id, fingerprint),
            ).fetchone()
            if existing is None:
                raise RuntimeError("Duplicate document disappeared before lookup")
            return DocumentSummary(**existing), False

    def get(self, document_id: UUID) -> DocumentSummary | None:
        with psycopg.connect(
            self.database_url, row_factory=dict_row, connect_timeout=5
        ) as connection:
            row = connection.execute(
                SELECT_SUMMARY + " WHERE tenant_id = %s AND id = %s",
                (self.tenant_id, document_id),
            ).fetchone()
        return DocumentSummary(**row) if row is not None else None

    def search(self, request: DocumentSearch) -> list[SearchHit]:
        embedding = None
        if request.mode != "keyword":
            if self.embedder is None:
                raise EmbeddingError("Semantic search is not configured")
            (vector,) = self.embedder.embed([request.query])
            embedding = json.dumps(vector)

        with psycopg.connect(
            self.database_url, row_factory=dict_row, connect_timeout=5
        ) as connection:
            if request.mode == "semantic":
                rows = connection.execute(
                    """
                    SELECT document_id, documents.title, position, document_chunks.content,
                           1 - (embedding <=> %s::vector) AS score
                    FROM document_chunks
                    JOIN documents ON documents.id = document_chunks.document_id
                    WHERE documents.tenant_id = %s AND embedding IS NOT NULL
                    ORDER BY score DESC, document_id, position
                    LIMIT %s
                    """,
                    (embedding, self.tenant_id, request.limit),
                ).fetchall()
            else:
                rows = connection.execute(
                    RANKED_SEARCH,
                    {
                        "query": request.query,
                        "tenant": self.tenant_id,
                        "embedding": embedding,
                        "candidates": max(20, request.limit * 2),
                        "limit": request.limit,
                    },
                ).fetchall()
        return [SearchHit(**row) for row in rows]

    def backfill_batch(self) -> int:
        if self.embedder is None:
            raise EmbeddingError("Backfill requires an embedding service")
        with psycopg.connect(
            self.database_url, row_factory=dict_row, connect_timeout=5
        ) as connection:
            rows = connection.execute(
                """
                SELECT document_id, position, content
                FROM document_chunks
                WHERE embedding IS NULL AND document_id IN (
                    SELECT id FROM documents WHERE tenant_id = %s
                )
                ORDER BY document_id, position
                LIMIT 32
                FOR UPDATE
                """,
                (self.tenant_id,),
            ).fetchall()
            if not rows:
                return 0
            vectors = self.embedder.embed([row["content"] for row in rows])
            with connection.cursor() as cursor:
                cursor.executemany(
                    """
                    UPDATE document_chunks SET embedding = %s::vector
                    WHERE document_id = %s AND position = %s
                    """,
                    [
                        (json.dumps(vector), row["document_id"], row["position"])
                        for row, vector in zip(rows, vectors, strict=True)
                    ],
                )
        return len(rows)
