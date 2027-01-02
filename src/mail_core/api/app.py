"FastAPI entrypoint for mail-core (sole backend)."

from __future__ import annotations
import logging
import os
import re
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from mail_core import __version__
from mail_core.api.accounts import router as accounts_router
from mail_core.api.outgoing import router as outgoing_router, validation_message as outgoing_validation_message
from mail_core.api.auth_routes import router as auth_router
from mail_core.api.senders import configure_smtp, router as senders_router
from mail_core.api.deps import require_auth
from mail_core.api.mail import preview_router, router as mail_router
from mail_core.api.oauth_routes import router as oauth_router
from mail_core.api.preferences import router as preferences_router
from mail_core.api.sse import router as sse_router

_RESERVED_SPA_ROOTS = frozenset(
    {"api", "health", "ready", "docs", "openapi.json", "assets"}
)


def _is_reserved_spa_path(full_path: str) -> bool:
    return full_path.partition("/")[0] in _RESERVED_SPA_ROOTS


def _resolve_spa_candidate(dist_root: Path, full_path: str) -> Path | None:
    try:
        candidate = (dist_root / full_path).resolve()
        if candidate.is_relative_to(dist_root) and candidate.is_file():
            return candidate
    except Exception as exc:
        logging.getLogger("mail_core.api").debug(
            "SPA fallback path resolution failed (%s)", type(exc).__name__
        )
    return None


def _frontend_dist() -> Path | None:
    env = os.environ.get("KKMAIL_FRONTEND_DIST", "").strip()
    candidates = []
    if env:
        candidates.append(Path(env))
    root = Path(__file__).resolve().parents[2]
    candidates.append(root / "frontend" / "dist")
    for c in candidates:
        if c.is_dir() and (c / "index.html").is_file():
            return c
    return None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    from mail_core.blobs.crypto import load_keyring_from_env
    from mail_core.config.loader import resolve_embedded_worker
    from mail_core.logging_config import configure_logging
    from mail_core.security.auth import validate_auth_config

    configure_logging(service_name="mail-core-api")
    load_keyring_from_env()
    validate_auth_config()
    from mail_core.db.session import get_session_factory
    from mail_core.mail.application.outgoing import recover_submissions

    if os.environ.get("MAIL_CORE_DATABASE_URL"):
        with get_session_factory().begin() as session:
            recover_submissions(session)
    pool = None
    if resolve_embedded_worker():
        from mail_core.sync.coordinator import get_coordinator_pool

        pool = get_coordinator_pool()
        pool.start()
    try:
        yield
    finally:
        if pool is not None:
            pool.stop(timeout=5.0)


app = FastAPI(
    title="kkmail mail-core",
    version=__version__,
    description="Local-authoritative mail kernel (sole backend).",
    lifespan=lifespan,
)


def _install_proxy_headers(app: FastAPI, forwarded_allow_ips: str) -> None:
    trusted = [host.strip() for host in forwarded_allow_ips.split(",") if host.strip()]
    if not trusted:
        return
    try:
        from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    except ImportError:
        logging.getLogger("mail_core.api").error(
            "MAIL_CORE_FORWARDED_ALLOW_IPS is set but uvicorn ProxyHeadersMiddleware could not be imported; forwarded headers remain disabled"
        )
        return
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=trusted)


_forwarded_allow_ips = (os.environ.get("MAIL_CORE_FORWARDED_ALLOW_IPS") or "").strip()
_install_proxy_headers(app, _forwarded_allow_ips)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Request-ID"],
)
_SPA_CSP = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'"


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers.setdefault("Content-Security-Policy", _SPA_CSP)
    return response


@app.middleware("http")
async def trace_id_middleware(request: Request, call_next):
    import uuid
    from mail_core.logging_config import reset_trace_id, set_trace_id

    req_id = request.headers.get("X-Request-ID") or request.headers.get("X-Trace-ID")
    if not req_id or re.fullmatch("[A-Za-z0-9._-]{1,64}", req_id) is None:
        req_id = f"req_{uuid.uuid4().hex[:10]}"
    token = set_trace_id(req_id)
    try:
        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        return response
    finally:
        reset_trace_id(token)


@app.exception_handler(RequestValidationError)
async def handle_request_validation(request: Request, exc: RequestValidationError):
    if request.url.path == "/api/outgoing" or request.url.path.startswith("/api/outgoing/"):
        return JSONResponse(status_code=422, content={"detail": outgoing_validation_message(exc.errors())})
    if request.scope.get("endpoint") is configure_smtp:
        return JSONResponse(status_code=422, content={"detail": "请检查 SMTP 主机、端口和认证信息"})
    return await request_validation_exception_handler(request, exc)


