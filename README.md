# KMU Dashboard SaaS (Flask + klassisches JavaScript)

Eine **laufende, minimal-funktionale** SaaS-Webapp für kleine Unternehmen:
- Startseite + Pricing (20 / 50 / 75 €)
- Registrierung/Login (Session, Passwörter gehasht) + **3D Flip Auth Portal** (Register ↔ Login)
- Neu (Enterprise Auth): **Sessions-Übersicht + Widerruf**, **Trusted Devices** (OTP bei neuem Gerät), **Magic Link Login** (optional), **Passkeys (Beta UI)**
- Onboarding (Betriebsart, Firmenname)
- Dashboard mit Sidebar + Top-Navigation (inkl. Suche)
- Seiten: **Geld**, **Kunden**, **Ausgaben**, **Suche**, **Einstellungen**, **KI-Board (optional)**
- Neu: **Einnahmen (Cash‑In)** als eigene Seite (Übersicht + Erfassen + Liste)
- Multi-User / Mandantenfähig (jede*r User sieht nur eigene Daten)
- CSV Export (Kunden, Ausgaben, Transaktionen)
- Bank-CSV Import (Pro)
- Dateiupload für Rechnungen (Premium)
- Neu (Batch 5): **Beleg-Inbox** (Premium) – Upload-Queue für Belege, PDF-Text-Analyse, Vorschläge, Bank-Matching, 1-Klick-Konvertierung in Ausgaben

UI Notes:
- **/auth/register** und **/auth/login** sind jetzt eine gemeinsame "Auth Portal" Oberfläche.
  Klick auf Login/Registrieren klappt die Karte mit einer 3D‑Transition um (ohne Reload; Links funktionieren trotzdem als Fallback).
- Auf der Startseite gibt es unten rechts eine **Schnell‑Navigation**, damit man ohne Hochscrollen zwischen Sektionen springen kann.
- Unter **Account & Sicherheit** gibt es einen neuen Block „Login‑Sicherheit (Enterprise)“: Sessions, Geräte, Magic Link, Passkeys (Beta).

## Start (lokal)

```bash
cd <dein-ordner>
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/Mac:
# source .venv/bin/activate

pip install -r requirements.txt
copy .env.example .env   # Windows
# cp .env.example .env   # Linux/Mac
flask --app app run --debug
```

## Neu: Design Studio + 3D Cockpit

- **Design Studio**: `/design-studio` (UI Token: Radius/Blur/Density/Scale etc. – lokal im Browser)
- **3D Cockpit (Beta)**: `/mode/3d` (WASD + Mouse, Panels sind echte Seiten via same-origin iframes)

Tipp: Im 3D Cockpit kannst du mit **E** zwischen *Fly* und *Interact* wechseln.


### Neu (v2): Branding Presets + 3D Map/Edit

- **Settings → Branding (Firma)**: Logo‑URL, Farben (Accent/Accent2), Schrift, Theme/Preset Defaults.
  - „Auf diesem Gerät anwenden“ schreibt die Defaults in den Browser (LocalStorage) und lädt neu.
  - „Lokale Overrides löschen“ entfernt lokale Theme/Accent/Font Overrides.

- **3D Cockpit**:
  - **Map** (Button oder Taste **M**) zeigt Mini‑Map + Teleport‑Liste.
  - **Edit** (Button oder Taste **P**) aktiviert Drag‑&‑Drop der Portals (am Header/Bar ziehen).
    - **Alt+Drag** = Tiefe (Z), **Shift** = feinere Bewegung.
  - **Save** speichert Portal‑Layout pro aktiver Firma (LocalStorage). **Reset Layout** setzt Default.


## .env

- `SECRET_KEY` unbedingt setzen
- `DATABASE_URL` optional (Default: SQLite in instance/app.db)
- `OPENAI_API_KEY` optional (nur Premium KI-Board)

Zusätzliche Production-Flags:
- `ASYNC_PROCESSING=1` → OCR/Inbox Analyse als Background Job (Worker läuft separat)
- `ENABLE_CSP=1` → Content Security Policy Header
  - `CSP_MODE=relaxed` (Default) lässt Inline-Skripte/onclick zu (UI bricht nicht)
  - `CSP_MODE=strict` ist möglich, erfordert aber Refactoring von Inline-Handlern
- `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` → Postgres Pool-Tuning
- `AUTO_BOOTSTRAP_SCHEMA=0|1` → steuert automatisches `create_all()`/Schema-Bootstrap
- `ALLOW_DEV_BILLING_FALLBACK=0|1` → schützt Dev-Planaktivierung ohne Stripe

## Deployment (Beispiel)

```bash
gunicorn -w 2 -b 0.0.0.0:8000 "app:create_app()"
```

### Production (Postgres + Docker)

Im Root liegt ein `docker-compose.yml`:

```bash
docker compose up --build
```

Services:
- `db` = Postgres
- `web` = Gunicorn
- `worker` = Background Worker (OCR/Inbox Jobs)

