"""
Dristik AI FastAPI Main Entrypoint
Enterprise-grade autonomous website intelligence & growth auditor API Gateway.
"""
from contextlib import asynccontextmanager
import logging
import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import mount_http
from app.core.config import settings, validate_production_configuration
from app.identity.store import get_store

from app.logging_config import setup_logging

setup_logging()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    validate_production_configuration(settings)
    get_store().seed_system()
    try:
        from app.connectors.authority.store import ExternalStore
        ExternalStore().ensure_schema()
    except Exception as exc:
        logging.getLogger(__name__).info("external authority schema init skipped: %s", type(exc).__name__)
    require_workers = os.getenv("REQUIRE_BACKGROUND_WORKERS", "").strip().lower() in ("1", "true", "yes")
    # RUN_BACKGROUND_WORKERS=false: this process only serves HTTP. Durable jobs and schedules are run
    # by separate `python -m app.workers.run` processes (see deployment), so API servers can scale out.
    run_workers = background_workers_enabled()
    _app.state.run_background_workers = run_workers
    _app.state.worker_queue_ready = False
    _app.state.worker_queue_error = None
    _app.state.scheduler_ready = False
    _app.state.scheduler_error = None
    if run_workers:
        try:
            from app.workers.run import start_background_workers
            await start_background_workers()
            _app.state.worker_queue_ready = True
            _app.state.scheduler_ready = True
        except Exception as exc:
            _app.state.worker_queue_error = str(exc)
            logging.getLogger(__name__).error("Background worker startup failed: %s", exc)
            if require_workers:
                raise
    else:
        logging.getLogger(__name__).info("RUN_BACKGROUND_WORKERS=false: jobs and schedules run in worker processes.")
    yield
    if run_workers:
        from app.workers.run import stop_background_workers
        await stop_background_workers()
    try:
        from app.crawl.browser import BrowserRenderService
        await BrowserRenderService.shutdown()
    except Exception as exc:
        logging.getLogger(__name__).debug("BrowserRenderService shutdown skipped: %s", exc)
    try:
        from app.core.inference.llm_client import close_pooled_http_clients
        await close_pooled_http_clients()
    except Exception:
        pass
    try:
        from app.db.connection import dispose_unified_engines
        dispose_unified_engines()
    except Exception:
        pass
    try:
        from app.db.compat import close_pools
        close_pools()
    except Exception:
        pass


def background_workers_enabled() -> bool:
    return os.getenv("RUN_BACKGROUND_WORKERS", "true").strip().lower() not in ("0", "false", "no", "off")



from typing import Optional
from fastapi.openapi.docs import get_swagger_ui_html, get_redoc_html
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi import Depends, HTTPException, status
from app.domain.enums import UserRole
from app.identity.authorizer import ORG_STAFF_ROLES, UserIdentity
from app.identity.deps import get_current_user_optional
from app.identity import service

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Dristik AI: Enterprise Evidence-Driven Website Intelligence Platform",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

security = HTTPBasic(auto_error=False)


def verify_docs_access(
    credentials: Optional[HTTPBasicCredentials] = Depends(security),
    current_user: Optional[UserIdentity] = Depends(get_current_user_optional),
) -> UserIdentity:
    """Ensure only Admin or Staff can access API documentation."""
    # 1. Existing session cookie or Bearer token
    if current_user:
        is_staff_or_admin = (
            current_user.is_system
            or current_user.role in (UserRole.SYSTEM_ADMIN, UserRole.OWNER, UserRole.ADMIN)
            or current_user.role in ORG_STAFF_ROLES
        )
        if is_staff_or_admin:
            return current_user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access restricted to administrators and staff members.",
        )

    # 2. HTTP Basic Auth dialog in browser
    if credentials:
        try:
            user, token = service.login(credentials.username, credentials.password)
            service.logout(token)  # the browser resends the password each time; keep no session for it
            is_staff_or_admin = (
                user.is_system
                or user.role in (UserRole.SYSTEM_ADMIN, UserRole.OWNER, UserRole.ADMIN)
                or user.role in ORG_STAFF_ROLES
            )
            if is_staff_or_admin:
                return user
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access restricted to administrators and staff members.",
            )
        except service.MfaRequired as exc:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This account uses two-factor sign-in. Sign in to Dristik in this browser, then open the docs again.",
            ) from exc
        except ValueError:
            pass

    # 3. Prompt browser for credentials
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Admin or Staff authentication required.",
        headers={"WWW-Authenticate": "Basic"},
    )


