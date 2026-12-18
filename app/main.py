import asyncio
import csv
import io
import json
import os
import pathlib
import re
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from html import escape as html_escape
from urllib.parse import quote

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import nicknames
from .db import DB
from .i18n import LANGUAGES, I18n
from .live import LETTERS, Live, LiveError
from .util import hash_secret, new_code, new_token, now_ms

BASE = pathlib.Path(__file__).resolve().parent.parent
STATIC = BASE / "static"
SETUP_CODE_TTL_MS = 7 * 24 * 3600 * 1000


# ---------------------------------------------------------------- models
class DeviceAuth(BaseModel):
    id: str = Field(max_length=64)
    secret: str = Field(max_length=128)


class JoinIn(DeviceAuth):
    code: str = Field(max_length=16)


class ClaimIn(BaseModel):
    code: str = Field(max_length=32)
    label: str = Field(default="", max_length=100)


class NameIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class CourseIn(BaseModel):
    name: str = Field(default="", max_length=100)
    subject: str = Field(default="", max_length=60)      # Fach, e.g. "Englisch"
    class_name: str = Field(default="", max_length=20)   # Klasse, e.g. "7c"

    def clean(self, i18n: I18n) -> tuple[str, str, str]:
        subject, klass = self.subject.strip(), self.class_name.strip()
        name = self.name.strip() or f"{subject} {klass}".strip()
        if not name:
            raise HTTPException(422, i18n.t("err.course_name"))
        return name, subject, klass


class SettingsIn(BaseModel):
    language: str = Field(max_length=8)


class SetIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    questions: list = Field(default_factory=list, max_length=300)
    course_id: int | None = None
    lesson_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


def clean_questions(raw: list) -> list[dict]:
    """Normalise a question list from the editor. Incomplete questions are
    kept (drafts); they are validated strictly when a round is started."""
    out = []
    for q in raw:
        if not isinstance(q, dict):
            continue
        options = q.get("options") if isinstance(q.get("options"), list) else []
        options = [str(o or "")[:500] for o in options[:6]]
        correct = q.get("correct")
        if not isinstance(correct, int) or isinstance(correct, bool) \
                or not 0 <= correct < max(len(options), 1):
            correct = 0
        out.append({"text": str(q.get("text") or "")[:2000], "options": options,
                    "correct": correct, "explanation": str(q.get("explanation") or "")[:3000]})
    return out


def load_admin_token(data_dir: pathlib.Path) -> str:
    env = os.environ.get("WISSMA_ADMIN_TOKEN")
    if env:
        return env
    path = data_dir / "admin_token.txt"
    if path.exists():
        return path.read_text("utf-8").strip()
    data_dir.mkdir(parents=True, exist_ok=True)
    token = new_token()
    path.write_text(token, "utf-8")
    return token


# Past lessons (with their rounds and answers) are deleted after this many days.
RETENTION_DAYS = int(os.environ.get("WISSMA_RETENTION_DAYS", "365"))


def purge_old_sessions(db: DB, days: int = RETENTION_DAYS) -> int:
    """Delete ended lessons that started more than `days` ago, including their
    rounds and answers (and therefore the points earned in them)."""
    cutoff = now_ms() - days * 86_400_000
    old = "SELECT id FROM sessions WHERE ended_at IS NOT NULL AND started_at < ?"
    n = len(db.q(old, cutoff))
    if n:
        db.run(f"DELETE FROM answers WHERE round_id IN (SELECT id FROM rounds WHERE session_id IN ({old}))", cutoff)
        db.run(f"DELETE FROM rounds WHERE session_id IN ({old})", cutoff)
        db.run("DELETE FROM sessions WHERE ended_at IS NOT NULL AND started_at < ?", cutoff)
        print(f"[wissma] {n} Stunde(n) älter als {days} Tage gelöscht")
    return n


