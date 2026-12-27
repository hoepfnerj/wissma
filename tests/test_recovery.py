"""Recovery codes: get a student's identity back on another iPad."""

import re
import sqlite3

from test_flow import END, admin, client, make_device, make_teacher, recv_until  # noqa: F401

CODE = re.compile(r"^[A-Z0-9]{4}-[A-Z0-9]{4}$")


def new_student(client, th):  # noqa: F811
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    join = client.post("/api/device/join", json={"code": course["join_code"]}).json()
    return course, join["device"]


def test_registration_returns_a_code_and_stores_only_its_hash(client):  # noqa: F811
    th = make_teacher(client)
    _, dev = new_student(client, th)
    assert CODE.match(dev["recovery_code"])
    row = client.app.state.db.one("SELECT recovery_hash FROM devices WHERE id=?", dev["id"])
    assert row["recovery_hash"] and dev["recovery_code"].replace("-", "") not in row["recovery_hash"]


def test_restore_gives_the_identity_a_new_secret_and_logs_out_the_old_ipad(client):  # noqa: F811
    th = make_teacher(client)
    course, dev = new_student(client, th)
    with client.websocket_connect("/ws/student") as old:
        old.send_json({"auth": {"id": dev["id"], "secret": dev["secret"]}})
        recv_until(old, lambda m: m.get("type") == "state")
        # typed in lower case, without the dash
        r = client.post("/api/device/restore", json={"code": dev["recovery_code"].replace("-", "").lower()})
        assert r.status_code == 200, r.text
        new = r.json()
        assert new["id"] == dev["id"] and new["nickname"] == dev["nickname"] and new["emoji"] == dev["emoji"]
        assert new["secret"] != dev["secret"]
        # the old iPad is told it is unknown
        assert recv_until(old, lambda m: m.get("type") == "error")["code"] == "auth"
    # old secret is dead, new one works, enrollment is still there
    assert client.post("/api/device/join", json={"id": dev["id"], "secret": dev["secret"],
                                                  "code": course["join_code"]}).status_code == 401
    with client.websocket_connect("/ws/student") as fresh:
        fresh.send_json({"auth": {"id": new["id"], "secret": new["secret"]}})
        st = recv_until(fresh, lambda m: m.get("type") == "state")
        assert st["me"]["nickname"] == dev["nickname"] and st["courses"][0]["name"] == "9a"
    # the code stays valid (the new iPad can be restored again)
    assert client.post("/api/device/restore", json={"code": dev["recovery_code"]}).status_code == 200


def test_wrong_codes_are_refused_and_limited(client):  # noqa: F811
    th = make_teacher(client)
    _, dev = new_student(client, th)
    for bad in ("", "ABCD", "ZZZZ-ZZZZ", "AAAA-AAAA"):
        assert client.post("/api/device/restore", json={"code": bad}).status_code == 404
    codes = {client.post("/api/device/restore", json={"code": f"AAAA-{i:04d}"}).status_code for i in range(15)}
    assert codes == {404, 429}
    # blocked even with the right code until the block is lifted
    assert client.post("/api/device/restore", json={"code": dev["recovery_code"]}).status_code == 429
    client.post("/api/admin/reset-limits", headers=admin(client))
    assert client.post("/api/device/restore", json={"code": dev["recovery_code"]}).status_code == 200


def test_a_new_code_replaces_the_old_one(client):  # noqa: F811
    th = make_teacher(client)
    course, dev = new_student(client, th)
    r = client.post("/api/device/recovery-code", json={"id": dev["id"], "secret": dev["secret"]})
    new_code = r.json()["code"]
    assert CODE.match(new_code) and new_code != dev["recovery_code"]
    assert client.post("/api/device/restore", json={"code": dev["recovery_code"]}).status_code == 404
    assert client.post("/api/device/restore", json={"code": new_code}).status_code == 200
    assert client.post("/api/device/recovery-code", json={"id": dev["id"], "secret": "wrong"}).status_code == 401


def test_teacher_can_issue_a_code_for_a_student_of_the_course_only(client):  # noqa: F811
    th = make_teacher(client)
    course, dev = new_student(client, th)
    url = f"/api/teacher/courses/{course['id']}/devices/{dev['id']}/recovery-code"
    assert client.post(url).status_code == 401
    code = client.post(url, headers=th).json()["code"]
    assert CODE.match(code)
    assert client.post("/api/device/restore", json={"code": dev["recovery_code"]}).status_code == 404  # replaced
    assert client.post("/api/device/restore", json={"code": code}).json()["id"] == dev["id"]
    # not for a student who is not in the course, nor for another teacher's course
    other_dev = make_device(client)
    assert client.post(f"/api/teacher/courses/{course['id']}/devices/{other_dev['id']}/recovery-code",
                       headers=th).status_code == 404
    other = make_teacher(client, "Herr Anders")
    assert client.post(url, headers=other).status_code == 404


def test_devices_from_before_codes_can_get_one_and_migration_keeps_them(tmp_path):
    from app.db import DB
    path = str(tmp_path / "v4.db")
    DB(path)  # new database at the current version, then pretend it is a v4 one
    con = sqlite3.connect(path)
    con.executescript("DROP INDEX idx_devices_recovery; ALTER TABLE devices DROP COLUMN recovery_hash; PRAGMA user_version=4;")
    con.execute("INSERT INTO devices(id, secret_hash, nickname, emoji, created_at) VALUES('d1','h','blue fish','x',1)")
    con.commit()
    con.close()
    db = DB(path)
    assert db.one("SELECT nickname, recovery_hash FROM devices") == {"nickname": "blue fish", "recovery_hash": None}
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == 5
