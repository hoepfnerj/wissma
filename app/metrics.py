"""Operational metrics: shown on the admin page (JSON) and exported for Prometheus (/metrics).

Both use `snapshot()`, so they always show the same numbers. The Prometheus text format is
written by hand (no extra dependency). Nothing personal is exported: no names, nicknames or ids.
"""

import os
import platform
import threading
import time

from .util import now_ms

DAY_MS = 86_400_000
CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


class Metrics:
    """Counters that only live in memory (they start at 0 with every server start, which is
    what Prometheus expects from a counter)."""

    def __init__(self):
        self.started_at = time.time()
        self.requests: dict[tuple[str, str], int] = {}        # (handler, status class) -> count
        self.durations: dict[str, list[float]] = {}           # handler -> [count, seconds]
        self.websockets = {"student": 0, "teacher": 0}         # connections accepted since start
        self.ai = {"ok": 0, "error": 0, "rate_limited": 0}     # question generation requests
        self.purged = {"devices": 0, "lessons": 0}             # deleted by the daily clean-up

    def observe_request(self, handler: str, status: int, seconds: float) -> None:
        key = (handler, f"{status // 100}xx")
        self.requests[key] = self.requests.get(key, 0) + 1
        d = self.durations.setdefault(handler, [0, 0.0])
        d[0] += 1
        d[1] += seconds


def _rss_bytes() -> int | None:
    try:  # Linux only
        with open("/proc/self/status", encoding="ascii") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError):
        pass
    return None


def _open_fds() -> int | None:
    try:
        return len(os.listdir("/proc/self/fd"))
    except OSError:
        return None


def _db_size(db) -> int | None:
    path = getattr(db, "path", ":memory:")
    if path == ":memory:":
        return None
    try:
        return sum(os.path.getsize(p) for p in (path, f"{path}-wal") if os.path.exists(p))
    except OSError:
        return None


def snapshot(ctx) -> dict:
    """All current values as one dict (JSON-serialisable)."""
    db, live, m = ctx.db, ctx.live, ctx.metrics
    now = now_ms()
    counts = db.one(
        "SELECT (SELECT COUNT(*) FROM schools) AS schools, "
        "(SELECT COUNT(*) FROM teachers WHERE active=1) AS teachers, "
        "(SELECT COUNT(*) FROM devices) AS students, "
        "(SELECT COUNT(*) FROM courses WHERE archived=0) AS courses, "
        "(SELECT COUNT(*) FROM question_sets) AS question_sets, "
        "(SELECT COUNT(*) FROM sessions) AS lessons, "
        "(SELECT COUNT(*) FROM rounds) AS rounds, "
        "(SELECT COUNT(*) FROM answers) AS answers")
    teacher_seen = "COALESCE(k.last_used, k.created_at)"
    activity = db.one(
        f"SELECT (SELECT MAX({teacher_seen}) FROM teacher_tokens k) AS last_teacher, "
        "(SELECT MAX(COALESCE(last_seen, created_at)) FROM devices) AS last_student, "
        "(SELECT MAX(started_at) FROM sessions) AS last_lesson, "
        f"(SELECT COUNT(DISTINCT k.teacher_id) FROM teacher_tokens k WHERE {teacher_seen} > ?) AS teachers_24h, "
        f"(SELECT COUNT(DISTINCT k.teacher_id) FROM teacher_tokens k WHERE {teacher_seen} > ?) AS teachers_7d, "
        "(SELECT COUNT(*) FROM devices WHERE COALESCE(last_seen, created_at) > ?) AS students_24h, "
        "(SELECT COUNT(*) FROM devices WHERE COALESCE(last_seen, created_at) > ?) AS students_7d",
        now - DAY_MS, now - 7 * DAY_MS, now - DAY_MS, now - 7 * DAY_MS)
    sessions = list(live.sessions.values())
    try:
        load = os.getloadavg()
    except (AttributeError, OSError):  # not available on Windows
        load = None
    return {
        "version": ctx.version,
        "python": platform.python_version(),
        "started_at": int(m.started_at),
        "uptime_seconds": int(time.time() - m.started_at),
        "counts": counts,
        "activity": activity,
        "live": {
            "lessons_running": len(sessions),
            "rounds_open": sum(1 for s in sessions if s.phase == "open"),
            "students_connected": sum(1 for socks in live.students.values() if socks),
            "teacher_connections": sum(len(s.teachers) for s in sessions),
        },
        "server": {
            "memory_bytes": _rss_bytes(),
            "cpu_seconds": round(time.process_time(), 2),
            "threads": threading.active_count(),
            "open_fds": _open_fds(),
            "load": list(load) if load else None,
            "db_bytes": _db_size(db),
        },
        "ai": {"enabled": ctx.ai_enabled(), **m.ai},
        "prometheus": bool(os.environ.get("WISSMA_METRICS_TOKEN")),
        "websockets": dict(m.websockets),
        "purged": dict(m.purged),
    }


