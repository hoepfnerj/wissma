"""Plain state objects of a running lesson."""

import asyncio
import random

from fastapi import WebSocket

from ..util import now_ms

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
        self.school_id = teacher["school_id"]
        self.school_name = teacher.get("school", "")
        self.lang = teacher["lang"]  # language of the school; students see the lesson in it
        self.started_at = now_ms()
        self.last_teacher_activity = self.started_at  # commands, opening/leaving the live page
        self.phase = "lobby"  # lobby | open | closed | revealed
        self.round: Round | None = None
        self.rounds: list[Round] = []
        self.enrolled: dict[str, dict] = enrolled  # device -> {nickname, emoji}
        self.teachers: set[WebSocket] = set()
        self.timer: asyncio.Task | None = None
        self.board_cache: list[dict] | None = None  # final leaderboard
        self.scores_cache: dict[str, int] | None = None  # points per device
        self.excluded: set[str] = set()  # devices parked in another running lesson, back when it ends
        self.join_locked = False  # teacher closed the course for new students during this lesson
        self.show_board = True  # shown by default; the teacher can hide it on the iPads
