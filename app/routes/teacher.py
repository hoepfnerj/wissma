"""Teacher API: sign-in, courses, enrolled devices, starting a lesson."""

import json
from datetime import date
import re

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import ai, recovery
from ..context import AppContext
from ..schemas import ClaimIn, CourseIn
from ..course_end import next_occurrence, wipe_course
from ..util import hash_secret, new_code, new_course_code, new_token, now_ms



def build(ctx: AppContext) -> APIRouter:
    router = APIRouter()
    db, live, t_ = ctx.db, ctx.live, ctx.t

    @router.post("/api/teacher/claim")
    async def claim(body: ClaimIn, request: Request):
        ctx.limit_check("claim_try", request)
        ctx.limit_check("bad_claim", request)
        if ctx.limits["bad_claim_all"].blocked("*"):  # a distributed guessing attempt
            raise HTTPException(429, t_("err.too_many", ctx.request_lang(request)),
                                headers={"Retry-After": "600"})
        ctx.limits["claim_try"].add(ctx.client_ip(request))
        code = re.sub(r"[^A-Z0-9]", "", body.code.upper())
        row = db.one("SELECT * FROM setup_codes WHERE code=?", code)
        t = None
        if row and row["expires_at"] >= now_ms():
            t = db.one("SELECT t.id, t.name, s.name AS school, s.language AS lang FROM teachers t "
                       "JOIN schools s ON s.id=t.school_id WHERE t.id=? AND t.active=1",
                       row["teacher_id"])
        if not t:
            ctx.limits["bad_claim"].add(ctx.client_ip(request))
            ctx.limits["bad_claim_all"].add("*")
            raise HTTPException(404, t_("err.setup_code", ctx.request_lang(request)))
        db.run("DELETE FROM setup_codes WHERE code=?", code)  # one-time use
        token = new_token()
        db.run("INSERT INTO teacher_tokens(teacher_id, token_hash, label, created_at) VALUES(?,?,?,?)",
               t["id"], hash_secret(token), body.label[:100], now_ms())
        return {"token": token, "teacher": t}

    @router.get("/api/teacher/me")
    async def me(t=Depends(ctx.teacher_auth)):
        db.run("UPDATE teacher_tokens SET last_used=? WHERE id=?", now_ms(), t["token_id"])
        return {"id": t["id"], "name": t["name"], "school": t["school"], "lang": t["lang"],
                "default_course_end": next_occurrence(t["year_end"], date.today()),
                "ai": ai.enabled()}

    @router.post("/api/teacher/setup-code")
    async def teacher_setup_code(t=Depends(ctx.teacher_auth)):
        return ctx.create_setup_code(t["id"])

    @router.get("/api/teacher/year-boards")
    async def year_boards(t=Depends(ctx.teacher_auth)):
        """Final leaderboards of this teacher's ended courses, newest first."""
        rows = db.q("SELECT id, course_name, course_end, rows FROM year_boards WHERE teacher_id=? "
                    "ORDER BY course_end DESC, course_name COLLATE NOCASE", t["id"])
        for r in rows:
            r["rows"] = json.loads(r["rows"])
        return rows

    @router.get("/api/teacher/courses")
    async def list_courses(t=Depends(ctx.teacher_auth)):
        rows = db.q("SELECT c.id, c.name, c.subject, c.class_name, c.end_date, c.join_code, "
                    "(SELECT COUNT(*) FROM enrollments e WHERE e.course_id=c.id) AS devices "
                    "FROM courses c WHERE c.teacher_id=? AND c.archived=0 ORDER BY c.name", t["id"])
        for r in rows:
            s = live.session_for_course(r["id"])
            r["session_id"] = s.id if s else None
        return rows

    @router.post("/api/teacher/courses")
    async def create_course(body: CourseIn, t=Depends(ctx.teacher_auth)):
        name, subject, klass, end_date = body.clean(ctx.tr(t["lang"]))
        while True:
            code = new_course_code()
            if not db.one("SELECT 1 FROM courses WHERE join_code=?", code):
                break
        cid = db.run("INSERT INTO courses(teacher_id, name, subject, class_name, end_date, join_code, created_at) "
                     "VALUES(?,?,?,?,?,?,?)", t["id"], name, subject, klass, end_date, code, now_ms())
        return {"id": cid, "name": name, "subject": subject, "class_name": klass, "end_date": end_date,
                "join_code": code, "devices": 0, "session_id": None}

    @router.put("/api/teacher/courses/{course_id}")
    async def update_course(course_id: int, body: CourseIn, t=Depends(ctx.teacher_auth)):
        ctx.own_course(t, course_id)
        name, subject, klass, end_date = body.clean(ctx.tr(t["lang"]))
        db.run("UPDATE courses SET name=?, subject=?, class_name=?, end_date=? WHERE id=?",
               name, subject, klass, end_date, course_id)
        for s in live.sessions.values():  # running lesson shows the new name
            if s.course_id == course_id:
                s.course_name = name
        return {"ok": True}

    @router.delete("/api/teacher/courses/{course_id}")
    async def archive_course(course_id: int, delete_sets: bool = False, t=Depends(ctx.teacher_auth)):
        """The course disappears together with its lessons (rounds, answers).
        Its question sets are deleted too if `delete_sets`, else they stay "without a course"."""
        ctx.own_course(t, course_id)
        s = live.session_for_course(course_id)
        if s:
            await live.end_session(s)
        with db.transaction():
            wipe_course(db, course_id, delete_sets_of=t["id"] if delete_sets else None)
        return {"ok": True}

    @router.get("/api/teacher/courses/{course_id}")
    async def course_detail(course_id: int, t=Depends(ctx.teacher_auth)):
        c = ctx.own_course(t, course_id)
        c["devices"] = db.q("SELECT d.id, d.nickname, d.emoji, d.last_seen, e.joined_at "
                            "FROM enrollments e JOIN devices d ON d.id=e.device_id "
                            "WHERE e.course_id=? ORDER BY d.nickname", course_id)
        points = live.scores(course_id)  # same numbers as the leaderboard
        for d in c["devices"]:
            d["points"] = points.get(d["id"], 0)
        return c

    @router.delete("/api/teacher/courses/{course_id}/devices/{device_id}")
    async def remove_device(course_id: int, device_id: str, t=Depends(ctx.teacher_auth)):
        """Delete a student from the course: enrollment, answers and therefore
        points, and the entry in past reports of this course. The iPad itself
        stays (it may be in other courses) and can rejoin with the code."""
        ctx.own_course(t, course_id)
        await remove_devices(course_id, [device_id])
        return {"ok": True}

    @router.post("/api/teacher/courses/{course_id}/devices/{device_id}/recovery-code")
    async def device_recovery_code(course_id: int, device_id: str, t=Depends(ctx.teacher_auth)):
        """A new recovery code for a student of this course (the old one stops working), for a
        student who lost theirs. Shown to the teacher once; only its hash is stored."""
        ctx.own_course(t, course_id)
        if not db.one("SELECT 1 FROM enrollments WHERE course_id=? AND device_id=?", course_id, device_id):
            raise HTTPException(404, ctx.t("err.student_not_found", t["lang"]))
        return {"code": recovery.issue(db, device_id)}

    async def remove_devices(course_id: int, device_ids: list[str]) -> None:
        with db.transaction():
            for device_id in device_ids:
                db.run("DELETE FROM enrollments WHERE course_id=? AND device_id=?", course_id, device_id)
                db.run("DELETE FROM answers WHERE device_id=? AND round_id IN (SELECT r.id FROM rounds r "
                       "JOIN sessions se ON se.id=r.session_id WHERE se.course_id=?)", device_id, course_id)
                for r in db.q("SELECT r.id, r.participants FROM rounds r JOIN sessions se ON se.id=r.session_id "
                              "WHERE se.course_id=? AND r.participants LIKE ?", course_id, f"%{device_id}%"):
                    parts = [d for d in json.loads(r["participants"]) if d != device_id]
                    db.run("UPDATE rounds SET participants=? WHERE id=?", json.dumps(parts), r["id"])
        for device_id in device_ids:
            await live.device_removed(device_id, course_id)

    @router.post("/api/teacher/courses/{course_id}/devices/delete")
    async def remove_many_devices(course_id: int, body: dict, t=Depends(ctx.teacher_auth)):
        """Delete several students at once (same effect as deleting each one)."""
        ctx.own_course(t, course_id)
        ids = body.get("ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids) or len(ids) > 500:
            raise HTTPException(422)
        await remove_devices(course_id, list(dict.fromkeys(ids)))
        return {"ok": True, "deleted": len(ids)}

    @router.post("/api/teacher/courses/{course_id}/devices/{device_id}/reroll")
    async def reroll_device(course_id: int, device_id: str, t=Depends(ctx.teacher_auth)):
        ctx.own_course(t, course_id)
        if not db.one("SELECT 1 FROM enrollments WHERE course_id=? AND device_id=?",
                      course_id, device_id):
            raise HTTPException(404)
        await live.reroll(device_id)
        return db.one("SELECT nickname, emoji FROM devices WHERE id=?", device_id)

    @router.get("/api/teacher/courses/{course_id}/busy-students")
    async def busy_students(course_id: int, t=Depends(ctx.teacher_auth)):
        """Who of this course is connected to another teacher's running lesson (shown before starting)."""
        ctx.own_course(t, course_id)
        rows = [] if live.session_for_course(course_id) else live.busy_students(course_id, t["id"])
        return [{k: v for k, v in r.items() if k != "id"} for r in rows]

    @router.post("/api/teacher/courses/{course_id}/session")
    async def start_session(course_id: int, stop_others: bool = False, busy: str = "",
                            t=Depends(ctx.teacher_auth)):
        """Start a lesson. A teacher runs only one lesson at a time: another running
        one is ended only if the client confirmed (`stop_others`), else 409."""
        c = ctx.own_course(t, course_id)
        others = [s for s in live.sessions.values()
                  if s.teacher_id == t["id"] and s.course_id != course_id]
        if others and not stop_others:
            raise HTTPException(409, t_("err.other_lesson_running", t["lang"]).format(
                name=", ".join(s.course_name for s in others)))
        for s in others:
            await live.end_session(s)
        # students of this course still connected to ANOTHER teacher's lesson: the teacher decides
        busy_students = [] if live.session_for_course(course_id) else live.busy_students(course_id, t["id"])
        if busy_students and busy not in ("with", "without"):
            raise HTTPException(409, t_("err.students_busy", t["lang"]))
        s = await live.start_session(c, t, busy_students, with_busy=busy != "without")
        return {"session_id": s.id}

    return router
