from __future__ import annotations

from typing import Any, Dict, List, Tuple

# Premium, branchenübergreifende Modulstruktur (Hub + Platzhalterseiten)
# Existing pages can point to real endpoints; everything else renders provisional placeholders.
PREMIUM_SECTIONS: List[Dict[str, Any]] = [
    {
        "key": "dashboard",
        "title": "Dashboard",
        "icon": "bi-speedometer2",
        "description": "Übersicht, KPIs und tägliche Steuerung.",
        "items": [
            {"code": "dashboard/overview", "title": "Übersicht", "endpoint": "main.dashboard", "status": "implemented", "desc": "KPIs & Schnellzugriffe"},
            {"code": "dashboard/cashflow", "title": "Cashflow", "endpoint": "main.dashboard", "status": "implemented", "desc": "Cashflow-Chart & Trends"},
            {"code": "dashboard/open-items", "title": "Offene Posten", "endpoint": "main.dashboard_open_items", "status": "implemented", "desc": "Forderungen / Verbindlichkeiten Übersicht (Workspace Phase 1)"},
            {"code": "dashboard/tasks-reminders", "title": "Aufgaben / Erinnerungen", "endpoint": "main.dashboard_tasks_reminders", "status": "implemented", "desc": "To-dos, Mahnungen, Fälligkeiten (Workspace Phase 1)"},
            {"code": "dashboard/recent-activity", "title": "Letzte Aktivitäten", "endpoint": "main.dashboard_recent_activity", "status": "implemented", "desc": "Timeline / Audit / letzte Änderungen (Workspace Phase 1)"},
            {"code": "dashboard/executive", "title": "Chef-Dashboard", "endpoint": "main.workspace_live_dashboard_executive", "status": "implemented", "desc": "Executive KPIs, Liquidität, Prioritäten"},
        ],
    },
    {
        "key": "sales",
        "title": "Vertrieb / Einnahmen",
        "icon": "bi-graph-up-arrow",
        "description": "CRM, Angebote, Aufträge, Rechnungen und Cash-In.",
        "items": [
            {"code": "sales/customers", "title": "Kunden (CRM)", "endpoint": "main.customers", "status": "implemented", "desc": "Kundenstammdaten & CRM"},
            {"code": "sales/quotes", "title": "Angebote", "endpoint": "main.dashboard_quotes", "status": "implemented", "desc": "Angebotsliste & Status (Workspace Phase 2)"},
            {"code": "sales/workflow", "title": "Sales Workflow", "endpoint": "main.workspace_live_sales_workflow", "status": "implemented", "desc": "Angebot → Auftrag → Rechnung → Zahlung → Mahnung"},
            {"code": "sales/quote-detail", "title": "Angebot Detail", "status": "implemented", "desc": "Positionen, PDF, Historie, Auftragsübergabe"},
            {"code": "sales/orders", "title": "Aufträge", "endpoint": "main.workspace_live_sales_orders", "status": "implemented", "desc": "Auftragsliste / Workflow / Teilfakturierung"},
            {"code": "sales/order-detail", "title": "Auftrag Detail", "status": "implemented", "desc": "Auftrag → Teilrechnung / Verlauf"},
            {"code": "sales/invoices", "title": "Rechnungen", "endpoint": "main.umsatz", "status": "implemented", "desc": "Rechnungsworkflow / Umsatz"},
            {"code": "sales/invoice-detail", "title": "Rechnung Detail", "endpoint": "main.umsatz", "status": "implemented", "desc": "Rechnung öffnen / zahlen / exportieren"},
            {"code": "sales/recurring-invoices", "title": "Wiederkehrende Rechnungen", "endpoint": "main.workspace_live_recurring_invoices", "status": "implemented", "desc": "Abo- / Intervall-Rechnungen"},
            {"code": "sales/credit-notes", "title": "Gutschriften", "endpoint": "main.workspace_live_sales_credit_notes", "status": "implemented", "desc": "Voll- und Teilgutschriften"},
            {"code": "sales/dunning", "title": "Mahnwesen", "endpoint": "main.workspace_live_dunning", "status": "implemented", "desc": "Mahnstufen & Erinnerungen"},
            {"code": "sales/income-cashin", "title": "Einnahmen (Cash-In)", "endpoint": "main.einnahmen", "status": "implemented", "desc": "Schnelle Einnahme-Erfassung"},
            {"code": "sales/payments-in", "title": "Zahlungen (Eingänge)", "endpoint": "main.money", "status": "implemented", "desc": "Zahlungseingänge & Matching"},
        ],
    },
    {
        "key": "purchases",
        "title": "Einkauf / Ausgaben",
        "icon": "bi-cart-check",
        "description": "Lieferanten, Belege, Verbindlichkeiten, Ausgaben.",
        "items": [
            {"code": "purchases/suppliers", "title": "Lieferanten", "endpoint": "main.workspace_live_suppliers", "status": "implemented", "desc": "Lieferantenliste & Stammdaten"},
            {"code": "purchases/workflow", "title": "Purchase Workflow", "endpoint": "main.workspace_live_purchases_workflow", "status": "implemented", "desc": "Prüfung → Freigabe → Zahlungslauf → Matching"},
            {"code": "purchases/supplier-detail", "title": "Lieferant Detail", "endpoint": "main.workspace_live_supplier_detail", "status": "implemented", "desc": "Zahlungsbedingungen, Dokumente"},
            {"code": "purchases/supplier-contacts", "title": "Lieferanten-Kontakte", "endpoint": "main.workspace_live_supplier_contacts", "status": "implemented", "desc": "Ansprechpartner je Lieferant"},
            {"code": "purchases/supplier-invoices", "title": "Eingangsrechnungen", "endpoint": "main.workspace_live_supplier_invoices", "status": "implemented", "desc": "Lieferantenrechnungen / Prüfung / Freigabe"},
            {"code": "purchases/supplier-payments", "title": "Lieferanten-Zahlungen", "endpoint": "main.workspace_live_supplier_payments", "status": "implemented", "desc": "Zahlungslauf, SEPA-Export, Matching"},
            {"code": "purchases/supplier-documents", "title": "Lieferanten-Dokumente", "endpoint": "main.workspace_live_supplier_documents", "status": "implemented", "desc": "Verträge, Belege, Dateien"},
            {"code": "purchases/expenses", "title": "Ausgaben", "endpoint": "main.expenses", "status": "implemented", "desc": "Ausgabenliste"},
            {"code": "purchases/expense-detail", "title": "Ausgabe Detail", "endpoint": "main.expenses", "status": "implemented", "desc": "Beleg, Kategorie, Zahlung"},
            {"code": "purchases/receipts-inbox", "title": "Beleg-Inbox", "endpoint": "main.workspace_live_receipts_inbox", "status": "implemented", "desc": "Upload / Analyse / Matching / Konvertierung (inkl. E‑Rechnung)"},
            {"code": "purchases/recurring-expenses", "title": "Wiederkehrende Ausgaben", "endpoint": "main.workspace_live_recurring_expenses", "status": "implemented", "desc": "Miete, SaaS, Verträge"},
            {"code": "purchases/payables", "title": "Verbindlichkeiten", "endpoint": "main.workspace_live_payables", "status": "implemented", "desc": "Offene Rechnungen / Fälligkeiten"},
            {"code": "purchases/payments-out", "title": "Zahlungen (Ausgänge)", "endpoint": "main.money", "status": "implemented", "desc": "Zahlungsausgänge & Abgleich"},
        ],
    },
    {
        "key": "catalog",
        "title": "Leistungen / Produkte",
        "icon": "bi-box-seam",
        "description": "Produkt-/Leistungskatalog, Preise, Kategorien.",
        "items": [
            {"code": "catalog/services", "title": "Leistungen", "endpoint": "main.workspace_live_catalog_services", "status": "implemented", "desc": "Dienstleistungs-Katalog"},
            {"code": "catalog/products", "title": "Produkte", "endpoint": "main.workspace_live_catalog_products", "status": "implemented", "desc": "Artikelstammdaten"},
            {"code": "catalog/price-lists", "title": "Preislisten", "endpoint": "main.workspace_live_catalog_price_lists", "status": "implemented", "desc": "B2B/B2C/Projektpreise"},
            {"code": "catalog/categories", "title": "Kategorien", "endpoint": "main.workspace_live_catalog_categories", "status": "implemented", "desc": "Produkt- und Leistungskategorien"},
            {"code": "catalog/inventory", "title": "Lager (optional)", "endpoint": "main.workspace_live_catalog_inventory", "status": "implemented", "desc": "Bestände, Bewegungen, Mindestbestand"},
        ],
    },
    {
        "key": "work",
        "title": "Projekte / Arbeit",
        "icon": "bi-kanban",
        "description": "Projekte, Aufgaben, Zeit, Termine und Ressourcen.",
        "items": [
            {"code": "work/projects", "title": "Projekte", "endpoint": "main.workspace_live_projects", "status": "implemented", "desc": "Projektliste, Status, Archiv & Zuordnung"},
            {"code": "work/project-reports", "title": "Project Report Center", "endpoint": "main.workspace_live_work_project_reports", "status": "implemented", "desc": "Portfolio-Übersicht: Budget, Earned, Unbilled, Alerts, Export"},
            {"code": "work/project-portfolio", "title": "Portfolio Heatmap", "endpoint": "main.workspace_live_work_project_portfolio", "status": "implemented", "desc": "Heatmap: Risiko (Budget %) × Value (Unbilled) + Drilldowns"},
            {"code": "work/project-detail", "title": "Projekt Detail", "endpoint": "main.workspace_live_projects", "status": "implemented", "desc": "Detailseite je Projekt: Budget, KPIs, Tasks, Zeit, Abrechnung"},
            {"code": "work/tasks", "title": "Aufgaben", "endpoint": "main.workspace_live_work_tasks", "status": "implemented", "desc": "Kanban, Filter, Verknüpfungen"},
            {"code": "work/time-tracking", "title": "Zeiterfassung", "endpoint": "main.workspace_live_work_time_tracking", "status": "implemented", "desc": "Timer, manuell, Abrechnung → Rechnung"},
            {"code": "work/project-budget", "title": "Projektbudget", "endpoint": "main.workspace_live_projects", "status": "implemented", "desc": "Im Projekt-Detail: Budget vs. Ist (Stunden/Netto)"},
            {"code": "work/project-profitability", "title": "Projektprofitabilität", "endpoint": "main.workspace_live_projects", "status": "implemented", "desc": "Im Projekt-Detail: Umsatz/Kosten/Profit"},
            {"code": "work/calendar", "title": "Kalender", "endpoint": "main.workspace_live_work_calendar", "status": "implemented", "desc": "Agenda: Tasks, Zeit, OPOS"},
            {"code": "work/appointments", "title": "Termine / Buchungen", "endpoint": "main.workspace_live_work_appointments", "status": "implemented", "desc": "Termine, Buchungen, Ressourcen, Status"},
            {"code": "work/resources", "title": "Ressourcen", "endpoint": "main.workspace_live_work_resources", "status": "implemented", "desc": "Raum / Gerät / Fahrzeug / Personal-Slots"},
            {"code": "work/booking-settings", "title": "Buchungs-Einstellungen", "endpoint": "main.workspace_live_work_booking_settings", "status": "implemented", "desc": "Terminarten / Puffer / Regeln"},
        ],
    },
    {
        "key": "finance",
        "title": "Finanzen / Buchhaltung",
        "icon": "bi-bank",
        "description": "Bank, Abgleich, Steuer, Kontierung und Exporte.",
        "items": [
            {"code": "finance/accounts", "title": "Konten / Kasse / Bank", "endpoint": "main.money", "status": "implemented", "desc": "Kontenübersicht"},
            {"code": "finance/bank-transactions", "title": "Banktransaktionen", "endpoint": "main.money", "status": "implemented", "desc": "Bewegungen & Importe"},
            {"code": "finance/matching", "title": "Zuordnungen (Matching)", "endpoint": "main.money", "status": "implemented", "desc": "Bank ↔ Beleg ↔ OPOS"},
            {"code": "finance/cashflow", "title": "Cashflow", "endpoint": "main.money", "status": "implemented", "desc": "Liquidität / Verlauf"},
            {"code": "finance/reconciliation", "title": "Abstimmung", "endpoint": "main.money", "status": "implemented", "desc": "Kontenabgleich"},
            {"code": "finance/categories", "title": "Kategorien / Kontierungen", "endpoint": "main.workspace_live_finance_categories", "status": "implemented", "desc": "Kontenmapping / Regeln"},
            {"code": "finance/cost-centers", "title": "Kostenstellen", "endpoint": "main.workspace_live_cost_centers", "status": "implemented", "desc": "Kostenstellen (Dimension) für Auswertung & Kontierung"},
            {"code": "finance/tax-overview", "title": "Steuercenter", "endpoint": "main.tax_center", "status": "implemented", "desc": "USt / UStVA / Exporte"},
            {"code": "finance/vat-reports", "title": "USt-Auswertungen", "endpoint": "main.tax_center", "status": "implemented", "desc": "USt pro Zeitraum / Satz"},
            {"code": "finance/account-mapping", "title": "Konten-Mapping (SKR)", "endpoint": "main.account_mapping", "status": "implemented", "desc": "SKR03 / SKR04 Regeln & Defaults"},
            {"code": "finance/exports", "title": "Exporte (CSV / DATEV etc.)", "endpoint": "main.money", "status": "implemented", "desc": "Exporte & Übergabe"},
            {"code": "finance/period-closing", "title": "Periodenabschluss", "endpoint": "main.period_closing", "status": "implemented", "desc": "Monats-/Quartalsabschluss, Checks & Export-Paket"},
            {"code": "finance/audit-log", "title": "Audit Log", "endpoint": "main.money", "status": "implemented", "desc": "Änderungshistorie / GoBD"},
        ],
    },
    {
        "key": "documents",
        "title": "Dokumente",
        "icon": "bi-folder2-open",
        "description": "Ablage, Vorlagen, Upload-Inbox, Branding-Dateien.",
        "items": [
            {"code": "documents/repository", "title": "Dokumentenablage", "endpoint": "main.money", "status": "implemented", "desc": "Zentrale Dateien & Belege"},
            {"code": "documents/templates", "title": "Vorlagen", "endpoint": "main.workspace_live_documents_templates", "status": "implemented", "desc": "Angebot / Rechnung / Vertrag"},
            {"code": "documents/upload-inbox", "title": "Upload Inbox", "endpoint": "main.workspace_live_documents_upload_inbox", "status": "implemented", "desc": "Drag&Drop / OCR Queue"},
            {"code": "documents/contracts", "title": "Verträge / Dateien pro Kunde/Projekt", "endpoint": "main.workspace_live_documents_contracts", "status": "implemented", "desc": "Ablage nach Entität"},
            {"code": "documents/email-templates", "title": "E-Mail-Vorlagen", "endpoint": "main.workspace_live_documents_email_templates", "status": "implemented", "desc": "Versandtexte / Signaturen"},
            {"code": "documents/branding", "title": "Branding / PDFs", "endpoint": "main.workspace_live_settings_brand_studio", "status": "implemented", "desc": "Logo, CI, PDF-Look"},
        ],
    },
    {
        "key": "reports",
        "title": "Berichte / Analysen",
        "icon": "bi-bar-chart",
        "description": "Reports, KPIs, Profitabilität und Exportauswertungen.",
        "items": [
            {"code": "reports/revenue", "title": "Umsatzberichte", "endpoint": "main.umsatz", "status": "implemented", "desc": "Umsatz, Forecast, KPIs"},
            {"code": "reports/expenses", "title": "Kostenberichte", "endpoint": "main.expenses", "status": "implemented", "desc": "Kosten nach Kategorie"},
            {"code": "reports/profit", "title": "Gewinn / Marge", "endpoint": "main.workspace_live_reports_profit", "status": "implemented", "desc": "P&L, Marge, Trends, Ziele"},
            {"code": "reports/customers", "title": "Kundenanalyse", "endpoint": "main.customers", "status": "implemented", "desc": "Top-Kunden / Segmente"},
            {"code": "reports/projects", "title": "Projektprofitabilität", "endpoint": "main.workspace_live_reports_projects", "status": "implemented", "desc": "Projektprofit, Budget, Watchlist, Export"},
            {"code": "reports/tax", "title": "Steuerauswertungen", "endpoint": "main.tax_center", "status": "implemented", "desc": "USt / Tax-Modi / Ausland"},
            {"code": "reports/custom", "title": "Individuelle Reports", "endpoint": "main.workspace_live_reports_custom", "status": "implemented", "desc": "Report Builder mit Filtern, Gruppierung und CSV"},
        ],
    },
    {
        "key": "automation",
        "title": "Automationen",
        "icon": "bi-magic",
        "description": "Regeln, Erinnerungen, Workflows und Benachrichtigungen.",
        "items": [
            {"code": "automation/rules", "title": "Regeln", "endpoint": "main.workspace_live_automation_rules", "status": "implemented", "desc": "Expense-Regeln + Reminder-Builder"},
            {"code": "automation/reminders", "title": "Erinnerungen", "endpoint": "main.workspace_live_automation_reminders", "status": "implemented", "desc": "Scan, Wiedervorlage, Run/Queue"},
            {"code": "automation/workflows", "title": "Workflows", "endpoint": "main.workspace_live_workflows", "status": "implemented", "desc": "Statusmodelle & Prozessphasen"},
            {"code": "automation/notifications", "title": "Benachrichtigungen", "endpoint": "main.workspace_live_automation_notifications", "status": "implemented", "desc": "Einstellungen & Digests"},
            {"code": "automation/recurring-jobs", "title": "Wiederkehrende Jobs", "endpoint": "main.workspace_live_automation_recurring_jobs", "status": "implemented", "desc": "Abo-Regeln + Run-Due"},
            {"code": "automation/workflow-logs", "title": "Workflow-Logs", "endpoint": "main.workspace_live_automation_workflow_logs", "status": "implemented", "desc": "Runs, Jobs, Audit – nachvollziehbar"},
        ],
    },
    {
        "key": "settings",
        "title": "Einstellungen / System",
        "icon": "bi-gear",
        "description": "Unternehmen, Rollen, Steuer, Integrationen, Customisierung.",
        "items": [
            {"code": "settings/company", "title": "Unternehmen", "endpoint": "main.settings", "status": "implemented", "desc": "Firmendaten"},
            {"code": "settings/control-center", "title": "Control Center", "endpoint": "main.workspace_live_settings_control_center", "status": "implemented", "desc": "Premium-Readiness, White-Label, Team & Billing"},
            {"code": "settings/brand-studio", "title": "Brand Studio", "endpoint": "main.workspace_live_settings_brand_studio", "status": "implemented", "desc": "White-Label, Portal, PDFs, Support-Texte"},
            {"code": "settings/setup-studio", "title": "Setup Studio", "endpoint": "main.workspace_live_settings_setup_studio", "status": "implemented", "desc": "Onboarding, Starter-Kit, Quickstart"},
            {"code": "settings/users-roles", "title": "Benutzer / Rollen", "endpoint": "main.workspace_live_roles_permissions", "status": "implemented", "desc": "Team, Rollen, feinere Rechte"},
            {"code": "settings/team-invitations", "title": "Einladungen", "endpoint": "main.workspace_live_team_invitations", "status": "implemented", "desc": "Invite-Links, Resend, Historie"},
            {"code": "settings/approvals", "title": "Freigaben", "endpoint": "main.workspace_live_team_approvals", "status": "implemented", "desc": "Policies, Queue, Entscheide"},
            {"code": "settings/team-activity", "title": "Team-Aktivität", "endpoint": "main.workspace_live_team_activity", "status": "implemented", "desc": "Audit, Rechte-Änderungen, Verlauf"},
            {"code": "settings/workspace-experience", "title": "Workspace Experience", "endpoint": "main.workspace_live_settings_workspace_experience", "status": "implemented", "desc": "Dichte, Motion, Startmodul, mobile UX"},
            {"code": "settings/workspace-favorites", "title": "Workspace Favoriten", "endpoint": "main.workspace_live_settings_workspace_favorites", "status": "implemented", "desc": "Quick Launch, Favoriten, letzte Nutzung"},
            {"code": "settings/saved-views", "title": "Gespeicherte Views", "endpoint": "main.workspace_live_settings_saved_views", "status": "implemented", "desc": "Filtersets pro Modul, Defaults, Schnellzugriff"},
            {"code": "settings/locations", "title": "Standorte / Mandanten", "endpoint": "main.modules", "status": "implemented", "desc": "Multi-Company / Mandanten"},
            {"code": "settings/number-ranges", "title": "Nummernkreise", "endpoint": "main.workspace_live_settings_number_ranges", "status": "implemented", "desc": "Angebot/Auftrag/Rechnung/Gutschrift/Kunden/Lieferanten"},
            {"code": "settings/tax", "title": "Steuer / Währungen", "endpoint": "main.workspace_live_settings_tax", "status": "implemented", "desc": "Steuerregeln, Währungen, EU/Ausland"},
            {"code": "settings/payment-methods", "title": "Zahlungsarten", "endpoint": "main.workspace_live_settings_payment_methods", "status": "implemented", "desc": "Methoden, Defaults, Konditionen"},
            {"code": "settings/custom-fields", "title": "Custom Fields / Felder", "endpoint": "main.workspace_live_custom_fields", "status": "implemented", "desc": "Branchenflexibilität"},
            {"code": "settings/workflows", "title": "Workflows / Status", "endpoint": "main.workspace_live_workflows", "status": "implemented", "desc": "Statusmodelle & Phasen"},
            {"code": "settings/integrations", "title": "Integrationen", "endpoint": "main.workspace_live_settings_integrations", "status": "implemented", "desc": "Bank, Stripe, E-Mail, API, Accounting, Shop"},
            {"code": "settings/plans-billing", "title": "Pläne / Billing", "endpoint": "main.workspace_live_settings_billing_control", "status": "implemented", "desc": "Pakete & Upgrade"},
            {"code": "settings/data-export-import", "title": "Daten Export / Import", "endpoint": "main.money", "status": "implemented", "desc": "Export/Import Zentrale"},
            {"code": "settings/branch-template", "title": "Branchen-Template", "endpoint": "main.workspace_live_branch_template", "status": "implemented", "desc": "Preset-Auswahl je Branche"},
            {"code": "settings/design-studio", "title": "Design Studio", "endpoint": "main.design_studio", "status": "implemented", "desc": "UI / Theme / Farben"},
            {"code": "settings/3d-cockpit", "title": "3D Cockpit", "endpoint": "main.mode_3d", "status": "implemented", "desc": "3D Workspace"},
        ],
    },
]


def flatten_premium_sections() -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    flat: List[Dict[str, Any]] = []
    by_code: Dict[str, Dict[str, Any]] = {}
    for s in PREMIUM_SECTIONS:
        for item in s.get("items", []):
            row = dict(item)
            row["section_key"] = s.get("key")
            row["section_title"] = s.get("title")
            row["section_icon"] = s.get("icon")
            flat.append(row)
            by_code[row["code"]] = row
    return flat, by_code
