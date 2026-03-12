from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional
import re

from .extensions import db
from .premium_structure import flatten_premium_sections

PRESET_VERSION = 3


def _numbering(prefix: str, label: str) -> dict:
    return {
        'label': label,
        'prefix': prefix,
        'suffix': '',
        'separator': '-',
        'pad_length': 4,
        'start_no': 1,
        'reset_policy': 'yearly',
        'include_year': True,
        'year_digits': 4,
        'active': True,
    }


_COMMON_PAYMENT_METHODS = [
    {
        'method_key': 'bank_transfer', 'label': 'Banküberweisung', 'category': 'bank',
        'instructions': 'Bitte unter Angabe der Rechnungsnummer überweisen.', 'due_days': 14,
        'is_default': True,
    },
]

_COMMON_EMAIL_TEMPLATES = [
    {
        'name': 'Willkommen', 'template_key': 'welcome', 'purpose': 'welcome',
        'subject': 'Willkommen bei {{company_name}}',
        'body': 'Hallo {{customer_name}},\n\nwillkommen bei {{company_name}}. Wir freuen uns auf die Zusammenarbeit.\n\nViele Grüße\n{{company_name}}',
        'trigger_hint': 'nach Kundenanlage / Start der Zusammenarbeit',
    },
    {
        'name': 'Rechnung Versand', 'template_key': 'invoice_send', 'purpose': 'invoice_send',
        'subject': 'Rechnung {{invoice_no}} von {{company_name}}',
        'body': 'Hallo {{customer_name}},\n\nanbei erhalten Sie die Rechnung {{invoice_no}}. Bei Fragen melden Sie sich jederzeit gern.\n\nViele Grüße\n{{company_name}}',
        'trigger_hint': 'nach Finalisierung einer Rechnung',
    },
]

_COMMON_DOCUMENT_TEMPLATES = [
    {
        'name': 'Standard Angebot', 'template_kind': 'quote',
        'subject': 'Angebot {{quote_no}}',
        'body': 'Angebot für {{customer_name}}\n\nLeistungsbeschreibung:\n{{items_table}}\n\nGültig bis: {{valid_until}}',
        'filename_pattern': 'Angebot_{{quote_no}}',
    },
    {
        'name': 'Standard Rechnung', 'template_kind': 'invoice',
        'subject': 'Rechnung {{invoice_no}}',
        'body': 'Rechnung an {{customer_name}}\n\nLeistungszeitraum: {{service_period}}\n\n{{items_table}}',
        'filename_pattern': 'Rechnung_{{invoice_no}}',
    },
]


