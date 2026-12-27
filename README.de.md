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

* Ein Gerät kann in mehreren Kursen sein (verschiedene Lehrkräfte/Fächer).
  Schon installiert? In der App: **+ Kurs beitreten** → Code.
* Vorbereitete Fragen werden pro Gerät gemischt; Schnellfragen (A–D,
  Richtig/Falsch) behalten die Reihenfolge, weil die Frage an der Tafel steht.
* Eine Runde endet, wenn die Zeit abgelaufen ist, alle verbundenen Geräte
  geantwortet haben oder die Lehrkraft sie beendet. **Nächste Frage ▶**
  funktioniert auch während einer laufenden Runde (schaltet alle iPads zur
  nächsten Frage).
* Standardzeit pro Frage: 1 Minute (einstellbar). **⏸ Pause** hält den
  Countdown der laufenden Frage auf allen iPads an (Antworten werden weiter
  angenommen); **▶ Weiter** lässt ihn weiterlaufen. **+30 s** geht auch im
  Pausenzustand.
* Der Bildschirm der Lehrkraft hebt die richtige Antwort immer hervor (und
  zeigt die Erklärung, sobald die Runde vorbei ist). **Auflösen** zeigt die
  Antwort und, falls vorhanden, die Erklärung auf den Schüler-iPads. Hinweis:
  Den Lehrkraft-Bildschirm während einer Runde nicht auf den Beamer spiegeln.
* **Punkte & Rangliste:** ein Punkt pro richtiger Antwort in einer
  *aufgelösten* Runde, summiert über alle Stunden des Kurses (Schnellfragen
  zählen, sobald die Lehrkraft den richtigen Buchstaben markiert). Erst wenn
  die **letzte Frage der Fragensammlung** aufgelöst wird, erscheint die
  Rangliste unter den Antworten; Platz 1–3 bekommt eine goldene, silberne
  oder bronzene Krone (bei Gleichstand teilen sich Geräte den Platz).
  In einer laufenden Stunde kann die Lehrkraft die Rangliste jederzeit mit
  **🏆 Rangliste einblenden / ausblenden** (obere Leiste) auf allen iPads
  zeigen oder verbergen; das Auflösen der letzten Frage blendet sie
  automatisch ein. Geräte-IDs werden nie an andere Schüler geschickt; sichtbar
  sind nur Nicknames.
* **Schüler löschen:** Kursseite → „Löschen“ oder in der Live-Ansicht auf den
  Namens-Chip tippen. Entfernt das iPad aus dem Kurs und löscht seine
  Antworten und Punkte in diesem Kurs (auch in früheren Berichten). Mit dem
  Code kann es wieder beitreten und beginnt dann bei 0.
* Ergebnisse: Bericht pro Stunde, **CSV**-Download (Excel-tauglich, mit `;`
  getrennt) und **Drucken / PDF** über den Druckdialog des Browsers.

### Kurse, Termine, vergangene Stunden
* Ein Kurs hat ein Fach (z.B. „Englisch“) und eine Klasse (z.B. „7c“); der
  Name lautet standardmäßig „Englisch 7c“ und kann geändert werden. Fach und
  Jahrgangsstufe (führende Zahl der Klasse, „7c“ → 7) werden als [FACH] und
  [STUFE] in den KI-Prompt eingesetzt; das Thema wird im Dialog „Mit KI generieren“ abgefragt.
* Fragensammlungen gehören zu einem Kurs und haben ein optionales Datum der
  Stunde. Sie sind nach Datum sortiert; die heutige Fragensammlung ist hervorgehoben.
* Beim Starten einer Stunde ist die heutige Fragensammlung des Kurses
  vorausgewählt (sonst die zuletzt verwendete). Wird eine ältere Sammlung im
  Unterricht verwendet, bekommt sie das heutige Datum (`WISSMA_TZ`, Standard
  `Europe/Berlin`).
* Vergangene Stunden stehen auf der Kursseite (5 pro Seite). Wird ein Kurs
  gelöscht, werden auch seine vergangenen Stunden gelöscht; beim Löschen kann
  man wählen, ob die Fragensammlungen mitgelöscht werden oder unter „ohne Kurs“ erhalten bleiben.

### Fragen eingeben
* **Formular**: Enter springt ins nächste Feld; Enter im letzten Feld legt
  eine neue Frage an. Die iPad-Diktierfunktion (🎤 auf der Tastatur)
  funktioniert in allen Feldern.
