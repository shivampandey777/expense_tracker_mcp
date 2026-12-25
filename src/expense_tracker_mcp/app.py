"""FastMCP application factory and ASGI wiring."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastmcp import FastMCP
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import __version__
from .auth import build_auth_provider
from .config import Settings
from .db.engine import create_database_engine, create_session_factory
from .services.account import AccountService
from .services.expenses import ExpenseService
from .tools.account import register_account_tools
from .tools.expenses import register_expense_tools

logger = logging.getLogger(__name__)


def build_mcp(settings: Settings) -> tuple[FastMCP, AsyncEngine]:
    """Build the FastMCP server, its database engine, and its tools."""
    engine = create_database_engine(settings)
    session_factory: async_sessionmaker[AsyncSession] = create_session_factory(engine)
    auth_provider = build_auth_provider(settings)

    @asynccontextmanager
    async def lifespan(_: FastMCP) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await engine.dispose()

    mcp = FastMCP(
        settings.app_name,
        version=__version__,
        auth=auth_provider,
        lifespan=lifespan,
        mask_error_details=settings.environment == "production",
    )

    register_account_tools(
        mcp,
        account_service=AccountService(
            session_factory, default_currency=settings.default_currency
        ),
        provider=settings.auth_provider_name,
    )
    register_expense_tools(
        mcp,
        expense_service=ExpenseService(
            session_factory, default_currency=settings.default_currency
        ),
        provider=settings.auth_provider_name,
    )

    @mcp.custom_route("/healthz", methods=["GET"])
    async def healthz(_: Request) -> JSONResponse:
        """Unauthenticated liveness + database connectivity check."""
        try:
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        except Exception:
            logger.warning("Health check failed: database unavailable", exc_info=True)
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ok"})

    return mcp, engine


def create_http_app(settings: Settings) -> Starlette:
    """Create the Streamable HTTP ASGI app mounted at /mcp."""
    mcp, _engine = build_mcp(settings)
    is_production = settings.environment == "production"
    return mcp.http_app(
        path="/mcp",
        stateless_http=settings.stateless_http,
        host_origin_protection=True if is_production else "auto",
        allowed_hosts=settings.allowed_hosts if is_production else None,
    )
