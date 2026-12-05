import psycopg

from app.core.config import get_settings
from app.documents.embeddings import EMBEDDING_DIMENSIONS

INITIAL_SCHEMA = (
    "CREATE EXTENSION IF NOT EXISTS vector",
    """
    CREATE TABLE IF NOT EXISTS documents (
        id uuid PRIMARY KEY,
        fingerprint char(64) NOT NULL,
        title varchar(200) NOT NULL,
        content text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS tenant_id varchar(63) NOT NULL DEFAULT 'default'
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS documents_tenant_fingerprint_idx
    ON documents (tenant_id, fingerprint)
    """,
    """
    ALTER TABLE documents
    DROP CONSTRAINT IF EXISTS documents_fingerprint_key,
    ALTER COLUMN tenant_id DROP DEFAULT
    """,
    """
    CREATE TABLE IF NOT EXISTS document_chunks (
        document_id uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
        position integer NOT NULL CHECK (position >= 0),
        content text NOT NULL CHECK (char_length(content) > 0),
        PRIMARY KEY (document_id, position)
    )
    """,
    f"""
    ALTER TABLE document_chunks
    ADD COLUMN IF NOT EXISTS embedding vector({EMBEDDING_DIMENSIONS})
    """,
    """
    ALTER TABLE document_chunks
    ADD COLUMN IF NOT EXISTS search_terms tsvector
        GENERATED ALWAYS AS (to_tsvector('english', content)) STORED
    """,
    """
    CREATE INDEX IF NOT EXISTS document_chunks_search_terms_idx
    ON document_chunks USING gin (search_terms)
    """,
)


def migrate(database_url: str) -> None:
    """Apply the schema atomically; safe to run before every Compose start."""
    with psycopg.connect(database_url, connect_timeout=5) as connection:
        connection.execute("SELECT pg_advisory_xact_lock(573806194)")
        for statement in INITIAL_SCHEMA:
            connection.execute(statement)


if __name__ == "__main__":
    database_url = get_settings().database_url
    if database_url is None:
        raise SystemExit("DATABASE_URL is required to apply the schema")
    migrate(database_url.get_secret_value())
    print("Knowledge Engine schema is ready.")
