# Architecture

KnowledgeEngine is an independent HTTP service. Existing PHP, Java, Node.js and other applications can consume its versioned API.

## Current foundation

- app/main.py: application factory and router registration.
- app/core: environment-backed configuration.
- app/api/v1: HTTP transport and versioned routes.
- app/schemas: validated API contracts.
- app/documents: chunking, OpenAI embeddings, retrieval, and the LangGraph answer workflow.
- app/db: transactional schema setup for pgvector and indexed PostgreSQL full-text search.
- app/mcp: Streamable HTTP tool server and command-line client.
- tests: HTTP contract tests and a PostgreSQL persistence test.

## Retrieval and answers

Text ingestion stores source documents, ordered chunks, and optional embeddings in one
transaction. A backfill embeds previously stored chunks in batches. A stored full-text
column indexes chunk content, including chunks without vectors. Hybrid retrieval combines
full-text and exact cosine rankings with reciprocal rank fusion. The answer graph starts
with hybrid search. If that yields no hits, it tries keyword search with the question terms
joined by OR. The generation node sends the original question and the retrieved chunks to
the model, then resolves citation IDs against those chunks.

```mermaid
flowchart LR
    Start([Question]) --> Hybrid[Hybrid search]
    Hybrid -->|Chunks found| Generate[Generate and validate citations]
    Hybrid -->|No chunks| Keywords[Broaden keyword search]
    Keywords -->|Chunks found| Generate
    Keywords -->|No chunks| Empty([Empty answer])
    Generate --> Finish([Cited answer or empty answer])
```

The FastAPI application starts an MCP session manager with its lifespan. The
stateless `/mcp` endpoint exposes search and cited answers, using the same
repository and answer graph as the REST API.

## Tenant boundaries

REST dependencies and the MCP transport validate the bearer key and select the
tenant before document operations run. The repository uses that tenant for
document reads, chunk searches, duplicate detection, and embedding backfill.
Search filters candidate chunks by tenant before ranking, so the answer graph
only receives chunks from the authenticated tenant. The schema migration assigns
existing documents to `default` and enforces uniqueness per tenant.

The evaluation CLI uses the same authenticated HTTP routes as other clients.
It checks ranked chunks and cited answers against labeled examples.

The health endpoint reports liveness. The readiness endpoint checks that the
configured database has the schema required for document operations and, in
production, that tenant authentication is configured. Compose uses readiness
for its API health check.
