import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

ADMIN = "admin-test-token"
END = {"end_date": "2099-07-31"}  # every course needs an end date


@pytest.fixture()
def client(tmp_path):
    app = create_app(db_path=str(tmp_path / "t.db"), admin_token=ADMIN)
    with TestClient(app) as c:
        yield c


def admin(c):
    return {"Authorization": f"Bearer {ADMIN}"}


def make_school(c, name="Testschule"):
    for s in c.get("/api/admin/schools", headers=admin(c)).json():
        if s["name"] == name:
            return s["id"]
    r = c.post("/api/admin/schools", json={"name": name}, headers=admin(c))
    assert r.status_code == 200, r.text
    return r.json()["id"]


def make_teacher(c, name="Frau Test", school="Testschule"):
    r = c.post("/api/admin/teachers", json={"name": name, "school_id": make_school(c, school)},
               headers=admin(c))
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
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    d = make_device(client, course["join_code"])
    with client.websocket_connect(f"/ws/teacher/{sid}") as ws:
        ws.send_json({"auth": d["secret"]})
        assert ws.receive_json() == {"type": "error", "code": "auth"}


def test_other_teacher_cannot_access(client):
    a = make_teacher(client, "A")
    b = make_teacher(client, "B")
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=a).json()
    assert client.get(f"/api/teacher/courses/{course['id']}", headers=b).status_code == 404
    assert client.post(f"/api/teacher/courses/{course['id']}/session", headers=b).status_code == 404


def test_full_round(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "Physik 9a"}, headers=th).json()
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
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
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
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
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
            h_admin = {"Authorization": f"Bearer {ADMIN}"}
            school = (await c.post("/api/admin/schools", json={"name": "S"}, headers=h_admin)).json()
            r = await c.post("/api/admin/teachers", json={"name": "X", "school_id": school["id"]},
                             headers=h_admin)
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
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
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
    ca = client.post("/api/teacher/courses", json={**END, "name": "A-Kurs"}, headers=a).json()
    cb = client.post("/api/teacher/courses", json={**END, "name": "B-Kurs"}, headers=b).json()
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
    c1 = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    c2 = client.post("/api/teacher/courses", json={**END, "name": "10b"}, headers=th).json()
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

    # past lessons per course; deleting the course deletes its lessons too
    assert [s["id"] for s in client.get(f"/api/teacher/sessions?course_id={c1['id']}", headers=th).json()] == [sid]
    assert client.get(f"/api/teacher/sessions?course_id={c2['id']}", headers=th).json() == []
    client.delete(f"/api/teacher/courses/{c1['id']}", headers=th)
    assert client.get("/api/teacher/sessions?archived=true", headers=th).json() == []
    assert client.get(f"/api/teacher/sessions/{sid}/report", headers=th).status_code == 404
    # sets of the deleted course become "ohne Kurs"
    s = client.get(f"/api/teacher/sets/{new}", headers=th).json()
    assert s["course_id"] is None
    assert all(r["course_id"] is None for r in client.get("/api/teacher/sets", headers=th).json()
               if r["title"] in ("neu", "alt", "ohne"))


