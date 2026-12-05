import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager

import psycopg
from fastapi import FastAPI, HTTPException
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from app.core.auth import authenticated_tenant, bearer_auth
from app.core.config import Settings, get_settings
from app.documents.answer_workflow import run_answer_workflow
from app.documents.answers import AnswerServiceUnavailable, InvalidAnswer
from app.documents.embeddings import EmbeddingError
from app.documents.repository import DocumentRepository, StorageNotConfigured
from app.schemas.answer import AnswerResponse
from app.schemas.document import DocumentSearch, QueryText, SearchHit, SearchLimit, SearchMode

logger = logging.getLogger(__name__)


class SearchResults(BaseModel):
    hits: list[SearchHit]


@contextmanager
def document_services(ctx: Context) -> Iterator[tuple[Settings, DocumentRepository]]:
    request = ctx.request_context.request
    if not isinstance(request, Request) or not hasattr(request.state, "tenant_id"):
        raise ToolError("Tenant authentication is required")
    settings = get_settings()
    try:
        yield settings, DocumentRepository.from_settings(settings, request.state.tenant_id)
    except (StorageNotConfigured, EmbeddingError, AnswerServiceUnavailable) as exc:
        raise ToolError(str(exc)) from exc
    except psycopg.Error as exc:
        logger.warning("Document storage failure: %s", type(exc).__name__)
        raise ToolError("Document storage is unavailable") from exc
    except InvalidAnswer as exc:
        raise ToolError("Answer service returned an invalid answer") from exc


def create_mcp_server() -> MCPServer:
    server = MCPServer("KnowledgeEngine")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
    async def search_documents(
        ctx: Context, query: QueryText, limit: SearchLimit = 5, mode: SearchMode = "keyword"
    ) -> SearchResults:
        """Search ingested chunks. Keyword mode is the default and needs no model."""
        request = DocumentSearch(query=query, limit=limit, mode=mode)
        with document_services(ctx) as (_, store):
            return SearchResults(hits=await run_in_threadpool(store.search, request))

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
    async def ask_question(ctx: Context, question: QueryText) -> AnswerResponse:
        """Ask the configured model a question using retrieved chunks and return cited sources."""
        with document_services(ctx) as (settings, store):
            return await run_in_threadpool(run_answer_workflow, question, store, settings)

    return server


@asynccontextmanager
async def mcp_lifespan(app: FastAPI) -> AsyncIterator[None]:
    server = create_mcp_server()
    app.state.mcp_http = server.streamable_http_app(json_response=True, stateless_http=True)
    async with server.session_manager.run():
        yield


class MCPTransport:
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope)
        try:
            request.state.tenant_id = authenticated_tenant(
                get_settings(), await bearer_auth(request)
            )
        except HTTPException as exc:
            response = JSONResponse(
                {"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers
            )
            await response(scope, receive, send)
            return
        await scope["app"].state.mcp_http(scope, receive, send)
