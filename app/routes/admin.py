"""Admin API: schools and teacher accounts."""

import json
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import metrics
from ..context import AppContext
from ..i18n import LANGUAGES
from ..maintenance import DEVICE_RETENTION_DAYS, delete_devices
from ..schemas import DeleteStudentsIn, SchoolIn, TeacherIn
from ..util import now_ms


def build(ctx: AppContext) -> APIRouter:
    router = APIRouter()
    db, live = ctx.db, ctx.live

    def tr(request: Request):
        """Texts in the language the admin page currently shows (`X-Lang`)."""
        return ctx.tr(ctx.request_lang(request))

    # ------------------------------------------------------------ schools
    def unique_school_name(tr_, name: str, school_id: int | None = None) -> None:
        if db.one("SELECT 1 FROM schools WHERE name=? COLLATE NOCASE AND id IS NOT ?",
                  name, school_id):
            raise HTTPException(409, tr_("err.school_exists"))

    def checked_language(tr_, lang: str) -> str:
        if lang not in LANGUAGES:
            raise HTTPException(422, tr_("err.language"))
        return lang

    def checked_year_end(tr_, value: str | None) -> str | None:
        if not value:
            return None
        try:
            date.fromisoformat(value)
        except ValueError:
            raise HTTPException(422, tr_("err.year_end")) from None
        return value

    def checked_name(tr_, name: str | None) -> str:
        name = (name or "").strip()
        if not name:
            raise HTTPException(422, tr_("err.name_missing"))
        return name

    @router.get("/api/admin/schools", dependencies=[Depends(ctx.admin_auth)])
    async def admin_schools():
        return db.q("SELECT s.id, s.name, s.language, s.year_end, s.created_at, "
                    "(SELECT COUNT(*) FROM teachers t WHERE t.school_id=s.id) AS teachers "
                    "FROM schools s ORDER BY s.name COLLATE NOCASE")

    @router.post("/api/admin/schools", dependencies=[Depends(ctx.admin_auth)])
    async def admin_create_school(body: SchoolIn, request: Request):
        """`language` is the language of the school's teachers and students
        (German if left out)."""
        tr_ = tr(request)
        name = checked_name(tr_, body.name)
        language = checked_language(tr_, body.language or ctx.i18n.lang)
        year_end = checked_year_end(tr_, body.year_end)
        unique_school_name(tr_, name)
        sid = db.run("INSERT INTO schools(name, language, year_end, created_at) VALUES(?,?,?,?)",
                     name, language, year_end, now_ms())
        return {"id": sid, "name": name, "language": language, "year_end": year_end}

    @router.put("/api/admin/schools/{school_id}", dependencies=[Depends(ctx.admin_auth)])
    async def admin_update_school(school_id: int, body: SchoolIn, request: Request):
        """Rename, change the language and/or the default course end (send only
        what changes). Teachers see the new name on their next page load; running
        lessons switch the students' language at once. `year_end` (only day and
        month count) is what new courses of the school suggest as their end
        date; `year_end: null` removes it."""
        tr_ = tr(request)
        school = db.one("SELECT name, language, year_end FROM schools WHERE id=?", school_id)
        if not school:
            raise HTTPException(404, tr_("err.school_not_found"))
        name = school["name"] if body.name is None else checked_name(tr_, body.name)
        language = (school["language"] if body.language is None
                    else checked_language(tr_, body.language))
        year_end = (school["year_end"] if "year_end" not in body.model_fields_set
                    else checked_year_end(tr_, body.year_end))
        unique_school_name(tr_, name, school_id)
        db.run("UPDATE schools SET name=?, language=?, year_end=? WHERE id=?",
               name, language, year_end, school_id)
        await live.school_language_changed(school_id, language)
        return {"id": school_id, "name": name, "language": language, "year_end": year_end}

    @router.delete("/api/admin/schools/{school_id}", dependencies=[Depends(ctx.admin_auth)])
    async def admin_delete_school(school_id: int, request: Request):
        """Only an empty school can be deleted: teachers (with all their data)
        have to be deleted first, so nothing disappears by accident."""
        tr_ = tr(request)
        if not db.one("SELECT 1 FROM schools WHERE id=?", school_id):
            raise HTTPException(404, tr_("err.school_not_found"))
        if db.one("SELECT 1 FROM teachers WHERE school_id=?", school_id):
            raise HTTPException(409, tr_("err.school_not_empty"))
        db.run("DELETE FROM schools WHERE id=?", school_id)
        return {"ok": True}

    @router.post("/api/admin/reset-limits", dependencies=[Depends(ctx.admin_auth)])
    async def admin_reset_limits():
        """Lift all blocks at once (wrong codes / tokens, new devices): e.g. a class that was
        locked out behind one school address. The counters live in memory only."""
        for limiter in ctx.limits.values():
            limiter.reset()
        return {"ok": True}

    # ------------------------------------------------------------ teachers
    @router.get("/api/admin/teachers", dependencies=[Depends(ctx.admin_auth)])
    async def admin_teachers():
        return db.q("SELECT t.id, t.name, t.active, t.created_at, t.school_id, s.name AS school, "
                    "(SELECT COUNT(*) FROM teacher_tokens k WHERE k.teacher_id=t.id) AS devices, "
                    "(SELECT MIN(k.created_at) FROM teacher_tokens k WHERE k.teacher_id=t.id) AS joined_at, "
                    "(SELECT MAX(COALESCE(k.last_used, k.created_at)) FROM teacher_tokens k "
                    "WHERE k.teacher_id=t.id) AS last_active, "
                    "(SELECT COUNT(*) FROM courses c WHERE c.teacher_id=t.id AND c.archived=0) AS courses "
                    "FROM teachers t JOIN schools s ON s.id=t.school_id "
                    "ORDER BY s.name COLLATE NOCASE, t.active DESC, t.name")

    @router.post("/api/admin/teachers", dependencies=[Depends(ctx.admin_auth)])
    async def admin_create_teacher(body: TeacherIn, request: Request):
        tr_ = tr(request)
        name = body.clean_name(tr_)
        if not db.one("SELECT 1 FROM schools WHERE id=?", body.school_id):
            raise HTTPException(404, tr_("err.school_not_found"))
        tid = db.run("INSERT INTO teachers(school_id, name, created_at) VALUES(?,?,?)",
                     body.school_id, name, now_ms())
        return {"id": tid, "setup": ctx.create_setup_code(tid)}

    @router.post("/api/admin/teachers/{teacher_id}/setup-code", dependencies=[Depends(ctx.admin_auth)])
    async def admin_setup_code(teacher_id: int):
        if not db.one("SELECT 1 FROM teachers WHERE id=? AND active=1", teacher_id):
            raise HTTPException(404)
        return ctx.create_setup_code(teacher_id)

    @router.post("/api/admin/teachers/{teacher_id}/deactivate", dependencies=[Depends(ctx.admin_auth)])
    async def admin_deactivate(teacher_id: int):
        with db.transaction():
            db.run("UPDATE teachers SET active=0 WHERE id=?", teacher_id)
            db.run("DELETE FROM teacher_tokens WHERE teacher_id=?", teacher_id)
            db.run("DELETE FROM setup_codes WHERE teacher_id=?", teacher_id)
        for s in [s for s in live.sessions.values() if s.teacher_id == teacher_id]:
            await live.end_session(s)
        return {"ok": True}

    @router.delete("/api/admin/teachers/{teacher_id}", dependencies=[Depends(ctx.admin_auth)])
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
            db.run("DELETE FROM year_boards WHERE teacher_id=?", teacher_id)
            db.run(f"UPDATE question_sets SET course_id=NULL WHERE course_id IN ({courses})",
                   teacher_id)  # defensive: sets of other teachers never point here
            db.run(f"DELETE FROM enrollments WHERE course_id IN ({courses})", teacher_id)
            db.run("DELETE FROM courses WHERE teacher_id=?", teacher_id)
            db.run("DELETE FROM teacher_tokens WHERE teacher_id=?", teacher_id)
            db.run("DELETE FROM setup_codes WHERE teacher_id=?", teacher_id)
            db.run("DELETE FROM teachers WHERE id=?", teacher_id)
        return {"ok": True}

    # ------------------------------------------------------------ status
    @router.get("/api/admin/metrics", dependencies=[Depends(ctx.admin_auth)])
    async def admin_metrics():
        """Uptime, counts, live load and recent activity (the numbers behind /metrics)."""
        return metrics.snapshot(ctx)

    # ------------------------------------------------------------ students
    @router.get("/api/admin/students", dependencies=[Depends(ctx.admin_auth)])
    async def admin_students():
        """All student devices with creation date and last activity (last connection; for an
        iPad that never connected: its registration), the schools of their courses and
        whether they are connected right now."""
        rows = db.q("SELECT d.id, d.nickname, d.emoji, d.created_at, "
                    "COALESCE(d.last_seen, d.created_at) AS last_active, "
                    "(SELECT COUNT(*) FROM enrollments e WHERE e.device_id=d.id) AS courses, "
                    # same rule as the leaderboard: a correct answer in a revealed round is 1 point
                    "(SELECT COUNT(*) FROM answers a JOIN rounds r ON r.id=a.round_id "
                    "WHERE a.device_id=d.id AND r.revealed_at IS NOT NULL "
                    "AND json_extract(r.question, '$.correct') = a.option_idx) AS points, "
                    "(SELECT json_group_array(n) FROM (SELECT DISTINCT sc.name AS n FROM enrollments e "
                    "JOIN courses c ON c.id=e.course_id JOIN teachers t ON t.id=c.teacher_id "
                    "JOIN schools sc ON sc.id=t.school_id WHERE e.device_id=d.id ORDER BY sc.name)) AS schools "
                    "FROM devices d ORDER BY last_active, d.nickname")
        for r in rows:
            r["schools"] = json.loads(r["schools"])
            r["online"] = bool(live.students.get(r["id"]))
        return {"retention_days": DEVICE_RETENTION_DAYS, "students": rows}

    @router.post("/api/admin/students/delete", dependencies=[Depends(ctx.admin_auth)])
    async def admin_delete_students(body: DeleteStudentsIn):
        """Delete student devices for good, with their answers and points. Students in a running
        lesson are removed from it and sent back to the start page; an iPad that comes back
        registers again with a new nickname. Unknown ids are ignored."""
        deleted = delete_devices(db, body.ids)
        for dev in deleted:
            await live.device_deleted(dev)
        return {"ok": True, "deleted": len(deleted)}

    return router
