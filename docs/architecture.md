# Architecture

KnowledgeEngine is an independent HTTP service. Existing PHP, Java, Node.js and other applications can consume its versioned API.

## Current foundation

- app/main.py: application factory and router registration.
- app/core: environment-backed configuration.
- app/api/v1: HTTP transport and versioned routes.
- app/schemas: validated API contracts.
- app/documents: deterministic chunking and the PostgreSQL repository.
- app/db: transactional initial schema setup, including the pgvector extension.
- tests: HTTP contract tests and a PostgreSQL persistence test.

## Planned boundaries

Text ingestion stores source documents and ordered chunks in one transaction. Retrieval and generation will build on that domain layer. LangGraph workflows will orchestrate retrieval and tools. MCP adapters will connect external systems. PostgreSQL stores documents and chunks, with Redis added only when required.

The current health endpoint reports liveness only. Authentication, readiness, tenant isolation, embeddings, retrieval and evaluation are not implemented yet. Do not expose this development service publicly.
