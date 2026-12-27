"""Creates the README screenshots (docs/) in German and English.

Starts the server on a temp DB, sets up a school (language de / en), a course
and a question set through the API, plays one round with two student "iPads"
in headless Edge/Chrome and saves the teacher and the student view after the
reveal as docs/teacher-live.<lang>.png and docs/student-ipad.<lang>.png.

Run:  .venv/Scripts/python tests/make_screenshots.py
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import json
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import e2e_browser as e2e  # noqa: E402

DOCS = e2e.ROOT / "docs"

CONTENT = {
    "de": {
        "school": "Goethe-Gymnasium", "teacher": "Frau Neumann", "subject": "Physik", "klass": "9a",
        "set": "Mechanik",
        "q": {"text": "Was ist die Einheit der Kraft?", "options": ["Newton", "Joule", "Watt", "Pascal"],
              "correct": 0, "explanation": "1 N = 1 kg·m/s². Joule ist die Einheit der Energie."},
        "q2": {"text": "Welcher Planet ist der Sonne am nächsten?", "options": ["Merkur", "Venus", "Mars"],
               "correct": 0, "explanation": ""},
        "wrong": "Joule", "right": "Newton",
    },
    "en": {
        "school": "Lincoln High School", "teacher": "Ms Neumann", "subject": "Physics", "klass": "9a",
        "set": "Mechanics",
        "q": {"text": "What is the unit of force?", "options": ["Newton", "Joule", "Watt", "Pascal"],
              "correct": 0, "explanation": "1 N = 1 kg·m/s². The joule is the unit of energy."},
        "q2": {"text": "Which planet is closest to the sun?", "options": ["Mercury", "Venus", "Mars"],
               "correct": 0, "explanation": ""},
        "wrong": "Joule", "right": "Newton",
    },
}


def one_language(cdp, lang):
    c = CONTENT[lang]
    adm = lambda method, path, body=None: e2e.http(method, path, body, e2e.ADMIN)  # noqa: E731
    school = adm("POST", "/api/admin/schools", {"name": c["school"], "language": lang})
    teacher = adm("POST", "/api/admin/teachers", {"name": c["teacher"], "school_id": school["id"]})
    token = e2e.http("POST", "/api/teacher/claim", {"code": teacher["setup"]["code"], "label": "docs"})["token"]
    course = e2e.http("POST", "/api/teacher/courses",
                      {"name": f"{c['subject']} {c['klass']}", "subject": c["subject"], "class_name": c["klass"],
                       "end_date": "2099-07-31"}, token)
    e2e.http("POST", "/api/teacher/sets", {"title": c["set"], "course_id": course["id"],
                                           "lesson_date": time.strftime("%Y-%m-%d"),
                                           "questions": [c["q"], c["q2"]]}, token)
    sid = e2e.http("POST", f"/api/teacher/courses/{course['id']}/session", {}, token)["session_id"]

    studs = []
    for i in range(2):
        p = e2e.Page(cdp, f"student{i}-{lang}", 820, 1180, mobile=True)
        p.goto(f"/join/{course['join_code']}")
        p.click("#modal [data-close]")  # the recovery code shown after the first join
        studs.append(p)
    t = e2e.Page(cdp, f"teacher-{lang}", 1280, 860)
    t.goto("/teacher")
    t.js(f"localStorage.setItem('wissma.teacher.token', {json.dumps(token)}); "
         f"localStorage.setItem('wissma.lang.teacher', {json.dumps(lang)})")
    t.goto(f"/teacher#/live/{sid}")
    t.cdp.call("Page.reload", session=t.s)
    t.wait("!!document.querySelector('#conn') && document.querySelectorAll('.qrow').length===2", 15)
    t.wait("document.querySelector('#conn').innerText.includes('2')")
    for p in studs:
        p.wait("!!document.querySelector('#board li.me')", 15)
    t.click("#current [data-next]")
    for p in studs:
        p.wait("document.querySelectorAll('.opt').length===4")
    studs[0].js(f"[...document.querySelectorAll('.opt')].find(b=>b.innerText.includes({json.dumps(c['right'])})).click()")
    studs[1].js(f"[...document.querySelectorAll('.opt')].find(b=>b.innerText.includes({json.dumps(c['wrong'])})).click()")
    t.wait("document.querySelector('.round-over.all') !== null")
    t.click("[data-reveal]")
    studs[0].wait("!!document.querySelector('.result') && !!document.querySelector('.explanation')")
    t.wait("document.querySelector('[data-next], [data-show-next]') !== null")
    time.sleep(0.8)
    t.shot(f"teacher-live.{lang}")
    studs[0].shot(f"student-ipad.{lang}")


def main():
    DOCS.mkdir(exist_ok=True)
    e2e.SCREENS = DOCS
    browser = e2e.find_browser()
    tmp = tempfile.mkdtemp()
    env = dict(os.environ, WISSMA_DB=os.path.join(tmp, "docs.db"), WISSMA_ADMIN_TOKEN=e2e.ADMIN)
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory",
                               "--port", str(e2e.PORT), "--log-level", "warning"], cwd=e2e.ROOT, env=env)
    prof = tempfile.mkdtemp()
    br = subprocess.Popen([browser, "--headless=new", f"--remote-debugging-port={e2e.DEBUG_PORT}",
                           f"--user-data-dir={prof}", "--no-first-run", "--disable-gpu", "about:blank"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                ws_url = json.loads(urllib.request.urlopen(
                    f"http://127.0.0.1:{e2e.DEBUG_PORT}/json/version").read())["webSocketDebuggerUrl"]
                e2e.http("GET", "/manifest.webmanifest")
                break
            except Exception:
                time.sleep(0.2)
        cdp = e2e.CDP(ws_url)
        for lang in ("de", "en"):
            one_language(cdp, lang)
        print(f"screenshots in {DOCS}")
    finally:
        br.terminate()
        server.terminate()
        br.wait(10)
        server.wait(10)
        shutil.rmtree(prof, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