app.include_router(auth_router)
app.include_router(senders_router)
app.include_router(outgoing_router)
app.include_router(oauth_router)
app.include_router(accounts_router, dependencies=[Depends(require_auth)])
app.include_router(preferences_router, dependencies=[Depends(require_auth)])
app.include_router(
    sse_router, prefix="/api", tags=["realtime"], dependencies=[Depends(require_auth)]
)
app.include_router(mail_router, dependencies=[Depends(require_auth)])
app.include_router(preview_router)


@lru_cache(maxsize=1)
def _code_schema_head() -> str | None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    import mail_core.db as db_pkg

    here = Path(db_pkg.__file__).resolve().parent
    cfg = Config(str(here / "alembic.ini"))
    cfg.set_main_option("script_location", str(here / "alembic"))
    return ScriptDirectory.from_config(cfg).get_current_head()


class HealthOut(BaseModel):
    status: str
    service: str
    version: str
    schema_head: str | None


class ReadyOut(BaseModel):
    status: str
    schema_revision: str | None = None
    schema_head: str | None = None
    coordinator: bool | None = None
    reason: str | None = None


@app.get("/health", response_model=HealthOut)
def health() -> HealthOut:
    return HealthOut(
        status="ok",
        service="mail-core",
        version=__version__,
        schema_head=_code_schema_head(),
    )


@app.get("/ready", response_model=ReadyOut, responses={503: {"model": ReadyOut}})
def ready():
    "Readiness: DB reachable, schema at code head, in-process coordinator running."
    from fastapi.responses import JSONResponse
    from mail_core.mail.storage.health import get_current_schema_revision
    from mail_core.readiness import coordinator_active_now, get_readiness_probe

    probe = get_readiness_probe()

    def _invalidate_probe() -> None:
        invalidate = getattr(probe, "invalidate", None)
        if callable(invalidate):
            invalidate()

    head = _code_schema_head()
    try:
        rev = get_current_schema_revision()
    except Exception as exc:
        _invalidate_probe()
        body = ReadyOut(
            status="not_ready",
            schema_head=head,
            reason=f"database: {type(exc).__name__}",
        )
        return JSONResponse(status_code=503, content=body.model_dump())
    coordinator_ok = probe.cached_coordinator_active()
    if coordinator_ok is None:
        coordinator_ok = coordinator_active_now()
        probe.snapshot(schema_revision=rev, coordinator_active=coordinator_ok)
    if rev != head:
        _invalidate_probe()
        body = ReadyOut(
            status="not_ready",
            schema_revision=rev,
            schema_head=head,
            coordinator=coordinator_ok,
            reason="schema_out_of_date",
        )
        return JSONResponse(status_code=503, content=body.model_dump())
    if os.environ.get("MAIL_CORE_REQUIRE_WORKER_READY") == "1" and (not coordinator_ok):
        _invalidate_probe()
        body = ReadyOut(
            status="not_ready",
            schema_revision=rev,
            schema_head=head,
            coordinator=False,
            reason="coordinator_not_running",
        )
        return JSONResponse(status_code=503, content=body.model_dump())
    return ReadyOut(
        status="ready",
        schema_revision=rev,
        schema_head=head,
        coordinator=coordinator_ok,
    )


_DIST = _frontend_dist()
if _DIST is not None:
    assets = _DIST / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    @app.get("/", include_in_schema=False)
    def spa_index():
        return FileResponse(_DIST / "index.html")

    @app.api_route(
        "/{full_path:path}",
        methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        include_in_schema=False,
    )
    def spa_fallback(full_path: str, request: Request):
        if request.method not in ("GET", "HEAD"):
            # Non-GET requests never serve the SPA. A path that matches a
            # real route pattern with another method stays 405; every
            # other unmatched path (including removed API endpoints
            # under reserved prefixes) is a plain 404.
            from fastapi import HTTPException
            from starlette.routing import Match

            for route in request.app.routes:
                if getattr(route, "path", None) == "/{full_path:path}":
                    continue
                matched = route.matches(request.scope)
                if matched[0] is not Match.NONE:
                    raise HTTPException(405)
            raise HTTPException(404)
        if _is_reserved_spa_path(full_path):
            from fastapi import HTTPException

            raise HTTPException(404)
        candidate = _resolve_spa_candidate(_DIST.resolve(), full_path)
        if candidate is not None:
            return FileResponse(candidate)
        return FileResponse(_DIST / "index.html")
