import time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

ADMIN = "admin-test-token"


@pytest.fixture()
def client(tmp_path):
    app = create_app(db_path=str(tmp_path / "t.db"), admin_token=ADMIN)
    with TestClient(app) as c:
        yield c


def admin(c):
    return {"Authorization": f"Bearer {ADMIN}"}


def make_teacher(c, name="Frau Test"):
    r = c.post("/api/admin/teachers", json={"name": name}, headers=admin(c))
    assert r.status_code == 200
    code = r.json()["setup"]["code"]
    r = c.post("/api/teacher/claim", json={"code": code, "label": "Laptop"})
    assert r.status_code == 200
    # one-time code
    assert c.post("/api/teacher/claim", json={"code": code}).status_code == 404
    return {"Authorization": f"Bearer {r.json()['token']}"}


def make_device(c, join_code=None):
    d = c.post("/api/device").json()
    if join_code:
        r = c.post("/api/device/join", json={"id": d["id"], "secret": d["secret"], "code": join_code})
        assert r.status_code == 200, r.text
    return d


def recv_until(ws, pred, limit=20):
    for _ in range(limit):
        m = ws.receive_json()
        if pred(m):
            return m
    raise AssertionError("expected message not received")


QUESTION = {"text": "Einheit der Kraft?", "options": ["Newton", "Joule", "Watt"],
            "correct": 0, "explanation": "1 N = 1 kg·m/s²"}