import json
from fastapi.responses import HTMLResponse, JSONResponse, Response

@app.get("/docs", include_in_schema=False)
def get_documentation(_user: UserIdentity = Depends(verify_docs_access)):
    html_resp = get_swagger_ui_html(openapi_url="/openapi.json", title=f"{settings.APP_NAME} - Swagger UI")
    body = html_resp.body.decode("utf-8")
    top_bar = """
    <div style="background: #0f172a; border-bottom: 1px solid #334155; padding: 12px 24px; display: flex; align-items: center; justify-content: space-between; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; color: #f8fafc; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.1); position: sticky; top: 0; z-index: 9999;">
      <div style="display: flex; align-items: center; gap: 12px;">
        <span style="font-weight: 700; font-size: 16px; letter-spacing: -0.02em;">Dristik AI API Hub</span>
        <span style="background: rgba(56, 189, 248, 0.15); color: #38bdf8; font-size: 12px; font-weight: 600; padding: 3px 8px; border-radius: 9999px; border: 1px solid rgba(56, 189, 248, 0.3);">340+ Endpoints</span>
      </div>
      <div style="display: flex; align-items: center; gap: 10px;">
        <a id="download-json-btn" href="/api/v1/openapi/download" download="dristik_api_list.json" style="display: inline-flex; align-items: center; gap: 8px; background: #2563eb; color: #ffffff; text-decoration: none; padding: 8px 16px; border-radius: 6px; font-size: 13px; font-weight: 600; box-shadow: 0 1px 3px rgba(0,0,0,0.2); transition: background 0.15s ease;">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
          ⬇ 1-Click Download JSON
        </a>
        <a id="download-md-btn" href="/api/v1/openapi/markdown" download="dristik_api_list.md" style="display: inline-flex; align-items: center; gap: 8px; background: #1e293b; border: 1px solid #475569; color: #f1f5f9; text-decoration: none; padding: 8px 14px; border-radius: 6px; font-size: 13px; font-weight: 500;">
          ⬇ Download Markdown (.md)
        </a>
        <a href="/redoc" target="_blank" style="display: inline-flex; align-items: center; gap: 6px; background: #334155; color: #e2e8f0; text-decoration: none; padding: 8px 14px; border-radius: 6px; font-size: 13px; font-weight: 500;">
          ReDoc View
        </a>
      </div>
    </div>
    """
    body = body.replace('<div id="swagger-ui">', top_bar + '<div id="swagger-ui">')
    return HTMLResponse(content=body)


@app.get("/redoc", include_in_schema=False)
def get_redoc_documentation(_user: UserIdentity = Depends(verify_docs_access)):
    return get_redoc_html(openapi_url="/openapi.json", title=f"{settings.APP_NAME} - ReDoc")


@app.get("/openapi.json", include_in_schema=False)
def get_open_api_endpoint(_user: UserIdentity = Depends(verify_docs_access)):
    return JSONResponse(
        get_openapi(
            title=settings.APP_NAME,
            version=settings.APP_VERSION,
            description="Dristik AI: Enterprise Evidence-Driven Website Intelligence Platform",
            routes=app.routes,
        )
    )