BRANCH_PRESETS: Dict[str, Dict[str, Any]] = {
    'freelancer': {
        'label': 'Freelancer / Solo',
        'business_type': 'Freelancer',
        'description': 'Lean Setup für Dienstleister, Creator und Solo-Selbstständige.',
        'enabled_modules': ['agency'],
        'workspace': {
            'start_code': 'dashboard/overview',
            'favorites': ['dashboard/overview', 'sales/customers', 'sales/quotes', 'sales/invoices', 'purchases/expenses', 'money/accounts'],
        },
        'dashboard_focus': ['Liquidität', 'Angebote', 'Offene Rechnungen', 'Tools & Abos'],
        'starter_checklist': [
            'Firmenprofil prüfen', 'Zahlungsziel festlegen', 'Ersten Kunden anlegen', 'Erstes Angebot senden', 'Wiederkehrende Tools erfassen'
        ],
        'categories': {
            'expense_categories': ['Software', 'Hardware', 'Marketing', 'Reisen', 'Weiterbildung'],
            'income_types': ['Projekt', 'Retainer', 'Workshop', 'Coaching'],
        },
        'setup_defaults': {
            'settings': {
                'country': 'DE', 'language': 'de', 'currency': 'EUR', 'timezone': 'Europe/Berlin',
                'default_tax_mode': 'standard', 'vat_rates_json': [19.0, 7.0],
                'payment_methods_json': ['bank_transfer', 'paypal'], 'default_payment_method': 'bank_transfer',
                'fiscal_year_start_month': 1,
            },
            'profile': {
                'payment_terms_days': 14,
                'footer_text': 'Vielen Dank für Ihren Auftrag. Bitte bei der Überweisung die Rechnungsnummer angeben.',
            },
            'goals': {
                'monthly_revenue_target': 8000.0, 'target_profit_margin_pct': 35.0,
                'monthly_expense_cap': 2500.0, 'liquidity_buffer': 3000.0, 'runway_min_days': 30,
            },
        },
        'numbering': {
            'quote': _numbering('ANG', 'Angebote'),
            'sales_order': _numbering('AUF', 'Aufträge'),
            'invoice': _numbering('RE', 'Rechnungen'),
            'credit_note': _numbering('GS', 'Gutschriften'),
            'customer': _numbering('K', 'Kunden'),
            'supplier': _numbering('L', 'Lieferanten'),
        },
        'payment_methods': _COMMON_PAYMENT_METHODS + [
            {'method_key': 'paypal', 'label': 'PayPal', 'category': 'wallet', 'instructions': 'PayPal Zahlung möglich.', 'provider_name': 'PayPal', 'due_days': 0, 'is_default': False},
        ],
        'tax_rules': [
            {'code': 'de_std_19', 'name': 'DE Standard 19%', 'tax_rate': 19.0, 'tax_mode': 'standard', 'region_scope': 'domestic', 'country_code': 'DE', 'tax_key': '19', 'account_hint': '8400', 'is_default': True},
            {'code': 'de_red_7', 'name': 'DE Ermäßigt 7%', 'tax_rate': 7.0, 'tax_mode': 'standard', 'region_scope': 'domestic', 'country_code': 'DE', 'tax_key': '7', 'account_hint': '8300', 'is_default': False},
        ],
        'workflow_statuses': {
            'quote': [
                {'status_key': 'draft', 'label': 'In Arbeit', 'color': 'secondary', 'description': 'Angebot wird vorbereitet', 'is_default': True},
                {'status_key': 'sent', 'label': 'Versendet', 'color': 'info', 'description': 'Beim Kunden'},
                {'status_key': 'accepted', 'label': 'Gewonnen', 'color': 'success', 'description': 'Beauftragt'},
                {'status_key': 'declined', 'label': 'Verloren', 'color': 'danger', 'description': 'Nicht gewonnen'},
                {'status_key': 'converted', 'label': 'Umgesetzt', 'color': 'dark', 'description': 'In Auftrag/Rechnung gewandelt'},
            ],
            'invoice': [
                {'status_key': 'draft', 'label': 'Entwurf', 'color': 'secondary', 'description': 'Noch intern'},
                {'status_key': 'open', 'label': 'Offen', 'color': 'warning', 'description': 'Wartet auf Zahlung', 'is_default': True},
                {'status_key': 'partial', 'label': 'Teilzahlung', 'color': 'info', 'description': 'Teilweise bezahlt'},
                {'status_key': 'paid', 'label': 'Bezahlt', 'color': 'success', 'description': 'Abgeschlossen'},
                {'status_key': 'cancelled', 'label': 'Storniert', 'color': 'dark', 'description': 'Nicht mehr aktiv'},
            ],
        },
        'custom_fields': {
            'invoice': [
                {'field_key': 'projekt_code', 'label': 'Projektcode', 'field_type': 'text', 'placeholder': 'z.B. KUNDE-2026-01'},
                {'field_key': 'leistungszeitraum', 'label': 'Leistungszeitraum', 'field_type': 'text', 'placeholder': '01.02.–15.02.2026'},
            ],
            'expense': [
                {'field_key': 'abo_typ', 'label': 'Abo-Typ', 'field_type': 'select', 'options_json': ['Software', 'Tool', 'SaaS', 'Sonstiges']},
            ],
        },
        'booking_types': [
            {'code': 'intro_call', 'name': 'Erstgespräch', 'category': 'service', 'duration_min': 30, 'allow_online': True, 'requires_customer': True, 'default_location_kind': 'remote', 'default_location_label': 'Video-Call', 'color_token': 'info'},
            {'code': 'focus_session', 'name': 'Projekt-Session', 'category': 'service', 'duration_min': 90, 'allow_online': True, 'requires_customer': True, 'requires_project': True, 'default_location_kind': 'remote', 'default_location_label': 'Remote', 'color_token': 'primary'},
        ],
        'document_templates': _COMMON_DOCUMENT_TEMPLATES + [
            {'name': 'Freelancer Projektvertrag', 'template_kind': 'contract', 'subject': 'Projektvertrag', 'body': 'Leistungsumfang\n{{scope}}\n\nZeitraum\n{{timeline}}', 'filename_pattern': 'Projektvertrag_{{customer_name}}'},
        ],
        'email_templates': _COMMON_EMAIL_TEMPLATES + [
            {'name': 'Angebot Follow-up', 'template_key': 'quote_followup', 'purpose': 'quote_followup', 'subject': 'Kurzes Follow-up zu Angebot {{quote_no}}', 'body': 'Hallo {{customer_name}},\n\nich wollte kurz nachfragen, ob zu unserem Angebot {{quote_no}} noch Fragen offen sind.\n\nViele Grüße\n{{company_name}}', 'trigger_hint': '3-5 Tage nach Versand'},
        ],
        'account_mappings': [
            {'scope_type': 'default_expense', 'scope_value': '*', 'skr': 'SKR03', 'konto': '4980', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Fallback Ausgaben'},
            {'scope_type': 'default_income', 'scope_value': '*', 'skr': 'SKR03', 'konto': '8400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Fallback Einnahmen'},
            {'scope_type': 'expense_category', 'scope_value': 'Software', 'skr': 'SKR03', 'konto': '4930', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'SaaS/Tools'},
            {'scope_type': 'income_type', 'scope_value': 'Projekt', 'skr': 'SKR03', 'konto': '8400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Projektumsatz'},
        ],
    },
    'agency': {
        'label': 'Agentur',
        'business_type': 'Agentur',
        'description': 'Retainer, Kampagnen, Projektsteuerung und teamfähige Kundenarbeit.',
        'enabled_modules': ['agency'],
        'workspace': {
            'start_code': 'sales/quotes',
            'favorites': ['dashboard/overview', 'sales/customers', 'sales/quotes', 'sales/orders', 'sales/invoices', 'projects/projects'],
        },
        'dashboard_focus': ['Pipeline', 'Retainer-Umsatz', 'Projektprofitabilität', 'Offene Rechnungen'],
        'starter_checklist': ['Branchenprofil anwenden', 'Nummernkreise prüfen', 'Retainer-Textbausteine checken', 'Erste Kunden/Pipeline anlegen', 'Projektfavoriten pinnen'],
        'categories': {
            'expense_categories': ['Paid Ads', 'Tools', 'Freelancer', 'Produktion', 'Reisen'],
            'income_types': ['Retainer', 'Projekt', 'Kampagne', 'Workshop'],
        },
        'setup_defaults': {
            'settings': {
                'country': 'DE', 'language': 'de', 'currency': 'EUR', 'timezone': 'Europe/Berlin',
                'default_tax_mode': 'standard', 'vat_rates_json': [19.0, 7.0],
                'payment_methods_json': ['bank_transfer', 'invoice'], 'default_payment_method': 'invoice',
                'fiscal_year_start_month': 1,
            },
            'profile': {'payment_terms_days': 14, 'footer_text': 'Zahlbar innerhalb von 14 Tagen ohne Abzug.'},
            'goals': {'monthly_revenue_target': 25000.0, 'target_profit_margin_pct': 28.0, 'monthly_expense_cap': 14000.0, 'liquidity_buffer': 10000.0, 'runway_min_days': 45},
        },
        'numbering': {
            'quote': _numbering('AG', 'Angebote'), 'sales_order': _numbering('PRJ', 'Aufträge'), 'invoice': _numbering('RE', 'Rechnungen'),
            'credit_note': _numbering('GS', 'Gutschriften'), 'customer': _numbering('KUN', 'Kunden'), 'supplier': _numbering('SUP', 'Lieferanten'),
        },
        'payment_methods': _COMMON_PAYMENT_METHODS + [
            {'method_key': 'invoice', 'label': 'Rechnung', 'category': 'manual', 'instructions': 'Klassische Rechnungsstellung mit Zahlungsziel.', 'due_days': 14, 'is_default': False},
        ],
        'tax_rules': [
            {'code': 'de_std_19', 'name': 'DE Standard 19%', 'tax_rate': 19.0, 'tax_mode': 'standard', 'region_scope': 'domestic', 'country_code': 'DE', 'tax_key': '19', 'account_hint': '8400', 'is_default': True},
            {'code': 'eu_b2b_rc', 'name': 'EU B2B Reverse Charge', 'tax_rate': 0.0, 'tax_mode': 'eu_b2b', 'region_scope': 'eu', 'country_code': '', 'tax_key': 'RC', 'account_hint': '8336', 'is_default': False},
        ],
        'workflow_statuses': {
            'quote': [
                {'status_key': 'draft', 'label': 'Konzept', 'color': 'secondary', 'description': 'In Arbeit', 'is_default': True},
                {'status_key': 'sent', 'label': 'Pitch raus', 'color': 'info', 'description': 'Beim Kunden'},
                {'status_key': 'accepted', 'label': 'Won', 'color': 'success', 'description': 'Pitch gewonnen'},
                {'status_key': 'declined', 'label': 'Lost', 'color': 'danger', 'description': 'Nicht gewonnen'},
                {'status_key': 'converted', 'label': 'Live', 'color': 'dark', 'description': 'In Auftrag überführt'},
            ],
            'invoice': [
                {'status_key': 'draft', 'label': 'In Bearbeitung', 'color': 'secondary', 'description': 'Noch nicht raus'},
                {'status_key': 'open', 'label': 'Versendet', 'color': 'warning', 'description': 'Offen beim Kunden', 'is_default': True},
                {'status_key': 'partial', 'label': 'Teilzahlung', 'color': 'info', 'description': 'Milestone/Zwischenzahlung'},
                {'status_key': 'paid', 'label': 'Bezahlt', 'color': 'success', 'description': 'Fertig'},
                {'status_key': 'cancelled', 'label': 'Storno', 'color': 'dark', 'description': 'Storniert'},
            ],
        },
        'custom_fields': {
            'invoice': [
                {'field_key': 'kampagne', 'label': 'Kampagne', 'field_type': 'text'},
                {'field_key': 'retainer_monat', 'label': 'Retainer-Monat', 'field_type': 'text', 'placeholder': '2026-02'},
                {'field_key': 'channel_cluster', 'label': 'Channel-Cluster', 'field_type': 'select', 'options_json': ['Meta', 'Google', 'SEO', 'Content', 'Design']},
            ],
            'expense': [
                {'field_key': 'team', 'label': 'Team', 'field_type': 'text'},
                {'field_key': 'abrechenbar', 'label': 'Weiterberechenbar', 'field_type': 'checkbox'},
            ],
        },
        'booking_types': [
            {'code': 'kickoff', 'name': 'Kickoff', 'category': 'service', 'duration_min': 60, 'allow_online': True, 'requires_customer': True, 'requires_project': True, 'default_location_kind': 'remote', 'default_location_label': 'Video-Call', 'color_token': 'primary'},
            {'code': 'weekly_sync', 'name': 'Weekly Sync', 'category': 'support', 'duration_min': 30, 'allow_online': True, 'requires_customer': True, 'requires_project': True, 'default_location_kind': 'remote', 'default_location_label': 'Teams/Meet', 'color_token': 'info'},
            {'code': 'onsite_workshop', 'name': 'Workshop vor Ort', 'category': 'onsite', 'duration_min': 180, 'allow_online': False, 'requires_customer': True, 'default_location_kind': 'onsite', 'default_location_label': 'Beim Kunden', 'color_token': 'warning'},
        ],
        'document_templates': _COMMON_DOCUMENT_TEMPLATES + [
            {'name': 'Agentur Leistungsbeschreibung', 'template_kind': 'project', 'subject': 'Leistungsbeschreibung', 'body': 'Deliverables\n{{deliverables}}\n\nKPIs\n{{goals}}', 'filename_pattern': 'Leistungsbeschreibung_{{project_name}}'},
        ],
        'email_templates': _COMMON_EMAIL_TEMPLATES + [
            {'name': 'Pitch Follow-up', 'template_key': 'quote_followup', 'purpose': 'quote_followup', 'subject': 'Feedback zu Pitch {{quote_no}}', 'body': 'Hallo {{customer_name}},\n\nwie besprochen melde ich mich kurz zu unserem Pitch {{quote_no}}. Gern gehe ich offene Punkte mit Ihnen durch.\n\nViele Grüße\n{{company_name}}', 'trigger_hint': 'nach Angebotspräsentation'},
        ],
        'account_mappings': [
            {'scope_type': 'default_expense', 'scope_value': '*', 'skr': 'SKR03', 'konto': '4980', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Fallback Agentur-Ausgaben'},
            {'scope_type': 'default_income', 'scope_value': '*', 'skr': 'SKR03', 'konto': '8400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Fallback Agentur-Einnahmen'},
            {'scope_type': 'expense_category', 'scope_value': 'Paid Ads', 'skr': 'SKR03', 'konto': '4600', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Media Spend'},
            {'scope_type': 'expense_category', 'scope_value': 'Freelancer', 'skr': 'SKR03', 'konto': '4950', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Freelancer/Fremdleistung'},
            {'scope_type': 'income_type', 'scope_value': 'Retainer', 'skr': 'SKR03', 'konto': '8400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Retainer-Umsatz'},
        ],
    },
    'consulting': {
        'label': 'Beratung / Coaching',
        'business_type': 'Beratung',
        'description': 'Sessions, Pakete, Mandantenarbeit und Outcome-Tracking.',
        'enabled_modules': ['agency'],
        'workspace': {'start_code': 'sales/customers', 'favorites': ['dashboard/overview', 'sales/customers', 'sales/quotes', 'sales/invoices', 'calendar/schedule', 'projects/projects']},
        'dashboard_focus': ['Sessions', 'Paket-Umsätze', 'Offene Rechnungen', 'Kundenentwicklung'],
        'starter_checklist': ['Paketlogik wählen', 'Session-Typen anlegen', 'Ersten Mandanten anlegen', 'Willkommensmail prüfen'],
        'categories': {'expense_categories': ['Weiterbildung', 'Software', 'Reisen', 'Marketing'], 'income_types': ['Paket', 'Session', 'Workshop', 'Beratungstag']},
        'setup_defaults': {
            'settings': {'country': 'DE', 'language': 'de', 'currency': 'EUR', 'timezone': 'Europe/Berlin', 'default_tax_mode': 'standard', 'vat_rates_json': [19.0], 'payment_methods_json': ['bank_transfer'], 'default_payment_method': 'bank_transfer', 'fiscal_year_start_month': 1},
            'profile': {'payment_terms_days': 7, 'footer_text': 'Vielen Dank für Ihr Vertrauen. Zahlungsziel: 7 Tage.'},
            'goals': {'monthly_revenue_target': 15000.0, 'target_profit_margin_pct': 40.0, 'monthly_expense_cap': 5000.0, 'liquidity_buffer': 5000.0, 'runway_min_days': 60},
        },
        'numbering': {'quote': _numbering('ANG', 'Angebote'), 'sales_order': _numbering('PAK', 'Pakete/Aufträge'), 'invoice': _numbering('RE', 'Rechnungen'), 'credit_note': _numbering('GS', 'Gutschriften'), 'customer': _numbering('M', 'Mandanten'), 'supplier': _numbering('L', 'Lieferanten')},
        'payment_methods': _COMMON_PAYMENT_METHODS,
        'tax_rules': [{'code': 'de_std_19', 'name': 'DE Standard 19%', 'tax_rate': 19.0, 'tax_mode': 'standard', 'region_scope': 'domestic', 'country_code': 'DE', 'tax_key': '19', 'account_hint': '8400', 'is_default': True}],
        'workflow_statuses': {
            'quote': [
                {'status_key': 'draft', 'label': 'Konzept', 'color': 'secondary', 'description': 'Paket wird gestaltet', 'is_default': True},
                {'status_key': 'sent', 'label': 'Angeboten', 'color': 'info', 'description': 'Beim Mandanten'},
                {'status_key': 'accepted', 'label': 'Gebucht', 'color': 'success', 'description': 'Mandant hat zugesagt'},
                {'status_key': 'declined', 'label': 'Nicht gebucht', 'color': 'danger', 'description': 'Kein Abschluss'},
                {'status_key': 'converted', 'label': 'Aktiv', 'color': 'dark', 'description': 'In Leistung überführt'},
            ],
            'invoice': [
                {'status_key': 'draft', 'label': 'Entwurf', 'color': 'secondary', 'description': 'Noch intern'},
                {'status_key': 'open', 'label': 'Offen', 'color': 'warning', 'description': 'Wartet auf Zahlung', 'is_default': True},
                {'status_key': 'partial', 'label': 'Teilweise bezahlt', 'color': 'info', 'description': 'Anzahlung / Raten'},
                {'status_key': 'paid', 'label': 'Bezahlt', 'color': 'success', 'description': 'Geschlossen'},
                {'status_key': 'cancelled', 'label': 'Storniert', 'color': 'dark', 'description': 'Storno'},
            ],
        },
        'custom_fields': {'invoice': [{'field_key': 'paket', 'label': 'Paket', 'field_type': 'text'}, {'field_key': 'session_count', 'label': 'Session-Anzahl', 'field_type': 'number'}], 'expense': [{'field_key': 'mandant', 'label': 'Mandant / Kunde', 'field_type': 'text'}]},
        'booking_types': [
            {'code': 'coaching_call', 'name': 'Coaching Call', 'category': 'service', 'duration_min': 60, 'allow_online': True, 'requires_customer': True, 'default_location_kind': 'remote', 'default_location_label': 'Online', 'color_token': 'success'},
            {'code': 'strategy_day', 'name': 'Strategietag', 'category': 'onsite', 'duration_min': 360, 'allow_online': False, 'requires_customer': True, 'default_location_kind': 'onsite', 'default_location_label': 'Beim Mandanten', 'color_token': 'warning'},
        ],
        'document_templates': _COMMON_DOCUMENT_TEMPLATES,
        'email_templates': _COMMON_EMAIL_TEMPLATES,
        'account_mappings': [
            {'scope_type': 'default_expense', 'scope_value': '*', 'skr': 'SKR03', 'konto': '4980', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Fallback Beratung'},
            {'scope_type': 'default_income', 'scope_value': '*', 'skr': 'SKR03', 'konto': '8400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Fallback Beratung-Umsatz'},
            {'scope_type': 'income_type', 'scope_value': 'Paket', 'skr': 'SKR03', 'konto': '8400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Paket'},
        ],
    },
    'handwerk': {
        'label': 'Handwerk / Bau',
        'business_type': 'Handwerk',
        'description': 'Baustellen, Material/Lohn-Trennung, Abschläge und Fuhrpark.',
        'enabled_modules': ['handwerk'],
        'workspace': {'start_code': 'sales/orders', 'favorites': ['dashboard/overview', 'sales/orders', 'sales/invoices', 'purchases/expenses', 'purchases/suppliers', 'projects/projects']},
        'dashboard_focus': ['Baustellen', 'Abschlagsrechnungen', 'Materialkosten', 'Fällige Eingangsrechnungen'],
        'starter_checklist': ['Baustellenfelder prüfen', 'Lohn/Material-Logik festlegen', 'Lieferantenbankdaten ergänzen', 'Ersten Auftrag anlegen'],
        'categories': {'expense_categories': ['Material', 'Werkzeug', 'Fuhrpark', 'Subunternehmer', 'Miete'], 'income_types': ['Abschlag', 'Schlussrechnung', 'Service', 'Wartung']},
        'setup_defaults': {
            'settings': {'country': 'DE', 'language': 'de', 'currency': 'EUR', 'timezone': 'Europe/Berlin', 'default_tax_mode': 'standard', 'vat_rates_json': [19.0, 7.0], 'payment_methods_json': ['bank_transfer', 'cash'], 'default_payment_method': 'bank_transfer', 'fiscal_year_start_month': 1},
            'profile': {'payment_terms_days': 10, 'footer_text': 'Bitte Rechnungsnummer und Baustelle bei Zahlung angeben.'},
            'goals': {'monthly_revenue_target': 40000.0, 'target_profit_margin_pct': 22.0, 'monthly_expense_cap': 25000.0, 'liquidity_buffer': 15000.0, 'runway_min_days': 30},
        },
        'numbering': {'quote': _numbering('ANG', 'Angebote'), 'sales_order': _numbering('BAU', 'Aufträge'), 'invoice': _numbering('RE', 'Rechnungen'), 'credit_note': _numbering('GS', 'Gutschriften'), 'customer': _numbering('KUN', 'Kunden'), 'supplier': _numbering('LIF', 'Lieferanten')},
        'payment_methods': _COMMON_PAYMENT_METHODS + [{'method_key': 'cash', 'label': 'Bar', 'category': 'cash', 'instructions': 'Barzahlung gegen Quittung.', 'due_days': 0, 'is_default': False}],
        'tax_rules': [{'code': 'de_std_19', 'name': 'DE Standard 19%', 'tax_rate': 19.0, 'tax_mode': 'standard', 'region_scope': 'domestic', 'country_code': 'DE', 'tax_key': '19', 'account_hint': '8400', 'is_default': True}],
        'workflow_statuses': {
            'quote': [
                {'status_key': 'draft', 'label': 'Kalkulation', 'color': 'secondary', 'description': 'Baustelle kalkulieren', 'is_default': True},
                {'status_key': 'sent', 'label': 'Angebot raus', 'color': 'info', 'description': 'Beim Bauherrn'},
                {'status_key': 'accepted', 'label': 'Beauftragt', 'color': 'success', 'description': 'Baustelle bestätigt'},
                {'status_key': 'declined', 'label': 'Nicht beauftragt', 'color': 'danger', 'description': 'Nicht gewonnen'},
                {'status_key': 'converted', 'label': 'In Ausführung', 'color': 'dark', 'description': 'Auftrag aktiv'},
            ],
            'invoice': [
                {'status_key': 'draft', 'label': 'Entwurf', 'color': 'secondary', 'description': 'Noch intern'},
                {'status_key': 'open', 'label': 'Offen', 'color': 'warning', 'description': 'Noch nicht bezahlt', 'is_default': True},
                {'status_key': 'partial', 'label': 'Teilzahlung', 'color': 'info', 'description': 'Abschlag / Teilzahlung'},
                {'status_key': 'paid', 'label': 'Bezahlt', 'color': 'success', 'description': 'Geschlossen'},
                {'status_key': 'cancelled', 'label': 'Storno', 'color': 'dark', 'description': 'Storniert'},
            ],
        },
        'custom_fields': {'invoice': [{'field_key': 'baustelle', 'label': 'Baustelle', 'field_type': 'text', 'is_required': True}, {'field_key': 'bauabschnitt', 'label': 'Bauabschnitt', 'field_type': 'text'}], 'expense': [{'field_key': 'fahrzeug', 'label': 'Fahrzeug', 'field_type': 'text'}, {'field_key': 'materialschein', 'label': 'Materialschein', 'field_type': 'text'}]},
        'booking_types': [
            {'code': 'baustellen_check', 'name': 'Baustellen-Check', 'category': 'onsite', 'duration_min': 120, 'allow_online': False, 'requires_customer': True, 'default_location_kind': 'onsite', 'default_location_label': 'Baustelle', 'color_token': 'warning'},
            {'code': 'wartung', 'name': 'Wartungstermin', 'category': 'service', 'duration_min': 90, 'allow_online': False, 'requires_customer': True, 'default_location_kind': 'onsite', 'default_location_label': 'Kunde vor Ort', 'color_token': 'primary'},
        ],
        'document_templates': _COMMON_DOCUMENT_TEMPLATES + [{'name': 'Abnahmeprotokoll', 'template_kind': 'project', 'subject': 'Abnahmeprotokoll', 'body': 'Baustelle: {{project_name}}\n\nAbgenommen am: {{date}}\n\nBemerkungen:\n{{notes}}', 'filename_pattern': 'Abnahme_{{project_name}}'}],
        'email_templates': _COMMON_EMAIL_TEMPLATES,
        'account_mappings': [
            {'scope_type': 'default_expense', 'scope_value': '*', 'skr': 'SKR03', 'konto': '3400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Fallback Handwerk'},
            {'scope_type': 'default_income', 'scope_value': '*', 'skr': 'SKR03', 'konto': '8400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Fallback Handwerk-Umsatz'},
            {'scope_type': 'expense_category', 'scope_value': 'Material', 'skr': 'SKR03', 'konto': '3400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Material'},
            {'scope_type': 'expense_category', 'scope_value': 'Fuhrpark', 'skr': 'SKR03', 'konto': '4530', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Fuhrpark'},
            {'scope_type': 'income_type', 'scope_value': 'Abschlag', 'skr': 'SKR03', 'konto': '8400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Abschlagsrechnung'},
        ],
    },
    'ecommerce': {
        'label': 'E-Commerce',
        'business_type': 'E-Commerce',
        'description': 'Marketplace, Fulfillment, Gebühren, Retouren und schnelle Cashflows.',
        'enabled_modules': ['ecom'],
        'workspace': {'start_code': 'money/accounts', 'favorites': ['dashboard/overview', 'money/accounts', 'sales/invoices', 'purchases/expenses', 'documents/upload-inbox', 'catalog/items']},
        'dashboard_focus': ['Payouts', 'Marketplace-Fees', 'Retouren', 'Fulfillment'],
        'starter_checklist': ['Marktplätze definieren', 'Gebühren-Kategorien prüfen', 'Payout-Matching vorbereiten', 'Versand/Lieferanten hinterlegen'],
        'categories': {'expense_categories': ['Ads', 'Fulfillment', 'Retouren', 'Tools', 'Versand'], 'income_types': ['Shopify', 'Amazon', 'eBay', 'POS']},
        'setup_defaults': {
            'settings': {'country': 'DE', 'language': 'de', 'currency': 'EUR', 'timezone': 'Europe/Berlin', 'default_tax_mode': 'standard', 'vat_rates_json': [19.0, 7.0], 'payment_methods_json': ['stripe', 'paypal', 'card', 'bank_transfer'], 'default_payment_method': 'stripe', 'fiscal_year_start_month': 1},
            'profile': {'payment_terms_days': 0, 'footer_text': 'Vielen Dank für Ihren Einkauf.'},
            'goals': {'monthly_revenue_target': 60000.0, 'target_profit_margin_pct': 18.0, 'monthly_expense_cap': 45000.0, 'liquidity_buffer': 12000.0, 'runway_min_days': 25},
        },
        'numbering': {'quote': _numbering('ANG', 'Angebote'), 'sales_order': _numbering('ORD', 'Bestellungen'), 'invoice': _numbering('INV', 'Rechnungen'), 'credit_note': _numbering('CN', 'Gutschriften'), 'customer': _numbering('CUS', 'Kunden'), 'supplier': _numbering('SUP', 'Lieferanten')},
        'payment_methods': _COMMON_PAYMENT_METHODS + [
            {'method_key': 'stripe', 'label': 'Stripe', 'category': 'wallet', 'instructions': 'Online-Zahlung via Stripe.', 'provider_name': 'Stripe', 'due_days': 0, 'is_default': False},
            {'method_key': 'card', 'label': 'Karte', 'category': 'card', 'instructions': 'Kartenzahlung online oder vor Ort.', 'due_days': 0, 'is_default': False},
            {'method_key': 'paypal', 'label': 'PayPal', 'category': 'wallet', 'instructions': 'PayPal Checkout.', 'provider_name': 'PayPal', 'due_days': 0, 'is_default': False},
        ],
        'tax_rules': [{'code': 'de_std_19', 'name': 'DE Standard 19%', 'tax_rate': 19.0, 'tax_mode': 'standard', 'region_scope': 'domestic', 'country_code': 'DE', 'tax_key': '19', 'account_hint': '8400', 'is_default': True}, {'code': 'de_red_7', 'name': 'DE Ermäßigt 7%', 'tax_rate': 7.0, 'tax_mode': 'standard', 'region_scope': 'domestic', 'country_code': 'DE', 'tax_key': '7', 'account_hint': '8300', 'is_default': False}],
        'workflow_statuses': {
            'quote': [
                {'status_key': 'draft', 'label': 'Entwurf', 'color': 'secondary', 'description': 'Noch nicht live', 'is_default': True},
                {'status_key': 'sent', 'label': 'Shared', 'color': 'info', 'description': 'Zum Kunden gesendet'},
                {'status_key': 'accepted', 'label': 'Bestätigt', 'color': 'success', 'description': 'Angenommen'},
                {'status_key': 'declined', 'label': 'Abgebrochen', 'color': 'danger', 'description': 'Abgelehnt'},
                {'status_key': 'converted', 'label': 'Order', 'color': 'dark', 'description': 'In Verkauf überführt'},
            ],
            'invoice': [
                {'status_key': 'draft', 'label': 'Entwurf', 'color': 'secondary', 'description': 'Noch intern'},
                {'status_key': 'open', 'label': 'Offen/Payout', 'color': 'warning', 'description': 'Noch nicht im Payout', 'is_default': True},
                {'status_key': 'partial', 'label': 'Teilweise ausgezahlt', 'color': 'info', 'description': 'Teilweise ausgeglichen'},
                {'status_key': 'paid', 'label': 'Ausgeglichen', 'color': 'success', 'description': 'Vollständig ausgeglichen'},
                {'status_key': 'cancelled', 'label': 'Storno', 'color': 'dark', 'description': 'Storniert'},
            ],
        },
        'custom_fields': {'invoice': [{'field_key': 'order_id_ext', 'label': 'Order-ID extern', 'field_type': 'text'}, {'field_key': 'marketplace', 'label': 'Marketplace', 'field_type': 'select', 'options_json': ['Shopify', 'Amazon', 'eBay', 'Etsy', 'Andere']}], 'expense': [{'field_key': 'lieferant_typ', 'label': 'Lieferant-Typ', 'field_type': 'select', 'options_json': ['Hersteller', 'Fulfillment', 'Ads', 'Tools', 'Versand']}, {'field_key': 'shipment_ref', 'label': 'Shipment/Batch Ref', 'field_type': 'text'}]},
        'booking_types': [
            {'code': 'supplier_call', 'name': 'Lieferanten-Call', 'category': 'support', 'duration_min': 45, 'allow_online': True, 'requires_customer': False, 'default_location_kind': 'remote', 'default_location_label': 'Call', 'color_token': 'info'},
        ],
        'document_templates': _COMMON_DOCUMENT_TEMPLATES,
        'email_templates': _COMMON_EMAIL_TEMPLATES,
        'account_mappings': [
            {'scope_type': 'default_expense', 'scope_value': '*', 'skr': 'SKR03', 'konto': '4980', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Fallback E-Com-Ausgaben'},
            {'scope_type': 'default_income', 'scope_value': '*', 'skr': 'SKR03', 'konto': '8400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Fallback E-Com-Umsatz'},
            {'scope_type': 'expense_category', 'scope_value': 'Fulfillment', 'skr': 'SKR03', 'konto': '4780', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Fulfillment'},
            {'scope_type': 'expense_category', 'scope_value': 'Ads', 'skr': 'SKR03', 'konto': '4600', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Ads'},
            {'scope_type': 'income_type', 'scope_value': 'Amazon', 'skr': 'SKR03', 'konto': '8400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Amazon-Umsatz'},
        ],
    },
    'practice_studio': {
        'label': 'Praxis / Studio',
        'business_type': 'Praxis / Studio',
        'description': 'Termine, Pakete, No-Show-Risiko und wiederkehrende Kundenkontakte.',
        'enabled_modules': ['agency'],
        'workspace': {'start_code': 'calendar/schedule', 'favorites': ['dashboard/overview', 'calendar/schedule', 'sales/customers', 'sales/invoices', 'money/accounts']},
        'dashboard_focus': ['Termine', 'No-Show-Risiko', 'Tagesumsatz', 'Paketverkäufe'],
        'starter_checklist': ['Terminarten anlegen', 'Willkommensmail prüfen', 'Preise/Packages hinterlegen', 'Ersten Kunden erfassen'],
        'categories': {'expense_categories': ['Miete', 'Material', 'Software', 'Fortbildung'], 'income_types': ['Termin', 'Paket', 'Abo', 'Workshop']},
        'setup_defaults': {
            'settings': {'country': 'DE', 'language': 'de', 'currency': 'EUR', 'timezone': 'Europe/Berlin', 'default_tax_mode': 'standard', 'vat_rates_json': [19.0], 'payment_methods_json': ['card', 'cash', 'bank_transfer'], 'default_payment_method': 'card', 'fiscal_year_start_month': 1},
            'profile': {'payment_terms_days': 0, 'footer_text': 'Vielen Dank für Ihren Besuch.'},
            'goals': {'monthly_revenue_target': 18000.0, 'target_profit_margin_pct': 30.0, 'monthly_expense_cap': 7000.0, 'liquidity_buffer': 6000.0, 'runway_min_days': 45},
        },
        'numbering': {'quote': _numbering('ANG', 'Angebote'), 'sales_order': _numbering('PAK', 'Pakete'), 'invoice': _numbering('RE', 'Rechnungen'), 'credit_note': _numbering('GS', 'Gutschriften'), 'customer': _numbering('PAT', 'Kunden'), 'supplier': _numbering('L', 'Lieferanten')},
        'payment_methods': _COMMON_PAYMENT_METHODS + [{'method_key': 'card', 'label': 'Kartenzahlung', 'category': 'card', 'instructions': 'Kartenzahlung direkt im Studio.', 'due_days': 0, 'is_default': False}, {'method_key': 'cash', 'label': 'Bar', 'category': 'cash', 'instructions': 'Barzahlung gegen Quittung.', 'due_days': 0, 'is_default': False}],
        'tax_rules': [{'code': 'de_std_19', 'name': 'DE Standard 19%', 'tax_rate': 19.0, 'tax_mode': 'standard', 'region_scope': 'domestic', 'country_code': 'DE', 'tax_key': '19', 'account_hint': '8400', 'is_default': True}],
        'workflow_statuses': {},
        'custom_fields': {'invoice': [{'field_key': 'termin_art', 'label': 'Terminart', 'field_type': 'text'}, {'field_key': 'behandler', 'label': 'Behandler / Coach', 'field_type': 'text'}], 'expense': [{'field_key': 'raum', 'label': 'Raum', 'field_type': 'text'}]},
        'booking_types': [
            {'code': 'ersttermin', 'name': 'Ersttermin', 'category': 'service', 'duration_min': 60, 'allow_online': False, 'requires_customer': True, 'default_location_kind': 'onsite', 'default_location_label': 'Studio/Praxis', 'color_token': 'primary'},
            {'code': 'folge', 'name': 'Folgetermin', 'category': 'service', 'duration_min': 45, 'allow_online': False, 'requires_customer': True, 'default_location_kind': 'onsite', 'default_location_label': 'Studio/Praxis', 'color_token': 'success'},
            {'code': 'online', 'name': 'Online-Session', 'category': 'service', 'duration_min': 45, 'allow_online': True, 'requires_customer': True, 'default_location_kind': 'remote', 'default_location_label': 'Online', 'color_token': 'info'},
        ],
        'document_templates': _COMMON_DOCUMENT_TEMPLATES,
        'email_templates': _COMMON_EMAIL_TEMPLATES,
        'account_mappings': [
            {'scope_type': 'default_expense', 'scope_value': '*', 'skr': 'SKR03', 'konto': '4210', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Praxis/Studio Kosten'},
            {'scope_type': 'default_income', 'scope_value': '*', 'skr': 'SKR03', 'konto': '8400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Praxis-Umsatz'},
        ],
    },
    'project_business': {
        'label': 'Projektgeschäft / B2B',
        'business_type': 'Projektgeschäft',
        'description': 'Längere Lieferprojekte, Meilensteine, Freigaben und Auftragstransparenz.',
        'enabled_modules': ['agency', 'handwerk'],
        'workspace': {'start_code': 'sales/orders', 'favorites': ['dashboard/overview', 'sales/orders', 'sales/invoices', 'projects/projects', 'documents/contracts', 'purchases/expenses']},
        'dashboard_focus': ['Backlog', 'Meilensteine', 'Fakturierbare Restwerte', 'Freigaben'],
        'starter_checklist': ['Projektstatus anpassen', 'Meilenstein-Texte prüfen', 'Freigaben definieren', 'Ersten Auftrag anlegen'],
        'categories': {'expense_categories': ['Subunternehmer', 'Reisen', 'Software', 'Material'], 'income_types': ['Milestone', 'Projekt', 'Change Request', 'Wartung']},
        'setup_defaults': {
            'settings': {'country': 'DE', 'language': 'de', 'currency': 'EUR', 'timezone': 'Europe/Berlin', 'default_tax_mode': 'standard', 'vat_rates_json': [19.0], 'payment_methods_json': ['bank_transfer', 'invoice'], 'default_payment_method': 'invoice', 'fiscal_year_start_month': 1},
            'profile': {'payment_terms_days': 14, 'footer_text': 'Bitte Rechnungsnummer und Projektreferenz angeben.'},
            'goals': {'monthly_revenue_target': 50000.0, 'target_profit_margin_pct': 25.0, 'monthly_expense_cap': 32000.0, 'liquidity_buffer': 20000.0, 'runway_min_days': 45},
        },
        'numbering': {'quote': _numbering('ANG', 'Angebote'), 'sales_order': _numbering('PROJ', 'Projekte/Aufträge'), 'invoice': _numbering('RE', 'Rechnungen'), 'credit_note': _numbering('GS', 'Gutschriften'), 'customer': _numbering('KUN', 'Kunden'), 'supplier': _numbering('LIF', 'Lieferanten')},
        'payment_methods': _COMMON_PAYMENT_METHODS,
        'tax_rules': [{'code': 'de_std_19', 'name': 'DE Standard 19%', 'tax_rate': 19.0, 'tax_mode': 'standard', 'region_scope': 'domestic', 'country_code': 'DE', 'tax_key': '19', 'account_hint': '8400', 'is_default': True}],
        'workflow_statuses': {},
        'custom_fields': {'invoice': [{'field_key': 'milestone', 'label': 'Meilenstein', 'field_type': 'text'}, {'field_key': 'change_request', 'label': 'Change Request', 'field_type': 'text'}], 'expense': [{'field_key': 'kostenstelle', 'label': 'Kostenstelle', 'field_type': 'text'}]},
        'booking_types': [{'code': 'steering_committee', 'name': 'Steering Committee', 'category': 'service', 'duration_min': 90, 'allow_online': True, 'requires_customer': True, 'requires_project': True, 'default_location_kind': 'remote', 'default_location_label': 'Video-Call', 'color_token': 'dark'}],
        'document_templates': _COMMON_DOCUMENT_TEMPLATES + [{'name': 'Projekt-Meilenstein', 'template_kind': 'project', 'subject': 'Milestone', 'body': 'Projekt: {{project_name}}\nMeilenstein: {{milestone}}', 'filename_pattern': 'Milestone_{{project_name}}_{{milestone}}'}],
        'email_templates': _COMMON_EMAIL_TEMPLATES,
        'account_mappings': [{'scope_type': 'default_expense', 'scope_value': '*', 'skr': 'SKR03', 'konto': '4980', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Fallback Projektgeschäft'}, {'scope_type': 'default_income', 'scope_value': '*', 'skr': 'SKR03', 'konto': '8400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Fallback Projektgeschäft-Umsatz'}],
    },
    'realestate': {
        'label': 'Vermietung / Immobilien',
        'business_type': 'Immobilien',
        'description': 'Mietverträge, Nebenkosten, Kaution und wiederkehrende Zahlungsläufe.',
        'enabled_modules': ['realestate'],
        'workspace': {'start_code': 'dashboard/overview', 'favorites': ['dashboard/overview', 'sales/customers', 'sales/invoices', 'purchases/expenses', 'documents/contracts', 'money/accounts']},
        'dashboard_focus': ['Mieten', 'Nebenkosten', 'Fälligkeiten', 'Verträge'],
        'starter_checklist': ['Objekte/Einheiten definieren', 'Mietvertrag-Template prüfen', 'Wiederkehrende Zahlungen vorbereiten'],
        'categories': {'expense_categories': ['Nebenkosten', 'Instandhaltung', 'Hausverwaltung', 'Versicherung'], 'income_types': ['Miete', 'Nebenkosten', 'Kaution']},
        'setup_defaults': {
            'settings': {'country': 'DE', 'language': 'de', 'currency': 'EUR', 'timezone': 'Europe/Berlin', 'default_tax_mode': 'standard', 'vat_rates_json': [19.0, 0.0], 'payment_methods_json': ['bank_transfer', 'sepa'], 'default_payment_method': 'bank_transfer', 'fiscal_year_start_month': 1},
            'profile': {'payment_terms_days': 3, 'footer_text': 'Bitte Objekt und Monat im Verwendungszweck angeben.'},
            'goals': {'monthly_revenue_target': 30000.0, 'target_profit_margin_pct': 55.0, 'monthly_expense_cap': 12000.0, 'liquidity_buffer': 15000.0, 'runway_min_days': 90},
        },
        'numbering': {'quote': _numbering('ANG', 'Angebote'), 'sales_order': _numbering('MV', 'Mietverträge/Aufträge'), 'invoice': _numbering('RE', 'Rechnungen'), 'credit_note': _numbering('GS', 'Gutschriften'), 'customer': _numbering('MIE', 'Mieter'), 'supplier': _numbering('DL', 'Dienstleister')},
        'payment_methods': _COMMON_PAYMENT_METHODS + [{'method_key': 'sepa', 'label': 'SEPA', 'category': 'sepa', 'instructions': 'SEPA-Lastschrift / Dauerauftrag.', 'due_days': 0, 'is_default': False}],
        'tax_rules': [{'code': 'rent_taxfree', 'name': 'Miete steuerfrei', 'tax_rate': 0.0, 'tax_mode': 'taxfree', 'region_scope': 'domestic', 'country_code': 'DE', 'tax_key': '0', 'account_hint': '8336', 'is_default': True}, {'code': 'service_19', 'name': 'Nebenkosten / Service 19%', 'tax_rate': 19.0, 'tax_mode': 'standard', 'region_scope': 'domestic', 'country_code': 'DE', 'tax_key': '19', 'account_hint': '8400', 'is_default': False}],
        'workflow_statuses': {},
        'custom_fields': {'invoice': [{'field_key': 'objekt', 'label': 'Objekt', 'field_type': 'text'}, {'field_key': 'mietmonat', 'label': 'Mietmonat', 'field_type': 'text'}], 'expense': [{'field_key': 'einheit', 'label': 'Einheit', 'field_type': 'text'}]},
        'booking_types': [{'code': 'wohnungsbesichtigung', 'name': 'Besichtigung', 'category': 'onsite', 'duration_min': 45, 'allow_online': False, 'requires_customer': True, 'default_location_kind': 'onsite', 'default_location_label': 'Objekt vor Ort', 'color_token': 'info'}],
        'document_templates': _COMMON_DOCUMENT_TEMPLATES + [{'name': 'Mietvertrag', 'template_kind': 'contract', 'subject': 'Mietvertrag', 'body': 'Objekt: {{property_label}}\nMieter: {{customer_name}}\nMiete: {{amount}}', 'filename_pattern': 'Mietvertrag_{{customer_name}}'}],
        'email_templates': _COMMON_EMAIL_TEMPLATES,
        'account_mappings': [{'scope_type': 'default_expense', 'scope_value': '*', 'skr': 'SKR03', 'konto': '4210', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Immobilienkosten'}, {'scope_type': 'default_income', 'scope_value': '*', 'skr': 'SKR03', 'konto': '8336', 'gegenkonto': '1200', 'tax_key': '0', 'note': 'Mietumsatz'}],
    },
    'saas': {
        'label': 'SaaS / Subscription',
        'business_type': 'SaaS',
        'description': 'Abo-Umsätze, Seats, Pläne, Churn- und Billing-Fokus.',
        'enabled_modules': ['saas'],
        'workspace': {'start_code': 'sales/invoices', 'favorites': ['dashboard/overview', 'sales/invoices', 'sales/customers', 'money/accounts', 'documents/email-templates', 'settings/integrations']},
        'dashboard_focus': ['MRR', 'ARR', 'Offene Zahlungen', 'Churn-Risiko'],
        'starter_checklist': ['Pläne/Seats definieren', 'Billing-Texte prüfen', 'Zahlungsarten festlegen', 'Ersten Testkunden anlegen'],
        'categories': {'expense_categories': ['Hosting', 'Tools', 'Ads', 'Support'], 'income_types': ['Subscription', 'Setup Fee', 'Add-on', 'Usage']},
        'setup_defaults': {
            'settings': {'country': 'DE', 'language': 'de', 'currency': 'EUR', 'timezone': 'Europe/Berlin', 'default_tax_mode': 'standard', 'vat_rates_json': [19.0], 'payment_methods_json': ['stripe', 'card', 'bank_transfer'], 'default_payment_method': 'stripe', 'fiscal_year_start_month': 1},
            'profile': {'payment_terms_days': 7, 'footer_text': 'Vielen Dank. Fragen zu Ihrem Plan beantworten wir gern.'},
            'goals': {'monthly_revenue_target': 35000.0, 'target_profit_margin_pct': 45.0, 'monthly_expense_cap': 15000.0, 'liquidity_buffer': 12000.0, 'runway_min_days': 90},
        },
        'numbering': {'quote': _numbering('ANG', 'Angebote'), 'sales_order': _numbering('SUB', 'Subscriptions'), 'invoice': _numbering('INV', 'Invoices'), 'credit_note': _numbering('CN', 'Credit Notes'), 'customer': _numbering('ACC', 'Accounts'), 'supplier': _numbering('SUP', 'Suppliers')},
        'payment_methods': _COMMON_PAYMENT_METHODS + [{'method_key': 'stripe', 'label': 'Stripe', 'category': 'wallet', 'instructions': 'Automatische Online-Zahlung via Stripe.', 'provider_name': 'Stripe', 'due_days': 0, 'is_default': False}, {'method_key': 'card', 'label': 'Karte', 'category': 'card', 'instructions': 'Kreditkarte / Debitkarte.', 'due_days': 0, 'is_default': False}],
        'tax_rules': [{'code': 'de_std_19', 'name': 'DE Standard 19%', 'tax_rate': 19.0, 'tax_mode': 'standard', 'region_scope': 'domestic', 'country_code': 'DE', 'tax_key': '19', 'account_hint': '8400', 'is_default': True}, {'code': 'eu_b2b_rc', 'name': 'EU B2B Reverse Charge', 'tax_rate': 0.0, 'tax_mode': 'eu_b2b', 'region_scope': 'eu', 'country_code': '', 'tax_key': 'RC', 'account_hint': '8336', 'is_default': False}],
        'workflow_statuses': {},
        'custom_fields': {'invoice': [{'field_key': 'plan_name', 'label': 'Plan', 'field_type': 'text'}, {'field_key': 'seat_count', 'label': 'Seats', 'field_type': 'number'}], 'expense': [{'field_key': 'vendor_area', 'label': 'Vendor Area', 'field_type': 'select', 'options_json': ['Hosting', 'Observability', 'Sales', 'Support', 'Security']}]},
        'booking_types': [{'code': 'onboarding_call', 'name': 'Customer Onboarding', 'category': 'service', 'duration_min': 45, 'allow_online': True, 'requires_customer': True, 'default_location_kind': 'remote', 'default_location_label': 'Video-Call', 'color_token': 'primary'}, {'code': 'qbr', 'name': 'QBR', 'category': 'support', 'duration_min': 60, 'allow_online': True, 'requires_customer': True, 'default_location_kind': 'remote', 'default_location_label': 'Video-Call', 'color_token': 'info'}],
        'document_templates': _COMMON_DOCUMENT_TEMPLATES,
        'email_templates': _COMMON_EMAIL_TEMPLATES + [{'name': 'Subscription Renewal', 'template_key': 'contract_notice', 'purpose': 'contract_notice', 'subject': 'Ihr Plan {{plan_name}} verlängert sich', 'body': 'Hallo {{customer_name}},\n\nIhr Plan {{plan_name}} verlängert sich zum {{renewal_date}}.\n\nViele Grüße\n{{company_name}}', 'trigger_hint': 'vor Verlängerung'}],
        'account_mappings': [{'scope_type': 'default_expense', 'scope_value': '*', 'skr': 'SKR03', 'konto': '4930', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'SaaS Tools'}, {'scope_type': 'default_income', 'scope_value': '*', 'skr': 'SKR03', 'konto': '8400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'Subscription Umsatz'}, {'scope_type': 'income_type', 'scope_value': 'Subscription', 'skr': 'SKR03', 'konto': '8400', 'gegenkonto': '1200', 'tax_key': '19', 'note': 'MRR/Subscription'}],
    },
}


def _safe_field_key(raw: str) -> str:
    raw = (raw or '').strip().lower()
    raw = re.sub(r'[^a-z0-9_\-]+', '_', raw)
    raw = re.sub(r'_+', '_', raw).strip('_-')
    return raw[:80]


def get_branch_preset(code: str) -> Optional[Dict[str, Any]]:
    return BRANCH_PRESETS.get((code or '').strip().lower())


def list_branch_presets() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for code, p in BRANCH_PRESETS.items():
        rows.append({
            'code': code,
            'label': p.get('label', code),
            'business_type': p.get('business_type', ''),
            'description': p.get('description', ''),
            'enabled_modules': list(p.get('enabled_modules', []) or []),
            'dashboard_focus': list(p.get('dashboard_focus', []) or []),
            'starter_checklist': list(p.get('starter_checklist', []) or []),
            'categories': p.get('categories', {}) or {},
            'workflows': p.get('workflow_statuses') or p.get('workflows') or {},
            'workspace': p.get('workspace', {}) or {},
            'custom_fields_counts': {
                'invoice': len((p.get('custom_fields', {}) or {}).get('invoice', []) or []),
                'expense': len((p.get('custom_fields', {}) or {}).get('expense', []) or []),
            },
            'stats': {
                'tax_rules': len(p.get('tax_rules', []) or []),
                'payment_methods': len(p.get('payment_methods', []) or []),
                'booking_types': len(p.get('booking_types', []) or []),
                'document_templates': len(p.get('document_templates', []) or []),
                'email_templates': len(p.get('email_templates', []) or []),
                'favorites': len(((p.get('workspace', {}) or {}).get('favorites', []) or [])),
                'account_mappings': len(p.get('account_mappings', []) or []),
            },
        })
    return rows


def guess_branch_preset(business_type: str) -> str:
    txt = (business_type or '').strip().lower()
    if not txt:
        return ''
    rules = [
        ('realestate', ['immobil', 'vermiet', 'wohnung', 'miete', 'hausverwaltung']),
        ('saas', ['saas', 'software', 'subscription', 'app']),
        ('ecommerce', ['e-commerce', 'ecommerce', 'shop', 'amazon', 'shopify', 'ebay', 'etsy', 'handel online']),
        ('handwerk', ['handwerk', 'bau', 'baustelle', 'elektro', 'sanit', 'dach', 'fliesen', 'maler', 'garten', 'tischler']),
        ('agency', ['agentur', 'marketing', 'seo', 'ads', 'design', 'social media']),
        ('consulting', ['beratung', 'coach', 'coaching', 'training', 'consult']),
        ('practice_studio', ['praxis', 'studio', 'beauty', 'salon', 'physio', 'fitness', 'therapie']),
        ('project_business', ['projekt', 'b2b', 'implementierung', 'rollout', 'anlagebau']),
        ('freelancer', ['freelancer', 'solo', 'selbstständig', 'creator', 'dienstleister']),
    ]
    for code, words in rules:
        if any(w in txt for w in words):
            return code
    return 'freelancer'


def _is_empty(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, str):
        return not val.strip()
    if isinstance(val, (list, tuple, dict, set)):
        return len(val) == 0
    return False


def _set_default(obj: Any, attr: str, value: Any, *, overwrite: bool = False):
    cur = getattr(obj, attr, None)
    if overwrite or _is_empty(cur):
        setattr(obj, attr, value)


def _merge_unique(values: list[str], extra: list[str]) -> list[str]:
    out: list[str] = []
    for item in list(values or []) + list(extra or []):
        s = str(item or '').strip()
        if s and s not in out:
            out.append(s)
    return out


def get_current_branch_profile(company_id: int) -> dict:
    from .models import CompanyModuleConfig
    cfg = CompanyModuleConfig.query.filter_by(company_id=int(company_id)).first()
    conf = cfg.config_json if (cfg and isinstance(cfg.config_json, dict)) else {}
    bp = conf.get('branch_profile') if isinstance(conf.get('branch_profile'), dict) else {}
    return dict(bp or {})


def _upsert_numbering(company_id: int, numbering: dict, *, overwrite: bool = False) -> int:
    from .models import NumberingConfig
    touched = 0
    for key, cfg in (numbering or {}).items():
        row = NumberingConfig.query.filter_by(company_id=int(company_id), key=str(key)).first()
        if row is None:
            row = NumberingConfig(company_id=int(company_id), key=str(key))
            db.session.add(row)
        row.label = (cfg.get('label') or key.title())[:120]
        if overwrite or _is_empty(getattr(row, 'prefix', '')):
            row.prefix = str(cfg.get('prefix') or '')[:40]
        if overwrite or _is_empty(getattr(row, 'suffix', '')):
            row.suffix = str(cfg.get('suffix') or '')[:40]
        row.separator = str(cfg.get('separator') or '-')[:8]
        row.pad_length = int(cfg.get('pad_length') or 4)
        row.start_no = int(cfg.get('start_no') or 1)
        row.reset_policy = str(cfg.get('reset_policy') or 'yearly')[:20]
        row.include_year = bool(cfg.get('include_year', True))
        row.year_digits = int(cfg.get('year_digits') or 4)
        row.active = bool(cfg.get('active', True))
        touched += 1
    return touched


def _upsert_payment_methods(company_id: int, payment_methods: list[dict], *, overwrite: bool = False) -> int:
    from .models import PaymentMethodConfig
    touched = 0
    for idx, item in enumerate(payment_methods or [], start=1):
        key = (item.get('method_key') or '').strip().lower()[:60]
        if not key:
            continue
        row = PaymentMethodConfig.query.filter_by(company_id=int(company_id), method_key=key).first()
        if row is None:
            row = PaymentMethodConfig(company_id=int(company_id), method_key=key)
            db.session.add(row)
        row.label = (item.get('label') or key.replace('_', ' ').title())[:120]
        row.category = (item.get('category') or 'manual')[:40]
        if overwrite or _is_empty(getattr(row, 'instructions', '')):
            row.instructions = (item.get('instructions') or '')[:4000]
        _set_default(row, 'provider_name', (item.get('provider_name') or '')[:120], overwrite=overwrite)
        row.due_days = int(item.get('due_days') or 0)
        row.is_default = bool(item.get('is_default', False))
        row.sort_order = idx * 10
        touched += 1
    return touched


def _upsert_tax_rules(company_id: int, tax_rules: list[dict], *, overwrite: bool = False) -> int:
    from .models import CompanyTaxRule
    touched = 0
    for idx, item in enumerate(tax_rules or [], start=1):
        code = (item.get('code') or '').strip().lower()[:40]
        if not code:
            continue
        row = CompanyTaxRule.query.filter_by(company_id=int(company_id), code=code).first()
        if row is None:
            row = CompanyTaxRule(company_id=int(company_id), code=code)
            db.session.add(row)
        row.name = (item.get('name') or code.upper())[:160]
        row.tax_rate = float(item.get('tax_rate') or 0.0)
        row.tax_mode = (item.get('tax_mode') or 'standard')[:20]
        row.region_scope = (item.get('region_scope') or 'domestic')[:30]
        row.country_code = (item.get('country_code') or '')[:10]
        row.account_hint = (item.get('account_hint') or '')[:40]
        row.tax_key = (item.get('tax_key') or '')[:10]
        row.note = (item.get('note') or '')[:255]
        row.is_default = bool(item.get('is_default', False))
        row.is_active = True
        row.sort_order = idx * 10
        touched += 1
    return touched


def _upsert_booking_types(company_id: int, booking_types: list[dict], *, overwrite: bool = False) -> int:
    from .models import BookingType
    touched = 0
    for idx, item in enumerate(booking_types or [], start=1):
        code = (item.get('code') or '').strip().lower()[:40]
        if not code:
            continue
        row = BookingType.query.filter_by(company_id=int(company_id), code=code).first()
        if row is None:
            row = BookingType(company_id=int(company_id), code=code)
            db.session.add(row)
        row.name = (item.get('name') or code.replace('_', ' ').title())[:120]
        row.category = (item.get('category') or 'general')[:40]
        row.industry_scope = (item.get('industry_scope') or 'all')[:60]
        row.color_token = (item.get('color_token') or 'info')[:30]
        row.duration_min = int(item.get('duration_min') or 60)
        row.buffer_before_min = int(item.get('buffer_before_min') or 0)
        row.buffer_after_min = int(item.get('buffer_after_min') or 0)
        row.lead_time_min = int(item.get('lead_time_min') or 120)
        row.cancellation_notice_hours = int(item.get('cancellation_notice_hours') or 24)
        row.requires_customer = bool(item.get('requires_customer', False))
        row.requires_project = bool(item.get('requires_project', False))
        row.requires_resource = bool(item.get('requires_resource', False))
        row.allow_online = bool(item.get('allow_online', False))
        row.active = True
        row.sort_order = idx * 10
        row.default_location_kind = (item.get('default_location_kind') or 'onsite')[:20]
        row.default_location_label = (item.get('default_location_label') or '')[:160]
        row.notes = (item.get('notes') or '')[:4000]
        touched += 1
    return touched


def _upsert_document_templates(company_id: int, user_id: int, industry_scope: str, templates: list[dict], *, overwrite: bool = False) -> int:
    from .models import DocumentTemplate
    touched = 0
    for item in templates or []:
        name = (item.get('name') or '').strip()[:160]
        kind = (item.get('template_kind') or 'general').strip()[:40]
        if not name:
            continue
        row = DocumentTemplate.query.filter_by(company_id=int(company_id), name=name, template_kind=kind).first()
        created = False
        if row is None:
            row = DocumentTemplate(user_id=int(user_id), company_id=int(company_id), name=name, template_kind=kind)
            db.session.add(row)
            created = True
        row.language = (item.get('language') or 'de')[:10]
        row.industry_scope = (industry_scope or item.get('industry_scope') or 'all')[:60]
        row.subject = (item.get('subject') or '')[:255]
        row.body = (item.get('body') or '')[:12000]
        row.filename_pattern = (item.get('filename_pattern') or '')[:255]
        tags = _merge_unique((row.tags or '').split(','), ['starter', f'branch:{industry_scope or "all"}'])
        row.tags = ','.join(tags)[:255]
        row.is_active = True
        row.is_builtin = True
        if overwrite or created:
            row.is_default = bool(item.get('is_default', False))
        touched += 1
    return touched


def _upsert_email_templates(company_id: int, user_id: int, industry_scope: str, templates: list[dict], *, overwrite: bool = False) -> int:
    from .models import EmailTemplate
    touched = 0
    for item in templates or []:
        key = (item.get('template_key') or '').strip()[:60]
        purpose = (item.get('purpose') or 'general').strip()[:60]
        name = (item.get('name') or key or purpose).strip()[:160]
        row = None
        created = False
        if key:
            row = EmailTemplate.query.filter_by(company_id=int(company_id), template_key=key).first()
        if row is None:
            row = EmailTemplate.query.filter_by(company_id=int(company_id), name=name, purpose=purpose).first()
        if row is None:
            row = EmailTemplate(user_id=int(user_id), company_id=int(company_id), name=name, template_key=key)
            db.session.add(row)
            created = True
        row.name = name
        row.template_key = key
        row.purpose = purpose
        row.language = (item.get('language') or 'de')[:10]
        row.industry_scope = (industry_scope or item.get('industry_scope') or 'all')[:60]
        row.subject = (item.get('subject') or '')[:255]
        row.body = (item.get('body') or '')[:12000]
        row.signature = (item.get('signature') or '')[:4000]
        row.trigger_hint = (item.get('trigger_hint') or '')[:160]
        tags = _merge_unique((row.tags or '').split(','), ['starter', f'branch:{industry_scope or "all"}'])
        row.tags = ','.join(tags)[:255]
        row.is_active = True
        row.is_builtin = True
        if overwrite or created:
            row.is_default = bool(item.get('is_default', False))
        touched += 1
    return touched


def _upsert_custom_fields(company_id: int, custom_fields: dict, *, merge_mode: str = 'merge') -> dict:
    from .models import CustomFieldDefinition
    created_defs = 0
    updated_defs = 0
    allowed_types = {'text', 'textarea', 'number', 'date', 'select', 'checkbox'}
    for entity_type in ('invoice', 'expense'):
        defs = (custom_fields or {}).get(entity_type, []) or []
        existing = {d.field_key: d for d in CustomFieldDefinition.query.filter_by(company_id=int(company_id), entity_type=entity_type).all()}
        max_sort = max([int(d.sort_order or 0) for d in existing.values()] or [0])
        for idx, item in enumerate(defs, start=1):
            key = _safe_field_key(item.get('field_key') or item.get('label') or '')
            if not key:
                continue
            row = existing.get(key)
            if row and merge_mode == 'replace_missing_only':
                continue
            if row is None:
                row = CustomFieldDefinition(company_id=int(company_id), entity_type=entity_type, field_key=key)
                row.sort_order = max_sort + idx * 10
                db.session.add(row)
                created_defs += 1
            else:
                updated_defs += 1
            row.label = (item.get('label') or key.replace('_', ' ').title())[:120]
            ft = (item.get('field_type') or 'text').strip().lower()
            row.field_type = ft if ft in allowed_types else 'text'
            row.placeholder = (item.get('placeholder') or '')[:255]
            row.help_text = (item.get('help_text') or '')[:255]
            row.default_value = str(item.get('default_value') or '')[:255]
            row.is_required = bool(item.get('is_required', False))
            row.is_active = True
            opts = item.get('options_json') or item.get('options') or []
            if isinstance(opts, str):
                opts = [x.strip() for x in opts.split(',') if x.strip()]
            row.options_json = [str(x)[:80] for x in opts[:50]] if isinstance(opts, list) else []
    return {'created_defs': created_defs, 'updated_defs': updated_defs}


def _upsert_workflow_statuses(company_id: int, workflow_statuses: dict) -> int:
    from .models import WorkflowStatusDefinition
    touched = 0
    allowed_entities = {'quote', 'invoice'}
    for entity_type, defs in (workflow_statuses or {}).items():
        if entity_type not in allowed_entities:
            continue
        seen_default = False
        for idx, item in enumerate(defs or [], start=1):
            key = (item.get('status_key') or '').strip().lower()[:40]
            if not key:
                continue
            row = WorkflowStatusDefinition.query.filter_by(company_id=int(company_id), entity_type=entity_type, status_key=key).first()
            if row is None:
                row = WorkflowStatusDefinition(company_id=int(company_id), entity_type=entity_type, status_key=key)
                db.session.add(row)
            row.label = (item.get('label') or key.title())[:120]
            row.color = (item.get('color') or 'secondary')[:20]
            row.description = (item.get('description') or '')[:255]
            row.is_active = True
            row.is_locked = True
            is_default = bool(item.get('is_default', False))
            row.is_default = is_default
            row.sort_order = idx * 10
            touched += 1
            if is_default:
                seen_default = True
        if seen_default:
            default_keys = {(item.get('status_key') or '').strip().lower() for item in defs or [] if bool(item.get('is_default', False))}
            for other in WorkflowStatusDefinition.query.filter_by(company_id=int(company_id), entity_type=entity_type).all():
                if other.status_key not in default_keys:
                    other.is_default = False
    return touched


def _upsert_workspace(company_id: int, user_id: int, workspace: dict, *, overwrite: bool = False) -> dict:
    from .models import WorkspaceUiPreference, WorkspaceModuleFavorite
    flat, by_code = flatten_premium_sections()
    fav_count = 0
    pref = WorkspaceUiPreference.query.filter_by(user_id=int(user_id), company_id=int(company_id)).first()
    if pref is None:
        pref = WorkspaceUiPreference(user_id=int(user_id), company_id=int(company_id))
        db.session.add(pref)
    _set_default(pref, 'default_start_code', (workspace or {}).get('start_code') or 'dashboard/overview', overwrite=overwrite)
    _set_default(pref, 'nav_mode', 'expanded', overwrite=overwrite)
    _set_default(pref, 'show_empty_tips', True, overwrite=overwrite)
    _set_default(pref, 'sticky_filters', True, overwrite=overwrite)

    for idx, code in enumerate(((workspace or {}).get('favorites') or []), start=1):
        key = (code or '').strip()
        if not key:
            continue
        row = WorkspaceModuleFavorite.query.filter_by(user_id=int(user_id), company_id=int(company_id), module_code=key).first()
        meta = by_code.get(key) or {}
        if row is None:
            row = WorkspaceModuleFavorite(user_id=int(user_id), company_id=int(company_id), module_code=key)
            db.session.add(row)
        row.title = (meta.get('title') or key)[:160]
        row.section_key = (meta.get('section_key') or '')[:40]
        row.note = (meta.get('desc') or '')[:255]
        row.sort_order = idx * 10
        fav_count += 1
    return {'favorites': fav_count}


def _upsert_account_mappings(company_id: int, user_id: int, rules: list[dict]) -> int:
    from .models import AccountMapping
    touched = 0
    for item in rules or []:
        scope_type = (item.get('scope_type') or 'expense_category').strip()[:40]
        scope_value = (item.get('scope_value') or '').strip()[:140]
        skr = (item.get('skr') or 'SKR03').strip()[:10]
        if not scope_value:
            continue
        row = AccountMapping.query.filter_by(user_id=int(user_id), company_id=int(company_id), scope_type=scope_type, scope_value=scope_value, skr=skr).first()
        if row is None:
            row = AccountMapping(user_id=int(user_id), company_id=int(company_id), scope_type=scope_type, scope_value=scope_value, skr=skr)
            db.session.add(row)
        row.konto = (item.get('konto') or '')[:20]
        row.gegenkonto = (item.get('gegenkonto') or '')[:20]
        row.tax_key = (item.get('tax_key') or '')[:10]
        row.note = (item.get('note') or '')[:255]
        touched += 1
    return touched


def apply_branch_preset(company_id: int, user_id: int, preset_code: str, *, overwrite_nonempty: bool = False,
                        apply_modules: bool = True, apply_custom_fields: bool = True, apply_workflows: bool = True,
                        apply_settings: bool = True, apply_numbering: bool = True, apply_payment_methods: bool = True,
                        apply_tax_rules: bool = True, apply_templates: bool = True, apply_booking_types: bool = True,
                        apply_workspace: bool = True, apply_account_mappings: bool = True,
                        merge_custom_fields_mode: str = 'merge') -> dict:
    from .models import (
        Company, CompanyModuleConfig, CompanySettings, CompanyKpiGoals, CompanyInvoiceProfile,
        CustomFieldDefinition
    )

    preset = get_branch_preset(preset_code)
    if not preset:
        raise ValueError('preset_not_found')

    company = Company.query.filter_by(id=int(company_id)).first()
    if company is None:
        raise ValueError('company_not_found')

    settings = CompanySettings.query.filter_by(company_id=int(company_id)).first()
    if settings is None:
        settings = CompanySettings(company_id=int(company_id))
        db.session.add(settings)
    goals = CompanyKpiGoals.query.filter_by(company_id=int(company_id)).first()
    if goals is None:
        goals = CompanyKpiGoals(company_id=int(company_id))
        db.session.add(goals)
    profile = CompanyInvoiceProfile.query.filter_by(company_id=int(company_id)).first()
    if profile is None:
        profile = CompanyInvoiceProfile(company_id=int(company_id))
        db.session.add(profile)

    cfg = CompanyModuleConfig.query.filter_by(company_id=int(company_id)).first()
    if cfg is None:
        cfg = CompanyModuleConfig(company_id=int(company_id), enabled_json=[], config_json={})
        db.session.add(cfg)

    stats = {
        'profile_code': (preset_code or '').strip().lower(),
        'created_defs': 0,
        'updated_defs': 0,
        'numbering_rules': 0,
        'payment_methods': 0,
        'tax_rules': 0,
        'booking_types': 0,
        'document_templates': 0,
        'email_templates': 0,
        'workflow_statuses': 0,
        'workspace_favorites': 0,
        'account_mappings': 0,
        'enabled_modules': list(cfg.enabled_json or []),
    }

    if apply_modules:
        cfg.enabled_json = _merge_unique(list(cfg.enabled_json or []), list(preset.get('enabled_modules') or []))
        stats['enabled_modules'] = list(cfg.enabled_json or [])

    if apply_settings:
        s_defaults = ((preset.get('setup_defaults') or {}).get('settings') or {})
        p_defaults = ((preset.get('setup_defaults') or {}).get('profile') or {})
        g_defaults = ((preset.get('setup_defaults') or {}).get('goals') or {})
        for attr, val in s_defaults.items():
            if attr == 'payment_methods_json':
                cur = list(getattr(settings, attr, None) or [])
                merged = _merge_unique(cur, list(val or [])) if not overwrite_nonempty else list(val or [])
                if overwrite_nonempty or not cur:
                    setattr(settings, attr, merged)
                else:
                    setattr(settings, attr, merged)
            elif attr == 'vat_rates_json':
                if overwrite_nonempty or not list(getattr(settings, attr, None) or []):
                    setattr(settings, attr, list(val or []))
            else:
                _set_default(settings, attr, val, overwrite=overwrite_nonempty)
        for attr, val in p_defaults.items():
            _set_default(profile, attr, val, overwrite=overwrite_nonempty)
        for attr, val in g_defaults.items():
            _set_default(goals, attr, val, overwrite=overwrite_nonempty)
        _set_default(company, 'business_type', (preset.get('business_type') or '')[:120], overwrite=overwrite_nonempty)

    if apply_numbering:
        stats['numbering_rules'] = _upsert_numbering(int(company_id), preset.get('numbering') or {}, overwrite=overwrite_nonempty)
    if apply_payment_methods:
        stats['payment_methods'] = _upsert_payment_methods(int(company_id), preset.get('payment_methods') or [], overwrite=overwrite_nonempty)
    if apply_tax_rules:
        stats['tax_rules'] = _upsert_tax_rules(int(company_id), preset.get('tax_rules') or [], overwrite=overwrite_nonempty)
    if apply_booking_types:
        stats['booking_types'] = _upsert_booking_types(int(company_id), preset.get('booking_types') or [], overwrite=overwrite_nonempty)
    if apply_templates:
        stats['document_templates'] = _upsert_document_templates(int(company_id), int(user_id), stats['profile_code'], preset.get('document_templates') or [], overwrite=overwrite_nonempty)
        stats['email_templates'] = _upsert_email_templates(int(company_id), int(user_id), stats['profile_code'], preset.get('email_templates') or [], overwrite=overwrite_nonempty)
    if apply_custom_fields:
        cf_stats = _upsert_custom_fields(int(company_id), preset.get('custom_fields') or {}, merge_mode=merge_custom_fields_mode)
        stats.update(cf_stats)
    if apply_workflows:
        stats['workflow_statuses'] = _upsert_workflow_statuses(int(company_id), preset.get('workflow_statuses') or {})
    if apply_workspace:
        ws_stats = _upsert_workspace(int(company_id), int(user_id), preset.get('workspace') or {}, overwrite=overwrite_nonempty)
        stats['workspace_favorites'] = int(ws_stats.get('favorites') or 0)
    if apply_account_mappings:
        stats['account_mappings'] = _upsert_account_mappings(int(company_id), int(user_id), preset.get('account_mappings') or [])

    conf = cfg.config_json if isinstance(cfg.config_json, dict) else {}
    conf = dict(conf or {})
    branch_profile = conf.get('branch_profile') if isinstance(conf.get('branch_profile'), dict) else {}
    branch_profile.update({
        'code': stats['profile_code'],
        'label': preset.get('label', stats['profile_code']),
        'business_type': preset.get('business_type', ''),
        'description': preset.get('description', ''),
        'applied_at': datetime.utcnow().isoformat(),
        'preset_version': PRESET_VERSION,
        'dashboard_focus': list(preset.get('dashboard_focus') or []),
        'starter_checklist': list(preset.get('starter_checklist') or []),
        'categories': preset.get('categories') or {},
        'workspace': preset.get('workspace') or {},
        'enabled_modules': list(cfg.enabled_json or []),
        'workflows': preset.get('workflow_statuses') or {},
        'starter_assets': {
            'numbering_rules': stats['numbering_rules'],
            'payment_methods': stats['payment_methods'],
            'tax_rules': stats['tax_rules'],
            'booking_types': stats['booking_types'],
            'document_templates': stats['document_templates'],
            'email_templates': stats['email_templates'],
            'workspace_favorites': stats['workspace_favorites'],
            'account_mappings': stats['account_mappings'],
            'custom_fields_created': stats['created_defs'],
            'custom_fields_updated': stats['updated_defs'],
        },
    })
    conf['branch_profile'] = branch_profile
    conf['dashboard_focus'] = list(preset.get('dashboard_focus') or [])
    conf['starter_kit'] = {
        'categories': preset.get('categories') or {},
        'starter_checklist': list(preset.get('starter_checklist') or []),
        'workspace': preset.get('workspace') or {},
    }
    cfg.config_json = conf

    return stats


def build_setup_studio_context(company_id: int, user_id: int) -> dict:
    from .models import (
        Company, CompanySettings, CompanyInvoiceProfile, CompanyModuleConfig,
        Customer, Supplier, Invoice, Expense, NumberingConfig, PaymentMethodConfig,
        CompanyTaxRule, BookingType, DocumentTemplate, EmailTemplate, CustomFieldDefinition,
        WorkspaceModuleFavorite, AccountMapping
    )

    company = Company.query.filter_by(id=int(company_id)).first()
    settings = CompanySettings.query.filter_by(company_id=int(company_id)).first()
    profile = CompanyInvoiceProfile.query.filter_by(company_id=int(company_id)).first()
    cfg = CompanyModuleConfig.query.filter_by(company_id=int(company_id)).first()
    conf = cfg.config_json if (cfg and isinstance(cfg.config_json, dict)) else {}
    current = conf.get('branch_profile') if isinstance(conf.get('branch_profile'), dict) else {}
    starter = conf.get('starter_kit') if isinstance(conf.get('starter_kit'), dict) else {}

    counts = {
        'customers': Customer.query.filter_by(company_id=int(company_id)).count(),
        'suppliers': Supplier.query.filter_by(company_id=int(company_id)).count(),
        'invoices': Invoice.query.filter_by(company_id=int(company_id)).count(),
        'expenses': Expense.query.filter_by(company_id=int(company_id)).count(),
        'numbering_rules': NumberingConfig.query.filter_by(company_id=int(company_id)).count(),
        'payment_methods': PaymentMethodConfig.query.filter_by(company_id=int(company_id)).count(),
        'tax_rules': CompanyTaxRule.query.filter_by(company_id=int(company_id)).count(),
        'booking_types': BookingType.query.filter_by(company_id=int(company_id)).count(),
        'document_templates': DocumentTemplate.query.filter_by(company_id=int(company_id)).count(),
        'email_templates': EmailTemplate.query.filter_by(company_id=int(company_id)).count(),
        'custom_fields': CustomFieldDefinition.query.filter_by(company_id=int(company_id)).count(),
        'favorites': WorkspaceModuleFavorite.query.filter_by(user_id=int(user_id), company_id=int(company_id)).count(),
        'account_mappings': AccountMapping.query.filter_by(user_id=int(user_id), company_id=int(company_id)).count(),
    }

    has_address = False
    if company and (company.address or '').strip():
        has_address = True
    elif settings and all(((settings.street or '').strip(), (settings.postal_code or '').strip(), (settings.city or '').strip())):
        has_address = True

    payment_ok = bool(profile and (profile.iban or '').strip()) or counts['payment_methods'] > 0
    tax_ok = bool(settings and (settings.default_tax_mode or '').strip()) and (counts['tax_rules'] > 0 or list(getattr(settings, 'vat_rates_json', None) or []))
    numbering_ok = counts['numbering_rules'] >= 4
    templates_ok = counts['document_templates'] >= 2 and counts['email_templates'] >= 2
    master_ok = counts['customers'] > 0 or counts['suppliers'] > 0
    activity_ok = counts['invoices'] > 0 or counts['expenses'] > 0
    categories_ok = counts['account_mappings'] > 0

    checklist = [
        {'key': 'profile', 'label': 'Branchenprofil', 'ok': bool(current.get('code')), 'note': current.get('label') or 'Noch kein Profil aktiv'},
        {'key': 'company', 'label': 'Firmenprofil', 'ok': bool(company and (company.name or '').strip() and has_address), 'note': 'Firma + Adresse'},
        {'key': 'tax', 'label': 'Steuer-Defaults', 'ok': bool(tax_ok), 'note': (settings.default_tax_mode if settings else '') or 'Steuermodus / Regeln'},
        {'key': 'payments', 'label': 'Zahlungen', 'ok': bool(payment_ok), 'note': (profile.iban if profile and profile.iban else '') or 'IBAN / Zahlungsarten'},
        {'key': 'numbering', 'label': 'Nummernkreise', 'ok': bool(numbering_ok), 'note': f"{counts['numbering_rules']} Regeln"},
        {'key': 'templates', 'label': 'Vorlagen', 'ok': bool(templates_ok), 'note': f"{counts['document_templates']} Dokumente · {counts['email_templates']} E-Mails"},
        {'key': 'booking', 'label': 'Terminarten', 'ok': counts['booking_types'] > 0, 'note': f"{counts['booking_types']} Terminarten"},
        {'key': 'categories', 'label': 'Kategorien / Kontierung', 'ok': bool(categories_ok), 'note': f"{counts['account_mappings']} Mapping-Regeln"},
        {'key': 'master_data', 'label': 'Stammdaten', 'ok': bool(master_ok), 'note': f"{counts['customers']} Kunden · {counts['suppliers']} Lieferanten"},
        {'key': 'activity', 'label': 'Erste Vorgänge', 'ok': bool(activity_ok), 'note': f"{counts['invoices']} Rechnungen · {counts['expenses']} Ausgaben"},
    ]

    next_actions: List[str] = []
    for item in checklist:
        if not item['ok']:
            next_actions.append(item['label'])
    if not next_actions:
        next_actions = ['Workspace personalisieren', 'Weitere Templates ergänzen', 'Erste Reports prüfen']

    return {
        'current_profile': current,
        'counts': counts,
        'checklist': checklist,
        'next_actions': next_actions[:5],
        'dashboard_focus': list((current.get('dashboard_focus') if isinstance(current, dict) else []) or conf.get('dashboard_focus') or []),
        'starter_checklist': list((current.get('starter_checklist') if isinstance(current, dict) else []) or starter.get('starter_checklist') or []),
        'categories': (current.get('categories') if isinstance(current, dict) else None) or starter.get('categories') or {},
        'workspace': (current.get('workspace') if isinstance(current, dict) else None) or starter.get('workspace') or {},
        'recommended_profile': guess_branch_preset((company.business_type if company else '') or ''),
        'enabled_modules': list((cfg.enabled_json or [])) if cfg else [],
    }
