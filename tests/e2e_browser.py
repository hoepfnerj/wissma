"""Browser end-to-end check with headless Edge/Chrome via the DevTools protocol.

Starts the server on a temp DB, opens one teacher and two student "iPads"
(separate browser contexts = separate storage), plays through a lesson,
saves screenshots to tests/screens/ and fails on any JS error.

Run:  .venv/Scripts/python tests/e2e_browser.py
"""

import base64
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import socket
import urllib.request

from websockets.sync.client import connect

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCREENS = ROOT / "tests" / "screens"


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


PORT = free_port()
DEBUG_PORT = free_port()
BASE = f"http://127.0.0.1:{PORT}"
ADMIN = "e2e-admin-token-0123456789"
def find_browser():
    """Chromium-based browser: $WISSMA_BROWSER (full path) or the first one found on PATH."""
    explicit = os.environ.get("WISSMA_BROWSER")
    if explicit:
        return explicit
    for name in ("msedge", "microsoft-edge", "chrome", "google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("no Edge/Chrome/Chromium found: set WISSMA_BROWSER to its executable path")


def http(method, path, body=None, token=None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=None if body is None else json.dumps(body).encode())
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


class CDP:
    def __init__(self, ws_url):
        self.ws = connect(ws_url, max_size=50_000_000)
        self.n = 0
        self.errors = []

    def call(self, method, params=None, session=None):
        self.n += 1
        msg = {"id": self.n, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        self.ws.send(json.dumps(msg))
        while True:
            m = json.loads(self.ws.recv())
            self._event(m)
            if m.get("id") == self.n:
                if "error" in m:
                    raise RuntimeError(f"{method}: {m['error']}")
                return m.get("result", {})

    def _event(self, m):
        meth = m.get("method")
        if meth == "Runtime.exceptionThrown":
            d = m["params"]["exceptionDetails"]
            self.errors.append(f"EXCEPTION {d.get('exception', {}).get('description') or d.get('text')}")
        elif meth == "Runtime.consoleAPICalled" and m["params"]["type"] == "error":
            self.errors.append("CONSOLE " + " ".join(str(a.get("value", a.get("description"))) for a in m["params"]["args"]))
        elif meth == "Log.entryAdded" and m["params"]["entry"]["level"] == "error":
            e = m["params"]["entry"]
            if "favicon" not in e.get("url", ""):
                self.errors.append(f"LOG {e['text']} {e.get('url', '')}")


class Page:
    def __init__(self, cdp, name, width=1180, height=820, mobile=False):
        self.cdp, self.name = cdp, name
        ctx = cdp.call("Target.createBrowserContext")["browserContextId"]
        tid = cdp.call("Target.createTarget", {"url": "about:blank", "browserContextId": ctx})["targetId"]
        self.s = cdp.call("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
        for d in ("Page.enable", "Runtime.enable", "Log.enable"):
            cdp.call(d, session=self.s)
        cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": height,
                                                        "deviceScaleFactor": 1, "mobile": mobile}, session=self.s)

    def goto(self, url):
        self.cdp.call("Page.navigate", {"url": BASE + url}, session=self.s)
        time.sleep(0.8)

    def js(self, expr):
        # Wrap in a block so `const` declarations don't leak between calls;
        # a trailing expression statement still provides the completion value.
        r = self.cdp.call("Runtime.evaluate", {"expression": "{" + expr + "\n}", "awaitPromise": True,
                                               "returnByValue": True}, session=self.s)
        if "exceptionDetails" in r:
            raise RuntimeError(f"[{self.name}] {expr}: {r['exceptionDetails']}")
        return r["result"].get("value")

    def wait(self, expr, timeout=8):
        end = time.time() + timeout
        while time.time() < end:
            if self.js(expr):
                return
            time.sleep(0.15)
        raise AssertionError(f"[{self.name}] timeout waiting for: {expr}\n"
                             f"url={self.js('location.href')}\nerrors={self.cdp.errors}\n"
                             f"{self.js('document.body.innerText')[:800]}")

    def click(self, selector):
        self.wait(f"!!document.querySelector({json.dumps(selector)})")
        self.js(f"document.querySelector({json.dumps(selector)}).click()")
        time.sleep(0.25)

    def shot(self, label):
        time.sleep(0.4)
        data = self.cdp.call("Page.captureScreenshot", {"format": "png"}, session=self.s)["data"]
        (SCREENS / f"{label}.png").write_bytes(base64.b64decode(data))


def main():
    browser = find_browser()
    if not browser:
        sys.exit("No Edge/Chrome found")
    SCREENS.mkdir(parents=True, exist_ok=True)
    global DB_FILE
    tmp = tempfile.mkdtemp()
    DB_FILE = os.path.join(tmp, "e2e.db")
    env = dict(os.environ, WISSMA_DB=DB_FILE, WISSMA_ADMIN_TOKEN=ADMIN)
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory",
                               "--port", str(PORT), "--log-level", "warning"], cwd=ROOT, env=env)
    prof = tempfile.mkdtemp()
    br = subprocess.Popen([browser, "--headless=new", f"--remote-debugging-port={DEBUG_PORT}",
                           f"--user-data-dir={prof}", "--no-first-run", "--disable-gpu",
                           "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                ws_url = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{DEBUG_PORT}/json/version").read())["webSocketDebuggerUrl"]
                http("GET", "/manifest.webmanifest")
                break
            except Exception:
                time.sleep(0.2)
        run(CDP(ws_url))
    finally:
        br.terminate()
        server.terminate()
        br.wait(10)
        server.wait(10)
        shutil.rmtree(prof, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)