def test_auth_required(client):
    assert client.get("/api/teacher/courses").status_code == 401
    assert client.get("/api/admin/teachers").status_code == 401
    assert client.get("/api/admin/teachers",
                      headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_student_cannot_use_teacher_socket(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={"name": "9a"}, headers=th).json()
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    d = make_device(client, course["join_code"])
    with client.websocket_connect(f"/ws/teacher/{sid}") as ws:
        ws.send_json({"auth": d["secret"]})
        assert ws.receive_json() == {"type": "error", "code": "auth"}


def test_other_teacher_cannot_access(client):
    a = make_teacher(client, "A")
    b = make_teacher(client, "B")
    course = client.post("/api/teacher/courses", json={"name": "9a"}, headers=a).json()
    assert client.get(f"/api/teacher/courses/{course['id']}", headers=b).status_code == 404
    assert client.post(f"/api/teacher/courses/{course['id']}/session", headers=b).status_code == 404


def test_full_round(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={"name": "Physik 9a"}, headers=th).json()
    d1 = make_device(client, course["join_code"])
    d2 = make_device(client, course["join_code"].lower())  # case-insensitive
    assert d1["nickname"] != d2["nickname"]

    with client.websocket_connect("/ws/student") as s1, \
            client.websocket_connect("/ws/student") as s2:
        s1.send_json({"auth": {"id": d1["id"], "secret": d1["secret"]}})
        s2.send_json({"auth": {"id": d2["id"], "secret": d2["secret"]}})
        st = s1.receive_json()
        assert st["phase"] == "idle" and st["courses"][0]["name"] == "Physik 9a"
        s2.receive_json()

        sid = client.post(f"/api/teacher/courses/{course['id']}/session",
                          headers=th).json()["session_id"]
        lobby = recv_until(s1, lambda m: m.get("phase") == "lobby")
        assert lobby["course"] == "Physik 9a" and lobby["has_rounds"] is False
        recv_until(s2, lambda m: m.get("phase") == "lobby")

        with client.websocket_connect(f"/ws/teacher/{sid}") as tw:
            tw.send_json({"auth": th["Authorization"][7:]})
            st = tw.receive_json()
            assert st["online"] == 2 and st["phase"] == "lobby"

            tw.send_json({"cmd": "start", "question": QUESTION, "duration": 60,
                          "source": {"set_id": 1, "index": 0}})
            q1 = recv_until(s1, lambda m: m.get("phase") == "open")
            assert "correct" not in q1["round"]  # never leak the answer early
            assert sorted(q1["round"]["options"]) == sorted(QUESTION["options"])
            q2 = recv_until(s2, lambda m: m.get("phase") == "open")
            t = recv_until(tw, lambda m: m.get("phase") == "open")
            assert "counts" not in t["round"]  # distribution hidden while open

            # d1 answers correctly (find "Newton" in its shuffled order)
            i1 = q1["round"]["options"].index("Newton")
            s1.send_json({"cmd": "answer", "round_id": q1["round"]["id"], "option": i1})
            assert recv_until(s1, lambda m: m.get("round", {}).get("my_answer") is not None)[
                "round"]["my_answer"] == i1
            t = recv_until(tw, lambda m: m.get("round", {}).get("answered") == 1)
            assert t["round"]["expected"] == 2

            # d2 answers wrong -> everybody answered -> round closes automatically
            i2 = q2["round"]["options"].index("Watt")
            s2.send_json({"cmd": "answer", "round_id": q2["round"]["id"], "option": i2})
            t = recv_until(tw, lambda m: m.get("phase") == "closed")
            assert t["round"]["counts"] == [1, 0, 1]
            assert t["round"]["no_answer"] == []

            # reveal with explanation
            tw.send_json({"cmd": "reveal", "explanation": True})
            r1 = recv_until(s1, lambda m: m.get("phase") == "revealed")
            assert r1["round"]["correct"] == r1["round"]["my_answer"]
            assert r1["round"]["explanation"].startswith("1 N")
            r2 = recv_until(s2, lambda m: m.get("phase") == "revealed")
            assert r2["round"]["correct"] != r2["round"]["my_answer"]

            # quick A-D round, then force "next" while it is open
            tw.send_json({"cmd": "start", "quick": "abcd", "duration": 60})
            q = recv_until(s1, lambda m: m.get("phase") == "open")
            assert q["round"]["options"] == ["A", "B", "C", "D"]
            s1.send_json({"cmd": "answer", "round_id": q["round"]["id"], "option": 2})
            tw.send_json({"cmd": "start", "quick": "tf", "duration": 60})  # forced next
            q = recv_until(s2, lambda m: m.get("phase") == "open" and m["round"]["kind"] == "tf")
            t = recv_until(tw, lambda m: m.get("round", {}).get("kind") == "tf")
            assert len(t["history"]) == 3 and t["history"][1]["answered"] == 1

            # nobody answers -> close manually, mark correct, reveal
            tw.send_json({"cmd": "close"})
            t = recv_until(tw, lambda m: m.get("phase") == "closed")
            assert len(t["round"]["no_answer"]) == 2
            tw.send_json({"cmd": "reveal", "correct": 1})
            r = recv_until(s1, lambda m: m.get("phase") == "revealed")
            assert r["round"]["correct"] == 1 and r["round"]["my_answer"] is None

            tw.send_json({"cmd": "lobby"})  # pause after rounds -> "nächste Frage"
            assert recv_until(s1, lambda m: m.get("phase") == "lobby")["has_rounds"] is True
            tw.send_json({"cmd": "end"})
            recv_until(tw, lambda m: m.get("type") == "ended")
            recv_until(s1, lambda m: m.get("phase") == "idle")

    rep = client.get(f"/api/teacher/sessions/{sid}/report", headers=th).json()
    assert [r["kind"] for r in rep["rounds"]] == ["set", "abcd", "tf"]
    assert rep["rounds"][0]["correct_count"] == 1
    assert len(rep["devices"]) == 2
    csv = client.get(f"/api/teacher/sessions/{sid}/csv", headers=th)
    assert csv.status_code == 200
    body = csv.content.decode("utf-8-sig")
    assert "Einheit der Kraft?" in body and "keine Antwort" in body
    assert body.count("\n") == 1 + 2 * 3


def test_timer_closes_round(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={"name": "9a"}, headers=th).json()
    d = make_device(client, course["join_code"])
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    with client.websocket_connect("/ws/student") as s1, \
            client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        s1.send_json({"auth": {"id": d["id"], "secret": d["secret"]}})
        tw.send_json({"auth": th["Authorization"][7:]})
        tw.receive_json()
        tw.send_json({"cmd": "start", "quick": "abcd", "duration": 10})
        recv_until(tw, lambda m: m.get("phase") == "open")
        # shorten: extend with negative not allowed, so patch the deadline directly
        live = client.app.state.live
        live.sessions[sid].round.deadline = int(time.time() * 1000) + 300
        tw.send_json({"cmd": "extend", "seconds": 5})  # deadline +5s -> still open
        recv_until(tw, lambda m: m.get("phase") == "open" and m["remaining_ms"] > 4000)
        live.sessions[sid].round.deadline = int(time.time() * 1000) + 200
        recv_until(tw, lambda m: m.get("phase") == "closed", limit=50)


def test_reroll_and_remove(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={"name": "9a"}, headers=th).json()
    d = make_device(client, course["join_code"])
    r = client.post(f"/api/teacher/courses/{course['id']}/devices/{d['id']}/reroll", headers=th)
    assert r.status_code == 200 and r.json()["nickname"]
    client.delete(f"/api/teacher/courses/{course['id']}/devices/{d['id']}", headers=th)
    assert client.get(f"/api/teacher/courses/{course['id']}", headers=th).json()["devices"] == []


def test_question_sets(client):
    th = make_teacher(client)
    sid = client.post("/api/teacher/sets", json={"title": "Mechanik", "questions": [QUESTION, {"text": "draft"}]},
                      headers=th).json()["id"]
    s = client.get(f"/api/teacher/sets/{sid}", headers=th).json()
    assert len(s["questions"]) == 2 and s["questions"][1]["options"] == []
    assert client.get("/api/teacher/sets", headers=th).json()[0]["count"] == 2


def test_wrong_join_code(client):
    d = client.post("/api/device").json()
    r = client.post("/api/device/join", json={"id": d["id"], "secret": d["secret"], "code": "XXXX"})
    assert r.status_code == 404
    r = client.post("/api/device/join", json={"id": d["id"], "secret": "bad", "code": "XXXX"})
    assert r.status_code == 401


def test_concurrent_requests_keep_auth(tmp_path):
    """Regression: sync dependencies ran in the thread pool and shared the
    SQLite connection concurrently, randomly returning 401."""
    import asyncio

    import httpx

    app = create_app(db_path=str(tmp_path / "c.db"), admin_token=ADMIN)

    async def scenario():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            r = await c.post("/api/admin/teachers", json={"name": "X"},
                             headers={"Authorization": f"Bearer {ADMIN}"})
            tok = (await c.post("/api/teacher/claim",
                                json={"code": r.json()["setup"]["code"]})).json()["token"]
            h = {"Authorization": f"Bearer {tok}"}
            paths = ["/api/teacher/me", "/api/teacher/courses", "/api/teacher/sets",
                     "/api/teacher/sessions"] * 50
            res = await asyncio.gather(*(c.get(p, headers=h) for p in paths))
            return [x.status_code for x in res]

    assert set(asyncio.run(scenario())) == {200}


def test_close_reason_and_past_sessions(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={"name": "9a"}, headers=th).json()
    d = make_device(client, course["join_code"])
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    # running lesson is not a "past" lesson
    assert client.get("/api/teacher/sessions", headers=th).json() == []
    with client.websocket_connect("/ws/student") as s1, \
            client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        s1.send_json({"auth": {"id": d["id"], "secret": d["secret"]}})
        tw.send_json({"auth": th["Authorization"][7:]})
        tw.send_json({"cmd": "start", "quick": "abcd", "duration": 60})
        q = recv_until(s1, lambda m: m.get("phase") == "open")
        s1.send_json({"cmd": "answer", "round_id": q["round"]["id"], "option": 0})
        assert recv_until(s1, lambda m: m.get("phase") == "closed")["round"]["close_reason"] == "all"
        assert recv_until(tw, lambda m: m.get("phase") == "closed")["round"]["close_reason"] == "all"
        tw.send_json({"cmd": "start", "quick": "tf", "duration": 60})
        recv_until(tw, lambda m: m.get("phase") == "open")
        tw.send_json({"cmd": "close"})
        assert recv_until(tw, lambda m: m.get("phase") == "closed")["round"]["close_reason"] == "teacher"
        tw.send_json({"cmd": "end"})
        recv_until(tw, lambda m: m.get("type") == "ended")
    past = client.get("/api/teacher/sessions", headers=th).json()
    assert [p["id"] for p in past] == [sid]


def test_delete_teacher(client):
    a = make_teacher(client, "A")
    b = make_teacher(client, "B")
    ca = client.post("/api/teacher/courses", json={"name": "A-Kurs"}, headers=a).json()
    cb = client.post("/api/teacher/courses", json={"name": "B-Kurs"}, headers=b).json()
    d = make_device(client, ca["join_code"])
    client.post("/api/device/join", json={"id": d["id"], "secret": d["secret"], "code": cb["join_code"]})
    client.post("/api/teacher/sets", json={"title": "S", "questions": [QUESTION]}, headers=a)
    client.post("/api/teacher/sets", json={"title": "S2", "questions": [QUESTION],
                                           "course_id": ca["id"]}, headers=a)  # set in a course
    sid = client.post(f"/api/teacher/courses/{ca['id']}/session", headers=a).json()["session_id"]
    with client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        tw.send_json({"auth": a["Authorization"][7:]})
        tw.send_json({"cmd": "start", "question": QUESTION, "duration": 60})
        recv_until(tw, lambda m: m.get("phase") == "open")

    teachers = client.get("/api/admin/teachers", headers=admin(client)).json()
    tid = next(t["id"] for t in teachers if t["name"] == "A")
    assert client.delete(f"/api/admin/teachers/{tid}", headers=admin(client)).status_code == 200
    assert client.delete(f"/api/admin/teachers/{tid}", headers=admin(client)).status_code == 404
    assert [t["name"] for t in client.get("/api/admin/teachers", headers=admin(client)).json()] == ["B"]
    assert client.get("/api/teacher/me", headers=a).status_code == 401
    db = client.app.state.db
    for table in ("courses", "question_sets", "sessions", "rounds"):
        assert db.one(f"SELECT COUNT(*) AS n FROM {table} WHERE "
                      + ("teacher_id=?" if table != "rounds" else "session_id=?"),
                      tid if table != "rounds" else sid)["n"] == 0
    assert sid not in client.app.state.live.sessions
    # the device and its enrollment with teacher B survive
    assert len(client.get(f"/api/teacher/courses/{cb['id']}", headers=b).json()["devices"]) == 1


def test_sets_per_course_with_date(client):
    from app.util import today_iso
    th = make_teacher(client)
    c1 = client.post("/api/teacher/courses", json={"name": "9a"}, headers=th).json()
    c2 = client.post("/api/teacher/courses", json={"name": "10b"}, headers=th).json()
    mk = lambda title, cid, date: client.post("/api/teacher/sets", headers=th, json={
        "title": title, "questions": [QUESTION], "course_id": cid, "lesson_date": date}).json()["id"]
    old = mk("alt", c1["id"], "2026-01-10")
    undated = mk("ohne", c1["id"], None)
    new = mk("neu", c1["id"], "2026-03-01")
    mk("anderer Kurs", c2["id"], "2026-05-01")
    rows = client.get(f"/api/teacher/sets?course_id={c1['id']}", headers=th).json()
    assert [r["title"] for r in rows] == ["neu", "alt", "ohne"]  # by date, undated last
    assert rows[0]["course"] == "9a"
    # invalid date / foreign course rejected
    assert client.post("/api/teacher/sets", headers=th, json={
        "title": "x", "lesson_date": "17.12.2026"}).status_code == 422
    other = make_teacher(client, "Fremd")
    assert client.post("/api/teacher/sets", headers=other, json={
        "title": "x", "course_id": c1["id"]}).status_code == 404

    # using an old set in class dates it today
    sid = client.post(f"/api/teacher/courses/{c1['id']}/session", headers=th).json()["session_id"]
    with client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        tw.send_json({"auth": th["Authorization"][7:]})
        tw.send_json({"cmd": "start", "question": QUESTION, "duration": 60,
                      "source": {"set_id": old, "index": 0}})
        st = recv_until(tw, lambda m: m.get("phase") == "open")
        assert st["course_id"] == c1["id"]
        tw.send_json({"cmd": "end"})
        recv_until(tw, lambda m: m.get("type") == "ended")
    assert client.get(f"/api/teacher/sets/{old}", headers=th).json()["lesson_date"] == today_iso()
    assert client.get(f"/api/teacher/sets/{undated}", headers=th).json()["lesson_date"] is None

    # past lessons per course; after deleting the course they are "archived"
    assert [s["id"] for s in client.get(f"/api/teacher/sessions?course_id={c1['id']}", headers=th).json()] == [sid]
    assert client.get(f"/api/teacher/sessions?course_id={c2['id']}", headers=th).json() == []
    client.delete(f"/api/teacher/courses/{c1['id']}", headers=th)
    assert [s["id"] for s in client.get("/api/teacher/sessions?archived=true", headers=th).json()] == [sid]
    assert client.get(f"/api/teacher/sessions/{sid}/report", headers=th).json()["course_id"] is None
    # sets of the deleted course become "ohne Kurs"
    s = client.get(f"/api/teacher/sets/{new}", headers=th).json()
    assert s["course_id"] is None
    assert all(r["course_id"] is None for r in client.get("/api/teacher/sets", headers=th).json()
               if r["title"] in ("neu", "alt", "ohne"))


def test_migration_of_old_database(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE question_sets(id INTEGER PRIMARY KEY, teacher_id INTEGER NOT NULL, "
                "title TEXT NOT NULL, questions TEXT NOT NULL DEFAULT '[]', updated_at INTEGER NOT NULL)")
    con.execute("INSERT INTO question_sets(teacher_id, title, updated_at) VALUES(1, 'alt', 0)")
    con.execute("CREATE TABLE courses(id INTEGER PRIMARY KEY, teacher_id INTEGER NOT NULL, name TEXT NOT NULL, "
                "join_code TEXT UNIQUE NOT NULL, archived INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL)")
    con.execute("INSERT INTO courses(teacher_id, name, join_code, created_at) VALUES(1, 'Physik 9a', 'ABCD', 0)")
    con.commit()
    con.close()
    from app.db import DB
    db = DB(str(path))
    row = db.one("SELECT * FROM question_sets")
    assert row["title"] == "alt" and row["course_id"] is None and row["lesson_date"] is None
    c = db.one("SELECT * FROM courses")
    assert c["name"] == "Physik 9a" and c["subject"] == "" and c["class_name"] == ""
    DB(str(path))  # second start: migration is idempotent


def test_reveal_shows_explanation_by_default(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={"name": "9a"}, headers=th).json()
    d = make_device(client, course["join_code"])
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    with client.websocket_connect("/ws/student") as s1, \
            client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        s1.send_json({"auth": {"id": d["id"], "secret": d["secret"]}})
        tw.send_json({"auth": th["Authorization"][7:]})
        tw.send_json({"cmd": "start", "question": QUESTION, "duration": 60})
        t = recv_until(tw, lambda m: m.get("phase") == "open")
        assert t["round"]["correct"] == 0  # teacher sees the correct answer while open
        tw.send_json({"cmd": "close"})
        recv_until(tw, lambda m: m.get("phase") == "closed")
        tw.send_json({"cmd": "reveal"})  # no explanation flag
        r = recv_until(s1, lambda m: m.get("phase") == "revealed")
        assert r["round"]["explanation"] == QUESTION["explanation"]


def test_copy_set_to_other_course(client):
    th = make_teacher(client)
    a = client.post("/api/teacher/courses", json={"name": "9a"}, headers=th).json()
    b = client.post("/api/teacher/courses", json={"name": "9b"}, headers=th).json()
    sid = client.post("/api/teacher/sets", headers=th, json={
        "title": "Optik", "questions": [QUESTION], "course_id": a["id"],
        "lesson_date": "2026-12-01"}).json()["id"]
    # into another course: same title, new date
    nid = client.post(f"/api/teacher/sets/{sid}/copy", headers=th,
                      json={"course_id": b["id"], "lesson_date": "2026-12-18"}).json()["id"]
    c = client.get(f"/api/teacher/sets/{nid}", headers=th).json()
    assert (c["title"], c["course_id"], c["lesson_date"]) == ("Optik", b["id"], "2026-12-18")
    assert c["questions"] == client.get(f"/api/teacher/sets/{sid}", headers=th).json()["questions"]
    # no body: duplicate within the same course
    did = client.post(f"/api/teacher/sets/{sid}/copy", headers=th).json()["id"]
    d = client.get(f"/api/teacher/sets/{did}", headers=th).json()
    assert (d["title"], d["course_id"], d["lesson_date"]) == ("Optik (Kopie)", a["id"], None)
    # foreign course is rejected
    other = make_teacher(client, "Fremd")
    oc = client.post("/api/teacher/courses", json={"name": "x"}, headers=other).json()
    assert client.post(f"/api/teacher/sets/{sid}/copy", headers=th,
                       json={"course_id": oc["id"]}).status_code == 404


def test_score_in_header_and_board_after_last_question(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={"name": "9a"}, headers=th).json()
    other = client.post("/api/teacher/courses", json={"name": "9b"}, headers=th).json()
    devs = [make_device(client, course["join_code"]) for _ in range(3)]
    make_device(client, other["join_code"])

    def play(socks, tw, answers, reveal=True, last=False):
        """answers: per device the option text or None; returns revealed states."""
        tw.send_json({"cmd": "start", "question": QUESTION, "duration": 60, "last": last})
        qs = [recv_until(s, lambda m: m.get("phase") == "open") for s in socks]
        for s, q, a in zip(socks, qs, answers):
            if a:
                s.send_json({"cmd": "answer", "round_id": q["round"]["id"],
                             "option": q["round"]["options"].index(a)})
        tw.send_json({"cmd": "close"})
        closed = [recv_until(s, lambda m: m.get("phase") == "closed") for s in socks]
        if not reveal:
            return closed
        tw.send_json({"cmd": "reveal"})
        return [recv_until(s, lambda m: m.get("phase") == "revealed") for s in socks]

    def session(answer_rounds):
        sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
        socks = [client.websocket_connect("/ws/student") for _ in devs]
        try:
            for s, d in zip(socks, devs):
                s.__enter__()
                s.send_json({"auth": {"id": d["id"], "secret": d["secret"]}})
                recv_until(s, lambda m: m.get("phase") == "lobby")
            with client.websocket_connect(f"/ws/teacher/{sid}") as tw:
                tw.send_json({"auth": th["Authorization"][7:]})
                out = [play(socks, tw, *r) for r in answer_rounds]
                tw.send_json({"cmd": "end"})
                recv_until(tw, lambda m: m.get("type") == "ended")
            return out
        finally:
            for s in socks:
                s.__exit__(None, None, None)

    nick = {d["nickname"]: i for i, d in enumerate(devs)}
    # lesson 1: d0 right, d1 wrong, d2 silent; the board is visible by default;
    # second round never revealed (d1 right) -> doesn't count
    (r1, c2) = session([(["Newton", "Watt", None],), (["Joule", "Newton", None], False)])
    assert all(len(x["board"]) == 3 for x in r1)
    assert sorted(x["points"] for x in r1[0]["board"]) == [0, 0, 1]
    assert [x["score"] for x in r1] == [1, 0, 0]  # own points in the header
    assert [x["score"] for x in c2] == [1, 0, 0]  # unrevealed round adds nothing

    # lesson 2: last question; points carry over across lessons
    (r2,) = session([(["Newton", "Newton", "Newton"], True, True)])
    assert [x["score"] for x in r2] == [2, 1, 1]
    board = r2[0]["board"]
    pts = {nick[x["nickname"]]: (x["points"], x["rank"], x["crown"]) for x in board}
    assert pts == {0: (2, 1, 1), 1: (1, 2, 2), 2: (1, 2, 2)}  # tie shares silver
    assert len(board) == 3  # other course's student not listed
    assert "dev" not in board[0] and "id" not in board[0]  # device ids never reach students
    assert [nick[x["nickname"]] for x in r2[1]["board"] if x["me"]] == [1]


def test_delete_student_removes_points_and_report_entry(client):
    th = make_teacher(client)
    other_t = make_teacher(client, "Andere")
    course = client.post("/api/teacher/courses", json={"name": "9a"}, headers=th).json()
    d1, d2 = make_device(client, course["join_code"]), make_device(client, course["join_code"])
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    with client.websocket_connect("/ws/student") as s1, \
            client.websocket_connect("/ws/student") as s2, \
            client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        s1.send_json({"auth": {"id": d1["id"], "secret": d1["secret"]}})
        s2.send_json({"auth": {"id": d2["id"], "secret": d2["secret"]}})
        tw.send_json({"auth": th["Authorization"][7:]})
        recv_until(tw, lambda m: m.get("online") == 2)
        tw.send_json({"cmd": "start", "question": QUESTION, "duration": 60})
        for s in (s1, s2):
            q = recv_until(s, lambda m: m.get("phase") == "open")
            s.send_json({"cmd": "answer", "round_id": q["round"]["id"],
                         "option": q["round"]["options"].index("Newton")})
        recv_until(tw, lambda m: m.get("phase") == "closed")
        tw.send_json({"cmd": "reveal"})
        assert recv_until(s2, lambda m: m.get("phase") == "revealed")["score"] == 1

        # another teacher can't delete; the course teacher can, also during the lesson
        url = f"/api/teacher/courses/{course['id']}/devices/{d2['id']}"
        assert client.delete(url, headers=other_t).status_code == 404
        assert client.delete(url, headers=th).status_code == 200
        t = recv_until(tw, lambda m: m.get("enrolled") == 1)
        assert [d["nickname"] for d in t["devices"]] == [d1["nickname"]]
        assert t["history"][0]["answered"] == 1
        assert recv_until(s2, lambda m: m.get("phase") == "idle")["courses"] == []
        tw.send_json({"cmd": "end"})
        recv_until(tw, lambda m: m.get("type") == "ended")

    rep = client.get(f"/api/teacher/sessions/{sid}/report", headers=th).json()
    assert [d["nickname"] for d in rep["devices"]] == [d1["nickname"]]
    assert rep["rounds"][0]["participants"] == 1 and rep["rounds"][0]["answered"] == 1
    # rejoining starts from zero
    make_device_join = client.post("/api/device/join", json={"id": d2["id"], "secret": d2["secret"],
                                                             "code": course["join_code"]})
    assert make_device_join.status_code == 200
    sid2 = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    with client.websocket_connect("/ws/student") as s2:
        s2.send_json({"auth": {"id": d2["id"], "secret": d2["secret"]}})
        assert recv_until(s2, lambda m: m.get("phase") == "lobby")["score"] == 0
    assert sid2 != sid


def test_course_subject_and_class(client):
    th = make_teacher(client)
    r = client.post("/api/teacher/courses", json={"subject": "Englisch", "class_name": "7c"}, headers=th)
    assert r.status_code == 200 and r.json()["name"] == "Englisch 7c"  # name defaults to "Fach Klasse"
    cid = r.json()["id"]
    assert client.post("/api/teacher/courses", json={"name": " "}, headers=th).status_code == 422
    r = client.put(f"/api/teacher/courses/{cid}",
                   json={"name": "Englisch 7c (bili)", "subject": "Englisch", "class_name": "7c"}, headers=th)
    assert r.status_code == 200
    c = client.get(f"/api/teacher/courses/{cid}", headers=th).json()
    assert (c["name"], c["subject"], c["class_name"]) == ("Englisch 7c (bili)", "Englisch", "7c")
    listed = client.get("/api/teacher/courses", headers=th).json()[0]
    assert listed["subject"] == "Englisch" and listed["class_name"] == "7c"


def test_teacher_toggles_leaderboard(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={"name": "9a"}, headers=th).json()
    d = make_device(client, course["join_code"])
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    with client.websocket_connect("/ws/student") as s1, \
            client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        s1.send_json({"auth": {"id": d["id"], "secret": d["secret"]}})
        # visible by default, already in the lobby
        st = recv_until(s1, lambda m: m.get("phase") == "lobby")
        assert st["board"][0]["me"] is True and st["board"][0]["points"] == 0
        tw.send_json({"auth": th["Authorization"][7:]})
        assert recv_until(tw, lambda m: m.get("type") == "state")["show_board"] is True
        tw.send_json({"cmd": "board"})  # teacher hides it
        assert "board" not in recv_until(s1, lambda m: m.get("type") == "state")
        assert recv_until(tw, lambda m: m.get("show_board") is False)
        tw.send_json({"cmd": "board", "show": True})  # ... and shows it again
        assert "board" in recv_until(s1, lambda m: m.get("type") == "state")
        tw.send_json({"cmd": "board", "show": False})
        assert "board" not in recv_until(s1, lambda m: m.get("type") == "state")
        # revealing the last question of the set switches it on automatically
        tw.send_json({"cmd": "start", "question": QUESTION, "duration": 60, "last": True})
        recv_until(tw, lambda m: m.get("phase") == "open")
        tw.send_json({"cmd": "close"})
        tw.send_json({"cmd": "reveal"})
        assert recv_until(tw, lambda m: m.get("phase") == "revealed")["show_board"] is True
        assert "board" in recv_until(s1, lambda m: m.get("phase") == "revealed")


def test_board_updates_when_students_join_or_leave(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={"name": "9a"}, headers=th).json()
    d1 = make_device(client, course["join_code"])
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    with client.websocket_connect("/ws/student") as s1:
        s1.send_json({"auth": {"id": d1["id"], "secret": d1["secret"]}})
        assert len(recv_until(s1, lambda m: m.get("phase") == "lobby")["board"]) == 1
        d2 = make_device(client, course["join_code"])  # a classmate joins the running lesson
        st = recv_until(s1, lambda m: len(m.get("board", [])) == 2)
        assert d2["nickname"] in [x["nickname"] for x in st["board"]]
        client.delete(f"/api/teacher/courses/{course['id']}/devices/{d2['id']}", headers=th)
        assert len(recv_until(s1, lambda m: len(m.get("board", [])) == 1)["board"]) == 1


def test_pause_freezes_timer(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={"name": "9a"}, headers=th).json()
    d = make_device(client, course["join_code"])
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    with client.websocket_connect("/ws/student") as s1, \
            client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        s1.send_json({"auth": {"id": d["id"], "secret": d["secret"]}})
        tw.send_json({"auth": th["Authorization"][7:]})
        tw.send_json({"cmd": "start", "quick": "abcd"})  # no duration -> default 1 minute
        t = recv_until(tw, lambda m: m.get("phase") == "open")
        assert t["duration_ms"] == 60_000 and t["paused"] is False
        tw.send_json({"cmd": "start", "quick": "abcd", "duration": 1})  # min 10 s
        recv_until(tw, lambda m: m.get("phase") == "open" and m["round"]["idx"] == 2)
        tw.send_json({"cmd": "pause"})
        p = recv_until(s1, lambda m: m.get("paused") is True)
        left = p["remaining_ms"]
        time.sleep(0.6)
        tw.send_json({"cmd": "extend", "seconds": 5})  # extending while paused adds to the frozen time
        p2 = recv_until(s1, lambda m: m.get("paused") is True and m["remaining_ms"] != left)
        assert p2["remaining_ms"] == left + 5000  # frozen: no time passed
        s1.send_json({"cmd": "answer", "round_id": p2["round"]["id"], "option": 1})  # answering still works
        # the only student answered -> round closes even while paused
        assert recv_until(tw, lambda m: m.get("phase") == "closed")["round"]["answered"] == 1
        # resume path: new round, pause, resume -> countdown continues
        tw.send_json({"cmd": "start", "quick": "tf", "duration": 30})
        recv_until(tw, lambda m: m.get("phase") == "open" and m["round"]["idx"] == 3)
        tw.send_json({"cmd": "pause"})
        recv_until(tw, lambda m: m.get("paused") is True)
        tw.send_json({"cmd": "pause"})
        r = recv_until(tw, lambda m: m.get("phase") == "open" and m.get("paused") is False)
        assert 25_000 < r["remaining_ms"] <= 30_000


def test_old_sessions_are_deleted_after_a_year(client):
    from app.main import purge_old_sessions
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={"name": "9a"}, headers=th).json()
    d = make_device(client, course["join_code"])
    sids = []
    for _ in range(2):
        sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
        with client.websocket_connect("/ws/student") as s1, \
                client.websocket_connect(f"/ws/teacher/{sid}") as tw:
            s1.send_json({"auth": {"id": d["id"], "secret": d["secret"]}})
            tw.send_json({"auth": th["Authorization"][7:]})
            tw.send_json({"cmd": "start", "quick": "abcd"})
            q = recv_until(s1, lambda m: m.get("phase") == "open")
            s1.send_json({"cmd": "answer", "round_id": q["round"]["id"], "option": 0})
            recv_until(tw, lambda m: m.get("phase") == "closed")
            tw.send_json({"cmd": "end"})
            recv_until(tw, lambda m: m.get("type") == "ended")
        sids.append(sid)
    db = client.app.state.db
    year = 365 * 86_400_000
    db.run("UPDATE sessions SET started_at=started_at-? WHERE id=?", year + 86_400_000, sids[0])
    assert purge_old_sessions(db) == 1
    left = client.get(f"/api/teacher/sessions?course_id={course['id']}", headers=th).json()
    assert [x["id"] for x in left] == [sids[1]]
    assert client.get(f"/api/teacher/sessions/{sids[0]}/report", headers=th).status_code == 404
    assert db.one("SELECT COUNT(*) AS n FROM rounds")["n"] == 1
    assert db.one("SELECT COUNT(*) AS n FROM answers")["n"] == 1
    assert purge_old_sessions(db) == 0


def test_language_setting(client, tmp_path):
    # default German; only the admin may read or change the language
    assert client.get("/api/admin/settings").status_code == 401
    assert client.put("/api/admin/settings", json={"language": "en"}).status_code == 401
    s = client.get("/api/admin/settings", headers=admin(client)).json()
    assert s["language"] == "de" and {x["code"] for x in s["languages"]} == {"de", "en"}
    assert '<html lang="de">' in client.get("/").text
    assert "wissma · Lehrkraft" in client.get("/t").text
    assert client.put("/api/admin/settings", json={"language": "fr"},
                      headers=admin(client)).status_code == 422

    r = client.put("/api/admin/settings", json={"language": "en"}, headers=admin(client))
    assert r.status_code == 200 and r.json()["language"] == "en"
    for path in ("/", "/j/ABCD", "/t", "/admin"):
        html = client.get(path).text
        assert '<html lang="en">' in html and "{{" not in html, path
    assert "wissma · Teacher" in client.get("/t").text
    assert client.get("/manifest.webmanifest").json()["name"] == "wissma"
    assert client.get("/manifest-teacher.webmanifest").json()["lang"] == "en"

    # server texts follow the language: errors, true/false options, CSV
    th = make_teacher(client)
    d = client.post("/api/device").json()
    r = client.post("/api/device/join", json={"id": d["id"], "secret": d["secret"], "code": "ZZZZ"})
    assert r.json()["detail"] == "This course code does not exist."
    c = client.post("/api/teacher/courses", json={"name": "Physics 9a"}, headers=th).json()
    make_device(client, c["join_code"])
    sid = client.post(f"/api/teacher/courses/{c['id']}/session", headers=th).json()["session_id"]
    with client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        tw.send_json({"auth": th["Authorization"].removeprefix("Bearer ")})
        recv_until(tw, lambda m: m["type"] == "state")
        tw.send_json({"cmd": "start", "question": {"text": "", "options": ["a", "b"], "correct": 0}})
        assert recv_until(tw, lambda m: m["type"] == "error")["message"] == "The question has no text."
        tw.send_json({"cmd": "start", "quick": "tf"})
        st = recv_until(tw, lambda m: m["type"] == "state" and m.get("round"))
        assert st["round"]["options"] == ["True", "False"]
        tw.send_json({"cmd": "end"})
        recv_until(tw, lambda m: m["type"] == "ended")
    body = client.get(f"/api/teacher/sessions/{sid}/csv", headers=th).content.decode("utf-8-sig")
    assert body.startswith("Course,Date,Round,Question,Correct answer,Nickname,")

    # persisted: a restarted server keeps the language
    db_path = client.app.state.db.conn.execute("PRAGMA database_list").fetchone()[2]
    app2 = create_app(db_path=db_path, admin_token=ADMIN)
    assert app2.state.i18n.lang == "en"
