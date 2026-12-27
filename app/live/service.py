"""Live lesson service: sockets, sessions, rounds, teacher commands.

The server is the single source of truth: it owns the timer, decides when a
round ends and pushes a complete state snapshot to every affected client
after each change. Clients only render what they receive, which makes
reconnecting trivial (just send the current snapshot again).

Everything relevant for results (rounds, answers, participants) is written to
the database immediately, so a server restart only loses the *running* state,
never collected answers.
"""

import asyncio
import json

from fastapi import WebSocket

from .. import nicknames
from ..db import DB
from ..i18n import I18n
from ..util import now_ms, today_iso
from .models import LiveError, Round, Session
from .questions import make_live_question
from .snapshots import Snapshots


class Live(Snapshots):
    def __init__(self, db: DB, i18n: I18n):
        self.db = db
        self.i18n = i18n
        self.version = ""  # release id of the frontend, sent to the iPads (set by AppContext)
        self.sessions: dict[int, Session] = {}
        self.students: dict[str, set[WebSocket]] = {}
        # device -> what it sees after its lesson ended (in memory only)
        self.recaps: dict[str, dict] = {}

    # ------------------------------------------------------------ pushing
    @staticmethod
    async def _send(ws: WebSocket, data: dict):
        try:
            await ws.send_json(data)
        except Exception:
            pass  # socket already gone; cleanup happens in its receive loop

    async def push_device(self, dev: str):
        sockets = self.students.get(dev)
        if not sockets:
            return
        state = self.student_state(dev)
        for ws in list(sockets):
            await self._send(ws, state)

    async def push_teachers(self, s: Session):
        if not s.teachers:
            return
        state = self.teacher_state(s)
        for ws in list(s.teachers):
            await self._send(ws, state)

    async def push_all(self, s: Session):
        await self.push_teachers(s)
        for dev in list(s.enrolled):
            await self.push_device(dev)

    # ------------------------------------------------------------ sessions
    def busy_students(self, course_id: int, teacher_id: int) -> list[dict]:
        """Students of this course that are connected right now to a running lesson
        of ANOTHER teacher (the teacher's own lessons don't count: they get ended
        first). The device id is for the server only."""
        out = []
        rows = self.db.q(
            "SELECT d.id, d.nickname, d.emoji FROM enrollments e "
            "JOIN devices d ON d.id=e.device_id WHERE e.course_id=? ORDER BY d.nickname", course_id)
        for r in rows:
            other = self.session_for_device(r["id"]) if self.students.get(r["id"]) else None
            if other and other.course_id != course_id and other.teacher_id != teacher_id:
                out.append({"id": r["id"], "nickname": r["nickname"], "emoji": r["emoji"],
                            "course": other.course_name, "teacher": other.teacher_name})
        return out

    async def start_session(self, course: dict, teacher: dict,
                            busy: list[dict] | None = None, with_busy: bool = True) -> Session:
        """`busy` are students of this course connected to another teacher's lesson:
        with `with_busy` they move over to the new lesson (and return to the old one
        when it ends), otherwise they stay in the other lesson and sit this one out."""
        existing = self.session_for_course(course["id"])
        if existing:
            return existing
        busy = busy or []
        busy_ids = {b["id"] for b in busy}
        sid = self.db.run(
            "INSERT INTO sessions(course_id, teacher_id, started_at) VALUES(?,?,?)",
            course["id"], teacher["id"], now_ms())
        enrolled = {
            r["id"]: {"nickname": r["nickname"], "emoji": r["emoji"]}
            for r in self.db.q(
                "SELECT d.id, d.nickname, d.emoji FROM enrollments e "
                "JOIN devices d ON d.id=e.device_id WHERE e.course_id=?", course["id"])}
        if not with_busy:
            enrolled = {d: v for d, v in enrolled.items() if d not in busy_ids}
        s = Session(sid, course, teacher, enrolled)
        moved: dict[int, Session] = {}
        if with_busy:
            for d in busy_ids:  # leave the other lesson (they come back when this one ends)
                old = self.session_for_device(d)
                if old and d in old.enrolled:
                    del old.enrolled[d]
                    old.excluded.add(d)
                    old.board_cache = old.scores_cache = None
                    moved[old.id] = old
        else:
            s.excluded = busy_ids & set(r["id"] for r in self.db.q(
                "SELECT device_id AS id FROM enrollments WHERE course_id=?", course["id"]))
        self.sessions[sid] = s
        await self.push_all(s)
        for old in moved.values():
            await self.push_all(old)
        return s

    async def end_session(self, s: Session):
        if s.phase == "open":
            await self.close_round(s, push=False)
        if s.timer:
            s.timer.cancel()
        self.db.run("UPDATE sessions SET ended_at=? WHERE id=?", now_ms(), s.id)
        self.sessions.pop(s.id, None)
        self.remember_recap(s)
        await self._return_parked_students(s)
        for ws in list(s.teachers):
            await self._send(ws, {"type": "ended", "session_id": s.id})
        for dev in list(s.enrolled):
            await self.push_device(dev)

    IDLE_LESSON_MS = 2 * 3600 * 1000  # lessons the teacher left alone stop on their own

    async def expire_sessions(self, now: int | None = None) -> int:
        """End lessons without any teacher activity for IDLE_LESSON_MS; returns how many."""
        now = now_ms() if now is None else now
        old = [s for s in self.sessions.values() if now - s.last_teacher_activity > self.IDLE_LESSON_MS]
        for s in old:
            await self.end_session(s)
        return len(old)

    async def _return_parked_students(self, ended: Session):
        """Students that sat out / were moved away from a running lesson because of
        `ended` rejoin that lesson now."""
        for o in list(self.sessions.values()):
            back = [d for d in o.excluded if d in ended.enrolled]
            for d in back:
                o.excluded.discard(d)
                row = self.db.one("SELECT d.nickname, d.emoji FROM devices d JOIN enrollments e "
                                  "ON e.device_id=d.id WHERE d.id=? AND e.course_id=?", d, o.course_id)
                if row:
                    o.enrolled[d] = row
            if back:
                o.board_cache = o.scores_cache = None
                await self.push_all(o)

    # ------------------------------------------------------------ rounds
    async def open_round(self, s: Session, q: dict, duration_ms: int):
        if s.phase == "open":
            # "Next question" while a round is running: force-close it first.
            await self.close_round(s, push=False)
        r_idx = len(s.rounds) + 1
        rid = self.db.run(
            "INSERT INTO rounds(session_id, idx, question, opened_at) VALUES(?,?,?,?)",
            s.id, r_idx, json.dumps(q, ensure_ascii=False), now_ms())
        r = Round(rid, r_idx, q, duration_ms)
        r.participants = set(self.online(s))
        s.rounds.append(r)
        s.round = r
        s.board_cache = None
        s.phase = "open"
        s.timer = asyncio.create_task(self._timer(s, r))
        await self.push_all(s)

    async def _timer(self, s: Session, r: Round):
        try:
            while True:
                remaining = r.deadline - now_ms()
                if remaining <= 0:
                    break
                await asyncio.sleep(remaining / 1000)  # re-checked: deadline may be extended
            if s.round is r and s.phase == "open":
                await self.close_round(s, reason="time")
        except asyncio.CancelledError:
            pass

    async def close_round(self, s: Session, push: bool = True, reason: str = "teacher"):
        r = s.round
        if s.phase != "open" or r is None:
            return
        s.phase = "closed"
        r.close_reason = reason
        r.closed_at = now_ms()
        if s.timer and s.timer is not asyncio.current_task():
            s.timer.cancel()
        s.timer = None
        self.db.run("UPDATE rounds SET closed_at=?, participants=? WHERE id=?",
                    r.closed_at, json.dumps(sorted(r.participants)), r.id)
        if push:
            await self.push_all(s)

    def _all_answered(self, s: Session) -> bool:
        online = self.online(s)
        return bool(online) and all(d in s.round.answers for d in online)

    # ------------------------------------------------------------ teacher
    async def teacher_command(self, s: Session, m: dict):
        cmd = m.get("cmd")
        s.last_teacher_activity = now_ms()
        r = s.round
        if cmd == "start":
            q = make_live_question(m, self.i18n.translator(s.lang))
            try:
                seconds = int(m.get("duration") or 60)
            except (TypeError, ValueError):
                seconds = 60
            await self.open_round(s, q, max(10, min(seconds, 1800)) * 1000)
            if q.get("source"):
                # A set that is used in class "belongs" to today from now on.
                self.db.run("UPDATE question_sets SET lesson_date=? WHERE id=? AND teacher_id=?",
                            today_iso(), q["source"]["set_id"], s.teacher_id)
        elif cmd == "close":
            await self.close_round(s)
        elif cmd == "extend":
            if s.phase == "open" and r:
                extra = max(5, min(int(m.get("seconds") or 30), 600)) * 1000
                r.deadline += extra
                r.duration += extra
                if r.paused_left is not None:
                    r.paused_left += extra
                await self.push_all(s)
        elif cmd == "pause":
            # Freeze / resume the countdown of the running round. Answers
            # are still accepted while paused.
            if s.phase == "open" and r:
                want = m.get("paused")
                pause = (r.paused_left is None) if want is None else bool(want)
                if pause and r.paused_left is None:
                    r.paused_left = max(0, r.deadline - now_ms())
                    if s.timer:
                        s.timer.cancel()
                    s.timer = None
                elif not pause and r.paused_left is not None:
                    r.deadline = now_ms() + r.paused_left
                    r.paused_left = None
                    s.timer = asyncio.create_task(self._timer(s, r))
                await self.push_all(s)
        elif cmd == "reveal":
            if s.phase in ("closed", "revealed") and r:
                c = m.get("correct")
                if r.q["kind"] != "set" and isinstance(c, int) and not isinstance(c, bool) \
                        and 0 <= c < len(r.q["options"]):
                    r.q["correct"] = c  # quick round: teacher marks the right letter
                r.show_expl = bool(m.get("explanation", True))  # explanation shown by default
                s.phase = "revealed"
                s.board_cache = s.scores_cache = None
                if r.q.get("last"):
                    s.show_board = True  # end of the set: show the final leaderboard
                self.db.run("UPDATE rounds SET revealed_at=?, question=? WHERE id=?", now_ms(),
                            json.dumps(r.q, ensure_ascii=False), r.id)
                await self.push_all(s)
        elif cmd == "lobby":
            if s.phase == "open":
                await self.close_round(s, push=False)
            s.phase = "lobby"
            await self.push_all(s)
        elif cmd == "board":
            if s.phase == "open":  # not while a question runs
                raise LiveError(self.i18n.t("live.board_while_open", s.lang))
            show = m.get("show")
            s.show_board = (not s.show_board) if show is None else bool(show)
            await self.push_all(s)
        elif cmd == "lock":
            lock = m.get("lock")
            s.join_locked = (not s.join_locked) if lock is None else bool(lock)
            await self.push_teachers(s)
        elif cmd == "end":
            await self.end_session(s)
        elif cmd == "reroll":
            dev = m.get("device_id")
            if dev in s.enrolled:
                await self.reroll(dev)
        else:
            raise LiveError(self.i18n.t("live.unknown_cmd", s.lang))

    async def school_language_changed(self, school_id: int, lang: str):
        """The admin changed a school's language: running lessons follow at once."""
        for s in list(self.sessions.values()):
            if s.school_id == school_id and s.lang != lang:
                s.lang = lang
                await self.push_all(s)

    async def reroll(self, dev: str):
        nick, emoji = nicknames.unique_nickname(self.db)
        self.db.run("UPDATE devices SET nickname=?, emoji=? WHERE id=?", nick, emoji, dev)
        for s in self.sessions.values():
            if dev in s.enrolled:
                s.enrolled[dev] = {"nickname": nick, "emoji": emoji}
                s.board_cache = None
                # a visible leaderboard shows the nickname: update every iPad
                await (self.push_all(s) if s.show_board else self.push_teachers(s))
        await self._rename_in_recaps(dev, nick, emoji)
        await self.push_device(dev)

    async def _rename_in_recaps(self, dev: str, nick: str, emoji: str):
        """The waiting screens after a lesson show a snapshot of the leaderboard: change the
        name in it too and update the iPads that show it right now."""
        done: set[int] = set()
        to_push: set[str] = set()
        for d, rc in self.recaps.items():
            rows = rc["rows"]
            if not rows:
                continue
            for row in rows:
                if row["dev"] == dev:
                    if id(rows) not in done:  # the rows are shared by all devices of that lesson
                        done.add(id(rows))
                        row["nickname"], row["emoji"] = nick, emoji
                        rows.sort(key=lambda x: (-x["points"], x["nickname"].lower()))
                    to_push.add(d)
        for d in to_push:
            if d != dev and not self.session_for_device(d):
                await self.push_device(d)

    async def teacher_connected(self, s: Session, ws: WebSocket):
        s.teachers.add(ws)
        s.last_teacher_activity = now_ms()
        await self._send(ws, self.teacher_state(s))

    def teacher_disconnected(self, s: Session, ws: WebSocket):
        s.teachers.discard(ws)
        s.last_teacher_activity = now_ms()  # the idle time counts from leaving

    # ------------------------------------------------------------ students
    async def student_connected(self, dev: str, ws: WebSocket):
        self.students.setdefault(dev, set()).add(ws)
        self.db.run("UPDATE devices SET last_seen=? WHERE id=?", now_ms(), dev)
        s = self.session_for_device(dev)
        if s and s.phase == "open" and s.round:
            s.round.participants.add(dev)
        await self._send(ws, self.student_state(dev))
        if s:
            await self.push_teachers(s)

    async def student_disconnected(self, dev: str, ws: WebSocket):
        sockets = self.students.get(dev)
        if sockets:
            sockets.discard(ws)
            if not sockets:
                del self.students[dev]
        s = self.session_for_device(dev)
        if s:
            if s.phase == "open" and self._all_answered(s):
                await self.close_round(s, reason="all")
            else:
                await self.push_teachers(s)

    async def student_answer(self, dev: str, m: dict):
        s = self.session_for_device(dev)
        r = s.round if s else None
        if not s or s.phase != "open" or r is None or m.get("round_id") != r.id:
            await self.push_device(dev)  # outdated client: resync
            return
        i = m.get("option")
        perm = r.perm(dev)
        if not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(perm):
            return
        t = now_ms()
        r.answers[dev] = (perm[i], t)
        r.participants.add(dev)
        self.db.run(
            "INSERT INTO answers(round_id, device_id, option_idx, answered_at) VALUES(?,?,?,?) "
            "ON CONFLICT(round_id, device_id) DO UPDATE SET option_idx=excluded.option_idx, "
            "answered_at=excluded.answered_at", r.id, dev, perm[i], t)
        if self._all_answered(s):
            await self.close_round(s, reason="all")
        else:
            await self.push_device(dev)
            await self.push_teachers(s)

    # ------------------------------------------------------------ enrollment
    async def device_enrolled(self, dev: str, course_id: int):
        s = self.session_for_course(course_id)
        if s:
            s.excluded.discard(dev)  # joined by code again: no longer sitting this lesson out
        if s and dev not in s.enrolled:
            d = self.db.one("SELECT nickname, emoji FROM devices WHERE id=?", dev)
            s.enrolled[dev] = d
            s.board_cache = None
            # the new student appears on the visible leaderboard of everybody
            await (self.push_all(s) if s.show_board else self.push_teachers(s))
        await self.push_device(dev)

    async def _forget_device(self, s: Session, dev: str):
        """Take a student out of a running lesson (its data is already deleted in the DB)."""
        s.excluded.discard(dev)
        if dev in s.enrolled:
            del s.enrolled[dev]
            for r in s.rounds:  # answers are deleted in the DB as well
                r.answers.pop(dev, None)
                r.participants.discard(dev)
            s.board_cache = s.scores_cache = None
            if s.phase == "open" and self._all_answered(s):
                await self.close_round(s, reason="all")
            await (self.push_all(s) if s.show_board else self.push_teachers(s))

    async def device_removed(self, dev: str, course_id: int):
        s = self.session_for_course(course_id)
        if s:
            await self._forget_device(s, dev)
        await self.push_device(dev)

    async def device_deleted(self, dev: str):
        """The whole device was deleted (admin): out of every running lesson, and its iPads are
        told they are unknown, which sends them back to the start page."""
        for s in list(self.sessions.values()):
            await self._forget_device(s, dev)
        await self.device_kicked(dev)

    async def device_kicked(self, dev: str):
        """The device's secret changed or it was deleted: its connected iPads are told they are
        unknown, which sends them back to the start page."""
        for ws in list(self.students.pop(dev, ())):
            await self._send(ws, {"type": "error", "code": "auth"})
            try:
                await ws.close(4001)
            except Exception:
                pass  # already closed
