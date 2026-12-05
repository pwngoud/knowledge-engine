import argparse

from pydantic import TypeAdapter, ValidationError

from app.core.config import DEFAULT_TENANT, TenantId, get_settings
from app.documents.embeddings import EmbeddingError, OpenAIEmbeddings
from app.documents.repository import DocumentRepository


def main() -> None:
    parser = argparse.ArgumentParser(description="Embed unindexed chunks for one tenant.")
    parser.add_argument("--tenant", default=DEFAULT_TENANT)
    args = parser.parse_args()
    try:
        tenant = TypeAdapter(TenantId).validate_python(args.tenant)
    except ValidationError:
        parser.error("Invalid tenant ID")

    settings = get_settings()
    if settings.database_url is None or not settings.openai_api_key.get_secret_value():
        raise SystemExit("DATABASE_URL and OPENAI_API_KEY are required")

    repository = DocumentRepository(
        settings.database_url.get_secret_value(),
        OpenAIEmbeddings(settings.openai_api_key.get_secret_value()),
        tenant_id=tenant,
    )
    total = 0
    try:
        while count := repository.backfill_batch():
            total += count
    except EmbeddingError as exc:
        raise SystemExit(f"{exc}. Committed {total} chunk embeddings before stopping.") from None
    print(f"Embedded {total} chunks.")


if __name__ == "__main__":
    main()
