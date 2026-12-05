import argparse
import asyncio
import json
import os
from typing import get_args

import httpx2
from mcp import Client, MCPError
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent

from app.schemas.document import SearchMode

DEFAULT_URL = "http://127.0.0.1:8000/mcp"


async def run(args: argparse.Namespace) -> None:
    token = os.getenv("MCP_ACCESS_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else None
    async with (
        httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(90, connect=5)) as http_client,
        Client(
            streamable_http_client(args.url, http_client=http_client), read_timeout_seconds=90
        ) as client,
    ):
        if args.command == "list":
            page = await client.list_tools()
            print(json.dumps([tool.name for tool in page.tools], indent=2))
            return

        if args.command == "search":
            result = await client.call_tool(
                "search_documents", {"query": args.query, "mode": args.mode, "limit": args.limit}
            )
        else:
            result = await client.call_tool("ask_question", {"question": args.question})

        if result.is_error:
            detail = " ".join(item.text for item in result.content if isinstance(item, TextContent))
            raise SystemExit(detail or "MCP tool call failed")
        print(json.dumps(result.structured_content, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Connect to the KnowledgeEngine MCP server.")
    parser.add_argument("--url", default=DEFAULT_URL)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="List the server's tools")
    search = commands.add_parser("search", help="Search ingested document chunks")
    search.add_argument("query")
    search.add_argument("--mode", choices=get_args(SearchMode), default="keyword")
    search.add_argument("--limit", type=int, default=5)
    ask = commands.add_parser("ask", help="Ask a question and receive citations")
    ask.add_argument("question")
    try:
        asyncio.run(run(parser.parse_args()))
    except MCPError as exc:
        raise SystemExit(f"MCP request failed: {exc}") from None


if __name__ == "__main__":
    main()
