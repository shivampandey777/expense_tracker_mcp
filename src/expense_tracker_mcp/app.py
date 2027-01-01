"""FastMCP application factory and ASGI wiring."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastmcp import FastMCP
from mcp.types import Icon
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import (
    JSONResponse,
    PlainTextResponse,
    Response,
)

from . import __version__
from .auth import build_auth_provider
from .branding import LOGO_MEDIA_TYPE, LOGO_PATH, LOGO_SVG
from .config import Settings
from .db.engine import create_database_engine, create_session_factory
from .observability.metrics import METRICS
from .observability.middleware import RequestObservabilityMiddleware
from .observability.rate_limit import FixedWindowRateLimiter, IpRateLimitMiddleware
from .services.account import AccountService
from .services.budgets import BudgetService
from .services.dashboard import DashboardService
from .services.expenses import ExpenseService
from .services.incomes import IncomeService
from .services.recurring import RecurringService
from .tools.account import register_account_tools
from .tools.budgets import register_budget_tools
from .tools.categories import register_category_tools
from .tools.common import ToolGuards
from .tools.expenses import register_expense_tools
from .tools.incomes import register_income_tools
from .tools.recurring import register_recurring_tools
from .web.routes import register_web_routes

logger = logging.getLogger(__name__)


def build_mcp(settings: Settings) -> tuple[FastMCP, AsyncEngine]:
    """Build the FastMCP server, its database engine, and its tools."""
    engine = create_database_engine(settings)
    session_factory: async_sessionmaker[AsyncSession] = create_session_factory(engine)
    auth_provider = build_auth_provider(settings)
    guards = ToolGuards(
        FixedWindowRateLimiter(settings.rate_limit_user_per_minute, 60.0)
    )

    @asynccontextmanager
    async def lifespan(_: FastMCP) -> AsyncIterator[None]:
        logger.info(
            "server_startup",
            extra={
                "event": "server_startup",
                "version": __version__,
                "environment": settings.environment,
                "auth_mode": settings.auth_mode,
                "base_url": settings.base_url,
            },
        )
        try:
            yield
        finally:
            await engine.dispose()
            logger.info("server_shutdown", extra={"event": "server_shutdown"})

    mcp = FastMCP(
        settings.app_name,
        version=__version__,
        auth=auth_provider,
        lifespan=lifespan,
        mask_error_details=settings.environment == "production",
        icons=[
            Icon(
                src=f"{settings.base_url.rstrip('/')}{LOGO_PATH}",
                mime_type=LOGO_MEDIA_TYPE,
                sizes=["any"],
            )
        ],
    )

    register_category_tools(
        mcp,
        provider=settings.auth_provider_name,
        guards=guards,
    )
    register_account_tools(
        mcp,
        account_service=AccountService(
            session_factory, default_currency=settings.default_currency
        ),
        provider=settings.auth_provider_name,
        guards=guards,
    )
    expense_service = ExpenseService(
        session_factory,
        default_currency=settings.default_currency,
        max_expenses_per_user=settings.max_expenses_per_user,
        max_export_rows=settings.max_export_rows,
    )
    register_expense_tools(
        mcp,
        expense_service=expense_service,
        provider=settings.auth_provider_name,
        guards=guards,
    )
    income_service = IncomeService(
        session_factory,
        default_currency=settings.default_currency,
        max_incomes_per_user=settings.max_incomes_per_user,
        max_export_rows=settings.max_export_rows,
    )
    register_income_tools(
        mcp,
        income_service=income_service,
        provider=settings.auth_provider_name,
        guards=guards,
    )
    register_budget_tools(
        mcp,
        budget_service=BudgetService(
            session_factory, default_currency=settings.default_currency
        ),
        provider=settings.auth_provider_name,
        guards=guards,
    )
    register_recurring_tools(
        mcp,
        recurring_service=RecurringService(
            session_factory,
            default_currency=settings.default_currency,
            max_expenses_per_user=settings.max_expenses_per_user,
        ),
        provider=settings.auth_provider_name,
        guards=guards,
    )
    register_web_routes(
        mcp,
        settings=settings,
        auth_provider=auth_provider,
        expense_service=expense_service,
        income_service=income_service,
        dashboard_service=DashboardService(
            session_factory, default_currency=settings.default_currency
        ),
    )

    @mcp.custom_route(LOGO_PATH, methods=["GET"])
    async def logo(_: Request) -> Response:
        """Public project logo used by the OAuth consent page and docs."""
        return Response(
            content=LOGO_SVG,
            media_type=LOGO_MEDIA_TYPE,
            headers={"Cache-Control": "public, max-age=86400"},
        )

    def _public_headers(request: Request) -> dict[str, str]:
        headers = {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        }
        request_id = getattr(request.state, "request_id", None)
        if isinstance(request_id, str) and request_id:
            headers["X-Request-ID"] = request_id
        return headers

    @mcp.custom_route("/livez", methods=["GET"])
    async def livez(request: Request) -> JSONResponse:
        """Static liveness probe that never touches the database."""
        return JSONResponse(
            {
                "status": "ok",
                "service": settings.app_name,
                "version": __version__,
                "timestamp": datetime.now(UTC).isoformat(),
                "request_id": getattr(request.state, "request_id", None),
            },
            headers=_public_headers(request),
        )

    @mcp.custom_route("/healthz", methods=["GET"])
    async def healthz(request: Request) -> JSONResponse:
        """Readiness check: verifies database connectivity."""
        try:
            async with asyncio.timeout(5):
                async with engine.connect() as connection:
                    await connection.execute(text("SELECT 1"))
        except Exception as exc:
            logger.warning(
                "healthz_database_unavailable",
                extra={
                    "event": "healthz_database_unavailable",
                    "error_type": type(exc).__name__,
                    "request_id": getattr(request.state, "request_id", None),
                },
            )
            return JSONResponse(
                {
                    "status": "unavailable",
                    "message": "Database is temporarily unavailable.",
                    "hint": (
                        "If this persists, the free Postgres instance may be "
                        "waking up or out of quota. Retry in a few seconds."
                    ),
                    "request_id": getattr(request.state, "request_id", None),
                },
                status_code=503,
                headers=_public_headers(request),
            )
        return JSONResponse(
            {
                "status": "ok",
                "service": settings.app_name,
                "version": __version__,
                "request_id": getattr(request.state, "request_id", None),
            },
            headers=_public_headers(request),
        )

    @mcp.custom_route("/api/status", methods=["GET"])
    async def api_status(request: Request) -> JSONResponse:
        """Public, low-cost service status and in-process metrics snapshot."""
        snapshot = METRICS.snapshot()
        base = settings.base_url.rstrip("/")
        return JSONResponse(
            {
                "status": "ok",
                "service": settings.app_name,
                "version": __version__,
                "timestamp": datetime.now(UTC).isoformat(),
                "uptime_seconds": snapshot["uptime_seconds"],
                "connector_url": f"{base}/mcp",
                "oauth_metadata_url": (
                    f"{base}/.well-known/oauth-authorization-server"
                ),
                "livez_url": f"{base}/livez",
                "health_url": f"{base}/healthz",
                "metrics_url": f"{base}/metrics",
                "troubleshooting_url": f"{base}/troubleshoot",
                "checks": {"liveness": "ok"},
                "metrics": snapshot,
                "request_id": getattr(request.state, "request_id", None),
            },
            headers=_public_headers(request),
        )

    @mcp.custom_route("/metrics", methods=["GET"])
    async def metrics(request: Request) -> PlainTextResponse:
        """Prometheus text exposition of aggregate process metrics."""
        return PlainTextResponse(
            METRICS.prometheus(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
            headers=_public_headers(request),
        )

    return mcp, engine


def create_http_app(settings: Settings) -> Starlette:
    """Create the Streamable HTTP ASGI app mounted at /mcp."""
    mcp, _engine = build_mcp(settings)
    is_production = settings.environment == "production"
    app = mcp.http_app(
        path="/mcp",
        stateless_http=settings.stateless_http,
        host_origin_protection=True if is_production else "auto",
        allowed_hosts=settings.allowed_hosts if is_production else None,
        allowed_origins=settings.frontend_origins,
    )
    app.add_middleware(
        IpRateLimitMiddleware,
        limiter=FixedWindowRateLimiter(settings.rate_limit_ip_per_minute, 60.0),
        trust_proxy_headers=settings.trust_proxy_headers,
    )
    # Order matters: CORS is outermost, then observability (so it sees rate-limit
    # responses and adds request IDs), then the per-IP rate limiter.
    app.add_middleware(
        RequestObservabilityMiddleware,
        base_url=settings.base_url,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.frontend_origins,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-CSRF-Token",
            "X-Request-ID",
        ],
        expose_headers=["Content-Disposition", "X-Request-ID", "Retry-After"],
        allow_credentials=False,
        max_age=600,
    )
    return app
