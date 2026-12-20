"""Lesson report: the business logic behind the report page and CSV export."""

import json

from fastapi import HTTPException

from .context import AppContext
from .live import LETTERS


def build_report(ctx: AppContext, t: dict, session_id: int) -> dict:
    """Per-round statistics and per-student answers of one lesson (owned by teacher `t`)."""
    db, live = ctx.db, ctx.live
    s = db.one("SELECT s.*, c.name AS course, c.archived AS course_archived FROM sessions s JOIN courses c "
               "ON c.id=s.course_id WHERE s.id=? AND s.teacher_id=?", session_id, t["id"])
    if not s:
        raise HTTPException(404, ctx.t("err.lesson_not_found", t["lang"]))
    rounds = db.q("SELECT * FROM rounds WHERE session_id=? ORDER BY idx", session_id)
    answers = db.q("SELECT a.* FROM answers a JOIN rounds r ON r.id=a.round_id "
                   "WHERE r.session_id=?", session_id)
    by_round: dict[int, dict[str, dict]] = {}
    for a in answers:
        by_round.setdefault(a["round_id"], {})[a["device_id"]] = a

    live_s = live.sessions.get(session_id)
    dev_ids: set[str] = set()
    for r in rounds:
        parts = set(json.loads(r["participants"]))
        if r["closed_at"] is None and live_s:  # round still running
            lr = next((x for x in live_s.rounds if x.id == r["id"]), None)
            parts = set(lr.participants) if lr else parts
        parts |= set(by_round.get(r["id"], {}))
        r["_parts"] = parts
        dev_ids |= parts
    names = {}
    if dev_ids:
        marks = ",".join("?" * len(dev_ids))
        for d in db.q(f"SELECT id, nickname, emoji FROM devices WHERE id IN ({marks})",
                      *dev_ids):
            names[d["id"]] = d

    out_rounds = []
    for r in rounds:
        q = json.loads(r["question"])
        ans = by_round.get(r["id"], {})
        counts = [0] * len(q["options"])
        for a in ans.values():
            if 0 <= a["option_idx"] < len(counts):
                counts[a["option_idx"]] += 1
        correct = q.get("correct")
        out_rounds.append({
            "id": r["id"], "idx": r["idx"], "kind": q["kind"], "text": q["text"],
            "options": q["options"], "correct": correct,
            "explanation": q.get("explanation", ""), "opened_at": r["opened_at"],
            "counts": counts, "answered": len(ans), "participants": len(r["_parts"]),
            "correct_count": None if correct is None
            else sum(1 for a in ans.values() if a["option_idx"] == correct),
            "no_answer": sorted(names[d]["nickname"] for d in r["_parts"] - set(ans)
                                if d in names),
        })

    devices = []
    for d in sorted(dev_ids, key=lambda x: names.get(x, {}).get("nickname", "")):
        cells = []
        for r, orr in zip(rounds, out_rounds):
            if d not in r["_parts"]:
                cells.append(None)
                continue
            a = by_round.get(r["id"], {}).get(d)
            cells.append({
                "answer": LETTERS[a["option_idx"]] if a else None,
                "ok": None if (not a or orr["correct"] is None)
                else a["option_idx"] == orr["correct"],
                "seconds": round((a["answered_at"] - r["opened_at"]) / 1000, 1) if a else None,
            })
        n = names.get(d, {"nickname": "?", "emoji": ""})
        devices.append({"nickname": n["nickname"], "emoji": n["emoji"], "cells": cells})

    return {"id": s["id"], "course": s["course"], "teacher": t["name"],
            "course_id": None if s["course_archived"] else s["course_id"],
            "started_at": s["started_at"], "ended_at": s["ended_at"],
            "rounds": out_rounds, "devices": devices}