### Migrations (Flask-Migrate / Alembic)

Ab Phase 1 ist das Projekt migrations-first vorbereitet.

Bei bereits vorhandener Datenbank zuerst auf die Baseline setzen:

```bash
python manage.py db stamp 0001_phase1_money_hardening
python manage.py db upgrade
```

Für frische lokale SQLite-Datenbanken bleibt der Komfort-Bootstrap aktiv.
Für produktive Postgres-Umgebungen ist `AUTO_BOOTSTRAP_SCHEMA` standardmäßig aus,
damit Schema-Änderungen nur noch über Migrationen laufen.

## Bank-CSV Import

Unter **Geld → Bank-CSV Import**: Header `date,description,amount` (UTF-8).
- `amount` positiv = Einnahme, negativ = Ausgabe

## Beleg-Inbox (Batch 5)

Im **Workspace** unter **Einkauf/Ausgaben → Beleg-Inbox**:

- Upload PDF/JPG/PNG (Premium)
- Best‑effort Analyse für PDFs (Text-Extraktion) → Vorschläge für Partner/Datum/Betrag
- Vorschläge für Kategorie/Konto/TaxKey via Regeln + Supplier-Defaults
- Bank-Matching Vorschläge (Betrag + Datum + Text) und Link zu Bankumsatz
- Konvertierung in eine Ausgabe inkl. GoBD Document-Link + Custom Fields


## E‑Rechnung (XRechnung / ZUGFeRD)

Auf der **Umsatz/Rechnungen**‑Seite kannst du jetzt E‑Rechnungen exportieren:

- **XRechnung (UBL 2.1 XML)**: Download über die Rechnungs‑Details → Dropdown neben „PDF“.
- **ZUGFeRD XML (CII)**
- **ZUGFeRD PDF (Hybrid)**: PDF mit eingebettetem XML‑Anhang (pragmatisch; PDF/A‑3 wird nicht erzwungen).
- **E‑Rechnung Check**: zeigt wichtige Pflichtfelder/Hinweise (kein vollständiger offizieller Validator).

Direkt‑Downloads:
- `/invoice/<id>/xrechnung.xml`
- `/invoice/<id>/zugferd.xml`
- `/invoice/<id>/zugferd.pdf`

API‑Check:
- `/api/finance/invoices/einvoice_validate?invoice_id=<id>`

Tipp für B2G: im Rechnungs‑„Erweitert“ Bereich **BuyerReference** und **Empfänger‑Scheme/ID** (z.B. Leitweg‑ID 0204) pflegen.

## Punkt 5: OCR + E-Mail Import (Beleg-Inbox)

### OCR (Bilder)
- Für JPG/PNG kann die Inbox jetzt **OCR** nutzen (optional).
- Voraussetzung (System): **Tesseract** installiert.
- Python Dependencies: `Pillow`, `pytesseract` (in requirements.txt).

Wenn Tesseract fehlt, läuft die App trotzdem weiter – du gibst Daten manuell ein.

### Background Jobs (optional, professional)

Wenn `ASYNC_PROCESSING=1` gesetzt ist, wird die Inbox-Analyse als Job in der DB gespeichert.
Starte zusätzlich zum Web-Prozess einen Worker:

```bash
ASYNC_PROCESSING=1 python worker.py
```

Die UI pollt dann `/api/jobs/status` und zeigt Fortschritt/Status an.

### E-Mail Import
- Du kannst **.eml** Dateien direkt in der Beleg‑Inbox hochladen.
- Jede E-Mail‑Anlage (PDF/JPG/PNG/XML) wird als eigener Inbox‑Eintrag angelegt.
- Optionaler Mailhook:
  - In der Inbox wird eine **Mailhook URL** angezeigt.
  - POST an diese URL mit raw RFC822 bytes oder multipart field `eml`.

## Punkt 6: Billing + Security/DSGVO + SaaS-Härtung

### Billing
- Seite: `/billing`
- Optional Stripe:
  - `.env` mit `STRIPE_SECRET_KEY`, `STRIPE_PRICE_PRO`, `STRIPE_PRICE_PREMIUM`, `STRIPE_WEBHOOK_SECRET`.
  - Webhook Endpoint: `/api/billing/stripe/webhook`

Ohne Stripe läuft ein Dev‑Fallback (Plan wird direkt aktiviert).

### Account & Sicherheit
- Seite: `/account/security`
- Features:
  - E-Mail Verifikation (optional SMTP)
  - Passwort‑Reset (optional SMTP)
  - Passwort ändern
  - GDPR Export ZIP: `/api/account/export.zip`
  - Account anonymisiert löschen: `/api/account/delete`

