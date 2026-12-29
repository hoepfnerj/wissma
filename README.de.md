# wissma

*[English version](README.md)*

Schnelle Multiple-Choice-Runden im Unterricht: Die Lehrkraft schickt eine
Frage gleichzeitig an alle Schüler-iPads, sieht live den Fortschritt und die
Verteilung der Antworten und entscheidet selbst, wann die richtige Antwort und
die Erklärung aufgelöst werden. Keine Anmeldung, kein App Store, keine
personenbezogenen Daten.

<table>
<tr>
<td valign="top"><b>Lehrkraft-Ansicht</b><br>Startet die Fragen, sieht live, wer geantwortet hat, die Antwortverteilung, die Erklärung und die Schülergeräte.<br><br><img src="docs/teacher-live.de.png" alt="Lehrkraft-Ansicht" width="640"></td>
<td valign="top"><b>Schüleransicht (iPad)</b><br>Zeigt nur die Frage und die Antwortknöpfe; nach der Auflösung das Ergebnis, die Erklärung und die Rangliste.<br><br><img src="docs/student-ipad.de.png" alt="Schüleransicht (iPad)" width="300"></td>
</tr>
</table>

* **Schülerinnen und Schüler** — `https://<host>/` (als Web-App auf dem Home-Bildschirm installiert)
* **Lehrkräfte** — `https://<host>/teacher`
* **Admin** — `https://<host>/admin` (Schulen und ihre Lehrkräfte anlegen, Einrichtungs-Codes ausgeben)

## So funktioniert es

| Wer | Einmalige Einrichtung | Jede Stunde |
|---|---|---|
| Admin | Schule, dann Lehrkraft auf `/admin` anlegen → Einrichtungs-Link/-Code weitergeben | – |
| Lehrkraft | Einrichtungs-Link auf den eigenen Geräten öffnen. Kurs anlegen → zeigt den Beitritts-Code, z.B. `KTPHM` | Übersicht → **▶ Stunde starten** |
| Schüler/in | `<host>/join/KTPHM` in Safari öffnen → Teilen → *Zum Home-Bildschirm* → Symbol öffnen. Bekommt automatisch einen lustigen Nickname | wissma-Symbol öffnen – die Frage erscheint von selbst |

* **Formeln** in Fragen, Antworten und Erklärungen: LaTeX zwischen Dollarzeichen (`$x^2$`, oder `$$…$$` in eigener Zeile), dargestellt mit KaTeX (mitgeliefert, kein CDN). Der Editor zeigt eine Vorschau. CSV- und PDF-Export enthalten den LaTeX-Quelltext.
* **Fragen** eingeben: im Formular, als Text zum Einfügen (`? Frage`, `+ richtig`, `- falsch`, `> Erklärung`)
  oder mit KI generieren.
* **Ablauf:** Eine Runde endet nach Ablauf der Zeit, wenn alle geantwortet haben oder die Lehrkraft sie beendet.
  Die Lehrkraft entscheidet, wann aufgelöst wird (richtige Antwort und Erklärung auf den iPads).
* **Punkte:** ein Punkt pro richtiger Antwort in einer aufgelösten Runde, summiert pro Kurs; die Rangliste erscheint
  nach der letzten Frage (oder auf Knopfdruck). Sichtbar sind nur Nicknames.
* **Kurse** haben ein Enddatum und werden danach gelöscht; ein Gerät kann in mehreren Kursen sein.
* **Ergebnisse:** Bericht pro Stunde, CSV-Download, Drucken / PDF.
* **Sprache:** Deutsch oder Englisch, vom Admin pro Schule eingestellt.

## Lokale Entwicklung

