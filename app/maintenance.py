"""Startup and housekeeping: admin token, data retention."""

import json
import logging
import os
import pathlib
from collections.abc import Collection

from .db import DB
from .util import new_token, now_ms

log = logging.getLogger("wissma")

DAY_MS = 86_400_000


MIN_ADMIN_TOKEN_LENGTH = 16  # a self-chosen token must not be guessable


def load_admin_token(data_dir: pathlib.Path) -> str:
    env = os.environ.get("WISSMA_ADMIN_TOKEN")
    if env:
        if len(env) < MIN_ADMIN_TOKEN_LENGTH:
            raise SystemExit(f"WISSMA_ADMIN_TOKEN is too short ({len(env)} characters, need at least "
                             f"{MIN_ADMIN_TOKEN_LENGTH}). Leave it unset for a random token in "
                             "data/admin_token.txt.")
        return env
    path = data_dir / "admin_token.txt"
    if path.exists():
        return path.read_text("utf-8").strip()
    data_dir.mkdir(parents=True, exist_ok=True)
    token = new_token()
    path.write_text(token, "utf-8")
    return token


def check_metrics_token() -> None:
    """The /metrics endpoint is only enabled with a token; a short one is refused at startup."""
    token = os.environ.get("WISSMA_METRICS_TOKEN")
    if token and len(token) < MIN_ADMIN_TOKEN_LENGTH:
        raise SystemExit(f"WISSMA_METRICS_TOKEN is too short ({len(token)} characters, need at least "
                         f"{MIN_ADMIN_TOKEN_LENGTH}). Leave it unset to disable /metrics.")


# Past lessons (with their rounds and answers) are deleted after this many days.
RETENTION_DAYS = int(os.environ.get("WISSMA_RETENTION_DAYS", "365"))
# Student iPads that have not connected for this many days are deleted.
DEVICE_RETENTION_DAYS = int(os.environ.get("WISSMA_DEVICE_RETENTION_DAYS", "365"))


def purge_old_sessions(db: DB, days: int = RETENTION_DAYS) -> int:
    """Delete ended lessons that started more than `days` ago, including their
    rounds and answers (and therefore the points earned in them)."""
    cutoff = now_ms() - days * DAY_MS
    old = "SELECT id FROM sessions WHERE ended_at IS NOT NULL AND started_at < ?"
    n = len(db.q(old, cutoff))
    if n:
        with db.transaction():
            db.run(f"DELETE FROM answers WHERE round_id IN (SELECT id FROM rounds WHERE session_id IN ({old}))", cutoff)
            db.run(f"DELETE FROM rounds WHERE session_id IN ({old})", cutoff)
            db.run("DELETE FROM sessions WHERE ended_at IS NOT NULL AND started_at < ?", cutoff)
        log.info("%d lesson(s) older than %d days deleted", n, days)
    return n


def delete_devices(db: DB, ids: Collection[str]) -> list[str]:
    """Delete student devices completely: enrollments, answers (and so their points) and their
    entries in past rounds. Unknown ids are ignored; returns the ids that existed. A running
    lesson has to be told separately (`Live.device_deleted`)."""
    with db.transaction():
        existing = [d for d in dict.fromkeys(ids) if db.one("SELECT 1 FROM devices WHERE id=?", d)]
        for dev in existing:
            db.run("DELETE FROM answers WHERE device_id=?", dev)
            db.run("DELETE FROM enrollments WHERE device_id=?", dev)
            for r in db.q("SELECT id, participants FROM rounds WHERE participants LIKE ?",
                          f"%{dev}%"):
                parts = [d for d in json.loads(r["participants"]) if d != dev]
                db.run("UPDATE rounds SET participants=? WHERE id=?", json.dumps(parts), r["id"])
            db.run("DELETE FROM devices WHERE id=?", dev)
    return existing


def purge_inactive_devices(db: DB, days: int = DEVICE_RETENTION_DAYS,
                           keep: Collection[str] = ()) -> int:
    """Delete student devices that have not connected for more than `days`
    (never connected: counted from registration), with their enrollments,
    answers and their entries in past rounds. `keep`: devices of running
    lessons, which stay untouched. A deleted iPad that comes back simply
    registers again and gets a new nickname."""
    cutoff = now_ms() - days * DAY_MS
    ids = [r["id"] for r in db.q(
        "SELECT id FROM devices WHERE COALESCE(last_seen, created_at) < ?", cutoff)
        if r["id"] not in keep]
    if not ids:
        return 0
    delete_devices(db, ids)
    log.info("%d device(s) inactive for more than %d days deleted", len(ids), days)
    return len(ids)
