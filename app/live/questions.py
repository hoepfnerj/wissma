"""Validation of questions the teacher starts as a round."""

from collections.abc import Callable

from .models import LiveError


def make_live_question(m: dict, t: Callable[[str], str]) -> dict:
    """`t` translates into the language of the lesson's school."""
    quick = m.get("quick")
    if quick == "abcd":
        return {"kind": "abcd", "text": str(m.get("text") or "")[:2000],
                "options": ["A", "B", "C", "D"], "correct": None, "explanation": ""}
    if quick == "tf":
        return {"kind": "tf", "text": str(m.get("text") or "")[:2000],
                "options": [t("tf.true"), t("tf.false")], "correct": None, "explanation": ""}

    q = m.get("question")
    if not isinstance(q, dict):
        raise LiveError(t("live.no_question"))
    text = str(q.get("text") or "").strip()[:2000]
    raw = q.get("options") or []
    correct_raw = q.get("correct")
    options, correct = [], None
    for i, o in enumerate(raw if isinstance(raw, list) else []):
        o = str(o or "").strip()[:500]
        if not o:
            continue
        if i == correct_raw:
            correct = len(options)
        options.append(o)
    if not text:
        raise LiveError(t("live.no_text"))
    if not 2 <= len(options) <= 6:
        raise LiveError(t("live.option_count"))
    if correct is None:
        raise LiveError(t("live.no_correct"))
    out = {"kind": "set", "text": text, "options": options, "correct": correct,
           "explanation": str(q.get("explanation") or "").strip()[:3000],
           # last question of the set: its reveal shows the final leaderboard
           "last": bool(m.get("last"))}
    src = m.get("source")
    if isinstance(src, dict):
        try:
            out["source"] = {"set_id": int(src["set_id"]), "index": int(src["index"])}
        except (KeyError, TypeError, ValueError):
            pass
    return out
