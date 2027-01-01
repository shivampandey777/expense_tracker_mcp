"""Landing page, GitHub OAuth login, dashboard shell, and dashboard JSON API."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html
import logging
import secrets
import time
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal, Protocol, cast
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

import httpx
from fastmcp import FastMCP
from fastmcp.server.auth import AccessToken as FastMCPAccessToken
from fastmcp.server.auth import AuthProvider
from mcp.server.auth.provider import AccessToken, AuthorizationCode
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl
from starlette.requests import Request
from starlette.responses import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)

from ..auth.identity import IdentityError, UserIdentity, identity_from_token
from ..config import Settings
from ..domain.errors import DomainError, ValidationError
from ..observability.context import get_request_id
from ..services.dashboard import DashboardService
from ..services.expenses import ExpenseService
from ..services.incomes import IncomeService
from .session import (
    LOGIN_COOKIE,
    LOGIN_TTL_SECONDS,
    SESSION_COOKIE,
    SESSION_TTL_SECONDS,
    SessionManager,
    WebSession,
)

logger = logging.getLogger(__name__)

_WEB_DIR = Path(__file__).parent
_TEMPLATES_DIR = _WEB_DIR / "templates"
_STATIC_DIR = _WEB_DIR / "static"
_STATIC_FILES = {
    "site.css": "text/css; charset=utf-8",
    "landing.js": "text/javascript; charset=utf-8",
    "dashboard.js": "text/javascript; charset=utf-8",
    "troubleshoot.js": "text/javascript; charset=utf-8",
}
_CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'self'"
)
_MAX_JSON_BODY_BYTES = 64 * 1024


class DashboardOAuthProvider(Protocol):
    """The OAuthProvider subset used by the dashboard login flow."""

    async def register_client(
        self, client_info: OAuthClientInformationFull
    ) -> None: ...

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None: ...

    async def load_authorization_code(
        self,
        client: OAuthClientInformationFull,
        authorization_code: str,
    ) -> AuthorizationCode | None: ...

    async def exchange_authorization_code(
        self,
        client: OAuthClientInformationFull,
        authorization_code: AuthorizationCode,
    ) -> OAuthToken: ...

    async def verify_token(self, token: str) -> AccessToken | None: ...


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _read_template(name: str) -> str:
    return (_TEMPLATES_DIR / name).read_text(encoding="utf-8")


def _secure_cookies(settings: Settings) -> bool:
    return settings.base_url.startswith("https://")


def _security_headers(*, html_response: bool, no_store: bool) -> dict[str, str]:
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "X-Frame-Options": "DENY",
    }
    if html_response:
        headers["Content-Security-Policy"] = _CONTENT_SECURITY_POLICY
    if no_store:
        headers["Cache-Control"] = "no-store"
    return headers


def _request_id(request: Request | None) -> str | None:
    if request is not None:
        value = getattr(request.state, "request_id", None)
        if isinstance(value, str) and value:
            return value
    return get_request_id()


def _error_json(
    message: str,
    *,
    status_code: int,
    code: str,
    hint: str | None = None,
    request: Request | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    payload: dict[str, Any] = {"error": message, "code": code}
    if hint:
        payload["hint"] = hint
    request_id = _request_id(request)
    if request_id:
        payload["request_id"] = request_id
    response_headers = _security_headers(html_response=False, no_store=True)
    if headers:
        response_headers.update(headers)
    return JSONResponse(payload, status_code=status_code, headers=response_headers)


def register_web_routes(
    mcp: FastMCP,
    *,
    settings: Settings,
    auth_provider: AuthProvider,
    expense_service: ExpenseService,
    income_service: IncomeService,
    dashboard_service: DashboardService,
) -> None:
    provider = cast(DashboardOAuthProvider, auth_provider)
    sessions = SessionManager.from_settings(settings)
    base_url = settings.base_url.rstrip("/")
    connector_url = f"{base_url}/mcp"
    callback_uri = f"{base_url}/dashboard/callback"
    client_id = (
        "expense-tracker-dashboard-"
        + hashlib.sha256(base_url.encode("utf-8")).hexdigest()[:16]
    )
    application_type: Literal["web", "native"] = (
        "web" if base_url.startswith("https://") else "native"
    )
    landing_template = _read_template("landing.html")
    dashboard_template = _read_template("dashboard.html")
    error_template = _read_template("error.html")
    troubleshoot_template = _read_template("troubleshoot.html")
    assets: dict[str, tuple[str, str]] = {
        filename: (
            (_STATIC_DIR / filename).read_text(encoding="utf-8"),
            media_type,
        )
        for filename, media_type in _STATIC_FILES.items()
    }

    def html_page(
        template: str,
        *,
        status_code: int = 200,
        replacements: dict[str, str] | None = None,
    ) -> HTMLResponse:
        content = template
        for placeholder, value in (replacements or {}).items():
            content = content.replace(placeholder, value)
        return HTMLResponse(
            content,
            status_code=status_code,
            headers=_security_headers(html_response=True, no_store=True),
        )

    def error_page(
        title: str,
        message: str,
        *,
        status_code: int = 400,
        request: Request | None = None,
    ) -> HTMLResponse:
        request_id = _request_id(request)
        reference_block = (
            f'<p class="micro-copy">Reference: {html.escape(request_id)}</p>'
            if request_id
            else ""
        )
        return html_page(
            error_template,
            status_code=status_code,
            replacements={
                "__ERROR_TITLE__": html.escape(title),
                "__ERROR_MESSAGE__": html.escape(message),
                "__REQUEST_ID_BLOCK__": reference_block,
            },
        )

    def load_session(request: Request) -> WebSession | None:
        return sessions.load_session(
            request.cookies.get(SESSION_COOKIE),
            provider=settings.auth_provider_name,
        )

    def load_api_session(request: Request) -> tuple[WebSession, bool] | None:
        authorization = request.headers.get("authorization", "")
        if authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
            session = sessions.load_session(token, provider=settings.auth_provider_name)
            return (session, True) if session is not None else None
        session = load_session(request)
        return (session, False) if session is not None else None

    def validate_next_url(raw: str | None) -> str | None:
        if raw is None or not raw.strip():
            return None
        parsed = urlsplit(raw.strip())
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.fragment
        ):
            raise ValidationError("Invalid frontend redirect URL")
        origin = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
        if origin not in settings.frontend_origins:
            raise ValidationError("Frontend redirect origin is not allowed")
        return urlunsplit(
            (
                parsed.scheme.lower(),
                parsed.netloc.lower(),
                parsed.path or "/",
                parsed.query,
                "",
            )
        )

    def unauthenticated_json(request: Request) -> JSONResponse:
        return _error_json(
            "Not authenticated",
            status_code=401,
            code="not_authenticated",
            hint=(
                "Sign in again from the dashboard, or reconnect the Expense "
                "Tracker connector, then retry."
            ),
            request=request,
        )

    @mcp.custom_route("/", methods=["GET"])
    async def landing(request: Request) -> Response:
        session = load_session(request)
        auth_href = "/dashboard" if session is not None else "/dashboard/login"
        auth_label = "Open dashboard" if session is not None else "Sign in with GitHub"
        return html_page(
            landing_template,
            replacements={
                "__CONNECTOR_URL__": html.escape(connector_url),
                "__AUTH_HREF__": auth_href,
                "__AUTH_LABEL__": html.escape(auth_label),
            },
        )

    @mcp.custom_route("/troubleshoot", methods=["GET"])
    async def troubleshoot(_: Request) -> Response:
        return html_page(
            troubleshoot_template,
            replacements={
                "__CONNECTOR_URL__": html.escape(connector_url),
                "__BASE_URL__": html.escape(base_url),
            },
        )

    @mcp.custom_route("/favicon.ico", methods=["GET"])
    async def favicon(_: Request) -> Response:
        return RedirectResponse("/logo.svg", status_code=307)

    @mcp.custom_route("/static/{filename}", methods=["GET"])
    async def static_asset(request: Request) -> Response:
        filename = str(request.path_params.get("filename", ""))
        asset = assets.get(filename)
        if asset is None:
            return JSONResponse({"error": "Not found"}, status_code=404)
        content, media_type = asset
        headers = _security_headers(html_response=False, no_store=False)
        headers["Cache-Control"] = "public, max-age=3600"
        return Response(content=content, media_type=media_type, headers=headers)

    @mcp.custom_route("/dashboard", methods=["GET"])
    async def dashboard(request: Request) -> Response:
        session = load_session(request)
        if session is None:
            return RedirectResponse("/?signin=required", status_code=303)
        return html_page(
            dashboard_template,
            replacements={
                "__CSRF_TOKEN__": html.escape(session.csrf_token),
                "__CONNECTOR_URL__": html.escape(connector_url),
            },
        )

    @mcp.custom_route("/dashboard/login", methods=["GET"])
    async def dashboard_login(request: Request) -> Response:
        try:
            next_url = validate_next_url(request.query_params.get("next"))
        except DomainError as exc:
            return error_page(
                "Invalid redirect", str(exc), status_code=400, request=request
            )
        client_info = OAuthClientInformationFull(
            client_id=client_id,
            client_name="Expense Tracker Dashboard",
            redirect_uris=[AnyUrl(callback_uri)],
            grant_types=["authorization_code"],
            response_types=["code"],
            token_endpoint_auth_method="none",
            application_type=application_type,
        )
        try:
            await provider.register_client(client_info)
        except Exception:
            logger.exception("Failed to register dashboard OAuth client")
            return error_page(
                "Sign-in unavailable",
                "Could not start GitHub sign-in. Please try again in a moment. "
                "If it keeps happening, open the troubleshooting page.",
                status_code=503,
                request=request,
            )
        verifier, challenge = _pkce_pair()
        state = secrets.token_urlsafe(24)
        login_cookie = sessions.create_login_state(
            state=state,
            verifier=verifier,
            redirect_uri=callback_uri,
            client_id=client_id,
            next_url=next_url,
        )
        query = urlencode(
            {
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": callback_uri,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": state,
                "resource": connector_url,
            }
        )
        response = RedirectResponse(f"{base_url}/authorize?{query}", status_code=302)
        response.set_cookie(
            LOGIN_COOKIE,
            login_cookie,
            max_age=LOGIN_TTL_SECONDS,
            httponly=True,
            secure=_secure_cookies(settings),
            samesite="lax",
            path="/dashboard",
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    @mcp.custom_route("/dashboard/callback", methods=["GET"])
    async def dashboard_callback(request: Request) -> Response:
        login_state = sessions.load_login_state(request.cookies.get(LOGIN_COOKIE))
        query_error = request.query_params.get("error")
        code = request.query_params.get("code")
        state = request.query_params.get("state")
        if query_error:
            response = error_page(
                "Sign-in cancelled",
                "GitHub sign-in was cancelled or denied. Please try again.",
                status_code=400,
                request=request,
            )
            response.delete_cookie(LOGIN_COOKIE, path="/dashboard")
            return response
        if (
            login_state is None
            or not code
            or not state
            or not hmac.compare_digest(login_state["state"], state)
        ):
            response = error_page(
                "Sign-in expired",
                "Your sign-in session expired or was already used. Please try again.",
                status_code=400,
                request=request,
            )
            response.delete_cookie(LOGIN_COOKIE, path="/dashboard")
            return response

        try:
            # Production GitHub login fast path: the authorization code record
            # already contains the upstream GitHub access token. Read it once,
            # consume the code atomically, and fetch the GitHub profile directly
            # instead of exchanging unused MCP tokens and re-verifying twice.
            identity = await _try_fast_github_login(
                provider,
                code=code,
                login_state=login_state,
                provider_name=settings.auth_provider_name,
            )
            if identity is None:
                client = await provider.get_client(login_state["client_id"])
                if client is None:
                    raise ValueError("Unknown dashboard client")
                auth_code = await provider.load_authorization_code(client, code)
                if auth_code is None or auth_code.expires_at < time.time():
                    raise ValueError("Authorization code expired")
                if str(auth_code.redirect_uri) != login_state["redirect_uri"]:
                    raise ValueError("Redirect URI mismatch")
                digest = (
                    base64.urlsafe_b64encode(
                        hashlib.sha256(login_state["verifier"].encode("ascii")).digest()
                    )
                    .rstrip(b"=")
                    .decode("ascii")
                )
                if not hmac.compare_digest(digest, auth_code.code_challenge):
                    raise ValueError("PKCE verification failed")
                tokens = await provider.exchange_authorization_code(client, auth_code)
                verified = await provider.verify_token(tokens.access_token)
                if verified is None:
                    raise ValueError("Access token verification failed")
                identity = identity_from_token(
                    FastMCPAccessToken(
                        token=verified.token,
                        client_id=verified.client_id,
                        scopes=list(verified.scopes),
                        expires_at=verified.expires_at,
                        resource=verified.resource,
                        subject=verified.subject,
                        claims=dict(verified.claims or {}),
                    ),
                    provider=settings.auth_provider_name,
                )
        except (ValueError, IdentityError):
            logger.warning("Dashboard sign-in callback rejected", exc_info=True)
            response = error_page(
                "Sign-in failed",
                "We could not finish signing you in. Please try again. If it "
                "keeps happening, open the troubleshooting page.",
                status_code=400,
                request=request,
            )
            response.delete_cookie(LOGIN_COOKIE, path="/dashboard")
            return response
        except Exception:
            logger.exception("Dashboard sign-in callback failed")
            response = error_page(
                "Sign-in failed",
                "We could not finish signing you in. Please try again. If it "
                "keeps happening, open the troubleshooting page.",
                status_code=502,
                request=request,
            )
            response.delete_cookie(LOGIN_COOKIE, path="/dashboard")
            return response

        _session, session_cookie = sessions.create_session(identity)
        frontend_next = login_state.get("next")
        if frontend_next:
            fragment = f"token={quote(session_cookie, safe='')}"
            redirect = RedirectResponse(f"{frontend_next}#{fragment}", status_code=302)
        else:
            redirect = RedirectResponse("/dashboard", status_code=302)
            redirect.set_cookie(
                SESSION_COOKIE,
                session_cookie,
                max_age=SESSION_TTL_SECONDS,
                httponly=True,
                secure=_secure_cookies(settings),
                samesite="lax",
                path="/",
            )
        redirect.delete_cookie(LOGIN_COOKIE, path="/dashboard")
        redirect.headers["Cache-Control"] = "no-store"
        return redirect

    @mcp.custom_route("/dashboard/logout", methods=["GET"])
    async def dashboard_logout(_: Request) -> Response:
        response = RedirectResponse("/?logged_out=1", status_code=303)
        response.delete_cookie(SESSION_COOKIE, path="/")
        response.delete_cookie(LOGIN_COOKIE, path="/dashboard")
        response.headers["Cache-Control"] = "no-store"
        return response

    @mcp.custom_route("/api/dashboard/overview", methods=["GET"])
    async def api_dashboard_overview(request: Request) -> Response:
        auth_session = load_api_session(request)
        if auth_session is None:
            return unauthenticated_json(request)
        session, _via_bearer = auth_session
        month = request.query_params.get("month") or None
        currency = request.query_params.get("currency") or None
        months_raw = request.query_params.get("months")
        try:
            months = int(months_raw) if months_raw is not None else 6
        except ValueError:
            return _error_json(
                "months must be an integer",
                status_code=400,
                code="validation_error",
                hint="Pass months as a whole number between 1 and 24.",
                request=request,
            )
        try:
            overview = await dashboard_service.get_overview(
                session.identity,
                month=month,
                months=months,
                currency=currency,
            )
        except DomainError as exc:
            return _error_json(
                str(exc),
                status_code=400,
                code="validation_error",
                hint="Check the requested month, currency, and months value.",
                request=request,
            )
        return JSONResponse(
            overview.model_dump(mode="json"),
            headers=_security_headers(html_response=False, no_store=True),
        )

    @mcp.custom_route("/api/dashboard/transactions", methods=["POST"])
    async def api_dashboard_transactions(request: Request) -> Response:
        auth_session = load_api_session(request)
        if auth_session is None:
            return unauthenticated_json(request)
        session, via_bearer = auth_session
        if not via_bearer:
            csrf_header = request.headers.get("x-csrf-token", "")
            if not csrf_header or not hmac.compare_digest(
                csrf_header, session.csrf_token
            ):
                return _error_json(
                    "Invalid CSRF token. Refresh the page and try again.",
                    status_code=403,
                    code="invalid_csrf",
                    hint=(
                        "Refresh the page and submit again. If your session "
                        "expired, sign in again."
                    ),
                    request=request,
                )
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > _MAX_JSON_BODY_BYTES:
                    return _error_json(
                        "Request body too large",
                        status_code=413,
                        code="payload_too_large",
                        hint="Send a smaller request body.",
                        request=request,
                    )
            except ValueError:
                pass
        try:
            body = await request.json()
        except Exception:
            return _error_json(
                "Invalid JSON body",
                status_code=400,
                code="invalid_json",
                hint="Send a valid JSON object.",
                request=request,
            )
        if not isinstance(body, dict):
            return _error_json(
                "Invalid JSON body",
                status_code=400,
                code="invalid_json",
                hint="Send a valid JSON object.",
                request=request,
            )
        try:
            result = await _add_dashboard_transaction(
                body,
                identity=session.identity,
                expense_service=expense_service,
                income_service=income_service,
            )
        except DomainError as exc:
            return _error_json(
                str(exc),
                status_code=400,
                code="validation_error",
                hint="Check the amount, category, currency, and date and retry.",
                request=request,
            )
        return JSONResponse(
            {"ok": True, "transaction": result},
            status_code=201,
            headers=_security_headers(html_response=False, no_store=True),
        )

    @mcp.custom_route("/api/dashboard/export.csv", methods=["GET"])
    async def api_dashboard_export(request: Request) -> Response:
        auth_session = load_api_session(request)
        if auth_session is None:
            return unauthenticated_json(request)
        session, _via_bearer = auth_session
        month = request.query_params.get("month") or None
        currency = request.query_params.get("currency") or None
        try:
            filename, content = await dashboard_service.export_transactions_csv(
                session.identity, month=month, currency=currency
            )
        except DomainError as exc:
            return _error_json(
                str(exc),
                status_code=400,
                code="validation_error",
                hint="Check the requested month and currency.",
                request=request,
            )
        headers = _security_headers(html_response=False, no_store=True)
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'
        return Response(content, media_type="text/csv; charset=utf-8", headers=headers)


async def _try_fast_github_login(
    provider: DashboardOAuthProvider,
    *,
    code: str,
    login_state: dict[str, str],
    provider_name: str,
) -> UserIdentity | None:
    """Finish a GitHub dashboard login without creating unused MCP tokens.

    Returns ``None`` for providers that do not expose the OAuth proxy code
    store (for example the loopback dev provider), so the caller can use the
    generic exchange + verify flow.
    """
    code_store = getattr(provider, "_code_store", None)
    if code_store is None:
        return None
    code_model = await code_store.get(key=code)
    if code_model is None:
        raise ValueError("Authorization code expired")
    if getattr(code_model, "client_id", None) != login_state["client_id"]:
        raise ValueError("Authorization code client mismatch")
    if str(getattr(code_model, "redirect_uri", "")) != login_state["redirect_uri"]:
        raise ValueError("Redirect URI mismatch")
    expires_at = getattr(code_model, "expires_at", 0)
    if not isinstance(expires_at, (int, float)) or expires_at < time.time():
        raise ValueError("Authorization code expired")
    idp_tokens = getattr(code_model, "idp_tokens", None)
    if not isinstance(idp_tokens, dict):
        return None
    access_token = idp_tokens.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        return None
    digest = (
        base64.urlsafe_b64encode(
            hashlib.sha256(login_state["verifier"].encode("ascii")).digest()
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    stored_challenge = getattr(code_model, "code_challenge", "") or ""
    if not isinstance(stored_challenge, str) or not hmac.compare_digest(
        digest, stored_challenge
    ):
        raise ValueError("PKCE verification failed")
    if not await code_store.delete(key=code):
        raise ValueError("Authorization code already used")
    return await _github_identity_from_access_token(
        access_token, provider_name=provider_name
    )


async def _github_identity_from_access_token(
    access_token: str, *, provider_name: str
) -> UserIdentity:
    response: httpx.Response | None = None
    last_error: httpx.HTTPError | None = None
    for attempt in range(2):
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(
                    "https://api.github.com/user",
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Accept": "application/vnd.github+json",
                        "User-Agent": "ExpenseTrackerMCP",
                    },
                )
        except httpx.HTTPError as exc:
            last_error = exc
            if attempt == 0:
                await asyncio.sleep(0.25)
                continue
            raise ValueError("GitHub user lookup failed") from exc
        if response.status_code in {502, 503, 504} and attempt == 0:
            await asyncio.sleep(0.25)
            continue
        break
    if response is None or response.status_code != 200:
        if last_error is not None:
            raise ValueError("GitHub user lookup failed") from last_error
        raise ValueError("GitHub user lookup failed")
    try:
        data = response.json()
        user_id = data["id"]
        raw_login = data.get("login")
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError("Invalid GitHub user response") from exc
    if isinstance(user_id, bool) or not isinstance(user_id, (int, str)):
        raise ValueError("Invalid GitHub user response")
    subject = str(user_id).strip()[:255]
    if not subject:
        raise ValueError("Invalid GitHub user response")
    login = (
        str(raw_login).strip()[:255]
        if isinstance(raw_login, str) and raw_login.strip()
        else subject
    )
    return UserIdentity(provider=provider_name, subject=subject, login=login)


async def _add_dashboard_transaction(
    body: dict[str, Any],
    *,
    identity: UserIdentity,
    expense_service: ExpenseService,
    income_service: IncomeService,
) -> dict[str, Any]:
    kind = body.get("kind")
    if kind not in ("expense", "income"):
        raise ValidationError("kind must be 'expense' or 'income'")
    raw_amount = body.get("amount")
    if isinstance(raw_amount, bool) or not isinstance(raw_amount, (str, int, float)):
        raise ValidationError("Amount is required")
    try:
        amount = Decimal(str(raw_amount).strip())
    except InvalidOperation as exc:
        raise ValidationError("Amount must be a valid number") from exc
    category = body.get("category")
    if not isinstance(category, str):
        raise ValidationError("Category is required")
    raw_subcategory = body.get("subcategory")
    if raw_subcategory is not None and not isinstance(raw_subcategory, str):
        raise ValidationError("subcategory must be a string")
    subcategory = raw_subcategory if isinstance(raw_subcategory, str) else None
    raw_currency = body.get("currency")
    if raw_currency is not None and not isinstance(raw_currency, str):
        raise ValidationError("currency must be a string")
    currency = raw_currency if isinstance(raw_currency, str) else None
    occurred_on: date | None = None
    raw_date = body.get("occurred_on")
    if raw_date is not None and raw_date != "":
        if not isinstance(raw_date, str):
            raise ValidationError("occurred_on must be YYYY-MM-DD")
        try:
            occurred_on = date.fromisoformat(raw_date)
        except ValueError as exc:
            raise ValidationError("occurred_on must be YYYY-MM-DD") from exc
    raw_note = body.get("note")
    if raw_note is not None and not isinstance(raw_note, str):
        raise ValidationError("note must be a string")
    note = raw_note if isinstance(raw_note, str) else None

    if kind == "expense":
        created = await expense_service.add_expense(
            identity,
            amount=amount,
            category=category,
            subcategory=subcategory,
            currency=currency,
            occurred_on=occurred_on,
            note=note,
        )
        return created.model_dump(mode="json")
    income = await income_service.add_income(
        identity,
        amount=amount,
        category=category,
        currency=currency,
        occurred_on=occurred_on,
        note=note,
    )
    return income.model_dump(mode="json")