* **Text / Einfügen**: ein Block pro Frage, Leerzeile zwischen den Fragen:
  ```
  ? Was ist die Einheit der Kraft?
  + Newton
  - Joule
  - Watt
  > 1 N = 1 kg·m/s²
  ```
* **Mit KI generieren** fragt nach Thema, Anzahl und weiteren Wünschen und
  erstellt einen Prompt für ChatGPT & Co., der genau dieses Format liefert.

### Sprache
Die Anwendung gibt es auf **Deutsch** (Standard) und **Englisch**.
* **Je Schule:** Der Admin stellt die Sprache jeder Schule auf `/admin` ein
  (Auswahl in der Schulliste und beim Anlegen einer Schule). Sie gilt für die
  Seiten der Lehrkräfte und Schüler dieser Schule, Fehlermeldungen, den
  CSV-Export (Deutsch: `;` und Dezimalkomma, Englisch: `,` und Dezimalpunkt),
  den KI-Prompt und die Richtig/Falsch-Schnellfrage. Lehrkräfte und Schüler
  wechseln beim Öffnen der Seite; eine laufende Stunde folgt sofort. Ein
  Schüler-iPad nutzt die Sprache der Schule der laufenden Stunde, sonst die
  des zuletzt beigetretenen Kurses (ohne Kurs: Deutsch).
* **Verwaltungsseite:** Ihre Sprache wird getrennt mit der Auswahl oben auf
  der Seite gewählt (im Browser gemerkt) und wirkt sich auf niemand anderen
  aus.

Nicknames sind in beiden Sprachen englisch; vorhandene Fragensammlungen und
frühere Ergebnisse werden nicht übersetzt.

## Lokal starten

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
allerdings HTTPS; für vollständige Tests daher den VPS nutzen.

## Tests

```bash
pip install -r requirements-dev.txt        # im aktivierten .venv
python -m pytest -q                        # API + Echtzeit-Ablauf
python tests/e2e_browser.py                # Headless Edge/Chrome/Chromium, Screenshots in tests/screens/
                                           # (Browser nicht im PATH? WISSMA_BROWSER=<Pfad zur Programmdatei> setzen)
python tests/make_screenshots.py            # erzeugt die README-Screenshots in docs/ (de + en)
```

## Docker / Docker Compose

```bash
docker compose up -d --build              # App unter http://localhost:8000
docker compose exec wissma cat data/admin_token.txt   # Admin-Token
docker compose logs -f wissma
```

Die Daten (SQLite + Admin-Token) liegen im benannten Volume `wissma-data` und
überstehen deshalb Rebuilds. Optionale Einstellungen in einer `.env`-Datei
neben der Compose-Datei:

```ini
WISSMA_TZ=Europe/Berlin
WISSMA_ADMIN_TOKEN=          # festes Admin-Token statt des generierten
WISSMA_PORT=8000             # auf einem Server hinter Caddy: 127.0.0.1:8000
WISSMA_DOMAIN=wissma.example.de
WISSMA_MISTRAL_API_KEY=     # optional, siehe „KI-Fragengenerierung“
WISSMA_METRICS_TOKEN=       # optional, aktiviert /metrics für Prometheus (siehe „Überwachung“)
```

