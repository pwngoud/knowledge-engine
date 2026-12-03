import hashlib
import json
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row

from app.documents.chunking import chunk_text
from app.schemas.document import DocumentCreate, DocumentSummary

SELECT_SUMMARY = """
    SELECT id, title, created_at,
        (SELECT count(*) FROM document_chunks WHERE document_id = documents.id) AS chunk_count
    FROM documents
"""


class DocumentRepository:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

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
                INSERT INTO documents (id, fingerprint, title, content)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (fingerprint) DO NOTHING
                RETURNING id, title, created_at
                """,
                (document_id, fingerprint, document.title, document.content),
            ).fetchone()
            if row is not None:
                with connection.cursor() as cursor:
                    cursor.executemany(
                        """
                        INSERT INTO document_chunks (document_id, position, content)
                        VALUES (%s, %s, %s)
                        """,
                        [(document_id, position, chunk) for position, chunk in enumerate(chunks)],
                    )
                return DocumentSummary(**row, chunk_count=len(chunks)), True

            existing = connection.execute(
                SELECT_SUMMARY + " WHERE fingerprint = %s", (fingerprint,)
            ).fetchone()
            if existing is None:
                raise RuntimeError("Duplicate document disappeared before lookup")
            return DocumentSummary(**existing), False

    def get(self, document_id: UUID) -> DocumentSummary | None:
        with psycopg.connect(
            self.database_url, row_factory=dict_row, connect_timeout=5
        ) as connection:
            row = connection.execute(SELECT_SUMMARY + " WHERE id = %s", (document_id,)).fetchone()
        return DocumentSummary(**row) if row is not None else None
