# wissma

*[English version](README.md)*

Schnelle Multiple-Choice-Runden im Unterricht: Die Lehrkraft schickt eine
Frage gleichzeitig an alle Schüler-iPads, sieht live den Fortschritt und die
Verteilung der Antworten und entscheidet selbst, wann die richtige Antwort und
die Erklärung aufgelöst werden. Keine Anmeldung, kein App Store, keine
personenbezogenen Daten.

* **Schülerinnen und Schüler** — `https://<host>/` (als Web-App auf dem Home-Bildschirm installiert)
* **Lehrkräfte** — `https://<host>/t`
* **Admin** — `https://<host>/admin` (Lehrkräfte anlegen, Einrichtungs-Codes ausgeben)

## So funktioniert es

| Wer | Einmalige Einrichtung | Jede Stunde |
|---|---|---|
| Admin | Lehrkraft auf `/admin` anlegen → Einrichtungs-Link/-Code weitergeben | – |
| Lehrkraft | Einrichtungs-Link auf den eigenen Geräten öffnen. Kurs anlegen → zeigt den Beitritts-Code, z.B. `K7P4` | Übersicht → **▶ Stunde starten** |
| Schüler/in | `<host>/j/K7P4` in Safari öffnen → Teilen → *Zum Home-Bildschirm* → Symbol öffnen. Bekommt automatisch einen lustigen Nickname | wissma-Symbol öffnen – die Frage erscheint von selbst |

* Ein Gerät kann in mehreren Kursen sein (verschiedene Lehrkräfte/Fächer).
  Schon installiert? In der App: **+ Kurs beitreten** → Code.
* Vorbereitete Fragen werden pro Gerät gemischt; Schnellfragen (A–D,
  Wahr/Falsch) behalten die Reihenfolge, weil die Frage an der Tafel steht.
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
  [STUFE] in den KI-Prompt eingesetzt; [THEMA] bleibt der Lehrkraft überlassen.
* Fragensammlungen gehören zu einem Kurs und haben ein optionales Datum der
  Stunde. Sie sind nach Datum sortiert; die heutige Fragensammlung ist hervorgehoben.
* Beim Starten einer Stunde ist die heutige Fragensammlung des Kurses
  vorausgewählt (sonst die zuletzt verwendete). Wird eine ältere Sammlung im
  Unterricht verwendet, bekommt sie das heutige Datum (`WISSMA_TZ`, Standard
  `Europe/Berlin`).
* Vergangene Stunden stehen auf der Kursseite (5 pro Seite). Wird ein Kurs
  gelöscht, bleiben seine Berichte unter „Stunden gelöschter Kurse“ und seine
  Fragensammlungen unter „ohne Kurs“ erhalten.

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
* **✨ KI-Prompt kopieren** kopiert einen Prompt für ChatGPT & Co., der genau
  dieses Format liefert.

### Sprache
Die gesamte Anwendung gibt es auf **Deutsch** (Standard) und **Englisch**.
Nur der Admin kann die Sprache ändern, und zwar für alle gleichzeitig:
`/admin` → *Sprache der Anwendung*. Sie gilt für die Seiten der Lehrkräfte
und Schüler, die Verwaltungsseite, Fehlermeldungen, den CSV-Export (Deutsch:
`;` und Dezimalkomma, Englisch: `,` und Dezimalpunkt), den KI-Prompt und die
Wahr/Falsch-Schnellfrage. Bereits geöffnete Seiten wechseln beim nächsten
Neuladen. Nicknames sind in beiden Sprachen englisch; vorhandene
Fragensammlungen und frühere Ergebnisse werden nicht übersetzt.

## Lokal starten

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt          # Windows
# .venv/bin/pip install -r requirements.txt            # Linux/macOS
.venv/Scripts/uvicorn app.main:create_app --factory --reload --host 0.0.0.0 --port 8000
```

Das Admin-Token wird beim ersten Start in `data/admin_token.txt` angelegt
(oder über `WISSMA_ADMIN_TOKEN` gesetzt). Dann `http://localhost:8000/admin`
öffnen.

Zum Testen mit echten iPads im lokalen Netz `http://<pc-ip>:8000/` verwenden –
„Zum Home-Bildschirm“ als eigenständige App und die Zwischenablage brauchen
allerdings HTTPS; für vollständige Tests daher den VPS nutzen.

## Tests

```bash
.venv/Scripts/pip install -r requirements-dev.txt
.venv/Scripts/python -m pytest -q                 # API + Echtzeit-Ablauf
.venv/Scripts/python tests/e2e_browser.py         # Headless Edge/Chrome, Screenshots in tests/screens/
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
```

Zeigt eine öffentliche Domain auf den Server (Ports 80/443 offen), startet
`docker compose --profile https up -d --build` den mitgelieferten Caddy mit
automatischem HTTPS.
Backup: `docker compose exec wissma python -c "import sqlite3; sqlite3.connect('data/wissma.db').backup(sqlite3.connect('data/backup.db'))"`
und `data/backup.db` mit `docker compose cp wissma:/app/data/backup.db .` herauskopieren.

## Deployment (VPS, 1 vCPU / 2 GB reichen völlig)

```bash
sudo useradd --system --home /opt/wissma wissma
sudo git clone <repo> /opt/wissma        # oder den Ordner kopieren
cd /opt/wissma
sudo python3 -m venv .venv && sudo .venv/bin/pip install -r requirements.txt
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

## Datenschutz

Schülerinnen und Schüler haben keine Konten; Geräte werden über eine
Zufalls-ID und einen generierten Nickname erkannt (Adjektiv + Tier aus
sorgfältig ausgewählten, unverfänglichen Listen). Kein Tracking, keine
Drittanbieter. Hosting in der EU.
Vergangene Stunden (Runden, Antworten) werden nach einem Jahr automatisch
gelöscht (geprüft beim Start und täglich; `WISSMA_RETENTION_DAYS`, Standard 365).
Punkte aus gelöschten Stunden verschwinden ebenfalls aus der Rangliste.

## Aufbau

```
app/main.py       HTTP-API, WebSockets, Seiten, CSV-Export
app/live.py       laufende Stunden: Runden, Timer, Antworten, Push an die Geräte
app/db.py         SQLite-Schema
app/nicknames.py  Wortlisten für Nicknames
app/i18n.py       Sprache der Anwendung (Tabelle settings) + Server-Texte (Fehler, CSV, Seitentitel)
static/           student.*, teacher.*, admin.html, qformat.js (Textformat für Fragen),
                  i18n.js (alle Texte der Oberfläche, de + en)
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
Das Repository ist privat, damit auch das Image. Auf jedem Host einmal anmelden
(Passwort = Personal Access Token nur mit dem Recht `read:packages`,
GitHub → Settings → Developer settings → Tokens (classic)):
```
docker login ghcr.io -u hoepfnerj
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