@app.get("/api/v1/openapi/download", include_in_schema=False)
@app.get("/openapi.json/download", include_in_schema=False)
def download_openapi_json(_user: UserIdentity = Depends(verify_docs_access)):
    schema = get_openapi(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description="Dristik AI: Enterprise Evidence-Driven Website Intelligence Platform",
        routes=app.routes,
    )
    return Response(
        content=json.dumps(schema, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="dristik_api_list.json"'},
    )


@app.get("/api/v1/openapi/markdown", include_in_schema=False)
def download_openapi_markdown(_user: UserIdentity = Depends(verify_docs_access)):
    schema = get_openapi(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description="Dristik AI: Enterprise Evidence-Driven Website Intelligence Platform",
        routes=app.routes,
    )
    lines = [
        f"# {settings.APP_NAME} - API Reference List",
        f"**Version**: {settings.APP_VERSION}  ",
        f"**Total Paths**: {len(schema.get('paths', {}))}  \n",
        "| Method | Endpoint Path | Summary | Tags |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for path, methods in sorted(schema.get("paths", {}).items()):
        for method, spec in methods.items():
            if method.lower() not in ("get", "post", "put", "delete", "patch", "options", "head"):
                continue
            summary = (spec.get("summary") or spec.get("description") or "").replace("\n", " ").strip()
            if len(summary) > 80:
                summary = summary[:77] + "..."
            tags = ", ".join(spec.get("tags", []))
            lines.append(f"| `{method.upper()}` | `{path}` | {summary or '-'} | {tags or '-'} |")

    return Response(
        content="\n".join(lines),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="dristik_api_list.md"'},
    )


origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
]
if settings.FRONTEND_URL:
    origins.append(settings.FRONTEND_URL.rstrip("/"))

# Pitch workspaces: read-only, feature-restricted project routes (added before CORS so CORS stays outermost)
from app.agency_pitch.guard import PitchGuard  # noqa: E402

app.add_middleware(PitchGuard)

# Per-client request limits (login, public tools, credential checks, and an overall API ceiling).
from app.core.security.abuse_guard import AbuseGuardMiddleware  # noqa: E402

app.add_middleware(AbuseGuardMiddleware)

# Cookie-authenticated writes must come from our own origin (CSRF defence in depth over SameSite=Lax).
from app.core.security.csrf import CSRFOriginMiddleware  # noqa: E402

app.add_middleware(CSRFOriginMiddleware, allowed_origins=origins)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(dict.fromkeys(origins)),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "Retry-After"],
)

# Outermost: every response (including 429/403 from the guards and CORS) carries X-Request-ID.
from app.core.observability.request_context import RequestContextMiddleware  # noqa: E402

app.add_middleware(RequestContextMiddleware)


@app.exception_handler(Exception)
async def _unhandled_error(request: Request, exc: Exception):
    """Log the traceback with the request id; never leak internals to the client."""
    from fastapi.responses import JSONResponse as _JSONResponse

    from app.logging_config import request_id_var

    rid = request_id_var.get()
    logging.getLogger("dristik.errors").exception("Unhandled error on %s %s", request.method, request.url.path)
    return _JSONResponse(status_code=500, content={"detail": "Internal server error.", "request_id": rid},
                         headers={"X-Request-ID": rid})

mount_http(app)



@app.get("/health", tags=["Health"])
def health_check():
    """Liveness: the process is up and serving. Use /health/ready to decide whether to send traffic."""
    return {
        "status": "healthy",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
    }


def _readiness_checks(state) -> dict:
    import shutil
    import tempfile
    from pathlib import Path

    from app.db.session import verify_database_connection

    checks: dict = {}
    try:
        verify_database_connection(timeout_seconds=3.0)
        checks["database"] = {"ok": True}
    except Exception as exc:
        checks["database"] = {"ok": False, "error": type(exc).__name__}

    from app.core.config import DATA_DIR

    data_dir = Path(DATA_DIR)
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=data_dir, prefix=".ready_", delete=True) as fh:
            fh.write(b"ok")
        usage = shutil.disk_usage(data_dir)
        free_mb = usage.free // (1024 * 1024)
        low = free_mb < 1024 and usage.free / max(usage.total, 1) < 0.05
        checks["storage"] = {"ok": not low, "free_mb": free_mb}
    except Exception as exc:
        checks["storage"] = {"ok": False, "error": type(exc).__name__}

    if getattr(state, "run_background_workers", True):
        from app.workers.queue import task_queue

        # Started once is not enough: a crashed worker loop must take this server out of rotation.
        checks["worker_queue"] = {"ok": bool(getattr(state, "worker_queue_ready", False)) and task_queue.is_running}
        checks["scheduler"] = {"ok": bool(getattr(state, "scheduler_ready", False))}
    else:
        # Workers run in their own processes; this API server only needs to reach the database.
        checks["worker_queue"] = {"ok": True, "mode": "external"}
        checks["scheduler"] = {"ok": True, "mode": "external"}
    return checks


@app.get("/health/ready", tags=["Health"])
async def readiness_check(request: Request):
    """Readiness: database reachable, data volume writable with space left, background workers running.

    Returns 503 when any check fails, so load balancers and container health checks stop routing
    traffic to an instance that would accept audits it cannot run.
    """
    import asyncio

    from fastapi.responses import JSONResponse

    checks = await asyncio.to_thread(_readiness_checks, request.app.state)
    ready = all(c.get("ok") for c in checks.values())
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ready" if ready else "not_ready", "version": settings.APP_VERSION, "checks": checks},
    )


