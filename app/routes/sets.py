"""Teacher API: question sets (CRUD, copy)."""

import json
import re

from fastapi import APIRouter, Depends, HTTPException

from .. import ai
from ..context import AppContext
from ..schemas import CopyIn, GenerateIn, SetIn, clean_questions
from ..util import now_ms



def build(ctx: AppContext) -> APIRouter:
    router = APIRouter()
    db, t_ = ctx.db, ctx.t

    # question sets
    def check_course(t: dict, course_id: int | None) -> int | None:
        if course_id is not None:
            ctx.own_course(t, course_id)
        return course_id

    SET_LIST_SQL = (
        "SELECT q.id, q.title, q.questions, q.updated_at, q.lesson_date, "
        "CASE WHEN c.archived=0 THEN q.course_id END AS course_id, "
        "CASE WHEN c.archived=0 THEN c.name END AS course "
        "FROM question_sets q LEFT JOIN courses c ON c.id=q.course_id "
        "WHERE q.teacher_id=? ")
    SET_ORDER = " ORDER BY q.lesson_date IS NULL, q.lesson_date DESC, q.updated_at DESC"

    @router.get("/api/teacher/sets")
    async def list_sets(course_id: int | None = None, t=Depends(ctx.teacher_auth)):
        """Sorted by lesson date (newest first, undated last). Sets of deleted
        courses are reported without course ("ohne Kurs")."""
        if course_id is None:
            rows = db.q(SET_LIST_SQL + SET_ORDER, t["id"])
        else:
            rows = db.q(SET_LIST_SQL + "AND q.course_id=?" + SET_ORDER, t["id"], course_id)
        for r in rows:
            r["count"] = len(json.loads(r.pop("questions")))
        return rows

    @router.post("/api/teacher/sets")
    async def create_set(body: SetIn, t=Depends(ctx.teacher_auth)):
        sid = db.run("INSERT INTO question_sets(teacher_id, title, questions, updated_at, "
                     "course_id, lesson_date) VALUES(?,?,?,?,?,?)", t["id"], body.title.strip(),
                     json.dumps(clean_questions(body.questions), ensure_ascii=False), now_ms(),
                     check_course(t, body.course_id), body.lesson_date)
        return {"id": sid}

    def own_set(t: dict, set_id: int) -> dict:
        row = db.one("SELECT * FROM question_sets WHERE id=? AND teacher_id=?", set_id, t["id"])
        if not row:
            raise HTTPException(404, t_("err.set_not_found", t["lang"]))
        row["questions"] = json.loads(row["questions"])
        if row["course_id"] and not db.one("SELECT 1 FROM courses WHERE id=? AND archived=0",
                                           row["course_id"]):
            row["course_id"] = None
        return row

    @router.get("/api/teacher/sets/{set_id}")
    async def get_set(set_id: int, t=Depends(ctx.teacher_auth)):
        return own_set(t, set_id)

    @router.put("/api/teacher/sets/{set_id}")
    async def update_set(set_id: int, body: SetIn, t=Depends(ctx.teacher_auth)):
        own_set(t, set_id)
        db.run("UPDATE question_sets SET title=?, questions=?, updated_at=?, course_id=?, "
               "lesson_date=? WHERE id=?",
               body.title.strip(), json.dumps(clean_questions(body.questions), ensure_ascii=False),
               now_ms(), check_course(t, body.course_id), body.lesson_date, set_id)
        return {"ok": True}

    @router.post("/api/teacher/sets/{set_id}/copy")
    async def copy_set(set_id: int, body: CopyIn | None = None, t=Depends(ctx.teacher_auth)):
        """Copy a set, optionally into another course (e.g. 9a -> 9b).
        Without a body it is duplicated within its own course."""
        s = own_set(t, set_id)
        target = body.course_id if body and "course_id" in body.model_fields_set else s["course_id"]
        check_course(t, target)
        title = s["title"] if target != s["course_id"] else f"{s['title']} {t_('set.copy_suffix', t['lang'])}"
        new_id = db.run("INSERT INTO question_sets(teacher_id, title, questions, updated_at, "
                        "course_id, lesson_date) VALUES(?,?,?,?,?,?)", t["id"], title,
                        json.dumps(s["questions"], ensure_ascii=False), now_ms(), target,
                        body.lesson_date if body else None)
        return {"id": new_id}

    @router.post("/api/teacher/ai/questions")
    async def generate_questions(body: GenerateIn, t=Depends(ctx.teacher_auth)):
        """Draft questions with the AI (Mistral). Nothing is saved: the editor
        appends them and the teacher reviews them."""
        if not ai.enabled():
            raise HTTPException(404, t_("err.ai_off", t["lang"]))
        key = str(t["id"])
        if ctx.limits["ai_teacher"].blocked(key) or ctx.limits["ai_all"].blocked("*"):
            ctx.metrics.ai["rate_limited"] += 1
            raise HTTPException(429, t_("err.ai_busy", t["lang"]), headers={"Retry-After": "60"})
        course = ctx.own_course(t, body.course_id) if body.course_id else None
        klass = (course["class_name"] if course else "").strip()
        grade = re.match(r"\d+", klass).group() if re.match(r"\d+", klass) else klass  # "7c" -> "7"
        ctx.limits["ai_teacher"].add(key)
        ctx.limits["ai_all"].add("*")
        try:
            questions = await ai.generate(t["lang"], (course["subject"] if course else "").strip(), grade,
                                          body.topic.strip(), body.count, body.extra.strip())
        except ai.AIError as e:
            ctx.metrics.ai["rate_limited" if e.status == 429 else "error"] += 1
            raise HTTPException(e.status, t_(e.key, t["lang"])) from None
        ctx.metrics.ai["ok"] += 1
        return {"questions": questions}

    @router.delete("/api/teacher/sets/{set_id}")
    async def delete_set(set_id: int, t=Depends(ctx.teacher_auth)):
        own_set(t, set_id)
        db.run("DELETE FROM question_sets WHERE id=?", set_id)
        return {"ok": True}

    return router