**KI-Fragengenerierung (optional).** Mit einem [Mistral](https://console.mistral.ai)-API-Key
(ein bezahltes Konto mit Guthaben; ein Quiz kostet einen Bruchteil eines Cents) in `WISSMA_MISTRAL_API_KEY` bekommt der
Dialog „Mit KI generieren“ im Fragen-Editor einen Button „Fragen direkt generieren“: Der Server holt bei
Mistral (Modell `WISSMA_MISTRAL_MODEL`, Standard `mistral-small-latest`) Fragenentwürfe und hängt sie
an die Sammlung an; die Lehrkraft prüft sie. Gesendet werden nur Thema, Fach, Klassenstufe und die
Zusatzwünsche, nie Schülerdaten. Limits: 20 Anfragen pro Lehrkraft und 200 insgesamt pro Stunde.
Ohne Key erstellt der Dialog nur einen Prompt zum Kopieren in einen Chatbot.

Zeigt eine öffentliche Domain auf den Server (Ports 80/443 offen), startet
`docker compose --profile https up -d --build` den mitgelieferten Caddy mit
automatischem HTTPS.
**Auf einem öffentlichen Server zusätzlich `WISSMA_PORT=127.0.0.1:8000` in `.env`
setzen**, sonst bleibt die App direkt auf Port 8000 erreichbar und umgeht Caddy
(Docker veröffentlicht Ports an der Host-Firewall, z. B. ufw, vorbei). Von außen
sollten nur 22, 80 und 443 erreichbar sein.
Backup: `docker compose exec wissma python -c "import sqlite3; sqlite3.connect('data/wissma.db').backup(sqlite3.connect('data/backup.db'))"`
und `data/backup.db` mit `docker compose cp wissma:/app/data/backup.db .` herauskopieren.

## Deployment (VPS, 1 vCPU / 2 GB reichen völlig)

```bash
sudo useradd --system --home /opt/wissma wissma
sudo git clone <repo> /opt/wissma        # oder den Ordner kopieren
cd /opt/wissma
sudo npm ci && sudo npm run build      # Frontend -> static/js (braucht Node 22+; oder stattdessen das Docker-Image nutzen)
sudo python3 -m venv .venv && sudo .venv/bin/pip install -r requirements.lock
sudo mkdir -p data && sudo chown -R wissma:wissma /opt/wissma
sudo cp deploy/wissma.service /etc/systemd/system/ && sudo systemctl enable --now wissma
# Caddy (https://caddyserver.com/docs/install): deploy/Caddyfile nach /etc/caddy/Caddyfile kopieren
sudo systemctl reload caddy
sudo cat /opt/wissma/data/admin_token.txt   # Admin-Token
```

* Nur **einen** uvicorn-Worker betreiben (der Live-Zustand liegt im Speicher).
* Backup: `sqlite3 data/wissma.db ".backup /backup/wissma-$(date +%F).db"` (Cron).
* Ein Neustart des Servers beendet laufende Stunden; alle bis dahin gegebenen
  Antworten bleiben erhalten.
* **Updates behalten die Daten.** Ändert eine neue Version die Datenbank, wird sie beim Start
  automatisch migriert (`app/migrations.py`). Vorher wird die Datei nach
  `data/wissma.db.v<alte Version>.bak` kopiert; diese Kopien kannst du löschen, sobald die neue
  Version gut läuft. Schlägt ein Schritt fehl, wird er zurückgerollt und der Server startet nicht;
  die Fehlermeldung nennt das Backup. Zurück zu einer älteren Version: diese Kopie wiederherstellen.
  Für Entwickler: Anleitung am Anfang von `app/migrations.py`.

## Datenschutz

Schülerinnen und Schüler haben keine Konten; Geräte werden über eine
Zufalls-ID und einen generierten Nickname erkannt (Adjektiv + Tier aus
sorgfältig ausgewählten, unverfänglichen Listen). Kein Tracking, keine
Drittanbieter. Hosting in der EU.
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

Nützliche Alarme: `up{job="wissma"} == 0` (Server down), `wissma_process_resident_memory_bytes > 1.5e9`
(Speicher auf einem 2-GB-Server), `rate(wissma_http_requests_total{status="5xx"}[5m]) > 0` (Fehler),
`wissma_process_open_fds > 800` (viele Verbindungen). Host-Metriken (Festplatte, gesamter RAM/CPU)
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

## Fertiges Docker-Image
Jeder Push auf `main` baut ein Image für amd64 und arm64 und veröffentlicht es
in der GitHub Container Registry (`.github/workflows/docker.yml`). Auf einem
beliebigen Host:
```
docker run -d --name wissma --restart unless-stopped -p 8000:8000 \
  -v wissma-data:/app/data ghcr.io/hoepfnerj/wissma:latest
docker exec wissma cat data/admin_token.txt
```
Oder mit Compose: `WISSMA_IMAGE=ghcr.io/hoepfnerj/wissma:latest` in `.env`
eintragen, dann `docker compose pull && docker compose up -d`.
Update: `docker compose pull && docker compose up -d` (Daten bleiben im Volume).

## Lizenz
[PolyForm Noncommercial 1.0.0](LICENSE.md): Nutzung, Änderung und Weitergabe
für **nicht-kommerzielle** Zwecke frei (auch Schulen und andere öffentliche
oder gemeinnützige Einrichtungen). Kommerzielle Nutzung ist nicht erlaubt.
Die Software wird **ohne Gewähr und ohne Haftung** bereitgestellt
(maßgeblich ist der englische Lizenztext).