### SMTP
Konfiguration via `.env`:
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM`

Ohne SMTP werden Links im Dev‑Modus in der UI angezeigt.


## Production Finish (Ops Center + JSON Logs + Index Tuning)

### Ops Center (UI)
Seite:
- `/ops`

Enthält:
- **One‑Click Production Checklist** (DB/Migrations/Security/Worker/Jobs/Integrationen)
- **Jobs Queue** (Retry/Cancel/Purge)
- **Worker Heartbeats** (online/offline)
- **Logs Tail** (wenn `LOG_FILE` gesetzt ist)
- **DB Info** (Dialekt/Version/Alembic)

### Enterprise Finish (Health Dashboard + Vacuum Hints + Ops Report ZIP)

Neu im Ops Center:
- **Health Tab**: Live‑Snapshot aus Postgres `pg_stat_*` (Connections, Locks, Long Queries, Table/Index Sizes)
- **Autovacuum/Vacuum Hinweise**: Top Tabellen nach Dead Tuples + Empfehlungen (VACUUM ANALYZE)
- **Report ZIP Export**: Ein Klick erzeugt ein ZIP mit `checklist.json`, `health.json`, `jobs.json`, `workers.json`, `logs_tail.txt`.

Endpoints:
- `GET /api/ops/health`
- `GET /api/ops/report.zip`

Rechte:
- Ops Center ist **tenant-scoped**.
- **Owner/Admin** (Einstellungen → Rollen & Rechte) dürfen Health/Jobs/Logs verwalten.
- Optional kann `OPS_ADMIN_EMAILS` weiterhin als Plattform-Override genutzt werden.



## Enterprise++ (Query Observability + Alerting + PDF Report)

Neu im Ops Center:
- **Queries Tab**:
  - **pg_stat_statements** (wenn aktiv): Top Queries nach total_time
  - **Slow Query Log** (App‑intern): DB‑basiertes Slowlog mit Threshold
- **Alerts Tab**:
  - **Rules UI** (failed_jobs, queued_jobs, worker_offline, slow_queries, locks_waiting)
  - **Events** (append-only) + Acknowledge
  - Optional E‑Mail Notify (SMTP)
- **Report PDF**: Ops Report zusätzlich als PDF

Endpoints:
- `GET /api/ops/pg_stat_statements`
- `GET /api/ops/slowlog`
- `POST /api/ops/slowlog/purge`
- `GET /api/ops/alerts/status`
- `POST /api/ops/alerts/rules/save`
- `POST /api/ops/alerts/rules/<id>/delete`
- `POST /api/ops/alerts/events/<id>/ack`
- `GET /api/ops/report.pdf`


## Enterprise+++ (Presets + Templates + Better PDF)

Neu im Ops Center:
- **Observability Presets** (Queries Tab): tenant‑scoped Thresholds für Slow Query Logging (ohne Deploy)
- **Reset pg_stat_statements** Button (Queries Tab)
- **Alert Templates** (Alerts Tab): Branchen‑Defaults (Freelancer/Agentur/E‑Commerce/Gastro)
- **Report PDF**: Tabellen‑Layout + Seitenzahlen (deutlich „Steuerberater/IT‑Ops‑tauglicher“)

Endpoints:
- `GET /api/ops/observability/settings`
- `POST /api/ops/observability/preset`
- `POST /api/ops/pg_stat_statements/reset`
- `GET /api/ops/alerts/templates`
- `POST /api/ops/alerts/templates/apply`

Hinweis:
- Presets/Templates **löschen keine** Custom Rules oder Daten – sie passen nur Defaults an.

Konfiguration (Beispiele):
```
# Slow Query Capture
SLOW_QUERY_LOG=1
SLOW_QUERY_THRESHOLD_MS=800

# Alert Scan (Worker)
OPS_ALERT_SCAN_SECONDS=60
OPS_ALERT_DEFAULT_EMAILS=ops@deinedomain.de
```

### pg_stat_statements aktivieren (Docker Compose)
In dieser Repo-Version startet Postgres (für frische Volumes) mit:
- `shared_preload_libraries=pg_stat_statements`
- init Script `CREATE EXTENSION pg_stat_statements;`

Wenn du schon ein bestehendes DB-Volume hast, musst du die Extension einmalig nachziehen (z.B. via psql):
```
CREATE EXTENSION pg_stat_statements;
```

### Logging (JSON)
Standard: JSON Logs nach stdout.

Wichtige `.env` Variablen:
- `LOG_LEVEL=INFO`
- `LOG_FORMAT=json` (oder `text`)
- Optional: `LOG_FILE=./logs/app.log`

Jede HTTP‑Request wird mit Request‑ID geloggt und der Header `X-Request-Id` wird zurückgegeben.

### Postgres Index Tuning
Beim App‑Start werden (idempotent) sinnvolle **Composite‑Indexes** erzeugt, sobald die DB Postgres ist.
Das verbessert u.a.:
- Inbox‑Listen
- Ledger‑Listen
- Matching
- Job‑Queue Polling

### Worker Heartbeat
`worker.py` schreibt alle `WORKER_HEARTBEAT_SECONDS` einen Heartbeat in die DB.
Im Ops Center wird der Worker als online angezeigt, wenn der letzte Heartbeat jünger als `WORKER_STALE_SECONDS` ist.
