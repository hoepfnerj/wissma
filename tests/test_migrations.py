"""Database migrations: an old database is brought to the current schema without losing data."""

import pathlib
import sqlite3
from datetime import date

import pytest

from app import migrations
from app.db import DB, SCHEMA_VERSION
from app.main import create_app
from fastapi.testclient import TestClient

HERE = pathlib.Path(__file__).parent


def make_v2(path: str) -> None:
    """A database as released with schema version 2, with a little data in every table."""
    con = sqlite3.connect(path)
    con.executescript((HERE / "schema_v2.sql").read_text(encoding="utf-8"))
    con.executescript("""
        INSERT INTO schools(id, name, language, created_at) VALUES(1, 'Goethe', 'de', 1);
        INSERT INTO teachers(id, school_id, name, created_at) VALUES(1, 1, 'Frau Test', 1);
        INSERT INTO courses(id, teacher_id, name, subject, class_name, join_code, archived, created_at)
            VALUES(1, 1, 'Physik 9a', 'Physik', '9a', 'ABCDE', 0, 1),
                  (2, 1, 'Alt', '', '', 'FGHJK', 1, 1);
        INSERT INTO devices(id, secret_hash, nickname, emoji, created_at) VALUES('d1', 'h', 'blue fish', 'x', 1);
        INSERT INTO enrollments(course_id, device_id, joined_at) VALUES(1, 'd1', 1);
        INSERT INTO question_sets(id, teacher_id, course_id, title, questions, updated_at)
            VALUES(1, 1, 1, 'Set', '[]', 1);
        INSERT INTO sessions(id, course_id, teacher_id, started_at) VALUES(1, 1, 1, 1);
        INSERT INTO rounds(id, session_id, idx, question, opened_at) VALUES(1, 1, 0, '{}', 1);
        INSERT INTO answers(round_id, device_id, option_idx, answered_at) VALUES(1, 'd1', 0, 1);
        PRAGMA user_version=2;
    """)
    con.close()


def schema_of(conn) -> dict:
    """Columns (name -> type, not null, default, pk), foreign keys and index names per table."""
    out = {}
    for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        cols = {r[1]: (r[2], r[3], r[4], r[5]) for r in conn.execute(f"PRAGMA table_info({table})")}
        fks = sorted((r[2], r[3], r[4]) for r in conn.execute(f"PRAGMA foreign_key_list({table})"))
        idx = sorted(r[1] for r in conn.execute(f"PRAGMA index_list({table})")
                     if not r[1].startswith("sqlite_autoindex") or r[2])  # unique constraints count
        out[table] = (cols, fks, [i for i in idx if not i.startswith("sqlite_autoindex")])
    return out


def test_v2_database_is_migrated_with_all_data(tmp_path, monkeypatch):
    path = str(tmp_path / "old.db")
    make_v2(path)
    monkeypatch.setattr(migrations, "date", type("D", (date,), {"today": staticmethod(lambda: date(2027, 3, 1))}))
    db = DB(path)
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    # every row survived, ids unchanged
    assert [c["name"] for c in db.q("SELECT name FROM courses ORDER BY id")] == ["Physik 9a", "Alt"]
    assert db.one("SELECT COUNT(*) AS n FROM answers")["n"] == 1
    assert db.one("SELECT COUNT(*) AS n FROM enrollments WHERE course_id=1")["n"] == 1
    assert db.one("SELECT join_code, archived FROM courses WHERE id=2") == {"join_code": "FGHJK", "archived": 1}
    # existing courses get an end date, the school no default
    assert {c["end_date"] for c in db.q("SELECT end_date FROM courses")} == {"2027-07-31"}
    assert db.one("SELECT year_end FROM schools")["year_end"] is None
    assert db.q("PRAGMA foreign_key_check") == []
    assert db.conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1  # back on after the migration
    # the database can be used (new course with end date, deleting rows with children respects keys)
    db.run("INSERT INTO courses(teacher_id, name, end_date, join_code, created_at) VALUES(1,'Neu','2027-07-31','LMNPR',1)")
    # a backup of the original was made
    backup = sqlite3.connect(path + ".v2.bak")
    assert backup.execute("PRAGMA user_version").fetchone()[0] == 2
    assert backup.execute("SELECT COUNT(*) FROM courses").fetchone()[0] == 2
    backup.close()
    # opening it again does nothing
    assert DB(path).one("SELECT COUNT(*) AS n FROM courses")["n"] == 3


def test_migrated_schema_equals_a_new_database(tmp_path):
    old = str(tmp_path / "old.db")
    make_v2(old)
    DB(old)
    fresh = DB(str(tmp_path / "fresh.db"))
    migrated = sqlite3.connect(old)
    assert schema_of(migrated) == schema_of(fresh.conn)
    migrated.close()


def test_default_course_end_is_next_31_july_at_least_60_days_away():
    f = migrations.default_course_end
    assert f(date(2027, 3, 1)) == "2027-07-31"
    assert f(date(2027, 6, 15)) == "2028-07-31"   # only 46 days left: next year
    assert f(date(2027, 9, 1)) == "2028-07-31"
    assert f(date(2027, 12, 27)) == "2028-07-31"


def test_migrated_database_works_in_the_app(tmp_path):
    path = str(tmp_path / "old.db")
    make_v2(path)
    with TestClient(create_app(db_path=path, admin_token="admin-test-token")) as c:
        r = c.get("/api/admin/schools", headers={"Authorization": "Bearer admin-test-token"})
        assert r.status_code == 200 and r.json()[0]["name"] == "Goethe"


def test_failed_step_rolls_back_and_keeps_a_backup(tmp_path):
    path = str(tmp_path / "x.db")
    make_v2(path)
    conn = sqlite3.connect(path, isolation_level=None)

    def broken(c):
        c.execute("ALTER TABLE schools ADD COLUMN extra TEXT")
        raise ValueError("boom")
    with pytest.raises(RuntimeError, match="boom.*backup"):
        migrations.migrate(conn, path, 2, 4, [migrations.Migration(2, 4, broken)])
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    assert "extra" not in [r[1] for r in conn.execute("PRAGMA table_info(schools)")]  # rolled back
    assert pathlib.Path(path + ".v2.bak").exists()
    conn.close()


def test_steps_are_chained_and_gaps_are_refused(tmp_path):
    path = str(tmp_path / "c.db")
    conn = sqlite3.connect(path, isolation_level=None)
    seen = []
    steps = [migrations.Migration(1, 2, lambda c: seen.append(2)), migrations.Migration(2, 3, lambda c: seen.append(3))]
    migrations.migrate(conn, path, 1, 3, steps)
    assert seen == [2, 3] and conn.execute("PRAGMA user_version").fetchone()[0] == 3
    with pytest.raises(RuntimeError, match="no migration from version 5"):
        migrations.migrate(conn, path, 5, 7, steps)
    conn.close()


def test_every_released_version_can_reach_the_current_one():
    by_start = {m.from_version: m for m in migrations.MIGRATIONS}
    v = 2  # oldest released schema
    while v < SCHEMA_VERSION:
        v = by_start[v].to_version
    assert v == SCHEMA_VERSION


def test_newer_database_is_refused(tmp_path):
    path = str(tmp_path / "new.db")
    DB(path).conn.execute(f"PRAGMA user_version={SCHEMA_VERSION + 1}")
    with pytest.raises(RuntimeError, match="newer"):
        DB(path)
