import os
import sqlite3
import threading
from contextlib import contextmanager

from .migrations import migrate

# Version of SCHEMA, stored in `PRAGMA user_version`. Bump it when the schema
# changes and add a migration for it in migrations.py (see there).
SCHEMA_VERSION = 5

SCHEMA = """
CREATE TABLE schools(
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    language TEXT NOT NULL,               -- UI language of the school's teachers and students
    year_end TEXT,                        -- optional default for new courses' end date: only its day and month count (e.g. 31 July)
    created_at INTEGER NOT NULL
);
-- Every teacher belongs to a school; courses, question sets, lessons and
-- results belong to the school through their teacher.
CREATE TABLE teachers(
    id INTEGER PRIMARY KEY,
    school_id INTEGER NOT NULL REFERENCES schools(id),
    name TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL
);
CREATE TABLE teacher_tokens(
    id INTEGER PRIMARY KEY,
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    token_hash TEXT UNIQUE NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    last_used INTEGER
);
CREATE TABLE setup_codes(
    code TEXT PRIMARY KEY,
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    expires_at INTEGER NOT NULL
);
CREATE TABLE courses(
    id INTEGER PRIMARY KEY,
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    name TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',     -- e.g. "Englisch"
    class_name TEXT NOT NULL DEFAULT '',  -- e.g. "7c"
    end_date TEXT NOT NULL,               -- YYYY-MM-DD: the day after it the course is deleted
    join_code TEXT UNIQUE NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE TABLE devices(
    id TEXT PRIMARY KEY,
    secret_hash TEXT NOT NULL,
    nickname TEXT UNIQUE NOT NULL,
    emoji TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    last_seen INTEGER,
    recovery_hash TEXT                    -- hash of the recovery code (see recovery.py)
);
CREATE TABLE enrollments(
    course_id INTEGER NOT NULL REFERENCES courses(id),
    device_id TEXT NOT NULL REFERENCES devices(id),
    joined_at INTEGER NOT NULL,
    PRIMARY KEY(course_id, device_id)
);
CREATE TABLE question_sets(
    id INTEGER PRIMARY KEY,
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    course_id INTEGER REFERENCES courses(id),
    title TEXT NOT NULL,
    questions TEXT NOT NULL DEFAULT '[]',
    lesson_date TEXT,                     -- YYYY-MM-DD
    updated_at INTEGER NOT NULL
);
CREATE TABLE sessions(
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES courses(id),
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    started_at INTEGER NOT NULL,
    ended_at INTEGER
);
CREATE TABLE rounds(
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    idx INTEGER NOT NULL,
    question TEXT NOT NULL,
    opened_at INTEGER NOT NULL,
    closed_at INTEGER,
    revealed_at INTEGER,
    participants TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE answers(
    round_id INTEGER NOT NULL REFERENCES rounds(id),
    device_id TEXT NOT NULL,
    option_idx INTEGER NOT NULL,
    answered_at INTEGER NOT NULL,
    PRIMARY KEY(round_id, device_id)
);
-- Final leaderboard of a course that has ended. Stands on its own
-- (nicknames, no device ids) because the course and its lessons are deleted.
CREATE TABLE year_boards(
    id INTEGER PRIMARY KEY,
    teacher_id INTEGER NOT NULL REFERENCES teachers(id),
    course_name TEXT NOT NULL,
    course_end TEXT NOT NULL,             -- YYYY-MM-DD: end date of the course
    rows TEXT NOT NULL,                   -- JSON: [{rank, nickname, emoji, points}]
    created_at INTEGER NOT NULL
);
CREATE INDEX idx_year_boards_teacher ON year_boards(teacher_id);
CREATE UNIQUE INDEX idx_devices_recovery ON devices(recovery_hash);
CREATE INDEX idx_teachers_school ON teachers(school_id);
CREATE INDEX idx_enroll_device ON enrollments(device_id);
CREATE INDEX idx_sets_course ON question_sets(course_id);
CREATE INDEX idx_rounds_session ON rounds(session_id);
CREATE INDEX idx_answers_device ON answers(device_id);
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
        self.path = path
        self.lock = threading.RLock()
        self._init_schema(path)

    def _init_schema(self, path: str):
        """Create the tables in a new database, migrate an older one (migrations.py),
        refuse everything else instead of running on a schema that doesn't fit."""
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            return
        has_tables = self.one("SELECT 1 FROM sqlite_master WHERE type='table'")
        if version == 0 and not has_tables:
            with self.lock:  # one script, all or nothing
                self.conn.executescript(
                    f"BEGIN;\n{SCHEMA}\nPRAGMA user_version={SCHEMA_VERSION};\nCOMMIT;")
        elif version == 0:
            raise RuntimeError(
                f"Database {path} has tables but no schema version (it was not made by wissma, or "
                f"by a very old version). Delete the database file (and its -wal/-shm files) to "
                f"start with an empty one.")
        elif version > SCHEMA_VERSION:
            raise RuntimeError(
                f"Database {path} has schema version {version}, newer than the {SCHEMA_VERSION} this "
                f"version of wissma knows. Update wissma (do not run an older version on this database).")
        else:
            with self.lock:
                migrate(self.conn, path, version, SCHEMA_VERSION)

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