def test_reveal_shows_explanation_by_default(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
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
    a = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    b = client.post("/api/teacher/courses", json={**END, "name": "9b"}, headers=th).json()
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
    oc = client.post("/api/teacher/courses", json={**END, "name": "x"}, headers=other).json()
    assert client.post(f"/api/teacher/sets/{sid}/copy", headers=th,
                       json={"course_id": oc["id"]}).status_code == 404


def test_score_in_header_and_board_after_last_question(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    other = client.post("/api/teacher/courses", json={**END, "name": "9b"}, headers=th).json()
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

    recaps = []  # per lesson: the idle states the devices get when it ends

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
                recaps.append([recv_until(s, lambda m: m.get("phase") == "idle") for s in socks])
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
    # first lesson of the course: nobody had points before -> no "moved up/down"
    assert all(x["recap"]["rank_before"] is None for x in recaps[0])
    assert [x["recap"]["rank"] for x in recaps[0]] == [1, 2, 2]

    # lesson 3: d1 and d2 answer both questions right, d0 wrong -> d0 drops 1st -> 3rd, d1/d2 rise 2nd -> 1st
    session([(["Joule", "Newton", "Newton"],), (["Joule", "Newton", "Newton"], True, True)])
    moves = {i: (x["recap"]["rank_before"], x["recap"]["rank"], x["recap"]["points"]) for i, x in enumerate(recaps[2])}
    assert moves == {0: (1, 3, 0), 1: (2, 1, 2), 2: (2, 1, 2)}


def test_delete_student_removes_points_and_report_entry(client):
    th = make_teacher(client)
    other_t = make_teacher(client, "Andere")
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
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
    r = client.post("/api/teacher/courses", json={**END, "subject": "Englisch", "class_name": "7c"}, headers=th)
    assert r.status_code == 200 and r.json()["name"] == "Englisch 7c"  # name defaults to "Fach Klasse"
    cid = r.json()["id"]
    assert client.post("/api/teacher/courses", json={**END, "name": " "}, headers=th).status_code == 422
    r = client.put(f"/api/teacher/courses/{cid}",
                   json={**END, "name": "Englisch 7c (bili)", "subject": "Englisch", "class_name": "7c"}, headers=th)
    assert r.status_code == 200
    c = client.get(f"/api/teacher/courses/{cid}", headers=th).json()
    assert (c["name"], c["subject"], c["class_name"]) == ("Englisch 7c (bili)", "Englisch", "7c")
    listed = client.get("/api/teacher/courses", headers=th).json()[0]
    assert listed["subject"] == "Englisch" and listed["class_name"] == "7c"


def test_teacher_toggles_leaderboard(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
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
        # ending the lesson: idle state with the lesson summary and the general board
        tw.send_json({"cmd": "end"})
        st = recv_until(s1, lambda m: m.get("phase") == "idle")
        assert st["recap"]["points"] == 0 and st["recap"]["total"] == 1
        assert st["board"][0]["me"] is True and "dev" not in st["board"][0]


def test_board_updates_when_students_join_or_leave(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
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
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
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
    from app.maintenance import purge_old_sessions
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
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


def test_inactive_devices_are_deleted_after_a_year(client):
    from app.maintenance import purge_inactive_devices
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    old, fresh, in_lesson = (make_device(client, course["join_code"]) for _ in range(3))
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    with client.websocket_connect("/ws/student") as s1, \
            client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        s1.send_json({"auth": {"id": old["id"], "secret": old["secret"]}})
        tw.send_json({"auth": th["Authorization"][7:]})
        tw.send_json({"cmd": "start", "quick": "abcd"})
        q = recv_until(s1, lambda m: m.get("phase") == "open")
        s1.send_json({"cmd": "answer", "round_id": q["round"]["id"], "option": 0})
        recv_until(tw, lambda m: m.get("phase") == "closed")
        tw.send_json({"cmd": "end"})
        recv_until(tw, lambda m: m.get("type") == "ended")
    db = client.app.state.db
    long_ago = 366 * 86_400_000
    # `old` was last seen > 1 year ago; `in_lesson` never connected (counts from
    # registration) but sits in a running lesson; `fresh` is recent
    db.run("UPDATE devices SET last_seen=last_seen-?, created_at=created_at-? WHERE id=?",
           long_ago, long_ago, old["id"])
    db.run("UPDATE devices SET created_at=created_at-? WHERE id=?", long_ago, in_lesson["id"])
    assert purge_inactive_devices(db, keep={in_lesson["id"]}) == 1
    ids = {r["id"] for r in db.q("SELECT id FROM devices")}
    assert ids == {fresh["id"], in_lesson["id"]}
    assert db.one("SELECT COUNT(*) AS n FROM answers")["n"] == 0
    assert old["id"] not in db.one("SELECT participants FROM rounds")["participants"]
    assert db.one("SELECT 1 FROM enrollments WHERE device_id=?", old["id"]) is None
    report = client.get(f"/api/teacher/sessions/{sid}/report", headers=th).json()
    assert report["devices"] == [] and report["rounds"][0]["participants"] == 0
    # the deleted iPad is unknown now -> the app re-registers it
    r = client.post("/api/device/join", json={"id": old["id"], "secret": old["secret"],
                                              "code": course["join_code"]})
    assert r.status_code == 401
    assert purge_inactive_devices(db) == 1  # in_lesson, once it is no longer kept


def test_csv_uses_school_time_zone(client, monkeypatch):
    import datetime
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    with client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        tw.send_json({"auth": th["Authorization"][7:]})
        tw.send_json({"cmd": "start", "quick": "abcd"})
        recv_until(tw, lambda m: m.get("phase") == "open")
        tw.send_json({"cmd": "end"})
        recv_until(tw, lambda m: m.get("type") == "ended")
    # 23:30 UTC on 31 Dec = 00:30 on 1 Jan in Berlin
    utc = datetime.datetime(2026, 12, 31, 23, 30, tzinfo=datetime.timezone.utc)
    client.app.state.db.run("UPDATE sessions SET started_at=? WHERE id=?",
                            int(utc.timestamp() * 1000), sid)
    r = client.get(f"/api/teacher/sessions/{sid}/csv", headers=th)
    assert "2027-01-01" in r.headers["content-disposition"]


def test_admin_token_with_non_ascii_is_rejected(client):
    r = client.get("/api/admin/teachers", headers={"Authorization": "Bearer t\u00f6ken".encode("latin-1")})
    assert r.status_code == 401


def test_schema_is_created_once_and_foreign_databases_are_refused(tmp_path):
    import sqlite3
    from app.db import DB, SCHEMA_VERSION
    path = str(tmp_path / "new.db")
    db = DB(path)
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    db.run("INSERT INTO schools(name, language, created_at) VALUES('S', 'de', 0)")
    assert DB(path).one("SELECT name FROM schools")["name"] == "S"  # restart keeps the data

    old = str(tmp_path / "old.db")  # a database from before schema versions
    con = sqlite3.connect(old)
    con.execute("CREATE TABLE teachers(id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
    con.close()
    with pytest.raises(RuntimeError, match="no schema version"):
        DB(old)


def test_schools(client):
    h = admin(client)
    assert client.get("/api/admin/schools").status_code == 401
    assert client.post("/api/admin/schools", json={"name": "Goethe"}).status_code == 401
    assert client.get("/api/admin/schools", headers=h).json() == []
    # a teacher needs an existing school
    assert client.post("/api/admin/teachers", json={"name": "X"}, headers=h).status_code == 422
    assert client.post("/api/admin/teachers", json={"name": "X", "school_id": 99},
                       headers=h).status_code == 404

    goethe = client.post("/api/admin/schools", json={"name": " Goethe "}, headers=h).json()
    assert goethe["name"] == "Goethe"
    assert client.post("/api/admin/schools", json={"name": "goethe"}, headers=h).status_code == 409
    assert client.post("/api/admin/schools", json={"name": "   "}, headers=h).status_code == 422
    schiller = client.post("/api/admin/schools", json={"name": "Schiller"}, headers=h).json()

    th = make_teacher(client, "Frau A", school="Goethe")
    make_teacher(client, "Herr B", school="Schiller")
    me = client.get("/api/teacher/me", headers=th).json()
    assert me["school"] == "Goethe"
    teachers = client.get("/api/admin/teachers", headers=h).json()
    assert [(t["name"], t["school"]) for t in teachers] == [("Frau A", "Goethe"), ("Herr B", "Schiller")]
    schools = client.get("/api/admin/schools", headers=h).json()
    assert [(s["name"], s["teachers"]) for s in schools] == [("Goethe", 1), ("Schiller", 1)]

    # rename: the teacher sees the new name; names stay unique
    assert client.put(f"/api/admin/schools/{goethe['id']}", json={"name": "Schiller"},
                      headers=h).status_code == 409
    assert client.put(f"/api/admin/schools/{goethe['id']}", json={"name": "Goethe-Gymnasium"},
                      headers=h).status_code == 200
    assert client.put(f"/api/admin/schools/{goethe['id']}", json={"name": "Goethe-Gymnasium"},
                      headers=h).status_code == 200  # same name again is fine
    assert client.get("/api/teacher/me", headers=th).json()["school"] == "Goethe-Gymnasium"

    # only an empty school can be deleted
    assert client.delete(f"/api/admin/schools/{schiller['id']}", headers=h).status_code == 409
    tid = next(t["id"] for t in teachers if t["name"] == "Herr B")
    assert client.delete(f"/api/admin/teachers/{tid}", headers=h).status_code == 200
    assert client.delete(f"/api/admin/schools/{schiller['id']}", headers=h).status_code == 200
    assert client.delete(f"/api/admin/schools/{schiller['id']}", headers=h).status_code == 404
    assert [s["name"] for s in client.get("/api/admin/schools", headers=h).json()] == ["Goethe-Gymnasium"]


def test_language_per_school(client):
    h = admin(client)
    goethe = client.post("/api/admin/schools", json={"name": "Goethe"}, headers=h).json()
    assert goethe["language"] == "de"  # default: the installation's language
    river = client.post("/api/admin/schools", json={"name": "Riverside", "language": "en"},
                        headers=h).json()
    assert river["language"] == "en"
    assert client.post("/api/admin/schools", json={"name": "X", "language": "fr"},
                       headers=h).status_code == 422
    assert {s["name"]: s["language"] for s in client.get("/api/admin/schools", headers=h).json()} \
        == {"Goethe": "de", "Riverside": "en"}

    th_de = make_teacher(client, "Frau A", school="Goethe")
    th_en = make_teacher(client, "Ms B", school="Riverside")
    assert client.get("/api/teacher/me", headers=th_de).json()["lang"] == "de"
    assert client.get("/api/teacher/me", headers=th_en).json()["lang"] == "en"
    # API errors follow the language of the teacher's school
    assert client.get("/api/teacher/courses/999", headers=th_de).json()["detail"] == "Kurs nicht gefunden"
    assert client.get("/api/teacher/courses/999", headers=th_en).json()["detail"] == "Course not found"

    course = client.post("/api/teacher/courses", json={**END, "name": "Physics"}, headers=th_en).json()
    # without a signed-in user the page's X-Lang decides, else the default language
    d = make_device(client)
    body = {"id": d["id"], "secret": d["secret"], "code": "ZZZZ"}
    assert client.post("/api/device/join", json=body).json()["detail"] == "Diesen Kurs-Code gibt es nicht."
    assert client.post("/api/device/join", json=body, headers={"X-Lang": "en"}).json()["detail"] \
        == "This course code does not exist."
    # join link and manifest know the school of the course
    assert '<html lang="en">' in client.get(f"/join/{course['join_code']}").text
    assert '<html lang="de">' in client.get("/join/ZZZZ").text
    assert client.get(f"/manifest.webmanifest?join={course['join_code']}").json()["lang"] == "en"

    # a device that has not joined anything yet gets the default language, later its school's
    with client.websocket_connect("/ws/student") as s0:
        s0.send_json({"auth": {"id": d["id"], "secret": d["secret"]}})
        assert recv_until(s0, lambda m: m.get("type") == "state")["lang"] == "de"
    client.post("/api/device/join", json=dict(body, code=course["join_code"]))
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th_en).json()["session_id"]
    with client.websocket_connect("/ws/student") as s1, \
            client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        s1.send_json({"auth": {"id": d["id"], "secret": d["secret"]}})
        assert recv_until(s1, lambda m: m.get("phase") == "lobby")["lang"] == "en"
        tw.send_json({"auth": th_en["Authorization"][7:]})
        tw.send_json({"cmd": "start", "quick": "tf"})
        assert recv_until(tw, lambda m: m.get("phase") == "open")["round"]["options"] == ["True", "False"]
        tw.send_json({"cmd": "nonsense"})
        assert recv_until(tw, lambda m: m["type"] == "error")["message"] == "Unknown command."
        csv_en = client.get(f"/api/teacher/sessions/{sid}/csv", headers=th_en).content.decode("utf-8-sig")
        assert csv_en.startswith("Course,Date,Round,")

        # the admin switches the school to German: the running lesson follows at once
        assert client.put(f"/api/admin/schools/{river['id']}", json={"language": "de"},
                          headers=h).json()["language"] == "de"
        assert recv_until(s1, lambda m: m.get("lang") == "de")["phase"] == "open"
        tw.send_json({"cmd": "nonsense"})
        assert recv_until(tw, lambda m: m["type"] == "error")["message"] == "Unbekannter Befehl."
    # renaming alone keeps the language; a wrong language is refused
    r = client.put(f"/api/admin/schools/{river['id']}", json={"name": "Riverside High"}, headers=h).json()
    assert r == {"id": river["id"], "name": "Riverside High", "language": "de", "year_end": None}
    assert client.put(f"/api/admin/schools/{river['id']}", json={"language": "fr"},
                      headers=h).status_code == 422


def test_pages_use_default_language_and_admin_follows_x_lang(client):
    # no school known: German; the pages switch to their school's language themselves
    for path in ("/", "/join/ABCD", "/teacher", "/admin"):
        html = client.get(path).text
        assert '<html lang="de">' in html and "{{" not in html, path
    assert client.get("/manifest-teacher.webmanifest").json()["lang"] == "de"
    # the admin page has its own language (browser setting, sent as X-Lang)
    assert client.get("/api/admin/teachers").json()["detail"] == "Nicht autorisiert"
    assert client.get("/api/admin/teachers", headers={"X-Lang": "en"}).json()["detail"] == "Not authorized"
    assert client.get("/api/admin/teachers", headers={"X-Lang": "fr"}).json()["detail"] == "Nicht autorisiert"
    h = dict(admin(client), **{"X-Lang": "en"})
    r = client.post("/api/admin/schools", json={"name": " "}, headers=h)
    assert r.status_code == 422 and r.json()["detail"] == "Please enter a name."
    client.post("/api/admin/schools", json={"name": "Goethe"}, headers=h)
    r = client.post("/api/admin/schools", json={"name": "goethe"}, headers=h)
    assert r.json()["detail"] == "A school with this name already exists."
    r = client.post("/api/admin/schools", json={"name": "goethe"}, headers=admin(client))
    assert r.json()["detail"] == "Eine Schule mit diesem Namen gibt es schon."
    # there is no installation-wide language setting any more
    assert client.get("/api/admin/settings", headers=admin(client)).status_code == 404


def test_websocket_origin_size_and_rate_limits(client):
    from starlette.websockets import WebSocketDisconnect
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    d = make_device(client, course["join_code"])
    auth = {"auth": {"id": d["id"], "secret": d["secret"]}}

    # foreign Origin: refused during the handshake
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/student", headers={"origin": "https://evil.example"}):
            pass
    # own Origin (same host) is fine
    with client.websocket_connect("/ws/student", headers={"origin": "http://testserver"}) as ws:
        ws.send_json(auth)
        assert recv_until(ws, lambda m: m.get("type") == "state")

    def closed(ws):
        try:
            while True:
                ws.receive_json()
        except WebSocketDisconnect as e:
            return e.code

    # oversized message: connection is closed (1009)
    with client.websocket_connect("/ws/student") as ws:
        ws.send_json(auth)
        recv_until(ws, lambda m: m.get("type") == "state")
        ws.send_text("x" * (70 * 1024))
        assert closed(ws) == 1009
    # flooding: excess messages are dropped, persistent flooding closes (1008)
    with client.websocket_connect("/ws/student") as ws:
        ws.send_json(auth)
        recv_until(ws, lambda m: m.get("type") == "state")
        for _ in range(400):
            ws.send_json({"cmd": "ping"})
        assert closed(ws) == 1008


def test_abuse_limits_per_ip(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    limits = client.app.state.limits
    d = make_device(client, course["join_code"])

    # wrong course codes are counted; correct ones keep working until the cap is hit
    limits["bad_join"].limit = 3
    body = {"id": d["id"], "secret": d["secret"], "code": "ZZZZ"}
    assert [client.post("/api/device/join", json=body).status_code for _ in range(3)] == [404] * 3
    assert client.post("/api/device/join", json=body).status_code == 429
    good = dict(body, code=course["join_code"])
    assert client.post("/api/device/join", json=good).status_code == 429  # blocked for this IP for a while

    # wrong setup codes
    limits["bad_claim"].limit = 2
    limits["bad_claim"].events.clear()  # make_teacher already used one failed attempt
    assert [client.post("/api/teacher/claim", json={"code": "AAAA-AAAA"}).status_code for _ in range(2)] == [404, 404]
    assert client.post("/api/teacher/claim", json={"code": "AAAA-AAAA"}).status_code == 429

    # device registrations
    limits["new_device"].limit = 2
    limits["new_device"].events.clear()
    ok = [client.post("/api/device").status_code for _ in range(3)]
    assert ok == [200, 200, 429]


def _join(client, d, code):
    return client.post("/api/device/join", json={"id": d["id"], "secret": d["secret"], "code": code})


def test_join_limits_per_device_course_cap_and_lock(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    code = course["join_code"]

    # wrong codes: the device is blocked after 10 tries, other devices are not
    guesser, other = make_device(client), make_device(client)
    assert all(_join(client, guesser, "XXXX").status_code == 404 for _ in range(10))
    assert _join(client, guesser, "XXXX").status_code == 429
    assert _join(client, other, code).status_code == 200

    # teacher locks joining during a lesson: new students are refused, enrolled ones can re-join
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    with client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        tw.send_json({"auth": th["Authorization"][7:]})
        assert recv_until(tw, lambda m: m.get("type") == "state")["join_locked"] is False
        tw.send_json({"cmd": "lock"})
        assert recv_until(tw, lambda m: m.get("join_locked") is True)
        assert _join(client, make_device(client), code).status_code == 403
        assert _join(client, other, code).status_code == 200
        tw.send_json({"cmd": "lock", "lock": False})
        assert recv_until(tw, lambda m: m.get("join_locked") is False)
        assert _join(client, make_device(client), code).status_code == 200
        tw.send_json({"cmd": "end"})

    # course cap (3 devices enrolled so far: other + the one joined after unlocking)
    client.app.state.ctx.max_course_students = 3
    assert _join(client, make_device(client), code).status_code == 200
    assert _join(client, make_device(client), code).status_code == 403
    assert _join(client, other, code).status_code == 200  # already enrolled: still fine


def test_bulk_delete_students(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    devs = [make_device(client, course["join_code"]) for _ in range(3)]
    url = f"/api/teacher/courses/{course['id']}"
    assert client.post(f"{url}/devices/delete", json={"ids": "nope"}, headers=th).status_code == 422
    r = client.post(f"{url}/devices/delete", json={"ids": [devs[0]["id"], devs[1]["id"]]}, headers=th)
    assert r.status_code == 200 and r.json()["deleted"] == 2
    left = client.get(url, headers=th).json()["devices"]
    assert [d["id"] for d in left] == [devs[2]["id"]]


def test_one_lesson_per_teacher_and_idle_end(client):
    import asyncio
    th = make_teacher(client)
    a = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    b = client.post("/api/teacher/courses", json={**END, "name": "9b"}, headers=th).json()
    sa = client.post(f"/api/teacher/courses/{a['id']}/session", headers=th).json()["session_id"]
    assert client.post(f"/api/teacher/courses/{a['id']}/session", headers=th).json()["session_id"] == sa
    r = client.post(f"/api/teacher/courses/{b['id']}/session", headers=th)
    assert r.status_code == 409 and "9a" in r.json()["detail"]
    r = client.post(f"/api/teacher/courses/{b['id']}/session?stop_others=true", headers=th)
    assert r.status_code == 200
    live = client.app.state.live
    assert [s.course_id for s in live.sessions.values()] == [b["id"]]
    # automatic end after 2 hours without teacher activity
    s = next(iter(live.sessions.values()))
    assert asyncio.run(live.expire_sessions()) == 0
    s.last_teacher_activity -= 2 * 3600 * 1000 - 60_000  # idle for just under 2 h
    s.started_at -= 5 * 3600 * 1000                       # a long lesson alone is fine
    assert asyncio.run(live.expire_sessions()) == 0
    s.last_teacher_activity -= 120_000
    assert asyncio.run(live.expire_sessions()) == 1
    assert not live.sessions


def test_device_is_created_only_when_joining_first_course(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    code = course["join_code"]
    assert len(code) == 5 and code.isalpha() and code.isupper()  # 5 letters, no digits
    db = client.app.state.db
    count = lambda: db.one("SELECT COUNT(*) AS n FROM devices")["n"]
    n0 = count()
    client.get("/")
    assert count() == n0                                  # opening the start page creates nobody
    assert client.post("/api/device/join", json={"code": "ZZZZZ"}).status_code == 404
    assert count() == n0                                  # wrong code: still nobody
    r = client.post("/api/device/join", json={"code": code.lower()})
    assert r.status_code == 200 and count() == n0 + 1
    dev = r.json()["device"]
    assert dev["nickname"] and dev["emoji"]
    # with the returned identity the second join creates no second device
    r2 = client.post("/api/device/join", json={"id": dev["id"], "secret": dev["secret"], "code": code})
    assert r2.status_code == 200 and "device" not in r2.json() and count() == n0 + 1
    assert client.post("/api/device/join", json={"id": dev["id"], "secret": "bad", "code": code}).status_code == 401


def test_setup_page_rate_limits(client):
    limits = client.app.state.limits
    limits["claim_try"].events.clear(); limits["bad_claim"].events.clear(); limits["bad_claim_all"].events.clear()
    codes = [client.post("/api/teacher/claim", json={"code": "AAAA-BBBB"}).status_code for _ in range(6)]
    assert codes[:5] == [404] * 5 and codes[5] == 429   # 5 wrong codes per IP and hour
    limits["bad_claim"].events.clear(); limits["claim_try"].events.clear()
    limits["bad_claim_all"].limit = 3
    limits["bad_claim_all"].events.clear()
    assert [client.post("/api/teacher/claim", json={"code": "AAAA-BBBB"}).status_code for _ in range(4)] == [404, 404, 404, 429]


def test_students_connected_to_another_teachers_lesson(client):
    ta, tb = make_teacher(client, "Frau A"), make_teacher(client, "Herr B")
    ca = client.post("/api/teacher/courses", json={**END, "name": "7a"}, headers=ta).json()
    cb = client.post("/api/teacher/courses", json={**END, "name": "9b"}, headers=tb).json()
    d, e = make_device(client, ca["join_code"]), make_device(client, ca["join_code"])
    for dev in (d, e):
        assert _join(client, dev, cb["join_code"]).status_code == 200  # both are in both courses
    live = client.app.state.live
    start = lambda c, h, q="": client.post(f"/api/teacher/courses/{c['id']}/session{q}", headers=h)

    def sees(ws, course):
        return recv_until(ws, lambda m: m.get("type") == "state" and m.get("course") == course)

    for mode in ("without", "with"):
        sid_a = start(ca, ta).json()["session_id"]
        with client.websocket_connect("/ws/student") as s1:  # only d is connected
            s1.send_json({"auth": {"id": d["id"], "secret": d["secret"]}})
            sees(s1, "7a")
            # teacher B is told who sits in which other lesson (no device ids)
            r = client.get(f"/api/teacher/courses/{cb['id']}/busy-students", headers=tb)
            assert [(x["nickname"], x["course"], x["teacher"]) for x in r.json()] == [(d["nickname"], "7a", "Frau A")]
            assert "id" not in r.json()[0]
            assert start(cb, tb).status_code == 409           # must choose first
            sid_b = start(cb, tb, f"?busy={mode}").json()["session_id"]
            sa, sb = live.sessions[sid_a], live.sessions[sid_b]
            if mode == "without":
                assert d["id"] not in sb.enrolled and e["id"] in sb.enrolled
                assert d["id"] in sa.enrolled
            else:
                assert d["id"] in sb.enrolled and d["id"] not in sa.enrolled   # moved over
                sees(s1, "9b")
            # when the lesson the student is away from / moved from ... the other one ends, d is back
            ender = sa if mode == "without" else sb
            tok = ta if mode == "without" else tb
            sid_end = sid_a if mode == "without" else sid_b
            with client.websocket_connect(f"/ws/teacher/{sid_end}") as tw:
                tw.send_json({"auth": tok["Authorization"][7:]})
                recv_until(tw, lambda m: m.get("type") == "state")
                tw.send_json({"cmd": "end"})
                recv_until(tw, lambda m: m.get("type") == "ended")
            if mode == "without":
                assert d["id"] in sb.enrolled and not sb.excluded    # joins B now
                st = sees(s1, "9b")
                assert st["recap"]["id"] == sid_a                    # lesson summary of A comes first
            else:
                assert d["id"] in sa.enrolled and not sa.excluded    # back in A
                st = sees(s1, "7a")
                assert st["recap"]["id"] == sid_b                    # summary of B, then A's lobby
                assert st["recap"]["total"] == 0 and "points" in st["recap"]
        for sess in list(live.sessions.values()):
            asyncio.run(live.end_session(sess))


def test_frontend_version_reaches_student_page_and_state(client):
    import re as _re
    version = client.app.state.ctx.version
    assert _re.fullmatch(r"[0-9a-f]{12}", version)
    assert f'<meta name="wissma-version" content="{version}">' in client.get("/").text
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    d = make_device(client, course["join_code"])
    with client.websocket_connect("/ws/student") as s1:
        s1.send_json({"auth": {"id": d["id"], "secret": d["secret"]}})
        assert recv_until(s1, lambda m: m.get("type") == "state")["version"] == version


def test_admin_page_shows_version_even_when_logged_out(client):
    version = client.app.state.ctx.version
    html = client.get("/admin").text  # no token: the login screen is what the page shows
    assert f"<code>{version}</code>" in html and "{{VERSION}}" not in html


def test_admin_sees_whether_and_when_teacher_joined(client):
    sid = make_school(client)
    r = client.post("/api/admin/teachers", json={"name": "Herr Neu", "school_id": sid}, headers=admin(client))
    code = r.json()["setup"]["code"]
    row = lambda: next(t for t in client.get("/api/admin/teachers", headers=admin(client)).json()
                       if t["name"] == "Herr Neu")
    assert row()["joined_at"] is None and row()["last_active"] is None   # setup code not used yet
    token = client.post("/api/teacher/claim", json={"code": code}).json()["token"]
    joined = row()["joined_at"]
    assert joined and row()["last_active"] >= joined
    client.get("/api/teacher/me", headers={"Authorization": f"Bearer {token}"})
    assert row()["joined_at"] == joined and row()["last_active"] >= joined  # joined stays, activity moves


def test_wrong_join_codes_are_limited_over_all_addresses(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    limits = client.app.state.limits
    limits["bad_join_all"].limit = 3
    join = lambda code: client.post("/api/device/join", json={"code": code})
    # one wrong code typed again and again counts once (a class with a wrong code on the board)
    assert [join("AAAAA").status_code for _ in range(5)] == [404] * 5
    assert join("CCCCC").status_code == 404 and join("DDDDD").status_code == 404  # 3 different codes
    # the cap is full: this address sent wrong codes itself -> refused, even with the right code
    assert join(course["join_code"]).status_code == 429
    assert join("EEEEE").status_code == 429
    # an address without wrong codes this hour (another school) is NOT affected
    limits["bad_join_hour"].events.clear()
    assert join(course["join_code"]).status_code == 200
    # window over: the cap is empty again
    limits["bad_join_all"].seen.clear()
    assert join("FFFFF").status_code == 404


def test_admin_token_brute_force_is_limited(client, monkeypatch):
    limits = client.app.state.limits
    for k in ("bad_admin", "bad_admin_all"):
        limits[k].events.clear()
    limits["bad_admin"].limit = 3
    bad = lambda: client.get("/api/admin/schools", headers={"Authorization": "Bearer nope"}).status_code
    assert [bad() for _ in range(4)] == [401, 401, 401, 429]
    assert client.get("/api/admin/schools", headers=admin(client)).status_code == 429  # even the right token waits
    limits["bad_admin"].events.clear()
    assert client.get("/api/admin/schools", headers=admin(client)).status_code == 200
    # a self-chosen token must be long enough
    from app.maintenance import load_admin_token
    import pathlib
    monkeypatch.setenv("WISSMA_ADMIN_TOKEN", "short")
    with pytest.raises(SystemExit):
        load_admin_token(pathlib.Path("."))
    monkeypatch.setenv("WISSMA_ADMIN_TOKEN", "a-long-enough-token-123")
    assert load_admin_token(pathlib.Path(".")) == "a-long-enough-token-123"


def test_admin_overall_cap_does_not_lock_out_a_clean_address(client):
    limits = client.app.state.limits
    for k in ("bad_admin", "bad_admin_all"):
        limits[k].events.clear()
    limits["bad_admin_all"].limit = 2
    bad = lambda: client.get("/api/admin/schools", headers={"Authorization": "Bearer nope"}).status_code
    assert [bad(), bad()] == [401, 401]                       # overall cap is now full
    assert bad() == 429                                       # this address already failed: refused
    assert client.get("/api/admin/schools", headers=admin(client)).status_code == 429
    limits["bad_admin"].events.clear()                        # the real admin comes from a clean address
    assert client.get("/api/admin/schools", headers=admin(client)).status_code == 200


def test_admin_can_reset_all_limits(client):
    limits = client.app.state.limits
    limits["bad_join_all"].limit = 1
    client.post("/api/device/join", json={"code": "ZZZZZ"})                    # fills the overall cap
    assert client.post("/api/device/join", json={"code": "YYYYY"}).status_code == 429
    assert client.post("/api/admin/reset-limits").status_code == 401           # admin only
    assert client.post("/api/admin/reset-limits", headers=admin(client)).status_code == 200
    assert client.post("/api/device/join", json={"code": "YYYYY"}).status_code == 404  # blocks lifted


def test_new_name_reaches_every_leaderboard_at_once(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    a, b = make_device(client, course["join_code"]), make_device(client, course["join_code"])
    url = f"/api/teacher/courses/{course['id']}/devices/{a['id']}/reroll"
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    names = lambda st: {x["nickname"] for x in st["board"]}
    with client.websocket_connect("/ws/student") as sb, client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        sb.send_json({"auth": {"id": b["id"], "secret": b["secret"]}})
        assert a["nickname"] in names(recv_until(sb, lambda m: m.get("phase") == "lobby"))
        tw.send_json({"auth": th["Authorization"][7:]})
        # during the lesson: the other student's leaderboard shows the new name immediately
        new = client.post(url, headers=th).json()["nickname"]
        st = recv_until(sb, lambda m: m.get("board") and new in names(m))
        assert a["nickname"] not in names(st)
        # after the lesson: the waiting view's leaderboard (idle) is updated as well
        tw.send_json({"cmd": "end"})
        idle = recv_until(sb, lambda m: m.get("phase") == "idle")
        assert new in names(idle)
        new2 = client.post(url, headers=th).json()["nickname"]
        idle2 = recv_until(sb, lambda m: m.get("phase") == "idle" and m.get("board") and new2 in names(m))
        assert new not in names(idle2)


def test_board_toggle_only_between_questions_and_visible_after_the_lesson(client):
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    d = make_device(client, course["join_code"])
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    with client.websocket_connect("/ws/student") as s1, client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        s1.send_json({"auth": {"id": d["id"], "secret": d["secret"]}})
        recv_until(s1, lambda m: m.get("phase") == "lobby")
        tw.send_json({"auth": th["Authorization"][7:]})
        tw.send_json({"cmd": "board", "show": False})                   # hidden between questions: ok
        assert "board" not in recv_until(s1, lambda m: m.get("type") == "state")
        tw.send_json({"cmd": "start", "question": QUESTION, "duration": 60})
        recv_until(tw, lambda m: m.get("phase") == "open")
        tw.send_json({"cmd": "board", "show": True})                    # not while a question runs
        err = recv_until(tw, lambda m: m.get("type") == "error")
        assert err["message"] if "message" in err else True
        tw.send_json({"cmd": "close"})
        recv_until(tw, lambda m: m.get("phase") == "closed")
        # the leaderboard stays hidden for the students, but not after the lesson
        tw.send_json({"cmd": "end"})
        idle = recv_until(s1, lambda m: m.get("phase") == "idle")
        assert idle["board"][0]["me"] is True
        assert idle["recap"]["rank"] == 1



def test_course_end_date_is_required_and_deletes_the_course(client):
    from datetime import date, timedelta
    h = admin(client)
    school = make_school(client)
    th = make_teacher(client)
    today = date.today()
    # the end date is required, must be a real date and not in the past
    assert client.post("/api/teacher/courses", json={"name": "x"}, headers=th).status_code == 422
    for bad in ("2020-01-01", "2027-02-30", "kaputt"):
        assert client.post("/api/teacher/courses", json={"name": "x", "end_date": bad},
                           headers=th).status_code == 422
    # the school's date is only a suggestion (day + month, next occurrence), teachers choose freely
    assert client.get("/api/teacher/me", headers=th).json()["default_course_end"] is None
    assert client.put(f"/api/admin/schools/{school}", json={"year_end": "2000-07-31"},
                      headers=h).json()["year_end"] == "2000-07-31"
    assert client.put(f"/api/admin/schools/{school}", json={"language": "en"}, headers=h).json()["year_end"] == "2000-07-31"
    suggestion = client.get("/api/teacher/me", headers=th).json()["default_course_end"]
    assert suggestion[5:] == "07-31" and date.fromisoformat(suggestion) >= today
    from app.course_end import next_occurrence
    assert next_occurrence("2000-07-31", date(2026, 8, 1)) == "2027-07-31"
    assert next_occurrence("2000-07-31", date(2026, 7, 31)) == "2026-07-31"
    assert next_occurrence("2024-02-29", date(2026, 1, 1)) == "2026-02-28"

    day = today + timedelta(days=3)
    course = client.post("/api/teacher/courses", json={"name": "Englisch 9a", "end_date": day.isoformat()},
                         headers=th).json()
    empty = client.post("/api/teacher/courses", json={"name": "Leer", "end_date": "2099-07-31"}, headers=th).json()
    assert course["end_date"] == day.isoformat()
    assert client.put(f"/api/teacher/courses/{empty['id']}", json={"name": "Leer"}, headers=th).status_code == 422
    assert client.put(f"/api/teacher/courses/{empty['id']}", json={"name": "Leer", "end_date": "2098-07-31"},
                      headers=th).status_code == 200
    assert {c["name"]: c["end_date"] for c in client.get("/api/teacher/courses", headers=th).json()} == {
        "Englisch 9a": day.isoformat(), "Leer": "2098-07-31"}

    d1, d2 = make_device(client, course["join_code"]), make_device(client, course["join_code"])
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    with client.websocket_connect("/ws/student") as s1, client.websocket_connect("/ws/student") as s2, \
            client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        s1.send_json({"auth": {"id": d1["id"], "secret": d1["secret"]}})
        s2.send_json({"auth": {"id": d2["id"], "secret": d2["secret"]}})
        tw.send_json({"auth": th["Authorization"][7:]})
        recv_until(tw, lambda m: m.get("online") == 2)
        tw.send_json({"cmd": "start", "question": QUESTION, "duration": 60})
        for s, answer in ((s1, "Newton"), (s2, "Joule")):
            q = recv_until(s, lambda m: m.get("phase") == "open")
            s.send_json({"cmd": "answer", "round_id": q["round"]["id"],
                         "option": q["round"]["options"].index(answer)})
        recv_until(tw, lambda m: m.get("phase") == "closed")
        tw.send_json({"cmd": "reveal"})
        recv_until(s1, lambda m: m.get("phase") == "revealed")

        # on the end date itself nothing happens, even while a lesson runs
        assert asyncio.run(run_course_ends(client, day)) == 0
        assert len(client.get("/api/teacher/courses", headers=th).json()) == 2

        # the day after: the running lesson ends, the leaderboard is saved, the course is gone
        assert asyncio.run(run_course_ends(client, day + timedelta(days=1))) == 1
        recv_until(tw, lambda m: m.get("type") == "ended")
        idle = recv_until(s1, lambda m: m.get("phase") == "idle" and m["courses"] == [])
        assert "board" not in idle  # the last lesson's leaderboard is gone from the waiting screen

    assert [c["name"] for c in client.get("/api/teacher/courses", headers=th).json()] == ["Leer"]
    assert client.get(f"/api/teacher/sessions/{sid}/report", headers=th).status_code == 404
    boards = client.get("/api/teacher/year-boards", headers=th).json()
    assert [(b["course_name"], b["course_end"]) for b in boards] == [("Englisch 9a", day.isoformat())]
    assert [(r["rank"], r["nickname"], r["points"]) for r in boards[0]["rows"]] == [
        (1, d1["nickname"], 1), (2, d2["nickname"], 0)]
    assert "device" not in str(boards)
    other = make_teacher(client, "Herr Anders", school="Andere Schule")
    assert client.get("/api/teacher/year-boards", headers=other).json() == []

    # the iPads keep their identity and start at 0 in a new course with the same name
    new = client.post("/api/teacher/courses", json={"name": "Englisch 9a", "end_date": "2099-07-31"},
                      headers=th).json()
    assert client.post("/api/device/join", json={"id": d1["id"], "secret": d1["secret"],
                                                 "code": new["join_code"]}).status_code == 200
    client.post(f"/api/teacher/courses/{new['id']}/session", headers=th)
    with client.websocket_connect("/ws/student") as s1:
        s1.send_json({"auth": {"id": d1["id"], "secret": d1["secret"]}})
        assert recv_until(s1, lambda m: m.get("phase") == "lobby")["score"] == 0
    # removing the school default; deleting the teacher deletes the saved leaderboards
    assert client.put(f"/api/admin/schools/{school}", json={"year_end": None}, headers=h).json()["year_end"] is None
    tid = client.get("/api/admin/teachers", headers=h).json()[0]["id"]
    assert client.delete(f"/api/admin/teachers/{tid}", headers=h).status_code == 200


async def run_course_ends(client, today):
    from app.course_end import run_due_course_ends
    app = client.app
    return await run_due_course_ends(app.state.db, app.state.live, today)


# ---------------------------------------------------------------- AI question generation
AI_REPLY = ('{"questions": [{"text": "Einheit der Kraft?", "correct": "Newton", '
            '"wrong": ["Joule", "Watt", "Newton", "Joule"], "explanation": "1 N = 1 kg*m/s2"},'
            '{"text": "", "correct": "x", "wrong": ["y"]}, {"text": "Nur eine Antwort", "correct": "a", "wrong": []}]}')


def test_ai_questions_off_without_key(client, monkeypatch):
    monkeypatch.delenv("WISSMA_MISTRAL_API_KEY", raising=False)
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    h = make_teacher(client)
    assert client.get("/api/teacher/me", headers=h).json()["ai"] is False
    assert client.post("/api/teacher/ai/questions", json={"topic": "Kraft"}, headers=h).status_code == 404


def test_ai_questions_generate_clean_and_limit(client, monkeypatch):
    from app import ai
    monkeypatch.setenv("WISSMA_MISTRAL_API_KEY", "test-key")
    seen = {}

    def fake_call(messages):
        seen["messages"] = messages
        return AI_REPLY
    monkeypatch.setattr(ai, "_call", fake_call)
    h = make_teacher(client)
    assert client.get("/api/teacher/me", headers=h).json()["ai"] is True
    course = client.post("/api/teacher/courses", json={"subject": "Physik", "class_name": "7c", **END},
                         headers=h).json()
    r = client.post("/api/teacher/ai/questions", json={"topic": "Kraft", "count": 3, "course_id": course["id"]},
                    headers=h)
    assert r.status_code == 200, r.text
    qs = r.json()["questions"]
    # invalid entries dropped; the correct answer is first, duplicates removed
    assert qs == [{"text": "Einheit der Kraft?", "options": ["Newton", "Joule", "Watt"], "correct": 0,
                   "explanation": "1 N = 1 kg*m/s2"}]
    prompt = seen["messages"][1]["content"]
    assert "Physik" in prompt and "Klassenstufe 7" in prompt and "Kraft" in prompt
    # only course data and the request are sent, never the teacher's name
    assert "Frau Test" not in str(seen["messages"])
    # someone else's course is refused
    other = make_teacher(client, "Herr Anders")
    assert client.post("/api/teacher/ai/questions", json={"topic": "x", "course_id": course["id"]},
                       headers=other).status_code == 404
    # per-teacher hourly limit
    for _ in range(25):
        r = client.post("/api/teacher/ai/questions", json={"topic": "Kraft"}, headers=h)
        if r.status_code == 429:
            break
    assert r.status_code == 429


def test_ai_provider_errors_are_reported(client, monkeypatch):
    from app import ai
    monkeypatch.setenv("WISSMA_MISTRAL_API_KEY", "test-key")
    h = make_teacher(client)
    monkeypatch.setattr(ai, "_call", lambda m: "not json")
    assert client.post("/api/teacher/ai/questions", json={"topic": "x"}, headers=h).status_code == 502

    def busy(m):
        raise ai.AIError(429, "err.ai_busy")
    monkeypatch.setattr(ai, "_call", busy)
    assert client.post("/api/teacher/ai/questions", json={"topic": "x"}, headers=h).status_code == 429
