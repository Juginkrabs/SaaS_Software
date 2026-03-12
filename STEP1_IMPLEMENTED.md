# Schritt 1 – tatsächlich umgesetzt

Diese ZIP basiert auf der vollständigen Original-ZIP und erweitert sie um drei echte Workspace-Live-Module:

1. Lieferanten-Kontakte
   - neues Modell `SupplierContact`
   - mehrere Ansprechpartner pro Lieferant
   - Rollen, Abteilung, E-Mail, Telefon, Mobil
   - Primärkontakt, Buchhaltung, Einkauf, Aktiv/Inaktiv
   - API zum Listen, Speichern und Löschen
   - neue Live-Seite `workspace_live_supplier_contacts.html`

2. Lieferanten-Dokumente
   - echtes Live-Modul statt Placeholder
   - vorhandene Dokumente mit Lieferanten verknüpfen
   - neue Dokumente hochladen und direkt verlinken
   - kompatibel mit `Document`, `DocumentVersion`, `SupplierDocumentLink`, `UploadInboxItem`
   - API zum Listen, Verknüpfen, Uploaden, Entkoppeln
   - neue Live-Seite `workspace_live_supplier_documents.html`

3. Finanzen / Kategorien / Kontierungen
   - echtes Live-Modul statt Placeholder
   - zentrale Übersicht über Ausgaben-Kategorien und Einnahme-Typen
   - Mapping-Coverage, Defaults für Ausgaben/Einnahmen
   - Nutzung bestehender `AccountMapping`-Logik
   - neue API `GET /api/finance/categories/center`
   - neue Live-Seite `workspace_live_finance_categories.html`

Zusätzlich:
- `premium_structure.py` auf implemented + echte Endpoints umgestellt
- Supplier-Modell um persistente Bankfelder ergänzt (`iban`, `bic`, `bank_name`, `account_holder`, `sepa_remittance_hint`)
- Lieferanten-Seite mit Direktlinks zu Kontakte/Dokumente ergänzt
- Python-Dateien syntaktisch geprüft (`py_compile`)
