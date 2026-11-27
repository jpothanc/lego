"""FastAPI application factory.

Run:  uvicorn app.main:get_app --factory --port 5080   (see server/start.bat)
"""
from __future__ import annotations

import logging
import time

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.deps import Services
from app.api.routes import router
from app.core.context import client_ip, correlation_id, new_correlation_id, user_agent
from app.core.errors import LegoError
from app.core.settings import Settings, get_settings
from app.db.engine import Database

log = logging.getLogger("lego")
VERSION = "0.1.0"


def create_app(settings: Settings | None = None, db: Database | None = None) -> FastAPI:
    settings = settings or get_settings()
    db = db or Database(settings.database)
    app = FastAPI(
        title="Lego — Application Risk Platform",
        version=VERSION,
        description="Risk register, application registry, lifecycle, dashboards and audit.",
        docs_url="/docs",
        openapi_url="/openapi.json",
    )
    app.state.services = Services.build(settings, db)

    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                           allow_methods=["*"], allow_headers=["*"],
                           expose_headers=["X-Correlation-Id", "X-Duration-Ms"])

    @app.middleware("http")
    async def _context(request: Request, call_next):
        cid = request.headers.get("x-correlation-id") or new_correlation_id()
        token = correlation_id.set(cid)
        fwd = request.headers.get("x-forwarded-for")
        ip = fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else None)
        t_ip = client_ip.set(ip[:64] if ip else None)
        t_ua = user_agent.set((request.headers.get("user-agent") or "")[:300] or None)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            correlation_id.reset(token)
            client_ip.reset(t_ip)
            user_agent.reset(t_ua)
        ms = int((time.perf_counter() - start) * 1000)
        response.headers["X-Correlation-Id"] = cid
        response.headers["X-Duration-Ms"] = str(ms)
        if request.url.path.startswith("/api/"):
            log.info("%s %s %s %dms cid=%s", request.method, request.url.path, response.status_code, ms, cid)
        return response

    @app.exception_handler(LegoError)
    async def _lego_error(request: Request, exc: LegoError):
        return JSONResponse(exc.to_body(), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        details = []
        for e in exc.errors():
            loc = [str(x) for x in e.get("loc", []) if x not in ("body", "query", "path")]
            details.append({"field": ".".join(loc) or "request", "message": e.get("msg", "invalid")})
        return JSONResponse({"error": {"code": "validation_failed", "message": "The request is invalid.",
                                       "details": details}}, status_code=422)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        log.exception("Unhandled error cid=%s", correlation_id.get())
        return JSONResponse({"error": {"code": "internal", "message": "Something went wrong on the server.",
                                       "details": {"correlation_id": request.headers.get("x-correlation-id")}}},
                            status_code=500)

    @app.get("/health", tags=["system"])
    def health():
        return {"status": "ok", "version": VERSION}

    @app.get("/health/ready", tags=["system"])
    def ready():
        try:
            db.ping()
            return {"status": "ok", "database": "ok"}
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"status": "degraded", "database": str(exc)[:300]}, status_code=503)

    app.include_router(router)
    return app


def _start_expiry_loop(app: FastAPI, every_s: int = 3600) -> None:
    """Hourly: lapsed acceptances/deferrals go back for review (see ApprovalService.expire_due)."""
    import threading

    def run():
        while True:
            try:
                n = app.state.services.approvals.expire_due()
                if n:
                    logging.getLogger("lego.expiry").info("acceptances expired: %d", n)
            except Exception:  # noqa: BLE001 - keep the loop alive; next tick retries
                logging.getLogger("lego.expiry").exception("expiry run failed")
            time.sleep(every_s)
    threading.Thread(target=run, name="lego-expiry", daemon=True).start()


def get_app() -> FastAPI:
    """Factory for ``uvicorn app.main:get_app --factory``."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    app = create_app()
    _start_expiry_loop(app)
    return app
