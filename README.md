# KnowledgeEngine

A technology-agnostic AI knowledge service for integrating RAG, LangGraph agents and MCP tools into existing applications through HTTP APIs.

**Status:** Phase 1 — FastAPI foundation. AI functionality is planned, not yet implemented.

## Quick start

Install Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
cp .env.example .env
uv run uvicorn app.main:app --reload
```

- Swagger: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc
- Health: http://localhost:8000/api/v1/health

```bash
curl http://localhost:8000/api/v1/health
# {"status":"ok"}
```

## Docker

```bash
docker compose up --build
```

## Development checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

## Roadmap

- [x] FastAPI application foundation
- [ ] PostgreSQL/pgvector and document ingestion
- [ ] Hybrid retrieval and cited RAG responses
- [ ] LangGraph agent workflows
- [ ] MCP client and server
- [ ] Authentication, tenant isolation and evaluation
- [ ] PHP, Java and Node.js integration examples

See [architecture notes](docs/architecture.md). This is a development service; production security and readiness checks are pending.
