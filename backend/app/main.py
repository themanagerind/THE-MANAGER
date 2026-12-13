"""FastAPI application entrypoint."""
import logging
from pathlib import Path

from typing import Annotated

from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.v1.account_entries import router as account_entries_router
from app.api.v1.admin_change import router as admin_change_router
from app.api.v1.admins import router as admins_router
from app.api.v1.amenities import router as amenities_router
from app.api.v1.auth import router as auth_router
from app.api.v1.complaints import router as complaints_router
from app.api.v1.expense_bills import router as expense_bills_router
from app.api.v1.manager_todos import router as manager_todos_router
from app.api.v1.notices import router as notices_router
from app.api.v1.notifications import router as notifications_router
from app.api.v1.payments import router as payments_router
from app.api.v1.properties import router as properties_router
from app.api.v1.proposals import router as proposals_router
from app.api.v1.reports import router as reports_router
from app.api.v1.residents import router as residents_router
from app.api.v1.societies import router as societies_router
from app.api.v1.staff import router as staff_router
from app.api.v1.subadmins import router as subadmins_router
from app.api.v1.team import router as team_router
from app.api.v1.audit import router as audit_router
from app.api.v1.uploads import router as uploads_router
from app.api.v1.users import router as users_router
from app.api.v1.visitors import router as visitors_router
from app.api.v1.wallet_redemptions import router as wallet_redemptions_router
from app.api.v1.showcase_prefill import router as showcase_prefill_router
from app.core.audit import AuditMiddleware
from app.core.config import get_settings
from app.core.db import get_db
from app.core.redis_client import get_redis

settings = get_settings()
logger = logging.getLogger("app")

app = FastAPI(title=settings.app_name)

_cors_origins = settings.cors_origins if isinstance(settings.cors_origins, list) else ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    # Wildcard origins + credentialed requests is a known-bad combo: browsers
    # forbid it outright (fetch() rejects a credentialed request whose
    # response carries `Access-Control-Allow-Origin: *`), but some CORS
    # middlewares — Starlette's included — instead reflect the request's
    # actual Origin header back verbatim, which quietly defeats the
    # wildcard's "any origin, but anonymous only" intent. Only allow
    # credentials once real origin(s) are configured.
    allow_credentials=_cors_origins != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Host-header forgery defense-in-depth. No new config: reuses CORS_ORIGINS'
# hostnames, since the only legitimate Host values in production are the
# same frontend origin(s) already configured there — and CORS_ORIGINS is
# already guaranteed non-wildcard in production by _refuse_insecure_
# production_config. Dev/test keep the unrestricted "*" (no origins
# configured there), so this never affects local runs or the test client's
# `Host: test` requests.
_allowed_hosts = ["*"] if _cors_origins == ["*"] else [urlparse(o).hostname or o for o in _cors_origins]

# Health checks skip the Host check: an AWS load balancer (and ECS/Docker)
# probes the container by its IP address, so the Host header is that IP,
# never the app's domain — with the check on, every probe got 400 and the
# target was marked unhealthy. The two health endpoints return only a
# status, so there is nothing for a forged Host to abuse there.
_HEALTH_PATHS = {"/health", "/health/ready"}


class _TrustedHostExceptHealth(TrustedHostMiddleware):
    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["path"] in _HEALTH_PATHS:
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


app.add_middleware(_TrustedHostExceptHealth, allowed_hosts=_allowed_hosts)

# Audit trail for sensitive actions and every 403 (app/core/audit.py).
app.add_middleware(AuditMiddleware)

# Pure-JSON API hardening headers — defense-in-depth, not a response to any
# known exploit here. Content-Security-Policy is skipped on /docs, /redoc,
# /openapi.json since Swagger/ReDoc load their own JS/CSS from a CDN and a
# strict policy there would just break the docs UI.
_DOCS_PATHS = {"/docs", "/redoc", "/openapi.json"}


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
    if request.url.path not in _DOCS_PATHS:
        response.headers["Content-Security-Policy"] = "default-src 'none'"
    return response


app.include_router(auth_router, prefix="/api/v1")
app.include_router(admins_router, prefix="/api/v1")
app.include_router(admin_change_router, prefix="/api/v1")
app.include_router(societies_router, prefix="/api/v1")
app.include_router(properties_router, prefix="/api/v1")
app.include_router(residents_router, prefix="/api/v1")
app.include_router(subadmins_router, prefix="/api/v1")
app.include_router(staff_router, prefix="/api/v1")
app.include_router(payments_router, prefix="/api/v1")
app.include_router(uploads_router, prefix="/api/v1")
app.include_router(proposals_router, prefix="/api/v1")
app.include_router(expense_bills_router, prefix="/api/v1")
app.include_router(manager_todos_router, prefix="/api/v1")
app.include_router(complaints_router, prefix="/api/v1")
app.include_router(visitors_router, prefix="/api/v1")
app.include_router(notices_router, prefix="/api/v1")
app.include_router(amenities_router, prefix="/api/v1")
app.include_router(account_entries_router, prefix="/api/v1")
app.include_router(users_router, prefix="/api/v1")
app.include_router(reports_router, prefix="/api/v1")
app.include_router(notifications_router, prefix="/api/v1")
app.include_router(wallet_redemptions_router, prefix="/api/v1")
app.include_router(showcase_prefill_router, prefix="/api/v1")
app.include_router(team_router, prefix="/api/v1")
app.include_router(audit_router, prefix="/api/v1")

# Audit fix: uploaded payment-proof files used to be served by a public
# StaticFiles mount here with no authentication at all. Files are now only
# readable through GET /payments/{payment_id}/proofs/{proof_id}/file
# (app/api/v1/payments.py), which enforces the same authorization as the
# proof-listing endpoint. This just ensures the storage directory exists.
Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """API Contract Freeze — production security: never leak a stack trace
    or internal error detail to the client. HTTPException (400/401/403/404/
    409/429 etc, all raised deliberately throughout the services) is NOT
    caught here — FastAPI handles those with their own status + detail as
    normal; this only catches genuinely unexpected exceptions (Section 41:
    structured logging, no print statements)."""
    logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "Internal server error"},
    )


@app.get("/health")
async def health() -> dict:
    """Section 41 — required for load balancer health checks.
    Pure liveness only: confirms the process is up and answering HTTP,
    not that it can actually serve a request (no DB/Redis access) — use
    /health/ready for that. Kept deliberately dependency-free so it never
    itself becomes unreachable for a reason unrelated to the process
    being alive."""
    return {"status": "ok"}


@app.get("/health/ready")
async def health_ready(db: Annotated[AsyncSession, Depends(get_db)]) -> JSONResponse:
    """Readiness check — /health alone previously reported "ok" even with
    Postgres or Redis unreachable, since it never touched either; a load
    balancer or Docker HEALTHCHECK relying on it would keep routing
    traffic to (or calling itself healthy as) a container that 500s on
    every real request. This actually exercises both."""
    problems = []
    try:
        await db.execute(text("SELECT 1"))
    except Exception:
        problems.append("database")
    try:
        await get_redis().ping()
    except Exception:
        problems.append("redis")

    if problems:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not ready", "unreachable": problems},
        )
    return JSONResponse(status_code=status.HTTP_200_OK, content={"status": "ready"})
