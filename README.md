# wissma

*[Deutsche Version](README.de.md)*

Quick multiple-choice rounds in class: the teacher sends a question to all
student iPads at once, sees live progress and the answer distribution, and
decides when to reveal the correct answer and explanation. No sign-in, no app
store, no personal data.

<table>
<tr>
<td valign="top"><b>Teacher view</b><br>Starts the questions, sees live who has answered, the answer distribution, the explanation and the student devices.<br><br><img src="docs/teacher-live.en.png" alt="Teacher view" width="640"></td>
<td valign="top"><b>Student view (iPad)</b><br>Shows only the question and the answer buttons; after the reveal the result, the explanation and the leaderboard.<br><br><img src="docs/student-ipad.en.png" alt="Student view (iPad)" width="300"></td>
</tr>
</table>

* **Students** — `https://<host>/` (installed as a home-screen web app)
* **Teachers** — `https://<host>/teacher`
* **Admin** — `https://<host>/admin` (create schools and their teachers, hand out setup codes)

## How it works

| Who | One-time setup | Every lesson |
|---|---|---|
| Admin | Create the school, then the teacher on `/admin` → give them the setup link/code | – |
| Teacher | Open setup link on own device(s). Create a course → shows join code, e.g. `KTPHM` | Overview → **▶ Start lesson** |
| Student | Open `<host>/join/KTPHM` in Safari → Share → *Add to Home Screen* → open the icon. Gets a fun nickname automatically | Open the wissma icon – the question appears by itself |

* **Formulas** in questions, answers and explanations: LaTeX between dollar signs (`$x^2$`, or `$$…$$` on its own line), rendered with KaTeX (bundled, no CDN). The editor shows a preview. CSV and PDF exports keep the LaTeX source.
* **Questions** are entered in a form, as text to paste (`? question`, `+ correct`, `- wrong`, `> explanation`)
  or generated with AI.
* **Flow:** a round ends when the time is up, everybody has answered or the teacher ends it. The teacher decides
  when to reveal the answer and explanation on the iPads.
* **Points:** one point per correct answer in a revealed round, summed per course; the leaderboard appears after the
  last question (or on a button). Only nicknames are visible.
* **Courses** have an end date and are deleted after it; a device can be in several courses.
* **Results:** report per lesson, CSV download, print / PDF.
* **Language:** German or English, set per school by the admin.

## Local development

