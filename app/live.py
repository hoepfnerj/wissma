"""In-memory state of running lessons ("sessions") and their realtime sockets.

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
import random

from fastapi import WebSocket

from . import nicknames
from .i18n import I18n
from .util import now_ms, today_iso

LETTERS = "ABCDEF"


class LiveError(Exception):
    pass


class Round:
    def __init__(self, rid: int, idx: int, question: dict, duration_ms: int):
        self.id = rid
        self.idx = idx
        self.q = question
        self.duration = duration_ms
        self.opened_at = now_ms()
        self.deadline = self.opened_at + duration_ms
        self.closed_at: int | None = None
        self.close_reason: str | None = None  # "time" | "all" | "teacher"
        self.show_expl = False
        self.paused_left: int | None = None  # ms left while the timer is paused
        self.answers: dict[str, tuple[int, int]] = {}  # device -> (original option idx, ms)
        self.perms: dict[str, list[int]] = {}  # device -> displayed order of options
        self.participants: set[str] = set()

    def perm(self, dev: str) -> list[int]:
        """Option order shown to a device. Prepared questions are shuffled per
        device so neighbours can't simply copy "B"; quick rounds (A-D, true/
        false) keep the order because the letters refer to the board."""
        p = self.perms.get(dev)
        if p is None:
            p = list(range(len(self.q["options"])))
            if self.q["kind"] == "set":
                random.shuffle(p)
            self.perms[dev] = p
        return p

    def counts(self) -> list[int]:
        c = [0] * len(self.q["options"])
        for opt, _ in self.answers.values():
            c[opt] += 1
        return c

    def summary(self) -> dict:
        correct = self.q.get("correct")
        return {
            "id": self.id,
            "idx": self.idx,
            "kind": self.q["kind"],
            "text": self.q["text"],
            "source": self.q.get("source"),
            "answered": len(self.answers),
            "participants": len(self.participants),
            "correct_count": None if correct is None
            else sum(1 for o, _ in self.answers.values() if o == correct),
        }


class Session:
    def __init__(self, sid: int, course: dict, teacher: dict, enrolled: dict):
        self.id = sid
        self.course_id = course["id"]
        self.course_name = course["name"]
        self.join_code = course.get("join_code", "")
        self.teacher_id = teacher["id"]
        self.teacher_name = teacher["name"]
        self.started_at = now_ms()
        self.phase = "lobby"  # lobby | open | closed | revealed
        self.round: Round | None = None
        self.rounds: list[Round] = []
        self.enrolled: dict[str, dict] = enrolled  # device -> {nickname, emoji}
        self.teachers: set[WebSocket] = set()
        self.timer: asyncio.Task | None = None
        self.board_cache: list[dict] | None = None  # final leaderboard
        self.scores_cache: dict[str, int] | None = None  # points per device
        self.show_board = True  # shown by default; the teacher can hide it on the iPads


def make_live_question(m: dict, i18n: I18n) -> dict:
    t = i18n.t
    quick = m.get("quick")
    if quick == "abcd":
        return {"kind": "abcd", "text": str(m.get("text") or "")[:2000],
                "options": ["A", "B", "C", "D"], "correct": None, "explanation": ""}
    if quick == "tf":
        return {"kind": "tf", "text": str(m.get("text") or "")[:2000],
                "options": [t("tf.true"), t("tf.false")], "correct": None, "explanation": ""}

    q = m.get("question")
    if not isinstance(q, dict):
        raise LiveError(t("live.no_question"))
    text = str(q.get("text") or "").strip()[:2000]
    raw = q.get("options") or []
    correct_raw = q.get("correct")
    options, correct = [], None
    for i, o in enumerate(raw if isinstance(raw, list) else []):
        o = str(o or "").strip()[:500]
        if not o:
            continue
        if i == correct_raw:
            correct = len(options)
        options.append(o)
    if not text:
        raise LiveError(t("live.no_text"))
    if not 2 <= len(options) <= 6:
        raise LiveError(t("live.option_count"))
    if correct is None:
        raise LiveError(t("live.no_correct"))
    out = {"kind": "set", "text": text, "options": options, "correct": correct,
           "explanation": str(q.get("explanation") or "").strip()[:3000],
           # last question of the set: its reveal shows the final leaderboard
           "last": bool(m.get("last"))}
    src = m.get("source")
    if isinstance(src, dict):
        try:
            out["source"] = {"set_id": int(src["set_id"]), "index": int(src["index"])}
        except (KeyError, TypeError, ValueError):
            pass
    return out


class Live:
    def __init__(self, db, i18n: I18n):
        self.db = db
        self.i18n = i18n
        self.sessions: dict[int, Session] = {}
        self.students: dict[str, set[WebSocket]] = {}

    # ------------------------------------------------------------ lookups
    def session_for_course(self, course_id: int) -> Session | None:
        return next((s for s in self.sessions.values() if s.course_id == course_id), None)

    def session_for_device(self, dev: str) -> Session | None:
        """A device sees the most recently started running session of any of
        its courses (two simultaneous lessons for one student are unusual)."""
        best = None
        for s in self.sessions.values():
            if dev in s.enrolled and (best is None or s.started_at > best.started_at):
                best = s
        return best

    def online(self, s: Session) -> list[str]:
        return [d for d in s.enrolled
                if self.students.get(d) and self.session_for_device(d) is s]

    # ------------------------------------------------------------ leaderboard
    def scores(self, course_id: int) -> dict[str, int]:
        """Points per device in a course: one point per correct answer in a
        revealed round (rounds the teacher never revealed don't count)."""
        return {r["device_id"]: r["pts"] for r in self.db.q(
            "SELECT a.device_id, COUNT(*) AS pts FROM answers a "
            "JOIN rounds r ON r.id=a.round_id JOIN sessions se ON se.id=r.session_id "
            "WHERE se.course_id=? AND r.revealed_at IS NOT NULL "
            "AND json_extract(r.question, '$.correct') = a.option_idx "
            "GROUP BY a.device_id", course_id)}

    def session_scores(self, s: Session) -> dict[str, int]:
        """Cached per session; only a reveal changes the points."""
        if s.scores_cache is None:
            s.scores_cache = self.scores(s.course_id)
        return s.scores_cache

    def board(self, s: Session) -> list[dict]:
        """Final leaderboard of the course, computed once and shared by all
        devices. Ties share a rank; ranks 1-3 with points get a crown."""
        if s.board_cache is not None:
            return s.board_cache
        pts = self.session_scores(s)
        rows = [{"dev": d, "nickname": v["nickname"], "emoji": v["emoji"], "points": pts.get(d, 0)}
                for d, v in s.enrolled.items()]
        rows.sort(key=lambda x: (-x["points"], x["nickname"].lower()))
        rank, prev = 0, None
        for i, x in enumerate(rows):
            if x["points"] != prev:
                rank, prev = i + 1, x["points"]
            x["rank"] = rank
            x["crown"] = rank if rank <= 3 and x["points"] > 0 else 0
        s.board_cache = rows
        return rows

    # ------------------------------------------------------------ snapshots
    def student_state(self, dev: str) -> dict:
        me = self.db.one("SELECT nickname, emoji FROM devices WHERE id=?", dev) or {}
        s = self.session_for_device(dev)
        if s is None:
            courses = self.db.q(
                "SELECT c.name, t.name AS teacher FROM enrollments e "
                "JOIN courses c ON c.id=e.course_id JOIN teachers t ON t.id=c.teacher_id "
                "WHERE e.device_id=? AND c.archived=0 ORDER BY c.name", dev)
            return {"type": "state", "phase": "idle", "me": me, "courses": courses}

        st = {"type": "state", "phase": s.phase, "me": me,
              "course": s.course_name, "teacher": s.teacher_name,
              "score": self.session_scores(s).get(dev, 0)}
        if s.show_board:
            # device ids stay on the server; the own row is flagged instead
            st["board"] = [{k: v for k, v in x.items() if k != "dev"} | {"me": x["dev"] == dev}
                           for x in self.board(s)]
        r = s.round
        if s.phase == "lobby" or r is None:
            st["phase"] = "lobby"
            st["has_rounds"] = bool(s.rounds)
            return st
        perm = r.perm(dev)
        q = r.q
        mine = r.answers.get(dev)
        rd = {"id": r.id, "idx": r.idx, "kind": q["kind"], "text": q["text"],
              "options": [q["options"][i] for i in perm],
              "my_answer": perm.index(mine[0]) if mine else None,
              "close_reason": r.close_reason}
        if s.phase == "open":
            st["remaining_ms"] = self.remaining(r)
            st["duration_ms"] = r.duration
            st["paused"] = r.paused_left is not None
        if s.phase == "revealed":
            rd["correct"] = perm.index(q["correct"]) if q["correct"] is not None else None
            if r.show_expl and q.get("explanation"):
                rd["explanation"] = q["explanation"]
        st["round"] = rd
        return st

    def teacher_state(self, s: Session) -> dict:
        online = set(self.online(s))
        r = s.round
        in_round = r is not None and s.phase != "lobby"
        devices = sorted(
            ({"id": d, "nickname": v["nickname"], "emoji": v["emoji"],
              "online": d in online, "answered": in_round and d in r.answers}
             for d, v in s.enrolled.items()),
            key=lambda x: x["nickname"])
        st = {"type": "state", "session_id": s.id, "course": s.course_name, "course_id": s.course_id, "join_code": s.join_code,
              "show_board": s.show_board,
              "phase": s.phase, "devices": devices, "online": len(online),
              "enrolled": len(s.enrolled),
              "history": [x.summary() for x in s.rounds]}
        if in_round:
            q = r.q
            expected = online | set(r.answers)
            rd = {"id": r.id, "idx": r.idx, "kind": q["kind"], "text": q["text"],
                  "options": q["options"], "correct": q["correct"],
                  "explanation": q.get("explanation", ""), "source": q.get("source"),
                  "answered": len(r.answers), "expected": len(expected),
                  "show_explanation": r.show_expl, "close_reason": r.close_reason}
            if s.phase == "open":
                st["remaining_ms"] = self.remaining(r)
                st["duration_ms"] = r.duration
                st["paused"] = r.paused_left is not None
            else:
                # Distribution is only sent after the round, so a projected
                # teacher screen doesn't influence the students.
                rd["counts"] = r.counts()
                rd["participants"] = len(r.participants)
                rd["no_answer"] = sorted(
                    s.enrolled[d]["nickname"] for d in r.participants - set(r.answers)
                    if d in s.enrolled)
            st["round"] = rd
        return st

    @staticmethod
    def remaining(r: Round) -> int:
        if r.paused_left is not None:
            return r.paused_left
        return max(0, r.deadline - now_ms())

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
    async def start_session(self, course: dict, teacher: dict) -> Session:
        existing = self.session_for_course(course["id"])
        if existing:
            return existing
        sid = self.db.run(
            "INSERT INTO sessions(course_id, teacher_id, started_at) VALUES(?,?,?)",
            course["id"], teacher["id"], now_ms())
        enrolled = {
            r["id"]: {"nickname": r["nickname"], "emoji": r["emoji"]}
            for r in self.db.q(
                "SELECT d.id, d.nickname, d.emoji FROM enrollments e "
                "JOIN devices d ON d.id=e.device_id WHERE e.course_id=?", course["id"])}
        s = Session(sid, course, teacher, enrolled)
        self.sessions[sid] = s
        await self.push_all(s)
        return s

    async def end_session(self, s: Session):
        if s.phase == "open":
            await self.close_round(s, push=False)
        if s.timer:
            s.timer.cancel()
        self.db.run("UPDATE sessions SET ended_at=? WHERE id=?", now_ms(), s.id)
        self.sessions.pop(s.id, None)
        for ws in list(s.teachers):
            await self._send(ws, {"type": "ended", "session_id": s.id})
        for dev in list(s.enrolled):
            await self.push_device(dev)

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
        r = s.round
        if cmd == "start":
            q = make_live_question(m, self.i18n)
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
            show = m.get("show")
            s.show_board = (not s.show_board) if show is None else bool(show)
            await self.push_all(s)
        elif cmd == "end":
            await self.end_session(s)
        elif cmd == "reroll":
            dev = m.get("device_id")
            if dev in s.enrolled:
                await self.reroll(dev)
        else:
            raise LiveError(self.i18n.t("live.unknown_cmd"))

    async def reroll(self, dev: str):
        nick, emoji = nicknames.unique_nickname(self.db)
        self.db.run("UPDATE devices SET nickname=?, emoji=? WHERE id=?", nick, emoji, dev)
        for s in self.sessions.values():
            if dev in s.enrolled:
                s.enrolled[dev] = {"nickname": nick, "emoji": emoji}
                s.board_cache = None
                # a visible leaderboard shows the nickname: update every iPad
                await (self.push_all(s) if s.show_board else self.push_teachers(s))
        await self.push_device(dev)

    async def teacher_connected(self, s: Session, ws: WebSocket):
        s.teachers.add(ws)
        await self._send(ws, self.teacher_state(s))

    def teacher_disconnected(self, s: Session, ws: WebSocket):
        s.teachers.discard(ws)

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
        if s and dev not in s.enrolled:
            d = self.db.one("SELECT nickname, emoji FROM devices WHERE id=?", dev)
            s.enrolled[dev] = d
            s.board_cache = None
            # the new student appears on the visible leaderboard of everybody
            await (self.push_all(s) if s.show_board else self.push_teachers(s))
        await self.push_device(dev)

    async def device_removed(self, dev: str, course_id: int):
        s = self.session_for_course(course_id)
        if s and dev in s.enrolled:
            del s.enrolled[dev]
            for r in s.rounds:  # answers are deleted in the DB as well
                r.answers.pop(dev, None)
                r.participants.discard(dev)
            s.board_cache = s.scores_cache = None
            if s.phase == "open" and self._all_answered(s):
                await self.close_round(s, reason="all")
            await (self.push_all(s) if s.show_board else self.push_teachers(s))
        await self.push_device(dev)