DB_FILE = None


def run(cdp):
    # --- admin creates teacher (through the admin UI)
    adm = Page(cdp, "admin", 900, 700)
    adm.goto("/admin")
    adm.js(f"document.querySelector('#loginForm input').value={json.dumps(ADMIN)}")
    adm.click("#loginForm button")
    adm.wait("!document.querySelector('#main').classList.contains('hidden')")
    # a teacher needs a school: the teacher section appears only once one exists
    adm.wait("document.querySelector('#teacherSection').classList.contains('hidden')")
    adm.shot("01_admin_no_school")
    adm.js("document.querySelector('#newSchool input').value='Goethe-Gymnasium'")
    adm.click("#newSchool button")
    adm.wait("!document.querySelector('#teacherSection').classList.contains('hidden')")
    adm.wait("document.querySelector('#newTeacher select').selectedOptions[0]?.text === 'Goethe-Gymnasium'")
    adm.js("document.querySelector('#newTeacher input').value='Frau Neumann'")
    adm.click("#newTeacher button")
    adm.wait("!!document.querySelector('#setup .code')")
    adm.shot("01_admin")
    link = adm.js("document.querySelector('#setup a').getAttribute('href')")
    # copy icon next to the setup link copies the full link
    adm.js("window.__clip = null; navigator.clipboard.writeText = async (x) => { window.__clip = x; }")
    adm.click("#setup .copy-join")
    adm.wait("window.__clip !== null && document.body.innerText.includes('Link kopiert')")
    assert adm.js("window.__clip") == adm.js("document.querySelector('#setup a').href")

    # the school dropdown filters the teacher table
    teacher_rows = "document.querySelectorAll('#teachers tr[style] td:first-child')"
    adm.js("document.querySelector('#newSchool input').value='Schiller-Realschule'")
    adm.click("#newSchool button")  # the new school gets selected -> it has no teachers yet
    adm.wait("document.querySelector('#newTeacher select').selectedOptions[0]?.text === 'Schiller-Realschule'")
    adm.wait(f"{teacher_rows}.length === 0 && document.querySelector('#teachers').innerText.includes('Noch keine')")
    adm.js("""{ const s = document.querySelector('#newTeacher select');
      s.value = [...s.options].find(o => o.text === 'Goethe-Gymnasium').value;
      s.dispatchEvent(new Event('change')); }""")
    adm.wait(f"{teacher_rows}.length === 1 && {teacher_rows}[0].innerText === 'Frau Neumann'")
    # the setup-code box of the last teacher disappears with the school change ...
    adm.wait("!document.querySelector('#setup .code')")
    # ... and when another school is created
    adm.js("document.querySelector('[data-code]').click()")  # show a setup code again
    adm.wait("!!document.querySelector('#setup .code')")
    adm.js("document.querySelector('#newSchool input').value='Humboldt-Schule'")
    adm.click("#newSchool button")
    adm.wait("document.querySelector('#newTeacher select').selectedOptions[0]?.text === 'Humboldt-Schule'")
    assert adm.js("document.querySelector('#setup').innerHTML") == ""
    adm.js("""{ const s = document.querySelector('#newTeacher select');
      s.value = [...s.options].find(o => o.text === 'Goethe-Gymnasium').value;
      s.dispatchEvent(new Event('change')); }""")
    adm.wait(f"{teacher_rows}.length === 1")

    # --- teacher claims the setup link
    t = Page(cdp, "teacher", 1280, 860)
    t.goto(link.replace(BASE, ""))
    t.wait("!!document.querySelector('#setupForm')")
    t.click("#setupForm button")
    t.wait("document.body.innerText.includes('Kurse')")
    t.wait("document.querySelector('#school').textContent === 'Goethe-Gymnasium'")
    token = t.js("localStorage.getItem('wissma.teacher.token')")

    # course + question set (set via text mode of the editor)
    # course via the dialog: subject + class, name follows automatically
    t.click("[data-act=new-course]")
    t.wait("!!document.querySelector('#modal [name=subject]')")
    t.js("""{ const f = document.querySelector('#modal form');
      f.subject.value = 'Physik'; f.subject.dispatchEvent(new Event('input'));
      f.class_name.value = '9a'; f.class_name.dispatchEvent(new Event('input'));
      f.end_date.value = '2099-07-31'; }""")
    assert t.js("document.querySelector('#modal [name=name]').value") == "Physik 9a"
    t.shot("01a_new_course_dialog")
    t.click("#modal button.primary")
    t.wait("location.hash.startsWith('#/course/')")
    t.wait("!!document.querySelector('[data-course-meta]')")
    assert t.js("document.querySelector('[data-course-meta]').textContent") == "Physik · Klasse 9a"
    course = next(c for c in http("GET", "/api/teacher/courses", None, token) if c["name"] == "Physik 9a")
    assert course["subject"] == "Physik" and course["class_name"] == "9a"
    t.goto("/teacher#/")
    # an older set of the same course (must NOT be preselected later)
    http("POST", "/api/teacher/sets", {"title": "Alte Stunde", "questions": [
        {"text": "Alt?", "options": ["ja", "nein"], "correct": 0}],
        "course_id": course["id"], "lesson_date": "2026-01-15"}, token)
    # create today's set via "+ Fragensammlung" on the course card
    t.cdp.call("Page.reload", session=t.s)
    time.sleep(0.8)
    t.click(f"[data-new-set='{course['id']}']")
    t.wait("!!document.querySelector('#modal form')")
    t.js("document.querySelector('#modal [name=title]').value='Mechanik'")
    import datetime
    if datetime.date.today().weekday() < 5:
        t.click("#modal [data-pick-day]")  # first working-day button = today
        assert t.js("document.querySelector('#modal [data-pick-day]').textContent") == "Heute"
        assert t.js("document.querySelectorAll('#modal [data-pick-day]').length") == 5
        assert t.js("document.querySelector('#modal [data-pick-day].active') !== null")
    else:  # weekend: no "today" button, set the field directly
        t.js("document.querySelector('#modal [name=date]').value=new Date().toLocaleDateString('sv-SE')")
    t.shot("01b_new_set_dialog")
    t.click("#modal button.primary")
    t.wait("location.hash.startsWith('#/set/')")
    s = {"id": int(t.js("location.hash.split('/').pop()"))}
    t.wait("document.querySelector('#date') && document.querySelector('#date').value.length===10")
    if datetime.date.today().weekday() < 5:  # on weekends there is no "today" button
        assert t.js("document.querySelector('.editor-top.meta [data-pick-day].active') !== null")
    assert t.js("document.querySelector('.crumbs').innerText").replace("\n", " ").split() == \
        ["Übersicht", "›", "Physik", "9a", "›", "Mechanik"]
    t.shot("01c_editor_top")
    # "Generate with AI": dialog asks topic/count/extras; subject and grade come from the course
    t.js("window.__clip = null; navigator.clipboard.writeText = async (x) => { window.__clip = x; }")
    t.click("[data-act=prompt]")
    t.js("const f=document.querySelector('#modal form'); f.topic.value='Newton'; f.count.value='7'; f.extra.value='eher schwer'; f.requestSubmit()")
    t.wait("document.querySelector('#modal [data-copy]') !== null")
    t.click("#modal [data-copy]")
    t.wait("window.__clip !== null")
    prompt = t.js("window.__clip")
    assert "Erstelle 7 Multiple-Choice-Fragen für das Fach Physik zum Thema: Newton für die Klassenstufe 9." in prompt, prompt[:120]
    assert "Weitere Anweisungen: eher schwer" in prompt
    t.click("#modal [data-x]")
    t.click("[data-mode=text]")
    src = ("? Was ist die Einheit der Kraft?\n+ Newton\n- Joule\n- Watt\n- Pascal\n"
           "> 1 N = 1 kg·m/s². Joule ist die Einheit der Energie.\n\n"
           "Welcher Planet ist der Sonne am nächsten?\n+ Merkur\n- Venus\n- Mars\n\n"
           "? Unvollständige Frage\n- nur falsch")
    t.js(f"const a=document.querySelector('#src'); a.value={json.dumps(src)}; a.dispatchEvent(new Event('input'))")
    t.wait("document.querySelector('#parseInfo').innerText.includes('3 Fragen')")
    t.shot("02_editor_text")
    t.click("[data-mode=form]")
    t.wait("document.querySelectorAll('.qcard').length===3")
    # keyboard-first: Enter on the last field creates a new question
    t.js("const f=[...document.querySelectorAll('[data-f]')].pop(); f.focus();"
         "f.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}))")
    t.wait("document.querySelectorAll('.qcard').length===4")
    for value in ["Neue Frage per Tastatur", "richtig", "falsch 1", "falsch 2"]:
        t.js(f"const x=document.activeElement; x.value={json.dumps(value)}; x.dispatchEvent(new Event('input',{{bubbles:true}}));"
             "x.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}))")
    assert t.js("document.activeElement.dataset.k") == "3"  # focus moved to 3rd wrong answer
    t.shot("03_editor_form")
    t.wait("document.querySelector('#saveState').innerText.includes('Gespeichert')")
    saved = http("GET", f"/api/teacher/sets/{s['id']}", token=token)
    assert len(saved["questions"]) == 4, saved
    assert saved["questions"][1]["options"][0] == "Merkur"
    assert saved["questions"][3]["options"] == ["richtig", "falsch 1", "falsch 2"]
    assert saved["course_id"] == course["id"] and saved["lesson_date"]

    # formulas (KaTeX): the editor preview appears only for questions that contain a formula
    card4 = "document.querySelectorAll('.qcard')[3]"
    set_text = (f"const x={card4}.querySelector('[data-f=text]'); x.value=%s;"
                "x.dispatchEvent(new Event('input',{bubbles:true}))")
    assert t.js(f"{card4}.querySelector('[data-preview]').hidden")
    t.js(set_text % json.dumps("Was ist $$\\frac{1}{2}$$ plus $x^2$? Kostet $5 und $6"))
    t.wait(f"!{card4}.querySelector('[data-preview]').hidden "
           f"&& {card4}.querySelectorAll('[data-preview] .katex').length === 2")
    assert "Kostet $5 und $6" in t.js(f"{card4}.querySelector('[data-preview] .q').innerText")
    t.js(f"{card4}.querySelector('[data-preview]').scrollIntoView({{block:'center'}})")
    time.sleep(0.5)
    t.shot("03a_editor_math_preview")
    t.js(set_text % json.dumps("Neue Frage per Tastatur"))
    t.wait(f"{card4}.querySelector('[data-preview]').hidden")
    t.wait("document.querySelector('#saveState').innerText.includes('Gespeichert')")

    # copy the set to another course (9a -> 9b) via the editor dialog
    course_b = http("POST", "/api/teacher/courses", {"name": "Physik 9b", "end_date": "2099-07-31"}, token)
    t.cdp.call("Page.reload", session=t.s)
    time.sleep(0.8)
    t.click("[data-act=copy]")
    t.wait("!!document.querySelector('#modal [name=course]')")
    assert t.js("document.querySelector('#modal [name=course]').value") == str(course_b["id"])
    t.click("#modal [data-pick-day]")
    t.shot("03c_copy_dialog")
    t.click("#modal button.primary")
    t.wait(f"location.hash !== '#/set/{s['id']}'")
    copy_id = int(t.js("location.hash.split('/').pop()"))
    copied = http("GET", f"/api/teacher/sets/{copy_id}", token=token)
    assert copied["course_id"] == course_b["id"] and copied["title"] == "Mechanik"
    assert len(copied["questions"]) == 4

    # a course ending within two weeks is flagged on the dashboard tile and on its page
    import datetime
    soon = http("POST", "/api/teacher/courses", {"name": "Bald weg",
                "end_date": (datetime.date.today() + datetime.timedelta(days=5)).isoformat()}, token)
    t.goto("/teacher#/")
    t.wait("document.querySelectorAll('.course-card').length>=3")
    cards = t.js("[...document.querySelectorAll('.course-card')].map(c=>[c.querySelector('h3').textContent, !!c.querySelector('.ending-soon')])")
    assert sorted(cards) == [["Bald weg", True], ["Physik 9a", False], ["Physik 9b", False]], cards
    t.goto(f"/teacher#/course/{soon['id']}")
    t.wait("!!document.querySelector('.ending-soon')")
    assert "in 5 Tagen" in t.js("document.querySelector('.ending-soon').innerText")
    t.goto(f"/teacher#/course/{course['id']}")
    t.wait("!!document.querySelector('#courseTabs')")
    assert t.js("document.querySelector('.ending-soon')") is None
    http("DELETE", f"/api/teacher/courses/{soon['id']}", token=token)  # keep later steps unchanged

    # course page: sets sorted by date, today's highlighted
    t.goto(f"/teacher#/course/{course['id']}")
    t.wait("document.querySelectorAll('.list-item').length>=2")
    titles = t.js("[...document.querySelectorAll('a.list-item strong')].map(x=>x.textContent)")
    assert titles[:2] == ["Mechanik", "Alte Stunde"], titles
    assert t.js("document.querySelector('.list-item.today strong').textContent") == "Mechanik"
    t.shot("03b_course_page")

    # --- two student iPads join via link
    studs = []
    for i in range(2):
        p = Page(cdp, f"student{i}", 820, 1180, mobile=True)
        p.goto(f"/join/{course['join_code']}")
        p.wait("document.body.innerText.includes('Warte auf deine Lehrkraft')")
        studs.append(p)
    # right after the first join the student sees the recovery code
    code_re = "/^[A-Z0-9]{4}-[A-Z0-9]{4}$/.test((document.querySelector('#recoveryCode')||{}).textContent||'')"
    studs[0].wait(code_re)
    code = studs[0].js("document.querySelector('#recoveryCode').textContent")
    studs[0].shot("04a_student_recovery_code")
    for p in studs:
        p.click("#modal [data-close]")
    studs[0].shot("04_student_idle")
    # the web app's data is gone (reinstalled): start page -> sign in with the code -> same nickname
    nick = studs[0].js("document.querySelector('h1').textContent")
    studs[0].js("localStorage.clear()")
    studs[0].goto("/")
    studs[0].click("[data-act=restore]")
    studs[0].js(f"const f = document.querySelector('#restoreForm'); f.code.value = {json.dumps(code.lower())}; f.requestSubmit()")
    studs[0].wait(f"(document.querySelector('h1')||{{}}).textContent === {json.dumps(nick)} && document.body.innerText.includes('Warte auf deine Lehrkraft')")

    # course page: "Neuer Name" keeps the join tab open
    t.goto(f"/teacher#/course/{course['id']}")
    t.cdp.call("Page.reload", session=t.s)  # same URL as before -> force reload
    time.sleep(0.8)
    t.wait("document.querySelectorAll('tr[data-row]').length===2")
    t.click("[data-tab=join]")
    before = t.js("document.querySelector('[data-name-cell]').textContent")
    t.click("[data-reroll]")
    t.wait("document.querySelector('#modal').innerText.includes('wirklich ändern')")
    t.click("#modal [data-ok]")
    t.wait(f"document.querySelector('[data-name-cell]').textContent !== {json.dumps(before)}")
    assert t.js("document.querySelector('[data-panel=join]').hidden") is False

    # --- teacher starts lesson
    t.goto("/teacher#/")
    t.wait("!!document.querySelector('[data-start]')")
    t.shot("05_dashboard")
    assert "läuft" not in t.js("document.body.innerText")
    # dropdown with today's set preselected
    assert t.js(f"document.querySelector('[data-setpick=\"{course['id']}\"]').value") == str(s["id"])
    # course 9b: choose "keine Fragensammlung" -> lesson starts without a set
    t.js(f"const p=document.querySelector('[data-setpick=\"{course_b['id']}\"]'); p.value='';"
         "p.dispatchEvent(new Event('change',{bubbles:true}))")
    t.click(f"[data-start='{course_b['id']}']")
    t.wait("location.hash.startsWith('#/live/')")
    t.wait("document.querySelector('#setSel') && document.querySelector('#courseName').textContent.startsWith('Physik 9b (Code ')")
    time.sleep(0.5)
    assert t.js("document.querySelector('#setSel').value") == ""
    assert t.js("document.querySelector('#conn').classList.contains('none')") is True
    t.shot("06b_live_no_devices")
    assert "Wähle oben eine Fragensammlung" in t.js("document.querySelector('#qlist').innerText")
    t.click("[data-act=end]")
    t.click("#modal [data-ok]")
    t.wait("location.hash.startsWith('#/report/')")
    t.goto("/teacher#/")
    t.wait("!!document.querySelector('[data-start]')")
    t.click("[data-start]")
    t.wait("!!document.querySelector('#conn') && document.querySelector('#conn').innerText.includes('2 verbunden')")
    for p in studs:
        p.wait("document.body.innerText.includes('Verbunden – warte auf erste Frage')")
        assert p.js("document.querySelector('.pulse')") is None  # no animation while waiting
    # today's set of this course is preselected automatically
    t.wait("document.querySelectorAll('.qrow').length===4")
    assert t.js("document.querySelector('#setSel').value") == str(s["id"])
    t.shot("06_live_lobby")
    assert t.js("document.querySelector('#courseName').textContent").endswith(f"(Code {course['join_code']})")
    # the leaderboard is visible on the iPads by default; with 0 points there is no "Platz 1"
    t.wait("document.querySelector('#boardBtn').textContent.includes('ausblenden')")
    for p in studs:
        p.wait("!!document.querySelector('#board li.me')")
        assert p.js("document.querySelector('#board .board-me')") is None
    studs[0].shot("06b_student_lobby_board")
    # teacher hides / shows it again
    t.click("#boardBtn")
    for p in studs:
        p.wait("document.querySelector('#board') === null")
    t.click("#boardBtn")
    for p in studs:
        p.wait("!!document.querySelector('#board li.me')")
    assert "Noch nicht gestartet" in t.js("document.querySelector('#current').innerText")
    assert "(Frage 1/4)" in t.js("document.querySelector('#current .q').innerText")

    # round 1: prepared question
    t.click("#current [data-next]")
    for p in studs:
        p.wait("document.querySelectorAll('.opt').length===4")
    studs[0].shot("07_student_question")
    t.shot("08_live_open")
    assert t.js("document.querySelector('.opts-plain .is-correct').textContent").strip().endswith('Newton')
    assert t.js("document.querySelector('#current .ok-mark')") is None  # no '✓ richtig' label while running
    studs[0].js("[...document.querySelectorAll('.opt')].find(b=>b.innerText.includes('Newton')).click()")
    studs[0].wait("document.body.innerText.includes('Antwort gespeichert')")
    studs[0].shot("09_student_answered")
    t.wait("document.querySelector('#current').innerText.includes('1 / 2')")
    studs[1].js("[...document.querySelectorAll('.opt')].find(b=>b.innerText.includes('Joule')).click()")
    t.wait("document.querySelector('#current').textContent.includes('beendet')")
    t.wait("document.querySelector('.round-over.all') !== null")
    studs[0].wait("document.querySelector('.closed-banner') !== null")
    assert "Alle haben geantwortet" in studs[0].js("document.querySelector('.closed-banner').textContent")
    studs[0].shot("10b_student_closed")
    t.shot("10_live_closed")
    assert t.js("document.querySelectorAll('[data-reveal]').length") == 1
    assert "Auflösen + Erklärung" not in t.js("document.body.innerText")
    t.click("[data-reveal]")
    for p in studs:
        p.wait("!!document.querySelector('.result')")
    studs[0].shot("11_student_correct")
    t.wait("document.querySelector('#current').textContent.includes('aufgelöst')")
    t.shot("11b_live_revealed")
    studs[1].shot("12_student_wrong")
    assert "Richtig" in studs[0].js("document.body.innerText")
    assert "Leider falsch" in studs[1].js("document.body.innerText")
    assert "Erklärung" in studs[1].js("document.body.innerText")
    # no points in the header; the board shows the rank only to students with points
    for p in studs:
        assert "Punkt" not in p.js("document.querySelector('.top').textContent")

    # "Nächste Frage" only shows a preview; "Frage starten" starts round 2
    # after the round the preview REPLACES the result in the main panel
    t.click("#current [data-show-next]")
    t.wait("document.querySelector('#current .not-started') !== null")
    assert "Welcher Planet" in t.js("document.querySelector('#current').innerText")
    assert "Newton" not in t.js("document.querySelector('#current').innerText")  # old result gone
    assert t.js("document.querySelector('#preview').classList.contains('hidden')") is True
    t.shot("11c_live_next_preview")
    # picking the next question after a reveal sends the iPads back to the waiting view
    for p in studs:
        p.wait("document.body.innerText.includes('warte auf nächste Frage')")
    time.sleep(0.5)
    assert "Frage 2" not in studs[0].js("document.body.innerText")
    t.click("#current [data-next]")
    for p in studs:
        p.wait("document.body.innerText.includes('Frage 2')")
    # default duration 1 minute; pause freezes the time on all iPads, again -> continue
    assert t.js("document.querySelector('#duration').value") == "60"
    t.click("#pauseBtn")
    for p in studs:
        p.wait("!!document.querySelector('.paused-tag')")
    t.wait("document.querySelector('#pauseBtn').textContent.includes('Weiter')")
    frozen = studs[0].js("document.querySelector('#timer').textContent")
    time.sleep(1.2)
    assert studs[0].js("document.querySelector('#timer').textContent") == frozen
    studs[0].shot("09c_student_paused")
    t.shot("09d_live_paused")
    t.click("#pauseBtn")
    for p in studs:
        p.wait("document.querySelector('.paused-tag') === null")
    # clicking a question in the list only previews it – nothing starts
    t.click("[data-qi='3']")
    t.wait("!document.querySelector('#preview').classList.contains('hidden')")
    assert "Neue Frage per Tastatur" in t.js("document.querySelector('#preview').innerText")
    # correct answer only highlighted, no "✓ richtig" label
    assert t.js("document.querySelector('#preview .ok-mark')") is None
    assert t.js("document.querySelectorAll('#preview .is-correct').length") == 1
    time.sleep(0.5)
    assert "Frage 3" not in studs[0].js("document.body.innerText")
    t.shot("09b_live_preview")
    # "Frage starten" in the preview force-starts it (round 2 is closed)
    t.click("#preview [data-next]")
    for p in studs:
        p.wait("document.body.innerText.includes('Frage 3') && document.body.innerText.includes('Neue Frage per Tastatur')")
    t.wait("document.querySelector('#preview').classList.contains('hidden')")
    # last question of the set: answer, close, reveal -> final leaderboard below the answers
    studs[0].js("[...document.querySelectorAll('.opt')].find(b=>b.innerText.includes('richtig')).click()")
    studs[1].js("[...document.querySelectorAll('.opt')].find(b=>b.innerText.includes('falsch 1')).click()")
    t.wait("document.querySelector('#current [data-reveal]') !== null")
    t.click("[data-reveal]")
    # the leaderboard is only shown while waiting, never during a question or its reveal
    for p in studs:
        p.wait("document.body.innerText.includes('Richtig') || document.body.innerText.includes('Leider falsch')")
        assert p.js("document.querySelector('#board')") is None

    # regression: a question previewed in the list must not cover the result of a spontaneous
    # round (it hid the reveal button)
    t.click("[data-qi='0']")
    t.wait("document.querySelector('#current').classList.contains('not-started-card')")
    # quick A-D round
    t.click("[data-quick=abcd]")
    for p in studs:
        p.wait("document.body.innerText.includes('Frage 4') && document.querySelectorAll('.opt').length===4")
    studs[1].shot("13_student_quick")
    # the right answer can be chosen right away, while the round runs; the leaderboard button waits
    t.wait("!!document.querySelector('#current [data-mark]')")
    assert t.js("document.querySelector('#boardBtn').disabled") is True
    t.click("#current [data-mark='2']")
    studs[0].click(".opt.c2")
    studs[1].click(".opt.c1")
    t.wait("document.querySelector('#current').textContent.includes('beendet')")
    assert t.js("document.querySelector('#boardBtn').disabled") is False
    assert t.js("document.querySelector('#current .bar.selected')?.dataset.mark") == "2"  # kept after closing
    t.shot("14_live_quick_mark")
    assert t.js("document.querySelector('#current').classList.contains('not-started-card')") is False
    t.wait("document.querySelector('#current [data-reveal]') !== null")
    t.click("[data-reveal]")
    studs[0].wait("document.body.innerText.includes('Richtig')")

    # student chip in the live view: menu with "Neuer Name" / "Aus Kurs entfernen …" (cancelled here)
    t.js("document.querySelector('#devSummary').closest('details') && (document.querySelector('#devSummary').closest('details').open = true)")
    # "New name" asks first; cancelling keeps the name
    before = t.js("document.querySelector('#chips [data-dev]').dataset.name")
    t.click("#chips [data-dev]")
    t.wait("!!document.querySelector('#modal [data-c=reroll]')")
    t.click("#modal [data-c=reroll]")
    t.wait("document.querySelector('#modal').innerText.includes('wirklich ändern')")
    t.click("#modal [data-x]")
    time.sleep(0.4)
    assert t.js("document.querySelector('#chips [data-dev]').dataset.name") == before
    t.click("#chips [data-dev]")
    t.wait("!!document.querySelector('#modal [data-c=delete]')")
    t.click("#modal [data-c=delete]")
    t.wait("document.querySelector('#modal').innerText.includes('Punkte in diesem Kurs werden gelöscht')")
    t.shot("14b_live_delete_student")
    t.click("#modal [data-x]")
    # end lesson -> report
    t.click("[data-act=end]")
    t.click("#modal [data-ok]")
    t.wait("location.hash.startsWith('#/report/')")
    t.wait("document.body.innerText.includes('Antworten je Gerät')")
    t.shot("15_report")
    # per question: percentage first, then "X von Y haben geantwortet"
    lines = t.js("[...document.querySelectorAll('.summary-line')].map(e => e.textContent)")
    low = t.js("[...document.querySelectorAll('.summary-line strong')].map(e => [parseInt(e.textContent), e.classList.contains('pct-low')])")
    assert low and all(is_low == (pct < 50) for pct, is_low in low), low   # red only below 50 %
    assert lines and all(l.index("% richtig") < l.index("haben geantwortet") for l in lines if "% richtig" in l), lines
    # lesson over: every iPad first shows the points of this lesson ...
    for p in studs:
        p.wait("document.body.innerText.includes('Stunde beendet')")
        assert p.js("document.querySelector('#board')") is None
    assert int(studs[0].js("document.querySelector('.recap-points').textContent")) >= 1
    studs[0].shot("15c_student_recap")
    # ... "Weiter" (or 15 seconds) leads to the waiting view with the general leaderboard
    studs[0].click("[data-act=recap-ok]")
    studs[0].wait("document.body.innerText.includes('Warte auf deine Lehrkraft')")
    studs[0].wait("!!document.querySelector('#board li.me')")
    studs[1].wait("document.body.innerText.includes('Warte auf deine Lehrkraft')", 25)
    studs[1].wait("!!document.querySelector('#board li.me')")

    # past lessons are paged (5 per page): add 6 older ended lessons directly in the DB
    import sqlite3
    con = sqlite3.connect(DB_FILE)
    tid = con.execute("SELECT teacher_id FROM courses WHERE id=?", (course["id"],)).fetchone()[0]
    day = 86_400_000
    now = int(time.time() * 1000)
    for k in range(1, 7):
        con.execute("INSERT INTO sessions(course_id, teacher_id, started_at, ended_at) VALUES(?,?,?,?)",
                    (course["id"], tid, now - k * day, now - k * day + 3_600_000))
    con.commit()
    con.close()
    t.goto(f"/teacher#/course/{course['id']}")
    t.cdp.call("Page.reload", session=t.s)
    t.wait("!!document.querySelector('#pastSessions .pager')")
    assert t.js("document.querySelectorAll('#pastSessions .list-item').length") == 5
    assert "Seite 1 von 2 · 7 Stunden" in t.js("document.querySelector('#pastSessions .pager').textContent")
    t.click("#pastSessions [data-page='1']")
    t.wait("document.querySelectorAll('#pastSessions .list-item').length === 2")
    assert t.js("document.querySelector('#pastSessions [data-page=\"1\"]').disabled") is True
    t.shot("15b_course_paged_sessions")
    t.click("#pastSessions [data-page='-1']")
    t.wait("document.querySelectorAll('#pastSessions .list-item').length === 5")

    # iOS Safari install hint for the join link
    ios = Page(cdp, "ios", 820, 1180, mobile=True)
    cdp.call("Emulation.setUserAgentOverride", {"userAgent":
             "Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"},
             session=ios.s)
    ios.goto(f"/join/{course['join_code']}")
    ios.wait("document.body.innerText.includes('Home-Bildschirm')")
    ios.shot("16_ios_install_hint")

    # --- admin switches the language of the school to English; the admin page itself
    #     keeps its own language until it is switched separately
    adm.goto("/admin")
    adm.wait("!!document.querySelector('[data-school-lang]') && document.documentElement.lang === 'de'")
    assert adm.js("document.querySelector('[data-school-lang]').value") == "de"
    adm.js("const l=document.querySelector('[data-school-lang]'); l.value='en'; "
           "l.dispatchEvent(new Event('change', {bubbles: true}))")
    adm.wait("document.body.innerText.includes('Sprache der Schule gespeichert')")
    assert adm.js("document.documentElement.lang") == "de"  # the admin page did not change
    assert "Schulen" in adm.js("document.body.innerText")
    adm.goto("/admin")  # reload: the stored value comes back, the page is still German
    adm.wait("!!document.querySelector('[data-school-lang]')")
    assert adm.js("document.querySelector('[data-school-lang]').value") == "en"
    assert adm.js("document.documentElement.lang") == "de"
    # the page language is chosen on the page itself
    adm.js("const l=document.querySelector('#pageLang'); l.value='en'; l.dispatchEvent(new Event('change'))")
    adm.wait("document.documentElement.lang === 'en' && document.title.includes('Administration')")
    adm.wait("document.body.innerText.includes('Add teacher') && document.body.innerText.includes('New code')")
    adm.shot("20_en_admin")
    # UI words only (test data such as "Alte Stunde" / "Neue Frage …" stays German)
    german = ["Kurs", "Fragen", "Stunden", "Gerät", "Antwort", "Übersicht", "Warte", "Runde", "beendet"]

    def no_german(page, where):
        text = page.js("document.body.innerText")
        found = [w for w in german if w in text]
        assert not found, f"{where}: German words {found}\n{text[:600]}"

    t.goto("/teacher#/")
    t.cdp.call("Page.reload", session=t.s)
    t.wait("document.body.innerText.includes('My courses') && !!document.querySelector('[data-start]')")
    no_german(t, "dashboard")
    t.shot("21_en_dashboard")
    t.goto(f"/teacher#/course/{course['id']}")
    t.wait("document.body.innerText.includes('Past lessons')")
    assert "Page 1 of 2 · 7 lessons" in t.js("document.querySelector('#pastSessions .pager').textContent")
    no_german(t, "course")
    t.goto(f"/teacher#/set/{s['id']}")
    t.wait("document.querySelectorAll('.qcard').length===4")
    assert t.js("document.querySelector('[data-f=text]').placeholder") == "Question"
    t.click("[data-mode=text]")
    t.wait("document.querySelector('#parseInfo').innerText.includes('4 questions recognized')")
    t.js("window.__clip = null; navigator.clipboard.writeText = async (x) => { window.__clip = x; }")
    t.click("[data-act=prompt]")
    t.js("const f=document.querySelector('#modal form'); f.topic.value='Newton'; f.count.value='7'; f.requestSubmit()")
    t.wait("document.querySelector('#modal [data-copy]') !== null")
    t.click("#modal [data-copy]")
    t.wait("window.__clip !== null")
    assert "Create 7 multiple-choice questions for the subject Physik on the topic: Newton for grade 9." in t.js("window.__clip")
    t.click("#modal [data-x]")
    t.shot("22_en_editor_text")
    t.click("[data-mode=form]")
    t.wait("document.querySelectorAll('.qcard').length===4")

    t.goto("/teacher#/")
    t.wait("!!document.querySelector('[data-start]')")
    t.click(f"[data-start='{course['id']}']")
    t.wait("!!document.querySelector('#conn') && document.querySelector('#conn').innerText.includes('2 connected')")
    for p in studs:
        p.cdp.call("Page.reload", session=p.s)
    for p in studs:
        p.wait("document.body.innerText.includes('Connected – waiting for the first question')")
        no_german(p, "student lobby")
    t.click("[data-quick=tf]")
    for p in studs:
        p.wait("document.body.innerText.includes('Question 1') && document.body.innerText.includes('True')")
    studs[0].click(".opt.c0")
    studs[0].wait("document.body.innerText.includes('Answer saved')")
    studs[0].shot("23_en_student_tf")
    no_german(t, "live open")
    t.shot("24_en_live_open")
    studs[1].click(".opt.c1")
    t.wait("document.querySelector('#current').textContent.includes('Round 1 · ended')")
    t.click("[data-mark='0']")
    t.click("[data-reveal]")
    studs[0].wait("document.body.innerText.includes('Correct!')")
    studs[1].wait("document.body.innerText.includes('Sorry, wrong')")
    # true/false: the answer is named ("True"), not as a letter that does not exist on the buttons
    assert "answer is 'True'" in studs[1].js("document.querySelector('.result').innerText"), studs[1].js("document.querySelector('.result').innerText")
    t.click("[data-act=end]")
    t.click("#modal [data-ok]")
    t.wait("location.hash.startsWith('#/report/') && document.body.innerText.includes('Answers per device')")
    no_german(t, "report")
    t.shot("25_en_report")
    for p in studs:  # lesson summary in the school's language, then the waiting view
        p.wait("document.body.innerText.includes('Lesson finished')")
        no_german(p, "student recap")
        p.click("[data-act=recap-ok]")
        p.wait("document.body.innerText.includes('Waiting for your teacher')")
    ios.cdp.call("Page.reload", session=ios.s)
    ios.wait("document.body.innerText.includes('Add to Home Screen')")
    no_german(ios, "ios hint")
    # start page of an iPad without identity: install button shows the steps, "Back" returns
    ios.goto("/")
    ios.wait("!!document.querySelector('[data-act=install]')")
    assert ios.js("localStorage.getItem('wissma.device')") is None  # nothing was created
    ios.shot("00_student_start")
    assert ios.js("document.querySelector('[data-act=install]').compareDocumentPosition(document.querySelector('[data-act=join]')) & 4")  # install above join
    assert "Neu hier?" in ios.js("document.querySelector('.new-here').innerText")
    assert "ohne die App zu installieren" in ios.js("document.querySelector('.new-here').innerText")
    ios.click("[data-act=install]")
    ios.wait("document.body.innerText.includes('Zum Home-Bildschirm')")  # default language: no school known yet
    ios.click("#inBrowser")
    ios.wait("!!document.querySelector('[data-act=join]')")
    # teachers get the same offer in the app bar (iOS: steps in a dialog)
    ios.goto("/teacher")
    ios.wait("!document.querySelector('#installBtn').classList.contains('hidden')")
    ios.click("#installBtn")
    ios.wait("document.querySelector('#modal').innerText.includes('Zum Home-Bildschirm')")
    ios.click("#modal [data-x]")
    assert ios.js("document.querySelector('#modal').classList.contains('hidden')") is True

    if cdp.errors:
        print("\n".join(cdp.errors))
        raise SystemExit("JS errors detected")
    print(f"E2E OK – screenshots in {SCREENS}")


if __name__ == "__main__":
    main()
