import os
import sqlite3
import threading
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS teachers(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS teacher_tokens(
    id INTEGER PRIMARY KEY,
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    token_hash TEXT UNIQUE NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    last_used INTEGER
);
CREATE TABLE IF NOT EXISTS setup_codes(
    code TEXT PRIMARY KEY,
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS courses(
    id INTEGER PRIMARY KEY,
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    name TEXT NOT NULL,
    join_code TEXT UNIQUE NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS devices(
    id TEXT PRIMARY KEY,
    secret_hash TEXT NOT NULL,
    nickname TEXT UNIQUE NOT NULL,
    emoji TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    last_seen INTEGER
);
CREATE TABLE IF NOT EXISTS enrollments(
    course_id INTEGER NOT NULL REFERENCES courses(id),
    device_id TEXT NOT NULL REFERENCES devices(id),
    joined_at INTEGER NOT NULL,
    PRIMARY KEY(course_id, device_id)
);
CREATE TABLE IF NOT EXISTS question_sets(
    id INTEGER PRIMARY KEY,
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    title TEXT NOT NULL,
    questions TEXT NOT NULL DEFAULT '[]',
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions(
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES courses(id),
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    started_at INTEGER NOT NULL,
    ended_at INTEGER
);
CREATE TABLE IF NOT EXISTS rounds(
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    idx INTEGER NOT NULL,
    question TEXT NOT NULL,
    opened_at INTEGER NOT NULL,
    closed_at INTEGER,
    revealed_at INTEGER,
    participants TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS answers(
    round_id INTEGER NOT NULL REFERENCES rounds(id),
    device_id TEXT NOT NULL,
    option_idx INTEGER NOT NULL,
    answered_at INTEGER NOT NULL,
    PRIMARY KEY(round_id, device_id)
);
CREATE TABLE IF NOT EXISTS settings(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_enroll_device ON enrollments(device_id);
CREATE INDEX IF NOT EXISTS idx_rounds_session ON rounds(session_id);
"""


class DB:
    """Thin wrapper around a single SQLite connection.

    Endpoints and dependencies are `async def`, so access normally happens on
    the event loop thread only. The lock is a safety net in case a sync
    function (run in FastAPI's thread pool) ever touches the database.
    """

    def __init__(self, path: str):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self.lock = threading.RLock()
        self._migrate()

    def _migrate(self):
        """Add columns introduced after the first version (idempotent)."""
        cols = {r["name"] for r in self.q("PRAGMA table_info(question_sets)")}
        if "course_id" not in cols:
            self.run("ALTER TABLE question_sets ADD COLUMN course_id INTEGER REFERENCES courses(id)")
        if "lesson_date" not in cols:
            self.run("ALTER TABLE question_sets ADD COLUMN lesson_date TEXT")  # YYYY-MM-DD
        self.run("CREATE INDEX IF NOT EXISTS idx_sets_course ON question_sets(course_id)")
        ccols = {r["name"] for r in self.q("PRAGMA table_info(courses)")}
        if "subject" not in ccols:  # e.g. "Englisch"
            self.run("ALTER TABLE courses ADD COLUMN subject TEXT NOT NULL DEFAULT ''")
        if "class_name" not in ccols:  # e.g. "7c"
            self.run("ALTER TABLE courses ADD COLUMN class_name TEXT NOT NULL DEFAULT ''")

    def q(self, sql: str, *args) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql: str, *args) -> dict | None:
        with self.lock:
            row = self.conn.execute(sql, args).fetchone()
        return dict(row) if row else None

    def run(self, sql: str, *args) -> int:
        with self.lock:
            return self.conn.execute(sql, args).lastrowid

    @contextmanager
    def transaction(self):
        """All statements inside succeed together or are rolled back together."""
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            self.conn.execute("COMMIT")
