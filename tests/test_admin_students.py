"""Admin: list of all students with points, and deleting them."""

from test_flow import END, admin, client, make_device, make_teacher, recv_until  # noqa: F401


def test_student_list_points_and_delete(client):  # noqa: F811
    assert client.get("/api/admin/students").status_code == 401
    assert client.post("/api/admin/students/delete", json={"ids": []}).status_code == 401
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    a, b = make_device(client, course["join_code"]), make_device(client, course["join_code"])
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    with client.websocket_connect("/ws/student") as sa, client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        sa.send_json({"auth": {"id": a["id"], "secret": a["secret"]}})
        tw.send_json({"auth": th["Authorization"][7:]})
        tw.send_json({"cmd": "start", "quick": "abcd"})
        q = recv_until(sa, lambda m: m.get("phase") == "open")
        sa.send_json({"cmd": "answer", "round_id": q["round"]["id"], "option": 2})
        tw.send_json({"cmd": "close"})
        recv_until(tw, lambda m: m.get("phase") == "closed")
        tw.send_json({"cmd": "reveal", "correct": 2})
        recv_until(sa, lambda m: m.get("phase") == "revealed")

        data = client.get("/api/admin/students", headers=admin(client)).json()
        assert data["retention_days"] == 365
        rows = {s["id"]: s for s in data["students"]}
        assert set(rows) == {a["id"], b["id"]}
        assert rows[a["id"]]["points"] == 1 and rows[b["id"]]["points"] == 0
        assert rows[a["id"]]["courses"] == 1 and rows[a["id"]]["schools"] == ["Testschule"]
        assert rows[a["id"]]["online"] is True and rows[b["id"]]["online"] is False
        assert rows[a["id"]]["created_at"] <= rows[a["id"]]["last_active"]
        assert rows[b["id"]]["last_active"] == rows[b["id"]]["created_at"]  # never connected
        # the teacher sees the same points for the course
        devs = {d["id"]: d for d in client.get(f"/api/teacher/courses/{course['id']}", headers=th).json()["devices"]}
        assert devs[a["id"]]["points"] == 1 and devs[b["id"]]["points"] == 0

        # deleting while the iPad is connected: gone from the lesson, the iPad is sent back to the start
        assert client.post("/api/admin/students/delete", json={"ids": ["x" * 3] * 2001},
                           headers=admin(client)).status_code == 422
        r = client.post("/api/admin/students/delete", json={"ids": [a["id"], "unknown"]}, headers=admin(client))
        assert r.json() == {"ok": True, "deleted": 1}
        assert recv_until(sa, lambda m: m.get("type") == "error")["code"] == "auth"
    db = client.app.state.db
    assert db.one("SELECT 1 FROM devices WHERE id=?", a["id"]) is None
    assert db.one("SELECT COUNT(*) AS n FROM answers")["n"] == 0
    assert db.one("SELECT 1 FROM enrollments WHERE device_id=?", a["id"]) is None
    assert db.one("SELECT 1 FROM devices WHERE id=?", b["id"]) is not None
    assert [s["id"] for s in client.get("/api/admin/students", headers=admin(client)).json()["students"]] == [b["id"]]
