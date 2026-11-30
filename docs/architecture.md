# Architecture

KnowledgeEngine is an independent HTTP service. Existing PHP, Java, Node.js and other applications can consume its versioned API.

## Current foundation

- app/main.py: application factory and router registration.
- app/core: environment-backed configuration.
- app/api/v1: HTTP transport and versioned routes.
- app/schemas: validated API contracts.
- tests: HTTP contract tests.

## Planned boundaries

RAG ingestion, retrieval and generation will live in a separate domain layer. LangGraph workflows will orchestrate retrieval and tools. MCP adapters will connect external systems. PostgreSQL/pgvector will store knowledge, with Redis added only when required.

The current health endpoint reports liveness only. Authentication, readiness, tenant isolation, persistence, AI capabilities and evaluation are not implemented yet. Do not expose this development service publicly.
