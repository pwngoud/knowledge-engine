# KnowledgeEngine

A technology-agnostic AI knowledge service for integrating RAG, LangGraph agents and MCP tools into existing applications through HTTP APIs.

**Status:** REST and MCP clients can search documents and get cited answers through LangGraph.

## Quick start

Install Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run uvicorn app.main:app --reload
```

- Swagger: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc
- Health: http://localhost:8000/api/v1/health
- Database readiness: http://localhost:8000/api/v1/ready

```bash
curl http://localhost:8000/api/v1/health
# {"status":"ok"}
```

## Document ingestion with PostgreSQL

The development stack runs FastAPI and PostgreSQL 17 with pgvector. It applies the
initial schema before starting the API. Both published ports bind to localhost.
Compose checks readiness against the migrated database. The liveness endpoint
can still respond when PostgreSQL is down.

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
characters) and stores overlapping text chunks.

To run the API from your Python environment instead of Docker, start only the
database with `docker compose up -d --wait db`, copy `.env.example` to `.env`
without overwriting an existing file, then run:

```bash
uv run python -m app.db.migrate
uv run uvicorn app.main:app --reload
```

If your local PostgreSQL runs on another port, update the host port mapping and
the local `DATABASE_URL` accordingly (Compose's internal URL stays unchanged).
The Compose database credentials and port bindings are intended for local development.

## Tenant authentication

Set `TENANT_API_KEYS` in the server's `.env` to a JSON object mapping tenant IDs
to distinct API keys. Generate a key for each tenant with
`uv run python -c "import secrets; print(secrets.token_urlsafe(32))"`.
Tenant IDs use lowercase letters, digits, hyphens, and underscores. Keys require
at least 32 URL-safe characters.

```dotenv
APP_ENV=production
TENANT_API_KEYS='{"default":"REPLACE_WITH_GENERATED_KEY","acme":"REPLACE_WITH_ANOTHER_GENERATED_KEY"}'
```

With keys configured, send `Authorization: Bearer <tenant-key>` on document,
search, answer, and MCP requests. In Swagger, use **Authorize** and enter the
key itself. The key selects the tenant, including the documents available for
retrieval and citations. The health endpoint stays public.

Existing documents migrate to the `default` tenant. Give that tenant a key if
you need access to those documents after enabling authentication. Without any
configured keys, local development uses `default`; in production, document
and MCP requests return HTTP 503 until keys are configured.

## Document search

Set `OPENAI_API_KEY` in your environment or local `.env` and restart the API.
With the key configured, new documents send their text chunks to OpenAI's
`text-embedding-3-small` model. Ingestion commits the document, chunks, and
embeddings together. With an empty key, ingestion stores text and keyword search
remains available. OpenAI bills embedding requests by input token.

After applying the schema, backfill chunks from earlier ingestion runs. You can
rerun the backfill after an interruption. It picks up chunks without embeddings.

```bash
uv run python -m app.documents.backfill
# Or, with the Docker Compose stack running
docker compose exec api python -m app.documents.backfill --tenant acme
```

The backfill processes the `default` tenant unless you pass `--tenant`.

In Swagger UI, call **POST /api/v1/documents/search** with:

```json
{
  "query": "KnowledgeEngine HTTP integration",
  "mode": "hybrid",
  "limit": 5
}
```

The default mode, `semantic`, embeds the query and ranks chunks by cosine
similarity. `keyword` uses PostgreSQL English full-text search and includes
chunks awaiting embeddings. `hybrid` combines the two rankings using reciprocal
rank fusion. Its score represents rank rather than cosine similarity. Each result
includes the document ID, title, zero-based chunk position, content, and score.
The limit defaults to 5 and accepts 1–50.

## Ask a question

With `OPENAI_API_KEY` configured and the schema applied, call
**POST /api/v1/answers** with this request in Swagger UI:

```json
{
  "question": "How can a client integrate with KnowledgeEngine?"
}
```

The answer workflow runs hybrid retrieval first. If it finds no chunks, it tries
a broader keyword search once. When both searches are empty, the workflow returns
an empty answer without calling the generation model.

The API sends the original question and up to five retrieved chunks to OpenAI. It uses
`gpt-4.1-mini` by default. Set `OPENAI_ANSWER_MODEL` to use a different Responses
API model that supports Structured Outputs. A successful answer includes
numbered references such as `[1]` and a `citations` array with the referenced
chunks. When the available sources cannot support an answer, the response is
`{"answer": null, "citations": []}`.

## MCP client and server

Start the service with `docker compose up -d --build --wait` or the local quick start.
Check `http://127.0.0.1:8000/api/v1/health` in a browser, then configure your
MCP client to use Streamable HTTP at `http://127.0.0.1:8000/mcp`.

| Tool | Arguments | Result |
| --- | --- | --- |
| `search_documents` | `query`, optional `mode` (default `keyword`) and `limit` | Ranked chunks with source metadata |
| `ask_question` | `question` | An answer with numbered citations and source chunks |

Both tools use the same PostgreSQL data and retrieval logic as the REST API.
Keyword search works without an OpenAI API key. The MCP server accepts loopback
hosts for local development.

The included Python client can list and call the tools:

```bash
uv run python -m app.mcp.client list
uv run python -m app.mcp.client search "HTTP integration" --mode keyword --limit 5
uv run python -m app.mcp.client ask "How do applications integrate with KnowledgeEngine?"
```

For a different local port, put `--url http://127.0.0.1:9000/mcp` before the command.
If you use Docker and do not have `uv` installed on Windows, run the connection
check inside the API container with `docker compose exec api python -m app.mcp.client list`.
When authentication is enabled, configure the MCP client's bearer header.
For the included CLI, set `MCP_ACCESS_TOKEN` in the client process environment
to the tenant key.

## Evaluate retrieval and answers

Run the sample against a disposable database or a dedicated evaluation tenant.
The evaluator ingests the three sample documents in the target tenant. Repeated
runs reuse those documents. If tenant authentication is enabled, set
`KNOWLEDGE_ENGINE_API_KEY` in the evaluator's environment to the tenant key.

```bash
uv run python -m app.evaluation evals/sample.json --mode keyword --k 5
uv run python -m app.evaluation evals/sample.json --mode hybrid --k 5 --answers
```

Use `--url` if the API runs on a different address. Keyword retrieval works
without an OpenAI key. Semantic and hybrid retrieval, and the optional answer
evaluation, use the API's configured OpenAI key.

The JSON report includes per-case results and averages for hit rate, recall,
and mean reciprocal rank at `k`. Retrieval averages include cases with labeled
evidence. With `--answers`, the evaluator also measures citation precision and
recall, required phrase matches, and abstention on unsupported questions. The
answer endpoint uses its own hybrid workflow regardless of the benchmark's
retrieval mode. Phrase checks measure literal, case-insensitive matches.

In a custom suite, a document label can point to an inline document or a UUID
already accessible to the tenant. Each case lists its expected document labels
and zero-based chunk positions. Use an empty evidence list for a question the
service should leave unanswered.

## PHP, Java, and Node.js clients

The [REST integration examples](examples/README.md) show how to authenticate
with a tenant key, ingest a document, search for chunks, and request an answer
with citations.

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
- [x] Embeddings and semantic search
- [x] Hybrid retrieval and cited RAG responses
- [x] LangGraph answer workflow
- [x] MCP client and server
- [x] Authentication and tenant isolation
- [x] Retrieval and answer evaluation
- [x] PHP, Java and Node.js integration examples

See [architecture notes](docs/architecture.md).
