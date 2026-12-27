"""Prometheus endpoint and the admin status numbers."""

import base64
import re

import pytest

from test_flow import END, admin, client, make_device, make_teacher, recv_until  # noqa: F401

TOKEN = "metrics-token-1234567890"
LINE = re.compile(r'^[a-zA-Z_:][a-zA-Z0-9_:]*(\{([a-zA-Z_][a-zA-Z0-9_]*="[^"]*"(,|(?=\})))*\})? [-+0-9.eE]+$')


def basic(user, password):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def value(text, name):
    m = re.search(rf"^{re.escape(name)} (\S+)$", text, re.M)
    return float(m.group(1)) if m else None


def test_metrics_endpoint_is_off_without_a_token(client, monkeypatch):  # noqa: F811
    monkeypatch.delenv("WISSMA_METRICS_TOKEN", raising=False)
    assert client.get("/metrics").status_code == 404
    assert client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 404


def test_metrics_need_the_token_bearer_or_basic(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("WISSMA_METRICS_TOKEN", TOKEN)
    r = client.get("/metrics")
    assert r.status_code == 401 and "Basic" in r.headers["www-authenticate"]
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/metrics", headers=basic("prometheus", "wrong")).status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Basic !!!not-base64"}).status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer t\u00f6ken".encode("latin-1")}).status_code == 401
    # the admin token does not open it
    assert client.get("/metrics", headers=admin(client)).status_code == 401
    ok1 = client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"})
    ok2 = client.get("/metrics", headers=basic("anything", TOKEN))
    assert ok1.status_code == ok2.status_code == 200
    assert ok1.headers["content-type"].startswith("text/plain; version=0.0.4")


def test_metrics_wrong_tokens_are_limited_per_address(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("WISSMA_METRICS_TOKEN", TOKEN)
    codes = {client.get("/metrics", headers={"Authorization": "Bearer nope"}).status_code for _ in range(25)}
    assert codes == {401, 429}
    # blocked even with the right token until the block is lifted
    assert client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 429
    client.post("/api/admin/reset-limits", headers=admin(client))
    assert client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200


def test_metrics_content(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("WISSMA_METRICS_TOKEN", TOKEN)
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    dev = make_device(client, course["join_code"])
    client.get("/api/teacher/me", headers=th)
    sid = client.post(f"/api/teacher/courses/{course['id']}/session", headers=th).json()["session_id"]
    auth = {"Authorization": f"Bearer {TOKEN}"}
    with client.websocket_connect("/ws/student") as s1, client.websocket_connect(f"/ws/teacher/{sid}") as tw:
        s1.send_json({"auth": {"id": dev["id"], "secret": dev["secret"]}})
        tw.send_json({"auth": th["Authorization"][7:]})
        recv_until(s1, lambda m: m.get("phase") == "lobby")
        text = client.get("/metrics", headers=auth).text
        assert value(text, "wissma_lessons_running") == 1
        assert value(text, "wissma_students_connected") == 1
        assert value(text, "wissma_teacher_connections") == 1
    text = client.get("/metrics", headers=auth).text
    assert value(text, "wissma_students_connected") == 0
    assert value(text, "wissma_uptime_seconds") >= 0
    assert value(text, "wissma_teachers") == 1 and value(text, "wissma_students") == 1
    assert value(text, "wissma_courses") == 1 and value(text, "wissma_schools") == 1
    assert 'wissma_active_users{role="student",window="24h"} 1' in text
    assert 'wissma_websocket_connections_total{role="student"} 1' in text
    assert 'wissma_http_requests_total{handler="/api/teacher/me",status="2xx"} 1' in text
    assert 'wissma_last_activity_timestamp_seconds{kind="teacher"}' in text
    # valid exposition format, and nothing personal in it
    for line in text.splitlines():
        assert line.startswith("# ") or LINE.match(line), line
    assert dev["nickname"] not in text and dev["id"] not in text and "Frau Test" not in text


def test_short_metrics_token_is_refused_at_startup(tmp_path, monkeypatch):
    from app.main import create_app
    monkeypatch.setenv("WISSMA_METRICS_TOKEN", "short")
    with pytest.raises(SystemExit, match="too short"):
        create_app(db_path=str(tmp_path / "t.db"), admin_token="admin-test-token")


def test_admin_status_numbers(client, monkeypatch):  # noqa: F811
    monkeypatch.delenv("WISSMA_METRICS_TOKEN", raising=False)
    assert client.get("/api/admin/metrics").status_code == 401
    th = make_teacher(client)
    course = client.post("/api/teacher/courses", json={**END, "name": "9a"}, headers=th).json()
    make_device(client, course["join_code"])
    client.get("/api/teacher/me", headers=th)
    s = client.get("/api/admin/metrics", headers=admin(client)).json()
    assert s["uptime_seconds"] >= 0 and s["started_at"] > 0 and s["version"]
    assert s["counts"]["teachers"] == 1 and s["counts"]["students"] == 1 and s["counts"]["schools"] == 1
    assert s["activity"]["last_teacher"] and s["activity"]["last_student"]
    assert s["activity"]["students_24h"] == 1 and s["activity"]["teachers_24h"] == 1
    assert s["live"]["lessons_running"] == 0 and s["live"]["students_connected"] == 0
    assert s["prometheus"] is False and s["ai"]["enabled"] in (True, False)
    assert s["server"]["threads"] >= 1 and s["server"]["db_bytes"] > 0