For working on the code. To run wissma on a server, see [Deployment](#deployment-docker-compose).

```bash
python -m venv .venv
source .venv/bin/activate                  # Windows (PowerShell): .venv\Scripts\Activate.ps1
pip install -r requirements.lock
npm ci && npm run build                   # bundles the TypeScript front end to static/js (Node 22+; `npm run watch` while developing)
uvicorn app.main:create_app --factory --reload --host 0.0.0.0 --port 8000
```

The admin token is created on first start in `data/admin_token.txt` (or set
`WISSMA_ADMIN_TOKEN`). Open `http://localhost:8000/admin`.

To test with real iPads on the local network use `http://<pc-ip>:8000/` –
note that "Add to Home Screen" as a standalone app and the clipboard need
HTTPS, so for full testing use a server (see Deployment).

## Tests

```bash
pip install -r requirements-dev.txt        # inside the activated .venv
python -m pytest -q                        # API + realtime flow
python tests/e2e_browser.py                # headless Edge/Chrome/Chromium, screenshots in tests/screens/
                                           # (browser not on PATH? set WISSMA_BROWSER=<path to the executable>)
python tests/make_screenshots.py            # regenerates the README screenshots in docs/ (de + en)
```

## Deployment (Docker Compose)

wissma is meant to run as a Docker container with Caddy in front for HTTPS. A VPS with 1 vCPU /
2 GB is plenty. You need a server with Docker (Compose v2) and a domain name pointing to it. Ports
80 and 443 must be open (HTTPS is required for "Add to Home Screen" and the clipboard); from the
outside only 22, 80 and 443 should be reachable.

### Set up

```bash
git clone <repo> /opt/wissma && cd /opt/wissma       # provides docker-compose.yml and deploy/Caddyfile.docker
cat > .env <<'EOF'
WISSMA_DOMAIN=wissma.example.de
WISSMA_BIND=127.0.0.1:8000                           # the app is reachable ONLY through Caddy
WISSMA_IMAGE=ghcr.io/hoepfnerj/wissma:latest         # prebuilt image; leave out to build on the server
EOF
docker compose pull                                  # skip when building on the server
docker compose --profile https up -d                 # with --build to build on the server instead
docker compose exec wissma cat data/admin_token.txt  # the admin token
```

Then open `https://wissma.example.de/admin`. Caddy gets and renews the certificate by itself.
The admin token is generated randomly on the first start and stored in `data/admin_token.txt` (in the
volume); the `cat` above only works if you did not set `WISSMA_ADMIN_TOKEN` yourself, in which case that value
(at least 16 characters, from your `.env`) is the token. Keep it secret: it opens the whole administration.
**Never set `WISSMA_BIND` to `0.0.0.0:8000`** on a public server: the app would be reachable directly on
port 8000 and bypass Caddy (Docker publishes ports past the host firewall, e.g. ufw). The default
`127.0.0.1:8000` is the safe setting.

The published image is built for amd64 and arm64 on every push to `main`
(`.github/workflows/docker.yml`, GitHub Container Registry).

### Configuration

All settings go into the `.env` file next to `docker-compose.yml`:

```ini
WISSMA_DOMAIN=wissma.example.de
WISSMA_BIND=127.0.0.1:8000   # default; 0.0.0.0:8000 for a LAN test without HTTPS (see below)
WISSMA_IMAGE=ghcr.io/hoepfnerj/wissma:latest
WISSMA_TZ=Europe/Berlin
WISSMA_ADMIN_TOKEN=          # fixed admin token instead of the generated one
WISSMA_MISTRAL_API_KEY=      # optional, see "AI question generation"
WISSMA_METRICS_TOKEN=        # optional, enables /metrics for Prometheus (see "Monitoring")
```

`WISSMA_BIND` defaults to `127.0.0.1:8000`, so the app is only reachable through Caddy. For a quick test without HTTPS on a local machine, set `WISSMA_BIND=0.0.0.0:8000` and open `http://<server>:8000`. Do not use this on a public server.

**AI question generation (optional).** With a [Mistral](https://console.mistral.ai) API key
(a paid account with credits; a quiz costs a fraction of a cent) in `WISSMA_MISTRAL_API_KEY`, the
question editor's "Generate with AI" dialog gets a "Generate questions directly" button: the server asks
Mistral for draft questions (model `WISSMA_MISTRAL_MODEL`, default `mistral-small-latest`) and
appends them to the set for the teacher to review. Only topic, subject, grade and the
teacher's extra instructions are sent, never student data. Limits: 20 requests per teacher
and 200 overall per hour. Without a key the dialog only builds a prompt to copy into a chatbot.

The app only trusts `X-Forwarded-For` from loopback and private networks
(`WISSMA_TRUSTED_PROXIES`, comma-separated IPs/CIDRs); this keeps the per-IP
brute-force limits meaningful. Docker's port publishing can make direct
connections look private, which is another reason to bind to `127.0.0.1`.

### Operation

* Data (SQLite + admin token) lives in the Docker volume `wissma-data` and survives updates and rebuilds.
* **Update:** `git pull && docker compose pull && docker compose --profile https up -d`
  (when building on the server: `docker compose --profile https up -d --build`).
* **Updates keep your data.** If a new version changes the database, it is migrated
  automatically at startup (`app/migrations.py`). Before that, the file is copied to
  `data/wissma.db.v<old version>.bak`; delete these copies once the new version runs well.
  A step that fails is rolled back and the server refuses to start, with the backup named in
  the message. To go back to an older wissma, restore that copy. Developers: see the
  instructions at the top of `app/migrations.py`.
* **Backup:** `docker compose exec wissma python -c "import sqlite3; sqlite3.connect('data/wissma.db').backup(sqlite3.connect('data/backup.db'))"`
  and copy `data/backup.db` out with `docker compose cp wissma:/app/data/backup.db .` (e.g. from a cron job).
* **Logs:** `docker compose logs -f wissma` (rotated: at most 3 x 10 MB per container).
* A server restart ends running lessons; all answers given so far are kept.
* Run **one** uvicorn worker only (live state is in memory); the image already does.
* **Quick test without HTTPS** (e.g. on a PC in the school network): `docker compose up -d --build` starts the
  app on `http://localhost:8000` (for iPads set `WISSMA_BIND=0.0.0.0:8000` in `.env`, then `http://<pc-ip>:8000`); "Add to Home Screen" as a standalone app and the
  clipboard need HTTPS, so use a server for the real thing.
* Without Compose: `docker run -d --name wissma --restart unless-stopped -p 127.0.0.1:8000:8000 -v wissma-data:/app/data ghcr.io/hoepfnerj/wissma:latest`
  (bring your own reverse proxy with WebSocket support).

### Without Docker (systemd)

Only if Docker is not an option: Python 3.12 and Node 22+ on the server, the app run by systemd
(`deploy/wissma.service`, one worker) behind Caddy (`deploy/Caddyfile`).

```bash
sudo useradd --system --home /opt/wissma wissma
sudo git clone <repo> /opt/wissma && cd /opt/wissma
sudo python3 -m venv .venv && sudo .venv/bin/pip install -r requirements.lock
sudo npm ci && sudo npm run build      # front end -> static/js
sudo mkdir -p data && sudo chown -R wissma:wissma /opt/wissma
sudo cp deploy/wissma.service /etc/systemd/system/ && sudo systemctl enable --now wissma
# Caddy (https://caddyserver.com/docs/install): put deploy/Caddyfile into /etc/caddy/Caddyfile
sudo systemctl reload caddy
sudo cat /opt/wissma/data/admin_token.txt   # admin token
```

Backup there: `sqlite3 data/wissma.db ".backup /backup/wissma-$(date +%F).db"`. Update: `git pull`, `npm ci && npm run build`,
`pip install -r requirements.lock`, `systemctl restart wissma`.

## Privacy

Students have no accounts; devices are identified by a random ID and a
generated nickname (adjective + animal from curated, non-offensive lists).
No tracking, no third-party services. Host in the EU.
Because the iPad's identity lives in the web app's storage (a web app cannot read hardware IDs), every
student gets a **recovery code** (e.g. `KTPH-4WME`, shown after the first join and under "My recovery
code"): typing it on the start page of a new iPad, or after the app was deleted, brings back the
nickname, points and courses, and signs the old device out. Only a hash of the code is stored; teachers
can create a new one for a student on the course page (the old one then stops working). Wrong codes are
limited per address and overall.
Past lessons (rounds, answers) are deleted automatically after one year
(checked at startup and daily; `WISSMA_RETENTION_DAYS`, default 365). Points
earned in deleted lessons disappear from the leaderboard as well.
Student devices that have not connected for a year are deleted too, with their
course memberships and answers (`WISSMA_DEVICE_RETENTION_DAYS`, default 365);
such an iPad simply registers again with a new nickname. On the admin page, the
**Students** tab lists all student iPads with creation date, last activity and points
(all courses together); selected students can be deleted there at once (also while
connected: they are removed from the running lesson and reset).

## Monitoring

The **Status** tab on `/admin` shows uptime, memory, CPU/load, database size, numbers of
teachers, students and courses, running lessons, connected students and the last activity.

For Prometheus the app exports the same numbers (plus request counts and durations per
route, WebSocket connections, AI requests, clean-up counts) at `GET /metrics`. The endpoint
**does not exist until you set a token**: `WISSMA_METRICS_TOKEN` (at least 16 characters, not
the admin token). It accepts the token as `Authorization: Bearer <token>` or as the password of
HTTP Basic auth (any user name). Wrong tokens are limited to 20 per address and hour. The output
contains no names, nicknames or ids.

```yaml
# prometheus.yml
scrape_configs:
  - job_name: wissma
    scheme: https
    metrics_path: /metrics
    authorization: { credentials: "<WISSMA_METRICS_TOKEN>" }   # or basic_auth: { username: prometheus, password: ... }
    static_configs: [{ targets: ["wissma.example.de"] }]
```

Ready-made alert rules are in [`deploy/wissma-alerts.yml`](deploy/wissma-alerts.yml) (add it under
`rule_files:` in `prometheus.yml`; check with `promtool check rules`). They cover: server down or
restarted, 5xx errors, slow responses, memory above 1.5 GB (sized for a 2 GB server), many open
connections (`wissma_process_open_fds > 800`), high CPU, a large database and failing AI requests.
Adjust the thresholds to your server. A Grafana dashboard for the same metrics is in
[`deploy/grafana-dashboard.json`](deploy/grafana-dashboard.json) (Dashboards → New → Import). Host metrics (disk, total RAM/CPU) come from
the `node_exporter`, not from wissma. To keep `/metrics` off the internet entirely, restrict the path
to your monitoring host in Caddy and keep the token as a second layer.

**Course end.** A teacher gives every course an end date when creating it
(changeable later). On the day after it, the course is deleted with its lessons
and memberships, so the students' points in it disappear. The final leaderboard
is saved first and stays visible to the teacher (nicknames and points only). The
admin can set a default end per school (e.g. 31 July, every year); it is only
the pre-filled value, the teacher may choose another date.

## Structure

```
app/main.py       app factory (wires services, middleware, routers)
app/routes/       HTTP + WebSocket endpoints by area (pages, device, teacher, sets, reports, admin, websockets)
app/live/         running lessons: state objects, snapshots, rounds/timer/answers, push to devices
app/context.py    shared services, auth and rate-limit helpers
app/report.py     lesson report (used by report page and CSV export)
app/db.py         SQLite schema; older databases are migrated automatically (app/migrations.py)
app/nicknames.py  nickname word lists
app/i18n.py       server-side texts per school language (errors, CSV, page titles)
web/src/         TypeScript front end (student, teacher/, admin, qformat, i18n/ = all UI texts de + en);
                  bundled with esbuild to static/js (not committed)
static/           HTML pages, CSS, icons
tests/            pytest flow tests, browser E2E
deploy/           systemd unit, Caddyfile
```

## Not yet implemented (ideas)
Local-AI wrong-answer suggestions (Ollama), images/formulas in questions,
sharing question sets between teachers, Jamf web-clip rollout, direct PDF
download.

## License
[PolyForm Noncommercial 1.0.0](LICENSE.md): free to use, modify and share for
any **non-commercial** purpose (including schools and other public or
charitable institutions). Commercial use is not permitted.
The software is provided **as is, without any warranty or liability**.
