"""HTML pages and web app manifests."""

import re
from html import escape as html_escape

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse

from ..context import STATIC, AppContext
from ..i18n import LANGUAGES



def build(ctx: AppContext) -> APIRouter:
    router = APIRouter()
    db, t_ = ctx.db, ctx.t

    def page(name: str, lang: str | None = None, **repl) -> HTMLResponse:
        """Serve an HTML template: {{LANG}} -> language, {{t:key}} -> translated
        server text, {{NAME}} -> repl[NAME]. The language is the default one
        unless the page knows the school (join link). Teacher and student
        pages switch to their school's language when the server tells them."""
        lang = lang if lang in LANGUAGES else ctx.i18n.lang
        html = (STATIC / name).read_text("utf-8")
        repl["LANG"] = lang
        repl["VERSION"] = ctx.version
        for k, v in repl.items():
            html = html.replace("{{" + k + "}}", v)
        html = re.sub(r"\{\{t:([\w.]+)\}\}", lambda m: html_escape(t_(m.group(1), lang)), html)
        return HTMLResponse(html, headers={"Cache-Control": "no-cache"})

    def course_language(code: str) -> str | None:
        """Language of the school the course with this join code belongs to."""
        row = db.one("SELECT s.language FROM courses c JOIN teachers t ON t.id=c.teacher_id "
                     "JOIN schools s ON s.id=t.school_id WHERE c.join_code=? AND c.archived=0", code)
        return row["language"] if row else None

    @router.get("/", response_class=HTMLResponse)
    async def student_page():
        return page("student.html", MANIFEST="/manifest.webmanifest")

    @router.get("/join/{code}", response_class=HTMLResponse)
    @router.get("/j/{code}", response_class=HTMLResponse)  # legacy links
    async def join_page(code: str):
        code = code.upper()
        if not re.fullmatch(r"[A-Z0-9]{3,8}", code):
            raise HTTPException(404)
        # Home-screen apps on iOS have their own storage. The manifest's
        # start_url carries the join code so the installed app joins by itself.
        return page("student.html", course_language(code), MANIFEST=f"/manifest.webmanifest?join={code}")

    @router.get("/manifest.webmanifest")
    async def manifest(join: str | None = None):
        start, lang = "/", ctx.i18n.lang
        if join and re.fullmatch(r"[A-Z0-9]{3,8}", join.upper()):
            start = f"/?join={join.upper()}"
            lang = course_language(join.upper()) or lang
        return JSONResponse({
            "name": t_("app.name"), "short_name": "wissma", "lang": lang, "start_url": start, "scope": "/",
            "display": "standalone", "background_color": "#f4f6fb", "theme_color": "#3b5bdb",
            "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
                      {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"}],
        }, media_type="application/manifest+json")

    @router.get("/manifest-teacher.webmanifest")
    async def manifest_teacher():
        return JSONResponse({
            "name": f"{t_('app.name')} – {t_('page.teacher_short')}", "short_name": t_("page.teacher_short"),
            "lang": ctx.i18n.lang, "start_url": "/teacher", "scope": "/", "display": "standalone",
            "background_color": "#f4f6fb", "theme_color": "#3b5bdb",
            "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
                      {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"}],
        }, media_type="application/manifest+json")

    @router.get("/teacher", response_class=HTMLResponse)
    async def teacher_page():
        return page("teacher.html")

    @router.get("/admin", response_class=HTMLResponse)
    async def admin_page():
        return page("admin.html")

    return router
