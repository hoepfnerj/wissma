"""Question generation with the Mistral API (optional).

Enabled by setting WISSMA_MISTRAL_API_KEY (or MISTRAL_API_KEY). Only the topic, subject, grade and the
teacher's extra instructions are sent, never student data. Uses the standard library
(urllib in a worker thread) so no extra dependency is needed.
"""

import asyncio
import json
import logging
import os
import urllib.error
import urllib.request

log = logging.getLogger("wissma")

API_URL = os.environ.get("WISSMA_MISTRAL_URL", "https://api.mistral.ai/v1/chat/completions")
MODEL = os.environ.get("WISSMA_MISTRAL_MODEL", "mistral-small-latest")
TIMEOUT = 60  # seconds
MAX_QUESTIONS = 30

PROMPTS = {
    "de": ("Du bist eine erfahrene Lehrkraft und schreibst Multiple-Choice-Fragen für den Unterricht. "
           "Schreibe auf Deutsch. Jede Frage hat genau eine richtige und 2 bis 5 plausible falsche "
           "Antworten, die typische Denkfehler aufgreifen. Alle Antworten sind etwa gleich lang. "
           "Die Fragen müssen fachlich korrekt sein; erfinde keine Fakten. "
           "Formeln schreibst du in LaTeX zwischen Dollarzeichen ($x^2$, eigene Zeile: $$...$$); "
           "in JSON muss jeder Backslash doppelt geschrieben werden (\"$\\\\frac{a}{b}$\")."),
    "en": ("You are an experienced teacher writing multiple-choice questions for class. Write in "
           "English. Each question has exactly one correct answer and 2 to 5 plausible wrong ones "
           "that reflect typical misconceptions. All answers are about the same length. The "
           "questions must be factually correct; do not invent facts. Write formulas in LaTeX "
           "between dollar signs ($x^2$, own line: $$...$$); in JSON every backslash must be "
           "doubled (\"$\\\\frac{a}{b}$\")."),
}
FORMAT = ('Antworte ausschließlich mit JSON der Form {"questions": [{"text": "...", "correct": "...", '
          '"wrong": ["...", "..."], "explanation": "kurze Erklärung"}]}. '
          'Reply with JSON only, in exactly that shape.')


class AIError(Exception):
    """Generation failed; `status` is the HTTP status to report."""

    def __init__(self, status: int, key: str):
        super().__init__(key)
        self.status, self.key = status, key


def api_key() -> str:
    return os.environ.get("WISSMA_MISTRAL_API_KEY") or os.environ.get("MISTRAL_API_KEY") or ""


def enabled() -> bool:
    return bool(api_key())


def build_messages(lang: str, subject: str, grade: str, topic: str, count: int, extra: str) -> list[dict]:
    en = lang == "en"
    parts = [f"Create {count} multiple-choice questions" if en else f"Erstelle {count} Multiple-Choice-Fragen"]
    if subject:
        parts.append(f"for the subject {subject}" if en else f"für das Fach {subject}")
    if topic:
        parts.append(f"on the topic: {topic}" if en else f"zum Thema: {topic}")
    if grade:
        parts.append(f"for grade {grade}" if en else f"für die Klassenstufe {grade}")
    user = " ".join(parts) + "."
    if extra:
        user += f"\n\n{'Additional instructions' if en else 'Weitere Anweisungen'}: {extra}"
    return [{"role": "system", "content": f"{PROMPTS.get(lang, PROMPTS['de'])}\n\n{FORMAT}"},
            {"role": "user", "content": user}]


def _call(messages: list[dict]) -> str:
    body = json.dumps({"model": MODEL, "messages": messages, "temperature": 0.7,
                       "response_format": {"type": "json_object"}}).encode()
    req = urllib.request.Request(API_URL, data=body, method="POST", headers={
        "Authorization": f"Bearer {api_key()}",
        "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = json.load(resp)
        return data["choices"][0]["message"]["content"]
    except urllib.error.HTTPError as e:
        detail = e.read(500).decode("utf-8", "replace") if hasattr(e, "read") else ""
        log.warning("Mistral API returned HTTP %s: %s", e.code, detail)
        # 429 = rate limit of the account reached; everything else (401 bad key, 5xx ...) is a provider problem
        if e.code == 429:
            raise AIError(429, "err.ai_busy") from None
        if e.code in (401, 402, 403):  # bad key, no plan/budget, no access: the admin must fix it
            raise AIError(502, "err.ai_config") from None
        raise AIError(502, "err.ai_failed") from None
    except (urllib.error.URLError, TimeoutError, OSError, KeyError, IndexError, ValueError) as e:
        log.warning("Mistral API call failed: %r", e)
        raise AIError(502, "err.ai_failed") from None


def parse_questions(content: str) -> list[dict]:
    """Model output -> questions in the stored format (`options[correct]` is the right answer).
    Invalid entries are dropped; the teacher reviews the rest anyway."""
    try:
        raw = json.loads(content)
        items = raw["questions"] if isinstance(raw, dict) else raw
    except (ValueError, KeyError, TypeError):
        log.warning("Mistral reply is not the expected JSON: %.300r", content)
        raise AIError(502, "err.ai_failed") from None
    out = []
    for q in items if isinstance(items, list) else []:
        if not isinstance(q, dict):
            continue
        text, correct = str(q.get("text") or "").strip(), str(q.get("correct") or "").strip()
        wrong = [str(w).strip() for w in q.get("wrong") or [] if str(w).strip()] \
            if isinstance(q.get("wrong"), list) else []
        wrong = [w for i, w in enumerate(wrong) if w != correct and w not in wrong[:i]][:5]
        if text and correct and wrong:
            out.append({"text": text[:2000], "options": [correct[:500]] + [w[:500] for w in wrong],
                        "correct": 0, "explanation": str(q.get("explanation") or "").strip()[:3000]})
    if not out:
        log.warning("Mistral reply had no usable questions: %.300r", content)
        raise AIError(502, "err.ai_failed")
    return out[:MAX_QUESTIONS]


async def generate(lang: str, subject: str, grade: str, topic: str, count: int, extra: str) -> list[dict]:
    content = await asyncio.to_thread(_call, build_messages(lang, subject, grade, topic, count, extra))
    return parse_questions(content)