Zum Arbeiten am Code. Um wissma auf einem Server zu betreiben, siehe [Deployment](#deployment-docker-compose).

```bash
python -m venv .venv
source .venv/bin/activate                  # Windows (PowerShell): .venv\Scripts\Activate.ps1
pip install -r requirements.lock
npm ci && npm run build                   # bündelt das TypeScript-Frontend nach static/js (Node 22+; beim Entwickeln `npm run watch`)
uvicorn app.main:create_app --factory --reload --host 0.0.0.0 --port 8000
```

Das Admin-Token wird beim ersten Start in `data/admin_token.txt` angelegt
(oder über `WISSMA_ADMIN_TOKEN` gesetzt). Dann `http://localhost:8000/admin`
öffnen.

Zum Testen mit echten iPads im lokalen Netz `http://<pc-ip>:8000/` verwenden –
„Zum Home-Bildschirm“ als eigenständige App und die Zwischenablage brauchen
allerdings HTTPS; für vollständige Tests daher einen Server nutzen (siehe Deployment).

## Tests

```bash
pip install -r requirements-dev.txt        # im aktivierten .venv
python -m pytest -q                        # API + Echtzeit-Ablauf
python tests/e2e_browser.py                # Headless Edge/Chrome/Chromium, Screenshots in tests/screens/
                                           # (Browser nicht im PATH? WISSMA_BROWSER=<Pfad zur Programmdatei> setzen)
python tests/make_screenshots.py            # erzeugt die README-Screenshots in docs/ (de + en)
```

## Deployment (Docker Compose)

wissma ist dafür gedacht, als Docker-Container zu laufen, mit Caddy davor für HTTPS. Ein VPS mit 1 vCPU /
2 GB reicht völlig. Du brauchst einen Server mit Docker (Compose v2) und einen Domainnamen, der auf ihn zeigt.
Die Ports 80 und 443 müssen offen sein (HTTPS ist für „Zum Home-Bildschirm“ und die Zwischenablage nötig);
von außen sollten nur 22, 80 und 443 erreichbar sein.

### Einrichten

```bash
git clone <repo> /opt/wissma && cd /opt/wissma       # liefert docker-compose.yml und deploy/Caddyfile.docker
cat > .env <<'EOF'
WISSMA_DOMAIN=wissma.example.de
WISSMA_BIND=127.0.0.1:8000                           # die App ist NUR über Caddy erreichbar
WISSMA_IMAGE=ghcr.io/hoepfnerj/wissma:latest         # fertiges Image; weglassen, um auf dem Server zu bauen
EOF
docker compose pull                                  # entfällt beim Bauen auf dem Server
docker compose --profile https up -d                 # mit --build, um stattdessen auf dem Server zu bauen
docker compose exec wissma cat data/admin_token.txt  # das Admin-Token
```

Dann `https://wissma.example.de/admin` öffnen. Caddy holt und erneuert das Zertifikat selbst.
Das Admin-Token wird beim ersten Start zufällig erzeugt und in `data/admin_token.txt` (im Volume) gespeichert;
das `cat` oben funktioniert nur, wenn du `WISSMA_ADMIN_TOKEN` nicht selbst gesetzt hast. Sonst ist dieser Wert
(mindestens 16 Zeichen, aus deiner `.env`) das Token. Halte es geheim: Es öffnet die gesamte Verwaltung.
**`WISSMA_BIND` auf einem öffentlichen Server nie auf `0.0.0.0:8000` setzen**: sonst ist die App direkt auf
Port 8000 erreichbar und umgeht Caddy (Docker veröffentlicht Ports an der Host-Firewall, z. B. ufw, vorbei).
Der Standard `127.0.0.1:8000` ist die sichere Einstellung.

Das fertige Image wird bei jedem Push auf `main` für amd64 und arm64 gebaut
(`.github/workflows/docker.yml`, GitHub Container Registry).

### Konfiguration

Alle Einstellungen stehen in der `.env`-Datei neben der `docker-compose.yml`:

```ini
WISSMA_DOMAIN=wissma.example.de
WISSMA_BIND=127.0.0.1:8000   # Standard; 0.0.0.0:8000 für einen LAN-Test ohne HTTPS (siehe unten)
WISSMA_IMAGE=ghcr.io/hoepfnerj/wissma:latest
WISSMA_TZ=Europe/Berlin
WISSMA_ADMIN_TOKEN=          # festes Admin-Token statt des generierten
WISSMA_MISTRAL_API_KEY=      # optional, siehe „KI-Fragengenerierung“
WISSMA_METRICS_TOKEN=        # optional, aktiviert /metrics für Prometheus (siehe „Überwachung“)
```

`WISSMA_BIND` ist standardmäßig `127.0.0.1:8000`, die App ist also nur über Caddy erreichbar. Für einen schnellen Test ohne HTTPS auf einem lokalen Rechner `WISSMA_BIND=0.0.0.0:8000` setzen und `http://<Server>:8000` öffnen. Auf einem öffentlichen Server nicht verwenden.

**KI-Fragengenerierung (optional).** Mit einem [Mistral](https://console.mistral.ai)-API-Key
(ein bezahltes Konto mit Guthaben; ein Quiz kostet einen Bruchteil eines Cents) in `WISSMA_MISTRAL_API_KEY` bekommt der
Dialog „Mit KI generieren“ im Fragen-Editor einen Button „Fragen direkt generieren“: Der Server holt bei
Mistral (Modell `WISSMA_MISTRAL_MODEL`, Standard `mistral-small-latest`) Fragenentwürfe und hängt sie
an die Sammlung an; die Lehrkraft prüft sie. Gesendet werden nur Thema, Fach, Klassenstufe und die
Zusatzwünsche, nie Schülerdaten. Limits: 20 Anfragen pro Lehrkraft und 200 insgesamt pro Stunde.
Ohne Key erstellt der Dialog nur einen Prompt zum Kopieren in einen Chatbot.

Die App vertraut `X-Forwarded-For` nur von Loopback und privaten Netzen
(`WISSMA_TRUSTED_PROXIES`, kommagetrennte IPs/CIDRs); dadurch bleiben die Begrenzungen pro
IP-Adresse aussagekräftig. Durch Dockers Port-Veröffentlichung können direkte Verbindungen privat
aussehen, ein weiterer Grund, an `127.0.0.1` zu binden.

### Betrieb

* Die Daten (SQLite + Admin-Token) liegen im Docker-Volume `wissma-data` und überstehen Updates und Rebuilds.
* **Update:** `git pull && docker compose pull && docker compose --profile https up -d`
  (beim Bauen auf dem Server: `docker compose --profile https up -d --build`).
* **Updates behalten die Daten.** Ändert eine neue Version die Datenbank, wird sie beim Start
  automatisch migriert (`app/migrations.py`). Vorher wird die Datei nach
  `data/wissma.db.v<alte Version>.bak` kopiert; diese Kopien kannst du löschen, sobald die neue
  Version gut läuft. Schlägt ein Schritt fehl, wird er zurückgerollt und der Server startet nicht;
  die Fehlermeldung nennt das Backup. Zurück zu einer älteren Version: diese Kopie wiederherstellen.
  Für Entwickler: Anleitung am Anfang von `app/migrations.py`.
* **Backup:** `docker compose exec wissma python -c "import sqlite3; sqlite3.connect('data/wissma.db').backup(sqlite3.connect('data/backup.db'))"`
  und `data/backup.db` mit `docker compose cp wissma:/app/data/backup.db .` herauskopieren (z. B. per Cron).
* **Logs:** `docker compose logs -f wissma` (rotiert: höchstens 3 x 10 MB pro Container).
* Ein Neustart des Servers beendet laufende Stunden; alle bis dahin gegebenen Antworten bleiben erhalten.
* Nur **einen** uvicorn-Worker betreiben (der Live-Zustand liegt im Speicher); das Image tut das bereits.
* **Schneller Test ohne HTTPS** (z. B. auf einem PC im Schulnetz): `docker compose up -d --build` startet die App
  unter `http://localhost:8000` (für iPads `WISSMA_BIND=0.0.0.0:8000` in der `.env` setzen, dann `http://<pc-ip>:8000`); „Zum Home-Bildschirm“ als eigenständige App und
  die Zwischenablage brauchen HTTPS, für den echten Betrieb also einen Server nutzen.
* Ohne Compose: `docker run -d --name wissma --restart unless-stopped -p 127.0.0.1:8000:8000 -v wissma-data:/app/data ghcr.io/hoepfnerj/wissma:latest`
  (einen eigenen Reverse-Proxy mit WebSocket-Unterstützung davorsetzen).

### Ohne Docker (systemd)

Nur falls Docker keine Option ist: Python 3.12 und Node 22+ auf dem Server, die App läuft unter systemd
(`deploy/wissma.service`, ein Worker) hinter Caddy (`deploy/Caddyfile`).

```bash
sudo useradd --system --home /opt/wissma wissma
sudo git clone <repo> /opt/wissma && cd /opt/wissma
sudo python3 -m venv .venv && sudo .venv/bin/pip install -r requirements.lock
sudo npm ci && sudo npm run build      # Frontend -> static/js
sudo mkdir -p data && sudo chown -R wissma:wissma /opt/wissma
sudo cp deploy/wissma.service /etc/systemd/system/ && sudo systemctl enable --now wissma
# Caddy (https://caddyserver.com/docs/install): deploy/Caddyfile nach /etc/caddy/Caddyfile kopieren
sudo systemctl reload caddy
sudo cat /opt/wissma/data/admin_token.txt   # Admin-Token
```

Backup dort: `sqlite3 data/wissma.db ".backup /backup/wissma-$(date +%F).db"`. Update: `git pull`, `npm ci && npm run build`,
`pip install -r requirements.lock`, `systemctl restart wissma`.

## Datenschutz

Schülerinnen und Schüler haben keine Konten; Geräte werden über eine
Zufalls-ID und einen generierten Nickname erkannt (Adjektiv + Tier aus
sorgfältig ausgewählten, unverfänglichen Listen). Kein Tracking, keine
Drittanbieter. Hosting in der EU.
Weil die Identität eines iPads im Speicher der Web-App liegt (eine Web-App kann keine Hardware-IDs lesen),
bekommt jeder Schüler einen **Wiederherstellungscode** (z.B. `KTPH-4WME`, nach dem ersten Beitritt und unter
„Mein Wiederherstellungscode“ zu sehen): Auf dem Startbildschirm eines neuen iPads oder nach dem Löschen der
App eingegeben, bringt er Nickname, Punkte und Kurse zurück und meldet das alte Gerät ab. Gespeichert wird nur
ein Hash des Codes; Lehrkräfte können auf der Kursseite einen neuen erzeugen (der alte wird dann ungültig).
Falsche Codes sind pro Adresse und insgesamt begrenzt.
Vergangene Stunden (Runden, Antworten) werden nach einem Jahr automatisch
gelöscht (geprüft beim Start und täglich; `WISSMA_RETENTION_DAYS`, Standard 365).
Punkte aus gelöschten Stunden verschwinden ebenfalls aus der Rangliste.
Schülergeräte, die sich ein Jahr lang nicht verbunden haben, werden samt
Kurszugehörigkeiten und Antworten gelöscht (`WISSMA_DEVICE_RETENTION_DAYS`,
Standard 365); ein solches iPad meldet sich einfach neu an und bekommt einen
neuen Nickname. Auf der Admin-Seite listet der Tab **Schüler** alle Schüler-iPads mit
Erstellungsdatum, letzter Aktivität und Punkten (alle Kurse zusammen); ausgewählte Schüler
lassen sich dort gesammelt löschen (auch während sie verbunden sind: sie werden aus der laufenden
Stunde entfernt und zurückgesetzt).

## Überwachung

Der Tab **Status** unter `/admin` zeigt Uptime, Speicher, CPU/Last, Datenbankgröße, Anzahl
Lehrkräfte, Schüler und Kurse, laufende Stunden, verbundene Schüler und die letzte Aktivität.

Für Prometheus exportiert die App dieselben Zahlen (dazu Anfragen und Antwortzeiten pro Route,
WebSocket-Verbindungen, KI-Anfragen, Aufräum-Zähler) unter `GET /metrics`. Den Endpunkt gibt es
**erst, wenn du ein Token setzt**: `WISSMA_METRICS_TOKEN` (mindestens 16 Zeichen, nicht das
Admin-Token). Das Token gilt als `Authorization: Bearer <Token>` oder als Passwort bei HTTP Basic
Auth (beliebiger Benutzername). Falsche Tokens sind auf 20 pro Adresse und Stunde begrenzt. Die
Ausgabe enthält keine Namen, Nicknames oder IDs.

```yaml
# prometheus.yml
scrape_configs:
  - job_name: wissma
    scheme: https
    metrics_path: /metrics
    authorization: { credentials: "<WISSMA_METRICS_TOKEN>" }   # oder basic_auth: { username: prometheus, password: ... }
    static_configs: [{ targets: ["wissma.example.de"] }]
```

Fertige Alarmregeln liegen in [`deploy/wissma-alerts.yml`](deploy/wissma-alerts.yml) (in
`prometheus.yml` unter `rule_files:` eintragen; prüfen mit `promtool check rules`). Sie decken ab:
Server down oder neu gestartet, 5xx-Fehler, langsame Antworten, Speicher über 1,5 GB (für einen
2-GB-Server), viele offene Verbindungen (`wissma_process_open_fds > 800`), hohe CPU, große
Datenbank und fehlschlagende KI-Anfragen. Passe die Schwellwerte an deinen Server an. Ein
Grafana-Dashboard für dieselben Metriken liegt in
[`deploy/grafana-dashboard.json`](deploy/grafana-dashboard.json) (Dashboards → New → Import). Host-Metriken (Festplatte, gesamter RAM/CPU)
liefert der `node_exporter`, nicht wissma. Soll `/metrics` gar nicht aus dem Internet erreichbar
sein, beschränke den Pfad in Caddy auf deinen Monitoring-Rechner; das Token bleibt als zweite Schicht.

**Kursende.** Beim Anlegen eines Kurses gibt die Lehrkraft ein Enddatum an
(später änderbar). Am Tag danach wird der Kurs samt Stunden und Mitgliedschaften
gelöscht, die Punkte der Schüler darin verschwinden. Vorher wird die
Abschluss-Rangliste gespeichert und bleibt für die Lehrkraft einsehbar (nur
Nicknames und Punkte). Der Admin kann pro Schule ein Standard-Kursende
hinterlegen (z.B. 31.07., jedes Jahr); es ist nur die Vorbelegung, die Lehrkraft
kann ein anderes Datum wählen.

## Aufbau

```
app/main.py       App-Factory (verdrahtet Dienste, Middleware, Router)
app/routes/       HTTP- und WebSocket-Endpunkte nach Bereich (pages, device, teacher, sets, reports, admin, websockets)
app/live/         laufende Stunden: Zustandsobjekte, Snapshots, Runden/Timer/Antworten, Push an die Geräte
app/context.py    gemeinsame Dienste, Auth- und Rate-Limit-Helfer
app/report.py     Stundenbericht (Berichtsseite und CSV-Export)
app/db.py         SQLite-Schema; ältere Datenbanken werden automatisch migriert (app/migrations.py)
app/nicknames.py  Wortlisten für Nicknames
app/i18n.py       Server-Texte je Schulsprache (Fehler, CSV, Seitentitel)
web/src/         TypeScript-Frontend (student, teacher/, admin, qformat, i18n/ = alle UI-Texte de + en);
                  wird mit esbuild nach static/js gebündelt (nicht eingecheckt)
static/           HTML-Seiten, CSS, Icons
tests/            pytest-Ablauftests, Browser-E2E
deploy/           systemd-Unit, Caddyfile
```

## Noch nicht umgesetzt (Ideen)
Vorschläge für falsche Antworten per lokaler KI (Ollama), Bilder/Formeln in
Fragen, Fragensammlungen zwischen Lehrkräften teilen, Verteilung als
Jamf-Web-Clip, direkter PDF-Download.

## Lizenz
[PolyForm Noncommercial 1.0.0](LICENSE.md): Nutzung, Änderung und Weitergabe
für **nicht-kommerzielle** Zwecke frei (auch Schulen und andere öffentliche
oder gemeinnützige Einrichtungen). Kommerzielle Nutzung ist nicht erlaubt.
Die Software wird **ohne Gewähr und ohne Haftung** bereitgestellt
(maßgeblich ist der englische Lizenztext).
