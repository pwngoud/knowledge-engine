import asyncio
import json
from uuid import uuid4

import httpx
import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent
from pydantic import SecretStr

from app.core.config import Settings
from app.main import create_app
from app.mcp import server
from app.schemas.document import SearchHit


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_mcp_discovers_and_calls_tools_over_http(monkeypatch, mode):
    hit = SearchHit(
        document_id=uuid4(),
        title="Setup",
        position=0,
        content="The xylophone service covers setup.",
        score=0.5,
    )
    searches = []

    class TestRepository:
        def search(self, request):
            searches.append((request.query, request.mode, request.limit))
            return [hit]

    def provider_post(url, **kwargs):
        prompt = json.loads(kwargs["json"]["input"])
        assert prompt["sources"][0]["content"] == hit.content
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [
                            {
                                "type": "output_text",
                                "text": json.dumps(
                                    {
                                        "statements": [
                                            {"text": "Setup is covered.", "source_ids": [1]}
                                        ]
                                    }
                                ),
                            }
                        ],
                    }
                ],
            },
        )

    monkeypatch.setattr(
        server,
        "get_settings",
        lambda: Settings(database_url=None, openai_api_key=SecretStr("test")),
    )
    monkeypatch.setattr(
        server.DocumentRepository,
        "from_settings",
        classmethod(lambda cls, settings, tenant_id: TestRepository()),
    )
    monkeypatch.setattr(httpx, "post", provider_post)
    app = create_app()

    async def exercise():
        async with (
            app.router.lifespan_context(app),
            httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app)) as http_client,
            Client(
                streamable_http_client("http://127.0.0.1:8000/mcp", http_client=http_client),
                mode=mode,
            ) as client,
        ):
            listing = await client.list_tools()
            assert {tool.name for tool in listing.tools} == {"search_documents", "ask_question"}
            assert all(tool.annotations.read_only_hint for tool in listing.tools)
            search = await client.call_tool("search_documents", {"query": "xylophone", "limit": 2})
            assert not search.is_error
            assert search.structured_content == {"hits": [hit.model_dump(mode="json")]}
            answer = await client.call_tool("ask_question", {"question": "Is setup included?"})
            assert not answer.is_error
            assert answer.structured_content["answer"] == "Setup is covered. [1]"
            assert answer.structured_content["citations"][0]["document_id"] == str(hit.document_id)

    asyncio.run(exercise())
    assert searches == [("xylophone", "keyword", 2), ("Is setup included?", "hybrid", 5)]


def test_mcp_tool_error_when_storage_is_unconfigured(monkeypatch):
    monkeypatch.setattr(server, "get_settings", lambda: Settings(database_url=None))
    app = create_app()

    async def exercise():
        async with (
            app.router.lifespan_context(app),
            httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app)) as http_client,
            Client(
                streamable_http_client("http://127.0.0.1:8000/mcp", http_client=http_client)
            ) as client,
        ):
            result = await client.call_tool(
                "search_documents", {"query": "test", "mode": "keyword"}
            )
            assert result.is_error
            assert any(
                isinstance(item, TextContent) and "Document storage is not configured" in item.text
                for item in result.content
            )

    asyncio.run(exercise())
