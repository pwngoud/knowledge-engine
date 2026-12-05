from fastapi import FastAPI
from starlette.routing import Route

from app.api.v1.router import router
from app.core.config import get_settings
from app.mcp.server import MCPTransport, mcp_lifespan


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(title=settings.app_name, version="0.1.0", lifespan=mcp_lifespan)
    application.include_router(router, prefix="/api/v1")
    application.router.routes.append(Route("/mcp", MCPTransport(), include_in_schema=False))
    return application


app = create_app()