# ---------------------------------------------------------------- app
def create_app(db_path: str | None = None, admin_token: str | None = None) -> FastAPI:
    db_path = db_path or os.environ.get("WISSMA_DB") or str(BASE / "data" / "wissma.db")
    db = DB(db_path)
    if admin_token is None:
        admin_token = load_admin_token(pathlib.Path(db_path).resolve().parent)
        print(f"[wissma] Admin-Seite: /admin  (Token steht in data/admin_token.txt "
              f"oder WISSMA_ADMIN_TOKEN)")
    # Running state is lost on restart; close sessions that were still open.
    db.run("UPDATE sessions SET ended_at=? WHERE ended_at IS NULL", now_ms())
    i18n = I18n(db)
    t_ = i18n.t
    live = Live(db, i18n)

    @asynccontextmanager
    async def lifespan(_app):
        async def daily_purge():
            while True:
                try:
                    purge_old_sessions(db)
                except Exception as e:  # never let cleanup take the server down
                    print(f"[wissma] Aufräumen fehlgeschlagen: {e}")
                await asyncio.sleep(24 * 3600)
        task = asyncio.create_task(daily_purge())
        yield
        task.cancel()

    app = FastAPI(title="wissma", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    app.state.db = db
    app.state.live = live
    app.state.i18n = i18n

    @app.middleware("http")
    async def no_cache_static(request: Request, call_next):
        resp = await call_next(request)
        if request.url.path.startswith("/static/"):
            # Always revalidate (cheap via ETag) so iPads never run stale JS.
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    # ------------------------------------------------------------ auth helpers
    def teacher_from_token(token: str) -> dict | None:
        if not token:
            return None
        row = db.one(
            "SELECT t.id, t.name, k.id AS token_id FROM teacher_tokens k "
            "JOIN teachers t ON t.id=k.teacher_id WHERE k.token_hash=? AND t.active=1",
            hash_secret(token))
        return row

    async def teacher_auth(authorization: str = Header(default="")) -> dict:
        row = teacher_from_token(authorization.removeprefix("Bearer ").strip())
        if not row:
            raise HTTPException(401, t_("err.unauthorized"))
        return row

    async def admin_auth(authorization: str = Header(default="")):
        if not secrets.compare_digest(authorization.removeprefix("Bearer ").strip(), admin_token):
            raise HTTPException(401, t_("err.unauthorized"))

    def device_auth(a: DeviceAuth) -> dict:
        dev = db.one("SELECT * FROM devices WHERE id=?", a.id)
        if not dev or not secrets.compare_digest(dev["secret_hash"], hash_secret(a.secret)):
            raise HTTPException(401, t_("err.device_unknown"))
        return dev

    def own_course(teacher: dict, course_id: int) -> dict:
        c = db.one("SELECT * FROM courses WHERE id=? AND teacher_id=? AND archived=0",
                   course_id, teacher["id"])
        if not c:
            raise HTTPException(404, t_("err.course_not_found"))
        return c

    def create_setup_code(teacher_id: int) -> dict:
        code = new_code(8)
        expires = now_ms() + SETUP_CODE_TTL_MS
        db.run("INSERT INTO setup_codes(code, teacher_id, expires_at) VALUES(?,?,?)",
               code, teacher_id, expires)
        return {"code": f"{code[:4]}-{code[4:]}", "link": f"/t?setup={code}", "expires_at": expires}

    # ------------------------------------------------------------ pages
    def page(name: str, **repl) -> HTMLResponse:
        """Serve an HTML template: {{LANG}} -> current language,
        {{t:key}} -> translated server text, {{NAME}} -> repl[NAME]."""
        html = (STATIC / name).read_text("utf-8")
        repl["LANG"] = i18n.lang
        for k, v in repl.items():
            html = html.replace("{{" + k + "}}", v)
        html = re.sub(r"\{\{t:([\w.]+)\}\}", lambda m: html_escape(t_(m.group(1))), html)
        return HTMLResponse(html, headers={"Cache-Control": "no-cache"})

    @app.get("/", response_class=HTMLResponse)
    async def student_page():
        return page("student.html", MANIFEST="/manifest.webmanifest")

    @app.get("/j/{code}", response_class=HTMLResponse)
    async def join_page(code: str):
        code = code.upper()
        if not re.fullmatch(r"[A-Z0-9]{3,8}", code):
            raise HTTPException(404)
        # Home-screen apps on iOS have their own storage. The manifest's
        # start_url carries the join code so the installed app joins by itself.
        return page("student.html", MANIFEST=f"/manifest.webmanifest?join={code}")

    @app.get("/manifest.webmanifest")
    async def manifest(join: str | None = None):
        start = "/"
        if join and re.fullmatch(r"[A-Z0-9]{3,8}", join.upper()):
            start = f"/?join={join.upper()}"
        return JSONResponse({
            "name": t_("app.name"), "short_name": "wissma", "lang": i18n.lang, "start_url": start, "scope": "/",
            "display": "standalone", "background_color": "#f4f6fb", "theme_color": "#3b5bdb",
            "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
                      {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"}],
        }, media_type="application/manifest+json")

    @app.get("/manifest-teacher.webmanifest")
    async def manifest_teacher():
        return JSONResponse({
            "name": f"{t_('app.name')} – {t_('page.teacher_short')}", "short_name": t_("page.teacher_short"),
            "lang": i18n.lang, "start_url": "/t", "scope": "/", "display": "standalone",
            "background_color": "#f4f6fb", "theme_color": "#3b5bdb",
            "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
                      {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"}],
        }, media_type="application/manifest+json")

    @app.get("/t", response_class=HTMLResponse)
    async def teacher_page():
        return page("teacher.html")

    @app.get("/admin", response_class=HTMLResponse)
    async def admin_page():
        return page("admin.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    # ------------------------------------------------------------ student API
    @app.post("/api/device")
    async def create_device():
        dev_id = uuid.uuid4().hex
        secret = new_token()
        nick, emoji = nicknames.unique_nickname(db)
        db.run("INSERT INTO devices(id, secret_hash, nickname, emoji, created_at) VALUES(?,?,?,?,?)",
               dev_id, hash_secret(secret), nick, emoji, now_ms())
        return {"id": dev_id, "secret": secret, "nickname": nick, "emoji": emoji}

    @app.post("/api/device/join")
    async def join_course(body: JoinIn):
        dev = device_auth(body)
        code = re.sub(r"[^A-Z0-9]", "", body.code.upper())
        c = db.one("SELECT c.id, c.name, t.name AS teacher FROM courses c "
                   "JOIN teachers t ON t.id=c.teacher_id "
                   "WHERE c.join_code=? AND c.archived=0 AND t.active=1", code)
        if not c:
            raise HTTPException(404, t_("err.join_code"))
        db.run("INSERT OR IGNORE INTO enrollments(course_id, device_id, joined_at) VALUES(?,?,?)",
               c["id"], dev["id"], now_ms())
        await live.device_enrolled(dev["id"], c["id"])
        return {"course": c["name"], "teacher": c["teacher"]}

    # ------------------------------------------------------------ teacher API
    @app.post("/api/teacher/claim")
    async def claim(body: ClaimIn):
        code = re.sub(r"[^A-Z0-9]", "", body.code.upper())
        row = db.one("SELECT * FROM setup_codes WHERE code=?", code)
        if not row or row["expires_at"] < now_ms():
            raise HTTPException(404, t_("err.setup_code"))
        t = db.one("SELECT id, name FROM teachers WHERE id=? AND active=1", row["teacher_id"])
        if not t:
            raise HTTPException(404, t_("err.setup_code"))
        db.run("DELETE FROM setup_codes WHERE code=?", code)  # one-time use
        token = new_token()
        db.run("INSERT INTO teacher_tokens(teacher_id, token_hash, label, created_at) VALUES(?,?,?,?)",
               t["id"], hash_secret(token), body.label[:100], now_ms())
        return {"token": token, "teacher": t}

    @app.get("/api/teacher/me")
    async def me(t=Depends(teacher_auth)):
        db.run("UPDATE teacher_tokens SET last_used=? WHERE id=?", now_ms(), t["token_id"])
        return {"id": t["id"], "name": t["name"]}

    @app.post("/api/teacher/setup-code")
    async def teacher_setup_code(t=Depends(teacher_auth)):
        return create_setup_code(t["id"])

    @app.get("/api/teacher/courses")
    async def list_courses(t=Depends(teacher_auth)):
        rows = db.q("SELECT c.id, c.name, c.subject, c.class_name, c.join_code, "
                    "(SELECT COUNT(*) FROM enrollments e WHERE e.course_id=c.id) AS devices "
                    "FROM courses c WHERE c.teacher_id=? AND c.archived=0 ORDER BY c.name", t["id"])
        for r in rows:
            s = live.session_for_course(r["id"])
            r["session_id"] = s.id if s else None
        return rows

    @app.post("/api/teacher/courses")
    async def create_course(body: CourseIn, t=Depends(teacher_auth)):
        name, subject, klass = body.clean(i18n)
        while True:
            code = new_code(4)
            if not db.one("SELECT 1 FROM courses WHERE join_code=?", code):
                break
        cid = db.run("INSERT INTO courses(teacher_id, name, subject, class_name, join_code, created_at) "
                     "VALUES(?,?,?,?,?,?)", t["id"], name, subject, klass, code, now_ms())
        return {"id": cid, "name": name, "subject": subject, "class_name": klass,
                "join_code": code, "devices": 0, "session_id": None}

    @app.put("/api/teacher/courses/{course_id}")
    async def update_course(course_id: int, body: CourseIn, t=Depends(teacher_auth)):
        own_course(t, course_id)
        name, subject, klass = body.clean(i18n)
        db.run("UPDATE courses SET name=?, subject=?, class_name=? WHERE id=?",
               name, subject, klass, course_id)
        for s in live.sessions.values():  # running lesson shows the new name
            if s.course_id == course_id:
                s.course_name = name
        return {"ok": True}

    @app.delete("/api/teacher/courses/{course_id}")
    async def archive_course(course_id: int, t=Depends(teacher_auth)):
        own_course(t, course_id)
        s = live.session_for_course(course_id)
        if s:
            await live.end_session(s)
        db.run("UPDATE courses SET archived=1 WHERE id=?", course_id)
        return {"ok": True}

    @app.get("/api/teacher/courses/{course_id}")
    async def course_detail(course_id: int, t=Depends(teacher_auth)):
        c = own_course(t, course_id)
        c["devices"] = db.q("SELECT d.id, d.nickname, d.emoji, d.last_seen, e.joined_at "
                            "FROM enrollments e JOIN devices d ON d.id=e.device_id "
                            "WHERE e.course_id=? ORDER BY d.nickname", course_id)
        return c

    @app.delete("/api/teacher/courses/{course_id}/devices/{device_id}")
    async def remove_device(course_id: int, device_id: str, t=Depends(teacher_auth)):
        """Delete a student from the course: enrollment, answers and therefore
        points, and the entry in past reports of this course. The iPad itself
        stays (it may be in other courses) and can rejoin with the code."""
        own_course(t, course_id)
        db.run("DELETE FROM enrollments WHERE course_id=? AND device_id=?", course_id, device_id)
        db.run("DELETE FROM answers WHERE device_id=? AND round_id IN (SELECT r.id FROM rounds r "
               "JOIN sessions se ON se.id=r.session_id WHERE se.course_id=?)", device_id, course_id)
        for r in db.q("SELECT r.id, r.participants FROM rounds r JOIN sessions se ON se.id=r.session_id "
                      "WHERE se.course_id=? AND r.participants LIKE ?", course_id, f"%{device_id}%"):
            parts = [d for d in json.loads(r["participants"]) if d != device_id]
            db.run("UPDATE rounds SET participants=? WHERE id=?", json.dumps(parts), r["id"])
        await live.device_removed(device_id, course_id)
        return {"ok": True}

    @app.post("/api/teacher/courses/{course_id}/devices/{device_id}/reroll")
    async def reroll_device(course_id: int, device_id: str, t=Depends(teacher_auth)):
        own_course(t, course_id)
        if not db.one("SELECT 1 FROM enrollments WHERE course_id=? AND device_id=?",
                      course_id, device_id):
            raise HTTPException(404)
        await live.reroll(device_id)
        return db.one("SELECT nickname, emoji FROM devices WHERE id=?", device_id)

    @app.post("/api/teacher/courses/{course_id}/session")
    async def start_session(course_id: int, t=Depends(teacher_auth)):
        c = own_course(t, course_id)
        s = await live.start_session(c, t)
        return {"session_id": s.id}

    # question sets
    def check_course(t: dict, course_id: int | None) -> int | None:
        if course_id is not None:
            own_course(t, course_id)
        return course_id

    SET_LIST_SQL = (
        "SELECT q.id, q.title, q.questions, q.updated_at, q.lesson_date, "
        "CASE WHEN c.archived=0 THEN q.course_id END AS course_id, "
        "CASE WHEN c.archived=0 THEN c.name END AS course "
        "FROM question_sets q LEFT JOIN courses c ON c.id=q.course_id "
        "WHERE q.teacher_id=? ")
    SET_ORDER = " ORDER BY q.lesson_date IS NULL, q.lesson_date DESC, q.updated_at DESC"

    @app.get("/api/teacher/sets")
    async def list_sets(course_id: int | None = None, t=Depends(teacher_auth)):
        """Sorted by lesson date (newest first, undated last). Sets of deleted
        courses are reported without course ("ohne Kurs")."""
        if course_id is None:
            rows = db.q(SET_LIST_SQL + SET_ORDER, t["id"])
        else:
            rows = db.q(SET_LIST_SQL + "AND q.course_id=?" + SET_ORDER, t["id"], course_id)
        for r in rows:
            r["count"] = len(json.loads(r.pop("questions")))
        return rows

    @app.post("/api/teacher/sets")
    async def create_set(body: SetIn, t=Depends(teacher_auth)):
        sid = db.run("INSERT INTO question_sets(teacher_id, title, questions, updated_at, "
                     "course_id, lesson_date) VALUES(?,?,?,?,?,?)", t["id"], body.title.strip(),
                     json.dumps(clean_questions(body.questions), ensure_ascii=False), now_ms(),
                     check_course(t, body.course_id), body.lesson_date)
        return {"id": sid}

    def own_set(t: dict, set_id: int) -> dict:
        row = db.one("SELECT * FROM question_sets WHERE id=? AND teacher_id=?", set_id, t["id"])
        if not row:
            raise HTTPException(404, t_("err.set_not_found"))
        row["questions"] = json.loads(row["questions"])
        if row["course_id"] and not db.one("SELECT 1 FROM courses WHERE id=? AND archived=0",
                                           row["course_id"]):
            row["course_id"] = None
        return row

    @app.get("/api/teacher/sets/{set_id}")
    async def get_set(set_id: int, t=Depends(teacher_auth)):
        return own_set(t, set_id)

    @app.put("/api/teacher/sets/{set_id}")
    async def update_set(set_id: int, body: SetIn, t=Depends(teacher_auth)):
        own_set(t, set_id)
        db.run("UPDATE question_sets SET title=?, questions=?, updated_at=?, course_id=?, "
               "lesson_date=? WHERE id=?",
               body.title.strip(), json.dumps(clean_questions(body.questions), ensure_ascii=False),
               now_ms(), check_course(t, body.course_id), body.lesson_date, set_id)
        return {"ok": True}

    class CopyIn(BaseModel):
        course_id: int | None = None
        lesson_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")

    @app.post("/api/teacher/sets/{set_id}/copy")
    async def copy_set(set_id: int, body: CopyIn | None = None, t=Depends(teacher_auth)):
        """Copy a set, optionally into another course (e.g. 9a -> 9b).
        Without a body it is duplicated within its own course."""
        s = own_set(t, set_id)
        target = body.course_id if body and "course_id" in body.model_fields_set else s["course_id"]
        check_course(t, target)
        title = s["title"] if target != s["course_id"] else f"{s['title']} {t_('set.copy_suffix')}"
        new_id = db.run("INSERT INTO question_sets(teacher_id, title, questions, updated_at, "
                        "course_id, lesson_date) VALUES(?,?,?,?,?,?)", t["id"], title,
                        json.dumps(s["questions"], ensure_ascii=False), now_ms(), target,
                        body.lesson_date if body else None)
        return {"id": new_id}

    @app.delete("/api/teacher/sets/{set_id}")
    async def delete_set(set_id: int, t=Depends(teacher_auth)):
        own_set(t, set_id)
        db.run("DELETE FROM question_sets WHERE id=?", set_id)
        return {"ok": True}

    # past lessons / reports
    @app.get("/api/teacher/sessions")
    async def list_sessions(course_id: int | None = None, archived: bool = False,
                            t=Depends(teacher_auth)):
        """Ended lessons of one course, or (archived=true) of deleted courses."""
        sql = ("SELECT s.id, s.started_at, s.ended_at, s.course_id, c.name AS course, "
               "(SELECT COUNT(*) FROM rounds r WHERE r.session_id=s.id) AS rounds "
               "FROM sessions s JOIN courses c ON c.id=s.course_id "
               "WHERE s.teacher_id=? AND s.ended_at IS NOT NULL ")
        args = [t["id"]]
        if course_id is not None:
            sql += "AND s.course_id=? "
            args.append(course_id)
        elif archived:
            sql += "AND c.archived=1 "
        # no limit needed: lessons are deleted after RETENTION_DAYS; the UI pages
        return db.q(sql + "ORDER BY s.started_at DESC", *args)

    def build_report(t: dict, session_id: int) -> dict:
        s = db.one("SELECT s.*, c.name AS course, c.archived AS course_archived FROM sessions s JOIN courses c "
                   "ON c.id=s.course_id WHERE s.id=? AND s.teacher_id=?", session_id, t["id"])
        if not s:
            raise HTTPException(404, t_("err.lesson_not_found"))
        rounds = db.q("SELECT * FROM rounds WHERE session_id=? ORDER BY idx", session_id)
        answers = db.q("SELECT a.* FROM answers a JOIN rounds r ON r.id=a.round_id "
                       "WHERE r.session_id=?", session_id)
        by_round: dict[int, dict[str, dict]] = {}
        for a in answers:
            by_round.setdefault(a["round_id"], {})[a["device_id"]] = a

        live_s = live.sessions.get(session_id)
        dev_ids: set[str] = set()
        for r in rounds:
            parts = set(json.loads(r["participants"]))
            if r["closed_at"] is None and live_s:  # round still running
                lr = next((x for x in live_s.rounds if x.id == r["id"]), None)
                parts = set(lr.participants) if lr else parts
            parts |= set(by_round.get(r["id"], {}))
            r["_parts"] = parts
            dev_ids |= parts
        names = {}
        if dev_ids:
            marks = ",".join("?" * len(dev_ids))
            for d in db.q(f"SELECT id, nickname, emoji FROM devices WHERE id IN ({marks})",
                          *dev_ids):
                names[d["id"]] = d

        out_rounds = []
        for r in rounds:
            q = json.loads(r["question"])
            ans = by_round.get(r["id"], {})
            counts = [0] * len(q["options"])
            for a in ans.values():
                if 0 <= a["option_idx"] < len(counts):
                    counts[a["option_idx"]] += 1
            correct = q.get("correct")
            out_rounds.append({
                "id": r["id"], "idx": r["idx"], "kind": q["kind"], "text": q["text"],
                "options": q["options"], "correct": correct,
                "explanation": q.get("explanation", ""), "opened_at": r["opened_at"],
                "counts": counts, "answered": len(ans), "participants": len(r["_parts"]),
                "correct_count": None if correct is None
                else sum(1 for a in ans.values() if a["option_idx"] == correct),
                "no_answer": sorted(names[d]["nickname"] for d in r["_parts"] - set(ans)
                                    if d in names),
            })

        devices = []
        for d in sorted(dev_ids, key=lambda x: names.get(x, {}).get("nickname", "")):
            cells = []
            for r, orr in zip(rounds, out_rounds):
                if d not in r["_parts"]:
                    cells.append(None)
                    continue
                a = by_round.get(r["id"], {}).get(d)
                cells.append({
                    "answer": LETTERS[a["option_idx"]] if a else None,
                    "ok": None if (not a or orr["correct"] is None)
                    else a["option_idx"] == orr["correct"],
                    "seconds": round((a["answered_at"] - r["opened_at"]) / 1000, 1) if a else None,
                })
            n = names.get(d, {"nickname": "?", "emoji": ""})
            devices.append({"nickname": n["nickname"], "emoji": n["emoji"], "cells": cells})

        return {"id": s["id"], "course": s["course"], "teacher": t["name"],
                "course_id": None if s["course_archived"] else s["course_id"],
                "started_at": s["started_at"], "ended_at": s["ended_at"],
                "rounds": out_rounds, "devices": devices}

    @app.get("/api/teacher/sessions/{session_id}/report")
    async def session_report(session_id: int, t=Depends(teacher_auth)):
        return build_report(t, session_id)

    @app.get("/api/teacher/sessions/{session_id}/csv")
    async def session_csv(session_id: int, t=Depends(teacher_auth)):
        rep = build_report(t, session_id)
        buf = io.StringIO()
        # BOM + ';' (German) / ',' (English): opens correctly in the local Excel
        w = csv.writer(buf, delimiter=t_("csv.delimiter"))
        w.writerow([t_(f"csv.{k}") for k in ("course", "date", "round", "question",
                    "correct_answer", "nickname", "answer", "answer_text", "correct", "seconds")])
        date = time.strftime(t_("csv.date_format"), time.localtime(rep["started_at"] / 1000))
        for i, r in enumerate(rep["rounds"]):
            text = r["text"] or (t_("csv.quick_abcd") if r["kind"] == "abcd" else
                                 t_("csv.quick_tf") if r["kind"] == "tf" else "")
            corr = r["correct"]
            corr_txt = "" if corr is None else f"{LETTERS[corr]}: {r['options'][corr]}"
            for d in rep["devices"]:
                c = d["cells"][i]
                if c is None:
                    continue
                if c["answer"] is None:
                    w.writerow([rep["course"], date, r["idx"], text, corr_txt, d["nickname"],
                                "", t_("csv.no_answer"), "", ""])
                    continue
                opt = r["options"][LETTERS.index(c["answer"])]
                ok = "" if c["ok"] is None else t_("csv.yes" if c["ok"] else "csv.no")
                w.writerow([rep["course"], date, r["idx"], text, corr_txt, d["nickname"],
                            c["answer"], opt, ok, str(c["seconds"]).replace(".", t_("csv.decimal"))])
        fname = f"wissma_{rep['course']}_{time.strftime('%Y-%m-%d', time.localtime(rep['started_at'] / 1000))}.csv"
        fname = re.sub(r"[^\w.\- ]", "_", fname)
        return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fname)}"})

    # ------------------------------------------------------------ admin API
    @app.get("/api/admin/settings", dependencies=[Depends(admin_auth)])
    async def admin_get_settings():
        return {"language": i18n.lang,
                "languages": [{"code": k, "name": v} for k, v in LANGUAGES.items()]}

    @app.put("/api/admin/settings", dependencies=[Depends(admin_auth)])
    async def admin_put_settings(body: SettingsIn):
        """Language of the whole application (all pages, CSV, error texts).
        Open pages switch on their next reload."""
        if body.language not in LANGUAGES:
            raise HTTPException(422, t_("err.language"))
        i18n.set_language(body.language)
        return {"language": i18n.lang}

    @app.get("/api/admin/teachers", dependencies=[Depends(admin_auth)])
    async def admin_teachers():
        return db.q("SELECT t.id, t.name, t.active, t.created_at, "
                    "(SELECT COUNT(*) FROM teacher_tokens k WHERE k.teacher_id=t.id) AS devices, "
                    "(SELECT COUNT(*) FROM courses c WHERE c.teacher_id=t.id AND c.archived=0) AS courses "
                    "FROM teachers t ORDER BY t.active DESC, t.name")

    @app.post("/api/admin/teachers", dependencies=[Depends(admin_auth)])
    async def admin_create_teacher(body: NameIn):
        tid = db.run("INSERT INTO teachers(name, created_at) VALUES(?,?)", body.name.strip(), now_ms())
        return {"id": tid, "setup": create_setup_code(tid)}

    @app.post("/api/admin/teachers/{teacher_id}/setup-code", dependencies=[Depends(admin_auth)])
    async def admin_setup_code(teacher_id: int):
        if not db.one("SELECT 1 FROM teachers WHERE id=? AND active=1", teacher_id):
            raise HTTPException(404)
        return create_setup_code(teacher_id)

    @app.post("/api/admin/teachers/{teacher_id}/deactivate", dependencies=[Depends(admin_auth)])
    async def admin_deactivate(teacher_id: int):
        db.run("UPDATE teachers SET active=0 WHERE id=?", teacher_id)
        db.run("DELETE FROM teacher_tokens WHERE teacher_id=?", teacher_id)
        db.run("DELETE FROM setup_codes WHERE teacher_id=?", teacher_id)
        for s in [s for s in live.sessions.values() if s.teacher_id == teacher_id]:
            await live.end_session(s)
        return {"ok": True}

    @app.delete("/api/admin/teachers/{teacher_id}", dependencies=[Depends(admin_auth)])
    async def admin_delete_teacher(teacher_id: int):
        """Delete a teacher with all courses, question sets and results.
        Student devices stay (they may belong to other teachers' courses)."""
        if not db.one("SELECT 1 FROM teachers WHERE id=?", teacher_id):
            raise HTTPException(404)
        for s in [s for s in live.sessions.values() if s.teacher_id == teacher_id]:
            await live.end_session(s)
        sessions = "SELECT id FROM sessions WHERE teacher_id=?"
        courses = "SELECT id FROM courses WHERE teacher_id=?"
        # Children before parents (foreign keys are enforced); all or nothing.
        with db.transaction():
            db.run(f"DELETE FROM answers WHERE round_id IN "
                   f"(SELECT id FROM rounds WHERE session_id IN ({sessions}))", teacher_id)
            db.run(f"DELETE FROM rounds WHERE session_id IN ({sessions})", teacher_id)
            db.run("DELETE FROM sessions WHERE teacher_id=?", teacher_id)
            db.run("DELETE FROM question_sets WHERE teacher_id=?", teacher_id)
            db.run(f"UPDATE question_sets SET course_id=NULL WHERE course_id IN ({courses})",
                   teacher_id)  # defensive: sets of other teachers never point here
            db.run(f"DELETE FROM enrollments WHERE course_id IN ({courses})", teacher_id)
            db.run("DELETE FROM courses WHERE teacher_id=?", teacher_id)
            db.run("DELETE FROM teacher_tokens WHERE teacher_id=?", teacher_id)
            db.run("DELETE FROM setup_codes WHERE teacher_id=?", teacher_id)
            db.run("DELETE FROM teachers WHERE id=?", teacher_id)
        return {"ok": True}

    # ------------------------------------------------------------ websockets
    async def receive_auth(ws: WebSocket) -> dict | None:
        try:
            msg = await asyncio.wait_for(ws.receive_json(), timeout=10)
            return msg.get("auth") if isinstance(msg, dict) else None
        except Exception:
            return None

    async def reject(ws: WebSocket, code: str):
        try:
            await ws.send_json({"type": "error", "code": code})
            await ws.close(4001)
        except Exception:
            pass

    async def message_loop(ws: WebSocket, handle):
        while True:
            try:
                raw = await ws.receive_text()
            except (WebSocketDisconnect, RuntimeError):
                return
            try:
                m = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(m, dict):
                continue
            if m.get("cmd") == "ping":
                await Live._send(ws, {"type": "pong"})
                continue
            await handle(m)

    @app.websocket("/ws/student")
    async def ws_student(ws: WebSocket):
        await ws.accept()
        auth = await receive_auth(ws)
        dev = None
        if isinstance(auth, dict):
            dev = db.one("SELECT id, secret_hash FROM devices WHERE id=?", str(auth.get("id", "")))
            if dev and not secrets.compare_digest(dev["secret_hash"],
                                                  hash_secret(str(auth.get("secret", "")))):
                dev = None
        if not dev:
            await reject(ws, "auth")
            return
        dev_id = dev["id"]
        await live.student_connected(dev_id, ws)

        async def handle(m):
            if m.get("cmd") == "answer":
                await live.student_answer(dev_id, m)

        try:
            await message_loop(ws, handle)
        finally:
            await live.student_disconnected(dev_id, ws)

    @app.websocket("/ws/teacher/{session_id}")
    async def ws_teacher(ws: WebSocket, session_id: int):
        await ws.accept()
        auth = await receive_auth(ws)
        t = teacher_from_token(str(auth)) if isinstance(auth, str) else None
        if not t:
            await reject(ws, "auth")
            return
        s = live.sessions.get(session_id)
        if not s or s.teacher_id != t["id"]:
            await reject(ws, "ended")
            return
        await live.teacher_connected(s, ws)

        async def handle(m):
            if live.sessions.get(s.id) is not s:
                await Live._send(ws, {"type": "ended", "session_id": s.id})
                return
            try:
                await live.teacher_command(s, m)
            except (LiveError, ValueError, TypeError) as e:
                await Live._send(ws, {"type": "error", "message": str(e)})

        try:
            await message_loop(ws, handle)
        finally:
            live.teacher_disconnected(s, ws)

    return app