# ---------------------------------------------------------------- Prometheus text format
def _esc(v: str) -> str:
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _fmt(name: str, labels: dict | None, value: float) -> str:
    lab = "{" + ",".join(f'{k}="{_esc(v)}"' for k, v in labels.items()) + "}" if labels else ""
    return f"{name}{lab} {value:g}" if isinstance(value, float) else f"{name}{lab} {value}"


def render(ctx) -> str:
    s, m = snapshot(ctx), ctx.metrics
    out: list[str] = []

    def metric(name: str, kind: str, help_: str, samples: list[tuple[dict | None, float | int | None]]) -> None:
        samples = [(lab, v) for lab, v in samples if v is not None]
        if not samples:
            return
        out.append(f"# HELP {name} {help_}")
        out.append(f"# TYPE {name} {kind}")
        out.extend(_fmt(name, lab, v) for lab, v in samples)

    c, a, lv, sv = s["counts"], s["activity"], s["live"], s["server"]
    metric("wissma_build_info", "gauge", "Version of the running frontend/app build.",
           [({"version": s["version"], "python": s["python"]}, 1)])
    metric("wissma_start_time_seconds", "gauge", "Start time of the server as Unix time.", [(None, s["started_at"])])
    metric("wissma_uptime_seconds", "gauge", "Seconds since the server started.", [(None, s["uptime_seconds"])])
    metric("wissma_schools", "gauge", "Number of schools.", [(None, c["schools"])])
    metric("wissma_teachers", "gauge", "Number of active teachers.", [(None, c["teachers"])])
    metric("wissma_students", "gauge", "Number of registered student devices.", [(None, c["students"])])
    metric("wissma_courses", "gauge", "Number of courses.", [(None, c["courses"])])
    metric("wissma_db_rows", "gauge", "Rows stored per kind of data.",
           [({"table": k}, c[k]) for k in ("question_sets", "lessons", "rounds", "answers")])
    metric("wissma_lessons_running", "gauge", "Lessons running right now.", [(None, lv["lessons_running"])])
    metric("wissma_rounds_open", "gauge", "Questions currently open for answers.", [(None, lv["rounds_open"])])
    metric("wissma_students_connected", "gauge", "Student devices connected right now.", [(None, lv["students_connected"])])
    metric("wissma_teacher_connections", "gauge", "Teacher live views connected right now.", [(None, lv["teacher_connections"])])
    metric("wissma_last_activity_timestamp_seconds", "gauge", "Last activity as Unix time (0 = never).",
           [({"kind": k}, (a[f"last_{k}"] or 0) / 1000) for k in ("teacher", "student", "lesson")])
    metric("wissma_active_users", "gauge", "Users active within the window.",
           [({"role": r, "window": w}, a[f"{r}s_{w}"]) for r in ("teacher", "student") for w in ("24h", "7d")])
    metric("wissma_websocket_connections_total", "counter", "WebSocket connections accepted since start.",
           [({"role": r}, n) for r, n in m.websockets.items()])
    metric("wissma_http_requests_total", "counter", "HTTP requests by route and status class.",
           [({"handler": h, "status": st}, n) for (h, st), n in sorted(m.requests.items())])
    for kind, idx in (("count", 0), ("sum", 1)):
        name = f"wissma_http_request_duration_seconds_{kind}"
        metric(name, "counter", f"HTTP request duration, {kind}.",
               [({"handler": h}, d[idx]) for h, d in sorted(m.durations.items())])
    metric("wissma_ai_requests_total", "counter", "Question generation requests by result.",
           [({"result": r}, n) for r, n in m.ai.items()])
    metric("wissma_purged_total", "counter", "Rows deleted by the daily clean-up since start.",
           [({"kind": k}, n) for k, n in m.purged.items()])
    metric("wissma_db_size_bytes", "gauge", "Size of the database file including the WAL.", [(None, sv["db_bytes"])])
    metric("wissma_process_resident_memory_bytes", "gauge", "Resident memory of the server process.", [(None, sv["memory_bytes"])])
    metric("wissma_process_cpu_seconds_total", "counter", "CPU time used by the server process.", [(None, sv["cpu_seconds"])])
    metric("wissma_process_threads", "gauge", "Threads of the server process.", [(None, sv["threads"])])
    metric("wissma_process_open_fds", "gauge", "Open file descriptors (sockets included).", [(None, sv["open_fds"])])
    if sv["load"]:
        metric("wissma_system_load", "gauge", "Host load average.",
               [({"period": p}, v) for p, v in zip(("1m", "5m", "15m"), sv["load"])])
    return "\n".join(out) + "\n"

