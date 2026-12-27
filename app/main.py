"""wissma application factory: wires services, middleware and routers."""

import asyncio
import logging
import os
import pathlib
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from .context import BASE, STATIC, AppContext
from .course_end import run_due_course_ends
from .db import DB
from .i18n import I18n
from .live import Live
from .maintenance import check_metrics_token, load_admin_token, purge_inactive_devices, purge_old_sessions
from .routes import admin, device, pages, reports, sets, teacher, websockets
from .routes import metrics as metrics_routes
from .util import now_ms

__all__ = ["create_app", "purge_old_sessions", "purge_inactive_devices"]

log = logging.getLogger("wissma")


def _setup_logging() -> None:
    """Log lines with time and level to stderr (journalctl / docker logs).
    Uvicorn only configures its own loggers, so ours needs a handler."""
    if not log.handlers:
        h = logging.StreamHandler()
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        log.addHandler(h)
        log.setLevel(os.environ.get("WISSMA_LOG_LEVEL", "INFO").upper())
        log.propagate = False


def create_app(db_path: str | None = None, admin_token: str | None = None) -> FastAPI:
    _setup_logging()
    db_path = db_path or os.environ.get("WISSMA_DB") or str(BASE / "data" / "wissma.db")
    check_metrics_token()
    db = DB(db_path)
    if admin_token is None:
        admin_token = load_admin_token(pathlib.Path(db_path).resolve().parent)
        log.info("Admin page: /admin (token in data/admin_token.txt or WISSMA_ADMIN_TOKEN)")
    # Running state is lost on restart; close sessions that were still open.
    db.run("UPDATE sessions SET ended_at=? WHERE ended_at IS NULL", now_ms())
    i18n = I18n()
    live = Live(db, i18n)
    ctx = AppContext(db, i18n, live, admin_token)

    @asynccontextmanager
    async def lifespan(_app):
        async def daily_purge():
            while True:
                try:
                    ctx.metrics.purged["lessons"] += purge_old_sessions(db)
                    in_lessons = {d for s in live.sessions.values() for d in s.enrolled}
                    ctx.metrics.purged["devices"] += purge_inactive_devices(db, keep=in_lessons)
                except Exception:  # never let cleanup take the server down
                    log.exception("Cleanup failed")
                await asyncio.sleep(24 * 3600)
        async def expire_lessons():
            while True:
                await asyncio.sleep(60)
                try:
                    await live.expire_sessions()
                except Exception:
                    log.exception("Ending expired lessons failed")
                try:
                    await run_due_course_ends(db, live)
                except Exception:
                    log.exception("Deleting ended courses failed")
        tasks = [asyncio.create_task(daily_purge()), asyncio.create_task(expire_lessons())]
        yield
        for task in tasks:
            task.cancel()

    app = FastAPI(title="wissma", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    app.state.db = db
    app.state.live = live
    app.state.i18n = i18n
    app.state.limits = ctx.limits
    app.state.ctx = ctx

    @app.middleware("http")
    async def no_cache_static(request: Request, call_next):
        resp = await call_next(request)
        if request.url.path.startswith("/static/"):
            # Always revalidate (cheap via ETag) so iPads never run stale JS.
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.middleware("http")
    async def count_requests(request: Request, call_next):
        start, status = time.perf_counter(), 500
        try:
            resp = await call_next(request)
            status = resp.status_code
            return resp
        finally:
            # the route template (bounded set), never the real path with ids
            handler = getattr(request.scope.get("route"), "path", None) or (
                "/static" if request.url.path.startswith("/static/") else "other")
            ctx.metrics.observe_request(handler, status, time.perf_counter() - start)

    for module in (pages, device, teacher, sets, reports, admin, websockets, metrics_routes):
        app.include_router(module.build(ctx))
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
