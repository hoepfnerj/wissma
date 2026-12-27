"""WebSocket endpoints for students and teachers."""

import asyncio
import json
import secrets
from urllib.parse import urlparse

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..context import AppContext
from ..live import Live, LiveError
from ..util import TokenBucket, hash_secret



def build(ctx: AppContext) -> APIRouter:
    router = APIRouter()
    db, live = ctx.db, ctx.live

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

    WS_MAX_MESSAGE = 64 * 1024  # bytes; real messages are a few hundred bytes (a question: a few KB)
    WS_MAX_DROPPED = 100        # messages over the rate limit before the connection is closed

    def origin_ok(ws: WebSocket) -> bool:
        """Browsers always send Origin on a WebSocket handshake. Only accept our own
        site (Origin host == Host header, which Caddy passes through unchanged).
        Clients without an Origin header (scripts, tests) are not browsers."""
        origin = ws.headers.get("origin")
        if not origin:
            return True
        return urlparse(origin).netloc.lower() == ws.headers.get("host", "").lower()

    async def message_loop(ws: WebSocket, handle):
        bucket, dropped = TokenBucket(rate=15, burst=30), 0
        while True:
            try:
                raw = await ws.receive_text()
            except (WebSocketDisconnect, RuntimeError):
                return
            if len(raw) > WS_MAX_MESSAGE:
                await ws.close(1009)  # message too big
                return
            if not bucket.take():  # flooding: drop, and hang up on persistent offenders
                dropped += 1
                if dropped > WS_MAX_DROPPED:
                    await ws.close(1008)
                    return
                continue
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

    @router.websocket("/ws/student")
    async def ws_student(ws: WebSocket):
        if not origin_ok(ws):
            await ws.close(1008)
            return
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
        ctx.metrics.websockets["student"] += 1
        await live.student_connected(dev_id, ws)

        async def handle(m):
            if m.get("cmd") == "answer":
                await live.student_answer(dev_id, m)

        try:
            await message_loop(ws, handle)
        finally:
            await live.student_disconnected(dev_id, ws)

    @router.websocket("/ws/teacher/{session_id}")
    async def ws_teacher(ws: WebSocket, session_id: int):
        if not origin_ok(ws):
            await ws.close(1008)
            return
        await ws.accept()
        auth = await receive_auth(ws)
        t = ctx.teacher_from_token(str(auth)) if isinstance(auth, str) else None
        if not t:
            await reject(ws, "auth")
            return
        s = live.sessions.get(session_id)
        if not s or s.teacher_id != t["id"]:
            await reject(ws, "ended")
            return
        ctx.metrics.websockets["teacher"] += 1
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

    return router
