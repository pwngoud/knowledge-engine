import psycopg

from app.core.config import get_settings

INITIAL_SCHEMA = (
    "CREATE EXTENSION IF NOT EXISTS vector",
    """
    CREATE TABLE IF NOT EXISTS documents (
        id uuid PRIMARY KEY,
        fingerprint char(64) NOT NULL UNIQUE,
        title varchar(200) NOT NULL,
        content text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS document_chunks (
        document_id uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
        position integer NOT NULL CHECK (position >= 0),
        content text NOT NULL CHECK (char_length(content) > 0),
        PRIMARY KEY (document_id, position)
    )
    """,
)


def migrate(database_url: str) -> None:
    """Apply the initial schema atomically; safe to run before every Compose start."""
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
