# STEP 3 IMPLEMENTED — Onboarding / Branchen-Start / Setup Studio

Diese Version erweitert die vollständige Schritt-2-Basis um ein deutlich stärkeres Startsystem für neue Firmen und Branchen.

## Umgesetzt

### 1) Preset-Engine / Branchen-Starter-Kits
Neue zentrale Logik in `saas/onboarding_presets.py`:
- 9 Presets:
  - Freelancer / Solo
  - Agentur
  - Beratung / Coaching
  - Handwerk / Bau
  - E-Commerce
  - Praxis / Studio
  - Projektgeschäft / B2B
  - Vermietung / Immobilien
  - SaaS / Subscription
- pro Preset vorbereitet:
  - empfohlene Module
  - Workspace-Startmodul + Favoriten
  - Dashboard-Fokus
  - Starter-Checkliste
  - empfohlene Ausgaben-/Einnahmen-Kategorien
  - Account-Mapping-Regeln
  - Nummernkreise
  - Zahlungsarten
  - Steuerregeln
  - Terminarten / Booking Types
  - Dokumentvorlagen
  - E-Mail-Vorlagen
  - Workflow-Labels / Status-Anpassungen
  - Custom Fields
  - Goals / Defaults / Company-Setup-Werte

### 2) Onboarding verbessert
`onboarding.html` wurde erweitert:
- Branchen-/Preset-Auswahl direkt im Startscreen
- visuelle Preset-Karten
- Empfehlung basierend auf `business_type`
- Starter-Kit wird direkt nach dem ersten Submit auf die Default-Company angewendet

### 3) Company Setup Wizard erweitert
`company_setup.html` + `routes_main.py`:
- Step 1 enthält jetzt Preset-/Starter-Kit-Auswahl
- Setup nutzt aktuelles oder empfohlenes Profil automatisch weiter
- Review-Step zeigt jetzt Starter-Kit-Status (Vorlagen, Favoriten, Nummernkreise, Mapping-Regeln, Terminarten etc.)
- direkter Einstieg ins neue Setup Studio

### 4) Neues Setup Studio
Neue Live-Seite:
- Route: `main.workspace_live_settings_setup_studio`
- Template: `workspace_live_settings_setup_studio.html`
- in `premium_structure.py` unter Einstellungen eingebunden

Inhalt:
- aktuelles Branchenprofil
- offene nächste Schritte
- Setup-Checkliste
- Starter-Kit-Bestand
- empfohlene Kategorien
- Quick Launch zu den wichtigsten Setup- und Produktionsseiten
- Produktivitätszähler (Kunden, Lieferanten, Rechnungen, Ausgaben)

### 5) Branchen-Template-Seite stark erweitert
`workspace_live_branch_template.html` + `/api/settings/branch-template`:
- deutlich umfangreichere Preview
- zeigt jetzt u. a.:
  - Dashboard-Fokus
  - Kategorien
  - Workspace-Defaults
  - Starter-Paket-Stats
  - Checkliste
  - Workflow-Labels
- zusätzliche Optionen beim Anwenden:
  - Settings/Defaults
  - Nummernkreise
  - Steuerregeln
  - Zahlungsarten
  - Terminarten
  - Dokument-/E-Mail-Vorlagen
  - Workspace-Defaults
  - Kontierung / Mappings
  - optionales Überschreiben bestehender Defaults

## Kompatibilität
- bestehende Funktionen wurden nicht entfernt
- die Erweiterung arbeitet defensiv: vorhandene Daten bleiben standardmäßig erhalten
- fehlende Defaults werden ergänzt; stärkeres Überschreiben ist nur optional möglich

## Technische Prüfung
- Python-Dateien syntaktisch geprüft (`py_compile`)
- neue/angepasste Templates auf Jinja-Syntax geprüft
