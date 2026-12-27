"""Read-only views of a running lesson: lookups, leaderboard and the state
snapshots that are pushed to students and teachers."""

from ..db import DB
from ..i18n import I18n
from ..util import now_ms
from .models import Round, Session


class Snapshots:
    """Mixin for `Live`; relies on `self.db`, `self.i18n`, `self.sessions` and `self.students`."""

    db: DB
    i18n: I18n
    sessions: dict[int, Session]
    students: dict[str, set]
    version: str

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

    @staticmethod
    def rank_map(points: dict[str, int], enrolled: dict[str, dict]) -> dict[str, int]:
        """Rank per device (ties share a rank), same ordering as the leaderboard."""
        order = sorted(enrolled, key=lambda d: (-points.get(d, 0), enrolled[d]["nickname"].lower()))
        ranks, rank, prev = {}, 0, None
        for i, d in enumerate(order):
            if points.get(d, 0) != prev:
                rank, prev = i + 1, points.get(d, 0)
            ranks[d] = rank
        return ranks

    # ------------------------------------------------------------ snapshots
    def device_language(self, dev: str) -> str:
        """Language of a device that is not in a lesson: the school of the
        course it joined last (default language if it has none)."""
        row = self.db.one(
            "SELECT s.language FROM enrollments e JOIN courses c ON c.id=e.course_id "
            "JOIN teachers t ON t.id=c.teacher_id JOIN schools s ON s.id=t.school_id "
            "WHERE e.device_id=? AND c.archived=0 ORDER BY e.joined_at DESC LIMIT 1", dev)
        return row["language"] if row else self.i18n.lang

    RECAP_SHOWN_MS = 20_000  # the iPad shows the lesson summary for 15 s; margin for latency

    def remember_recap(self, s: Session) -> None:
        """Called when a lesson ends: per device the points of this lesson plus
        the general leaderboard of the course for the waiting screen."""
        revealed = self.db.q(
            "SELECT id FROM rounds WHERE session_id=? AND revealed_at IS NOT NULL", s.id)
        lesson = {r["device_id"]: r["pts"] for r in self.db.q(
            "SELECT a.device_id, COUNT(*) AS pts FROM answers a "
            "JOIN rounds r ON r.id=a.round_id WHERE r.session_id=? AND r.revealed_at IS NOT NULL "
            "AND json_extract(r.question, '$.correct') = a.option_idx "
            "GROUP BY a.device_id", s.id)}
        s.scores_cache = None  # make sure the final standings are used
        s.board_cache = None
        # also when the teacher had hidden it during the lesson: after the lesson everybody sees it
        rows = self.board(s)
        # Did the student move up or down? Compare with the standings before this lesson
        # (not meaningful in a course's first lesson: nobody had points yet).
        after = {r["dev"]: r["rank"] for r in rows} if rows else {}
        before: dict[str, int] = {}
        if rows:
            total = self.session_scores(s)
            earlier = {d: total.get(d, 0) - lesson.get(d, 0) for d in s.enrolled}
            if any(v > 0 for v in earlier.values()):
                before = self.rank_map(earlier, s.enrolled)
        ended = now_ms()
        for dev in s.enrolled:
            self.recaps[dev] = {"session_id": s.id, "ended_at": ended, "rows": rows,
                                "points": lesson.get(dev, 0), "total": len(revealed),
                                "rank": after.get(dev), "rank_before": before.get(dev)}

    def student_state(self, dev: str) -> dict:
        st = self._student_state(dev)
        st["version"] = self.version  # lets an outdated page reload itself
        # Summary of the lesson that just ended. Also for a student who is back in ANOTHER running
        # lesson (he was moved over earlier): the iPad shows it first, then that lesson's view.
        recap = self.recaps.get(dev)
        if recap and now_ms() - recap["ended_at"] < self.RECAP_SHOWN_MS:
            cur = self.session_for_device(dev)
            if cur is None or cur.id != recap["session_id"]:
                st["recap"] = {"id": recap["session_id"], "points": recap["points"],
                               "total": recap["total"], "rank": recap["rank"],
                               "rank_before": recap["rank_before"]}
        return st

    def _student_state(self, dev: str) -> dict:
        me = self.db.one("SELECT nickname, emoji FROM devices WHERE id=?", dev) or {}
        s = self.session_for_device(dev)
        if s is None:
            st = self._idle_state(dev, me)
            recap = self.recaps.get(dev)
            if recap:
                if recap["rows"] is not None:
                    st["board"] = [{k: v for k, v in x.items() if k != "dev"} | {"me": x["dev"] == dev}
                                   for x in recap["rows"]]
            return st
        return self._lesson_state(dev, me, s)

    def _courses(self, dev: str) -> list[dict]:
        return self.db.q(
            "SELECT c.name, t.name AS teacher FROM enrollments e "
            "JOIN courses c ON c.id=e.course_id JOIN teachers t ON t.id=c.teacher_id "
            "WHERE e.device_id=? AND c.archived=0 ORDER BY c.name", dev)

    def _idle_state(self, dev: str, me: dict) -> dict:
        return {"type": "state", "phase": "idle", "me": me, "courses": self._courses(dev),
                "lang": self.device_language(dev)}

    def _lesson_state(self, dev: str, me: dict, s: Session) -> dict:
        st = {"type": "state", "phase": s.phase, "me": me, "lang": s.lang,
              "course": s.course_name, "teacher": s.teacher_name, "school": s.school_name,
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
              "show_board": s.show_board, "join_locked": s.join_locked,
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
