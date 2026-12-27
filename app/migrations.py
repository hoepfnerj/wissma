"""Database migrations.

`db.SCHEMA` always describes the newest schema and is only used for new databases.
An existing database is brought to the newest version by running the steps below,
one after the other, each in its own transaction. The version is kept in
`PRAGMA user_version`.

To change the schema:
  1. edit `SCHEMA` in db.py and raise `SCHEMA_VERSION`;
  2. add a `Migration(old_version, new_version, function)` to `MIGRATIONS`. The function
     gets the open connection (inside a transaction, foreign keys off) and must give an
     existing database exactly the schema `SCHEMA` would create. Write the SQL out in the
     function (do not reuse `SCHEMA`): a migration is a snapshot and must not change when
     the schema does later;
  3. add a test in tests/test_migrations.py (keep the old schema there as a fixture).
SQLite cannot change a column's constraints in place: add a column with ALTER TABLE, or
rebuild the table (create the new one, copy, drop the old one, rename) as `_v2_to_v4` does.

Before the first step the database file is copied to `<db>.v<version>.bak`.
"""

import logging
import os
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

log = logging.getLogger("wissma")


@dataclass(frozen=True)
class Migration:
    from_version: int
    to_version: int
    run: Callable[[sqlite3.Connection], None]


def default_course_end(today: date) -> str:
    """End date given to courses that existed before courses had one: the next 31 July
    that is at least 60 days away (so nothing is deleted right after the update). Teachers
    can change it in the course dialog."""
    end = date(today.year, 7, 31)
    if end < today + timedelta(days=60):
        end = date(today.year + 1, 7, 31)
    return end.isoformat()


def _v2_to_v4(conn: sqlite3.Connection) -> None:
    """v2 -> v4: courses get a required end date, schools an optional default for it, and
    the final leaderboards of ended courses are kept in `year_boards`."""
    conn.execute("ALTER TABLE schools ADD COLUMN year_end TEXT")
    # end_date is NOT NULL without a default: rebuild the table
    conn.execute("""CREATE TABLE courses_new(
        id INTEGER PRIMARY KEY,
        teacher_id INTEGER NOT NULL REFERENCES teachers(id),
        name TEXT NOT NULL,
        subject TEXT NOT NULL DEFAULT '',
        class_name TEXT NOT NULL DEFAULT '',
        end_date TEXT NOT NULL,
        join_code TEXT UNIQUE NOT NULL,
        archived INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL
    )""")
    conn.execute(
        "INSERT INTO courses_new(id, teacher_id, name, subject, class_name, end_date, join_code, "
        "archived, created_at) SELECT id, teacher_id, name, subject, class_name, ?, join_code, "
        "archived, created_at FROM courses", (default_course_end(date.today()),))
    conn.execute("DROP TABLE courses")
    conn.execute("ALTER TABLE courses_new RENAME TO courses")
    conn.execute("""CREATE TABLE year_boards(
        id INTEGER PRIMARY KEY,
        teacher_id INTEGER NOT NULL REFERENCES teachers(id),
        course_name TEXT NOT NULL,
        course_end TEXT NOT NULL,
        rows TEXT NOT NULL,
        created_at INTEGER NOT NULL
    )""")
    conn.execute("CREATE INDEX idx_year_boards_teacher ON year_boards(teacher_id)")


def _v4_to_v5(conn: sqlite3.Connection) -> None:
    """v4 -> v5: student devices can have a recovery code (only its hash is stored). Existing
    devices get one when their iPad asks for it."""
    conn.execute("ALTER TABLE devices ADD COLUMN recovery_hash TEXT")
    conn.execute("CREATE UNIQUE INDEX idx_devices_recovery ON devices(recovery_hash)")


MIGRATIONS = [
    Migration(2, 4, _v2_to_v4),  # version 3 was never released
    Migration(4, 5, _v4_to_v5),
]


def _backup(conn: sqlite3.Connection, path: str, version: int) -> str | None:
    """Copy of the database before it is changed (None for an in-memory database)."""
    if path == ":memory:":
        return None
    target = f"{path}.v{version}.bak"
    if os.path.exists(target):  # an earlier attempt already left one: keep it
        target = f"{path}.v{version}.{time.strftime('%Y%m%d-%H%M%S')}.bak"
    dest = sqlite3.connect(target)
    try:
        conn.backup(dest)  # consistent even with WAL and other connections
    finally:
        dest.close()
    return target


def migrate(conn: sqlite3.Connection, path: str, version: int, target: int,
            steps: list[Migration] | None = None) -> None:
    """Bring the database from `version` to `target`. All or nothing per step; on a
    failure the database is left at the last completed version and the backup stays."""
    steps = MIGRATIONS if steps is None else steps
    by_start = {m.from_version: m for m in steps}
    chain = []
    v = version
    while v < target:
        step = by_start.get(v)
        if not step or step.to_version <= v or step.to_version > target:
            raise RuntimeError(
                f"Database {path} has schema version {version}; there is no migration from version "
                f"{v} to {target}. Restore a backup or delete the database file (and its "
                f"-wal/-shm files) to start with an empty one.")
        chain.append(step)
        v = step.to_version
    backup = _backup(conn, path, version)
    log.warning("Migrating database %s from version %d to %d%s", path, version, target,
                f" (backup: {backup})" if backup else "")
    conn.execute("PRAGMA foreign_keys=OFF")  # needed to rebuild tables; checked again below
    try:
        for step in chain:
            conn.execute("BEGIN IMMEDIATE")
            try:
                step.run(conn)
                conn.execute(f"PRAGMA user_version={step.to_version}")
                broken = conn.execute("PRAGMA foreign_key_check").fetchall()
                if broken:
                    raise RuntimeError(f"foreign key violations after the migration: {[tuple(r) for r in broken[:5]]}")
                conn.execute("COMMIT")
            except BaseException as e:
                conn.execute("ROLLBACK")
                raise RuntimeError(
                    f"Migrating database {path} from version {step.from_version} to {step.to_version} "
                    f"failed: {e}. The database was not changed by this step"
                    + (f"; backup of the original: {backup}" if backup else "") + ".") from e
            log.warning("Database migrated to version %d", step.to_version)
    finally:
        conn.execute("PRAGMA foreign_keys=ON")

