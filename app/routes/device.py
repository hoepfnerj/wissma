"""Student API: register an iPad, join a course."""

import re
import uuid

from fastapi import APIRouter, HTTPException, Request

from .. import nicknames, recovery
from ..context import AppContext
from ..schemas import DeviceAuth, JoinIn, RestoreIn
from ..util import hash_secret, new_token, now_ms



def build(ctx: AppContext) -> APIRouter:
    router = APIRouter()
    db, live, t_ = ctx.db, ctx.live, ctx.t

    def make_device(request: Request) -> dict:
        ctx.limit_check("new_device", request)
        ctx.limits["new_device"].add(ctx.client_ip(request))
        dev_id = uuid.uuid4().hex
        secret = new_token()
        nick, emoji = nicknames.unique_nickname(db)
        db.run("INSERT INTO devices(id, secret_hash, nickname, emoji, created_at) VALUES(?,?,?,?,?)",
               dev_id, hash_secret(secret), nick, emoji, now_ms())
        return {"id": dev_id, "secret": secret, "nickname": nick, "emoji": emoji,
                "recovery_code": recovery.issue(db, dev_id)}

    @router.post("/api/device")
    async def create_device(request: Request):
        return make_device(request)

    @router.post("/api/device/recovery-code")
    async def new_recovery_code(body: DeviceAuth):
        """The iPad asks for a (new) recovery code, e.g. an iPad from before codes existed.
        The previous code stops working."""
        dev = ctx.device_auth(body)
        return {"code": recovery.issue(db, dev["id"])}

    @router.post("/api/device/restore")
    async def restore_device(body: RestoreIn, request: Request):
        """Get an identity back with its recovery code: the iPad receives the old id with a NEW
        secret. The secret of the old iPad no longer works (it is sent back to the start page)."""
        lang = ctx.request_lang(request)
        ip = ctx.client_ip(request)
        ctx.limit_check("bad_restore", request)
        if ctx.limits["bad_restore_all"].blocked() and ctx.limits["bad_restore_hour"].count(ip):
            raise HTTPException(429, t_("err.too_many", lang), headers={"Retry-After": "600"})
        dev = recovery.find(db, body.code)
        if not dev:
            ctx.limits["bad_restore"].add(ip)
            ctx.limits["bad_restore_all"].add(recovery.normalize(body.code))
            ctx.limits["bad_restore_hour"].add(ip)
            raise HTTPException(404, t_("err.recovery_invalid", lang))
        secret = new_token()
        db.run("UPDATE devices SET secret_hash=?, last_seen=? WHERE id=?", hash_secret(secret), now_ms(), dev["id"])
        await live.device_kicked(dev["id"])
        return {"id": dev["id"], "secret": secret, "nickname": dev["nickname"], "emoji": dev["emoji"]}

    @router.post("/api/device/join")
    async def join_course(body: JoinIn, request: Request):
        lang = ctx.request_lang(request)
        ctx.limit_check("bad_join", request)
        if ctx.limits["bad_join_all"].blocked() and ctx.limits["bad_join_hour"].count(ctx.client_ip(request)):
            raise HTTPException(429, t_("err.too_many", lang), headers={"Retry-After": "600"})
        dev = None
        if body.id is not None or body.secret is not None:
            dev = ctx.device_auth(DeviceAuth(id=body.id or "", secret=body.secret or ""))
            # per device first: a student who mistypes (or guesses) is blocked alone, not the whole class
            if ctx.limits["bad_join_device"].blocked(dev["id"]):
                raise HTTPException(429, t_("err.too_many", lang), headers={"Retry-After": "300"})
        code = re.sub(r"[^A-Z0-9]", "", body.code.upper())
        c = db.one("SELECT c.id, c.name, t.name AS teacher FROM courses c "
                   "JOIN teachers t ON t.id=c.teacher_id "
                   "WHERE c.join_code=? AND c.archived=0 AND t.active=1", code)
        if not c:
            ctx.limits["bad_join"].add(ctx.client_ip(request))
            ctx.limits["bad_join_all"].add(code)
            ctx.limits["bad_join_hour"].add(ctx.client_ip(request))
            if dev:
                ctx.limits["bad_join_device"].add(dev["id"])
            raise HTTPException(404, t_("err.join_code", lang))
        already = dev and db.one("SELECT 1 FROM enrollments WHERE course_id=? AND device_id=?",
                                 c["id"], dev["id"])
        if not already:  # re-joining a course you are already in always works
            s = live.session_for_course(c["id"])
            if s and s.join_locked:
                raise HTTPException(403, t_("err.join_locked", lang))
            n = db.one("SELECT COUNT(*) AS n FROM enrollments WHERE course_id=?", c["id"])["n"]
            if n >= ctx.max_course_students:
                raise HTTPException(403, t_("err.course_full", lang))
        created = None
        if dev is None:  # first course ever: only now the iPad gets its nickname and icon
            created = make_device(request)
            dev = {"id": created["id"]}
        db.run("INSERT OR IGNORE INTO enrollments(course_id, device_id, joined_at) VALUES(?,?,?)",
               c["id"], dev["id"], now_ms())
        await live.device_enrolled(dev["id"], c["id"])
        out = {"course": c["name"], "teacher": c["teacher"]}
        if created:
            out["device"] = created
        return out

    return router
