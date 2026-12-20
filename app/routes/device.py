"""Student API: register an iPad, join a course."""

import re
import uuid

from fastapi import APIRouter, HTTPException, Request

from .. import nicknames
from ..context import AppContext
from ..schemas import JoinIn
from ..util import hash_secret, new_token, now_ms



def build(ctx: AppContext) -> APIRouter:
    router = APIRouter()
    db, live, t_ = ctx.db, ctx.live, ctx.t

    @router.post("/api/device")
    async def create_device(request: Request):
        ctx.limit_check("new_device", request)
        ctx.limits["new_device"].add(ctx.client_ip(request))
        dev_id = uuid.uuid4().hex
        secret = new_token()
        nick, emoji = nicknames.unique_nickname(db)
        db.run("INSERT INTO devices(id, secret_hash, nickname, emoji, created_at) VALUES(?,?,?,?,?)",
               dev_id, hash_secret(secret), nick, emoji, now_ms())
        return {"id": dev_id, "secret": secret, "nickname": nick, "emoji": emoji}

    @router.post("/api/device/join")
    async def join_course(body: JoinIn, request: Request):
        ctx.limit_check("bad_join", request)
        dev = ctx.device_auth(body)
        code = re.sub(r"[^A-Z0-9]", "", body.code.upper())
        c = db.one("SELECT c.id, c.name, t.name AS teacher FROM courses c "
                   "JOIN teachers t ON t.id=c.teacher_id "
                   "WHERE c.join_code=? AND c.archived=0 AND t.active=1", code)
        if not c:
            ctx.limits["bad_join"].add(ctx.client_ip(request))
            raise HTTPException(404, t_("err.join_code", ctx.request_lang(request)))
        db.run("INSERT OR IGNORE INTO enrollments(course_id, device_id, joined_at) VALUES(?,?,?)",
               c["id"], dev["id"], now_ms())
        await live.device_enrolled(dev["id"], c["id"])
        return {"course": c["name"], "teacher": c["teacher"]}

    return router
