"""Course end dates.

Every course has an `end_date`. On the day after it the course is deleted
(lessons, answers, memberships), so the students' points in it disappear. The
final leaderboard is saved in `year_boards` first and stays visible to the
teacher. A school may have a default end date (`schools.year_end`, e.g. 31 July)
that is only a suggestion when a teacher creates a course.
"""

import json
import logging
from datetime import date

from .db import DB
from .live import Live
from .util import now_ms

log = logging.getLogger("wissma")


def wipe_course(db: DB, course_id: int, delete_sets_of: int | None = None) -> None:
    """Delete a course's lessons (rounds, answers) and enrollments and mark it
    deleted. Its question sets stay "without a course", or are deleted too
    (those of teacher `delete_sets_of`). Call inside a transaction."""
    sessions = "SELECT id FROM sessions WHERE course_id=?"
    db.run(f"DELETE FROM answers WHERE round_id IN "
           f"(SELECT id FROM rounds WHERE session_id IN ({sessions}))", course_id)
    db.run(f"DELETE FROM rounds WHERE session_id IN ({sessions})", course_id)
    db.run("DELETE FROM sessions WHERE course_id=?", course_id)
    db.run("DELETE FROM enrollments WHERE course_id=?", course_id)
    if delete_sets_of is not None:
        db.run("DELETE FROM question_sets WHERE course_id=? AND teacher_id=?", course_id, delete_sets_of)
    db.run("UPDATE courses SET archived=1 WHERE id=?", course_id)


def next_occurrence(day: str | None, today: date) -> str | None:
    """The next date (today or later) with the day and month of `day`, e.g. the
    school's "31.07." as a suggestion for a new course. 29 February becomes 28."""
    if not day:
        return None
    d = date.fromisoformat(day)
    for year in (today.year, today.year + 1):
        try:
            cand = date(year, d.month, d.day)
        except ValueError:
            cand = date(year, d.month, 28)
        if cand >= today:
            return cand.isoformat()
    return None  # unreachable


def _final_board(db: DB, live: Live, course_id: int) -> list[dict]:
    """Ranked students of a course with their points (ties share a rank)."""
    enrolled = {r["id"]: r for r in db.q(
        "SELECT d.id, d.nickname, d.emoji FROM enrollments e JOIN devices d ON d.id=e.device_id "
        "WHERE e.course_id=?", course_id)}
    points = live.scores(course_id)
    ranks = live.rank_map(points, enrolled)
    rows = [{"rank": ranks[d], "nickname": v["nickname"], "emoji": v["emoji"], "points": points.get(d, 0)}
            for d, v in enrolled.items()]
    rows.sort(key=lambda x: (x["rank"], x["nickname"].lower()))
    return rows


async def end_course(db: DB, live: Live, course: dict) -> None:
    """Save the course's leaderboard, then delete the course."""
    for _ in range(3):  # a lesson might be started while the previous one is ending
        s = live.session_for_course(course["id"])
        if not s:
            break
        await live.end_session(s)
    with db.transaction():
        devices = [r["device_id"] for r in db.q(
            "SELECT device_id FROM enrollments WHERE course_id=?", course["id"])]
        rows = _final_board(db, live, course["id"])
        if rows:  # a course nobody joined has no leaderboard to keep
            db.run("INSERT INTO year_boards(teacher_id, course_name, course_end, rows, created_at) "
                   "VALUES(?,?,?,?,?)", course["teacher_id"], course["name"], course["end_date"],
                   json.dumps(rows, ensure_ascii=False), now_ms())
        wipe_course(db, course["id"])
    for dev in devices:  # the iPads stop showing the course and its last leaderboard
        live.recaps.pop(dev, None)
        await live.push_device(dev)
    log.info("Course %d ended on %s and deleted", course["id"], course["end_date"])


async def run_due_course_ends(db: DB, live: Live, today: date | None = None) -> int:
    """Delete every course whose end date lies before `today`; returns how many."""
    today = today or date.today()
    due = db.q("SELECT id, teacher_id, name, end_date FROM courses WHERE archived=0 AND end_date < ?",
               today.isoformat())
    for c in due:
        await end_course(db, live, c)
    return len(due)
