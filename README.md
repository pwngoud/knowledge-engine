# KnowledgeEngine

A technology-agnostic AI knowledge service for integrating RAG, LangGraph agents and MCP tools into existing applications through HTTP APIs.

**Status:** FastAPI and plain-text ingestion are implemented. Embeddings and retrieval are next.

## Quick start

Install Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run uvicorn app.main:app --reload
```

- Swagger: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc
- Health: http://localhost:8000/api/v1/health

```bash
curl http://localhost:8000/api/v1/health
# {"status":"ok"}
```

## Document ingestion with PostgreSQL

The development stack runs FastAPI and PostgreSQL 17 with pgvector. It applies the
initial schema before starting the API. Both published ports bind to localhost.

```bash
docker compose up --build
```

In [Swagger UI](http://127.0.0.1:8000/docs), try **POST /api/v1/documents** with:

```json
{
  "title": "Integration notes",
  "content": "KnowledgeEngine exposes AI capabilities over HTTP."
}
```

A new document returns HTTP 201, its ID, and a chunk count. Submitting the same
title and content again returns HTTP 200 with the same ID. Inspect metadata via
**GET /api/v1/documents/{document_id}**. The API accepts JSON text (up to 100,000
characters), not file uploads. It stores overlapping text chunks but does not
generate embeddings or contact a model provider.

To run the API from your Python environment instead of Docker, start only the
database with `docker compose up -d --wait db`, copy `.env.example` to `.env`
without overwriting an existing file, then run:

```bash
uv run python -m app.db.migrate
uv run uvicorn app.main:app --reload
```

If your local PostgreSQL runs on another port, update the host port mapping and
the local `DATABASE_URL` accordingly (Compose's internal URL stays unchanged).
The Compose credentials are for local development only. Do not expose this
unauthenticated API or its database publicly.

## Development checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

Set `TEST_DATABASE_URL` to a **disposable** pgvector-enabled database to exercise
the real persistence test; it skips when that variable is unset. GitHub Actions
sets it automatically.

## Roadmap

- [x] FastAPI application foundation
- [x] PostgreSQL/pgvector and plain-text document ingestion
- [ ] Hybrid retrieval and cited RAG responses
- [ ] LangGraph agent workflows
- [ ] MCP client and server
- [ ] Authentication, tenant isolation and evaluation
- [ ] PHP, Java and Node.js integration examples

See [architecture notes](docs/architecture.md). This is a development service; production security and readiness checks are pending.