@app.get("/", tags=["Root"])
def root(request: Request):
    accept = (request.headers.get("accept") or "").lower()
    if getattr(settings, "ENABLE_AGENT_DISCOVERY", False) and "text/markdown" in accept:
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(
            f"# {settings.APP_NAME}\n\n"
            f"> Autonomous Website Intelligence & Growth Auditor (SEO, GEO, AEO, CRO) v{settings.APP_VERSION}.\n\n"
            f"- OpenAPI docs: `/docs`\n"
            f"- Agent index: `/llms.txt` and `/llms-full.txt`\n"
            f"- MCP endpoint: `/mcp`\n",
            media_type="text/markdown; charset=utf-8",
            headers={
                "Link": '</llms.txt>; rel="llms-txt", </llms-full.txt>; rel="llms-full-txt"',
                "Vary": "Accept",
            },
        )
    return {
        "message": "Welcome to Dristik AI — Autonomous Website Intelligence & Growth Auditor",
        "documentation": "/docs",
        "version": settings.APP_VERSION
    }


@app.get("/llms.txt", tags=["Agent Discovery"])
def llms_txt_endpoint():
    from fastapi import HTTPException
    from fastapi.responses import PlainTextResponse
    if not getattr(settings, "ENABLE_AGENT_DISCOVERY", False):
        raise HTTPException(status_code=404, detail="Agent discovery is disabled on this deployment.")
    body = (
        f"# {settings.APP_NAME}\n\n"
        f"> Enterprise SEO, GEO, AEO, and CRO Website Intelligence Platform.\n\n"
        "## Capabilities\n"
        "- `/api/v1/reports/{analysis_id}/aeo-intelligence`: Question Universe, Question-Page Graph, Answer Completeness, Passage Extractability, Voice Readiness\n"
        "- `/api/v1/geo-pipeline/sro/analyze`: Selection Rate Optimization (Gemini groundingSupports + cross-platform citations)\n"
        "- `/api/v1/geo-pipeline/rank-signal/catalog`: 15-signal controlled A/B passage optimization catalog\n"
        "- `/api/v1/geo-pipeline/battlecards`: Evidence-grounded competitor battlecards\n"
        "- `/mcp`: Authenticated Model Context Protocol server\n"
        "- `/llms-full.txt`: Extended product and API reference\n"
    )
    return PlainTextResponse(body, media_type="text/markdown; charset=utf-8")


@app.get("/llms-full.txt", tags=["Agent Discovery"])
def llms_full_txt_endpoint():
    from fastapi import HTTPException
    from fastapi.responses import PlainTextResponse
    if not getattr(settings, "ENABLE_AGENT_DISCOVERY", False):
        raise HTTPException(status_code=404, detail="Agent discovery is disabled on this deployment.")
    body = (
        f"# {settings.APP_NAME} — Full Agent Reference\n\n"
        f"Version: {settings.APP_VERSION}\n\n"
        "## Core Endpoints\n"
        "- `GET /api/v1/reports/{analysis_id}/aeo-intelligence`\n"
        "- `GET /api/v1/reports/{analysis_id}/aeo-analytics`\n"
        "- `POST /api/v1/geo-pipeline/sro/analyze`\n"
        "- `POST /api/v1/geo-pipeline/sro/bulk` (SSE)\n"
        "- `GET /api/v1/geo-pipeline/rank-signal/catalog`\n"
        "- `POST /api/v1/geo-pipeline/rank-signal/run` (SSE)\n"
        "- `POST /api/v1/geo-pipeline/battlecards`\n"
        "- `POST /api/v1/geo-pipeline/persona-fanout`\n"
        "- `POST /mcp` (Streamable HTTP MCP server)\n\n"
        "## CLI\n"
        "- `python -m app.cli audit <url> --json --min-score <n>` (exit code 3 below threshold)\n"
        "- `python -m app.cli check \"<prompt>\" --brand <name> --country US --json`\n"
        "- `python -m app.cli sro <url> --keyword \"<kw>\" --json`\n"
    )
    return PlainTextResponse(body, media_type="text/markdown; charset=utf-8")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host=settings.HOST, port=settings.PORT, reload=settings.DEBUG)
