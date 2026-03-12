from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Dict, List

from sqlalchemy import func

from ..extensions import db
from ..models import (
    ApprovalRequest,
    Company,
    CompanyInvoiceProfile,
    CompanyMember,
    CompanyModuleConfig,
    CompanySettings,
    Customer,
    Expense,
    IntegrationProfile,
    Invoice,
    PaymentMethodConfig,
    Quote,
    Supplier,
    TeamInvitation,
    TeamResponsibility,
    User,
    WorkspaceModuleFavorite,
    WorkspaceSavedView,
    WorkspaceUiPreference,
)


DEFAULT_BRAND_EXTRAS: Dict[str, Any] = {
    'portal_label': 'Kundenportal',
    'portal_headline': 'Willkommen im Kundenportal',
    'invoice_tagline': 'Professionell erstellt mit Ihrem Firmen-Branding.',
    'support_email': '',
    'support_phone': '',
    'custom_domain': '',
    'email_signature': '',
    'primary_cta_label': 'Dokument öffnen',
    'pdf_highlight': 'Digital, schnell, nachvollziehbar',
}

THEME_PRESETS: Dict[str, Dict[str, str]] = {
    'clean': {
        'brand_theme': 'tesla',
        'brand_preset': 'solid',
        'brand_accent': '#5b8cff',
        'brand_accent2': '#8c6bff',
        'brand_font': 'Inter, system-ui, sans-serif',
    },
    'executive': {
        'brand_theme': 'tesla',
        'brand_preset': 'glass',
        'brand_accent': '#0ea5e9',
        'brand_accent2': '#6366f1',
        'brand_font': 'Inter, system-ui, sans-serif',
    },
    'bold': {
        'brand_theme': 'cyber',
        'brand_preset': 'solid',
        'brand_accent': '#f97316',
        'brand_accent2': '#ef4444',
        'brand_font': 'Poppins, Inter, system-ui, sans-serif',
    },
    'neon': {
        'brand_theme': 'cyber',
        'brand_preset': 'neon',
        'brand_accent': '#22c55e',
        'brand_accent2': '#06b6d4',
        'brand_font': 'Space Grotesk, Inter, system-ui, sans-serif',
    },
}


def _clamp(value: float, min_value: float = 0.0, max_value: float = 100.0) -> float:
    return max(min_value, min(max_value, float(value)))


def readiness_bucket(score: float) -> str:
    score = _clamp(score)
    if score >= 85:
        return 'excellent'
    if score >= 65:
        return 'good'
    if score >= 45:
        return 'attention'
    return 'critical'


def readiness_tone(score: float) -> str:
    return {
        'excellent': 'success',
        'good': 'primary',
        'attention': 'warning',
        'critical': 'danger',
    }[readiness_bucket(score)]


def merge_brand_extras(config_json: dict | None) -> dict:
    cfg = dict(config_json or {})
    branding = dict(cfg.get('branding') or {})
    merged = dict(DEFAULT_BRAND_EXTRAS)
    merged.update({k: v for k, v in branding.items() if v is not None})
    return merged


def upsert_brand_extras(module_config: CompanyModuleConfig | None, extras: dict | None) -> CompanyModuleConfig:
    row = module_config or CompanyModuleConfig(enabled_json=[], config_json={})
    cfg = dict(row.config_json or {})
    merged = merge_brand_extras(cfg)
    if extras:
        for key in DEFAULT_BRAND_EXTRAS.keys():
            if key in extras:
                merged[key] = extras.get(key)
    cfg['branding'] = merged
    row.config_json = cfg
    return row


def build_brand_studio_snapshot(company_id: int, user_id: int | None = None) -> dict:
    company = Company.query.filter_by(id=company_id).first()
    settings = CompanySettings.query.filter_by(company_id=company_id).first()
    invoice_profile = CompanyInvoiceProfile.query.filter_by(company_id=company_id).first()
    ui_pref = WorkspaceUiPreference.query.filter_by(company_id=company_id, user_id=user_id).first() if user_id else None
    module_cfg = CompanyModuleConfig.query.filter_by(company_id=company_id).first()
    extras = merge_brand_extras(getattr(module_cfg, 'config_json', None))

    customer_portal_ready = bool(extras.get('portal_label')) and bool(extras.get('portal_headline'))
    pdf_ready = bool(company and company.name) and bool(invoice_profile and (invoice_profile.footer_text or invoice_profile.bank_name or invoice_profile.issuer_email))
    support_ready = bool(extras.get('support_email') or (invoice_profile.issuer_email if invoice_profile else ''))
    brand_ready = bool(company and (company.brand_accent or company.brand_accent2 or company.brand_logo_url or company.brand_theme or company.brand_preset))

    score = 0.0
    score += 30 if brand_ready else 0
    score += 20 if pdf_ready else 0
    score += 20 if support_ready else 0
    score += 15 if customer_portal_ready else 0
    score += 15 if bool(ui_pref and ui_pref.mobile_action_bar) else 0

    return {
        'company': company,
        'settings': settings,
        'invoice_profile': invoice_profile,
        'ui_pref': ui_pref,
        'extras': extras,
        'theme_presets': THEME_PRESETS,
        'health_score': int(round(score)),
        'health_bucket': readiness_bucket(score),
        'health_tone': readiness_tone(score),
        'checks': {
            'brand_ready': brand_ready,
            'pdf_ready': pdf_ready,
            'support_ready': support_ready,
            'customer_portal_ready': customer_portal_ready,
            'mobile_ready': bool(ui_pref and ui_pref.mobile_action_bar),
        },
    }


def build_billing_control_snapshot(company_id: int, user_id: int) -> dict:
    company = Company.query.filter_by(id=company_id).first()
    user = User.query.filter_by(id=user_id).first()
    settings = CompanySettings.query.filter_by(company_id=company_id).first()
    invoice_profile = CompanyInvoiceProfile.query.filter_by(company_id=company_id).first()
    integrations = IntegrationProfile.query.filter_by(company_id=company_id).order_by(IntegrationProfile.sort_order.asc(), IntegrationProfile.id.asc()).all()
    payment_methods = PaymentMethodConfig.query.filter_by(company_id=company_id, is_active=True).order_by(PaymentMethodConfig.sort_order.asc()).all()

    counts = {
        'customers': Customer.query.filter_by(company_id=company_id).count(),
        'suppliers': Supplier.query.filter_by(company_id=company_id).count(),
        'quotes': Quote.query.filter_by(company_id=company_id).count(),
        'invoices': Invoice.query.filter_by(company_id=company_id).count(),
        'expenses': Expense.query.filter_by(company_id=company_id).count(),
    }

    connected_integrations = [x for x in integrations if bool(x.enabled) and (x.status or '') in ('connected', 'configured')]
    payment_integrations = [x for x in integrations if (x.category or '') in ('payment', 'bank')]
    payment_method_labels = [x.label or x.method_key or 'Methode' for x in payment_methods[:6]]

    score = 35.0
    score += 15 if bool(getattr(user, 'plan_active', False)) else 0
    score += 15 if bool((getattr(user, 'stripe_customer_id', '') or '').strip()) else 0
    score += 10 if len(payment_methods) >= 2 else 0
    score += 10 if len(connected_integrations) >= 2 else 0
    score += 10 if bool(invoice_profile and (invoice_profile.iban or invoice_profile.issuer_email)) else 0
    score += 5 if bool(settings and settings.currency and settings.default_payment_method) else 0

    plan_name = (getattr(user, 'plan', '') or 'basic').strip().lower() or 'basic'
    plan_tier = {'basic': 'Basic', 'pro': 'Pro', 'premium': 'Premium'}.get(plan_name, plan_name.title())

    return {
        'company': company,
        'user': user,
        'settings': settings,
        'invoice_profile': invoice_profile,
        'integrations': integrations,
        'connected_integrations': connected_integrations,
        'payment_integrations': payment_integrations,
        'payment_methods': payment_methods,
        'payment_method_labels': payment_method_labels,
        'counts': counts,
        'plan_tier': plan_tier,
        'plan_active': bool(getattr(user, 'plan_active', False)),
        'stripe_ready': bool((getattr(user, 'stripe_customer_id', '') or '').strip()),
        'renewal_known': getattr(user, 'stripe_current_period_end', None),
        'health_score': int(round(score)),
        'health_bucket': readiness_bucket(score),
        'health_tone': readiness_tone(score),
    }


def build_premium_control_snapshot(company_id: int, user_id: int) -> dict:
    company = Company.query.filter_by(id=company_id).first()
    user = User.query.filter_by(id=user_id).first()
    settings = CompanySettings.query.filter_by(company_id=company_id).first()
    ui_pref = WorkspaceUiPreference.query.filter_by(company_id=company_id, user_id=user_id).first()
    members = CompanyMember.query.filter_by(company_id=company_id).all()
    invites = TeamInvitation.query.filter_by(company_id=company_id).all()
    approvals = ApprovalRequest.query.filter_by(company_id=company_id).all()
    responsibilities = TeamResponsibility.query.filter_by(company_id=company_id).all()
    integrations = IntegrationProfile.query.filter_by(company_id=company_id).all()
    favorites = WorkspaceModuleFavorite.query.filter_by(company_id=company_id, user_id=user_id).all()
    views = WorkspaceSavedView.query.filter_by(company_id=company_id, user_id=user_id).all()
    quote_count = Quote.query.filter_by(company_id=company_id).count()
    invoice_count = Invoice.query.filter_by(company_id=company_id).count()
    expense_count = Expense.query.filter_by(company_id=company_id).count()
    customer_count = Customer.query.filter_by(company_id=company_id).count()
    supplier_count = Supplier.query.filter_by(company_id=company_id).count()

    brand_snapshot = build_brand_studio_snapshot(company_id, user_id)
    billing_snapshot = build_billing_control_snapshot(company_id, user_id)

    team_size = len(members) + (1 if company and all(int(x.user_id) != int(company.owner_user_id or 0) for x in members) else 0)
    pending_invites = len([x for x in invites if (x.status or '') == 'pending'])
    pending_approvals = len([x for x in approvals if (x.status or '') == 'pending'])
    active_responsibilities = len([x for x in responsibilities if bool(getattr(x, 'is_active', True))])
    enabled_integrations = len([x for x in integrations if bool(x.enabled)])
    connected_integrations = len([x for x in integrations if bool(x.enabled) and (x.status or '') in ('configured', 'connected')])
    default_views = len([x for x in views if bool(x.is_default)])
    shared_views = len([x for x in views if bool(x.is_shared)])

    activity_window = datetime.utcnow() - timedelta(days=30)
    recently_used_favorites = len([x for x in favorites if x.last_opened_at and x.last_opened_at >= activity_window])
    recently_used_views = len([x for x in views if x.last_used_at and x.last_used_at >= activity_window])

    scores = {
        'branding': brand_snapshot['health_score'],
        'billing': billing_snapshot['health_score'],
        'team': int(round(_clamp(20 + team_size * 10 + active_responsibilities * 6 + (15 if pending_invites == 0 else 5) + (15 if pending_approvals == 0 else 8), 0, 100))),
        'workspace': int(round(_clamp(25 + (15 if ui_pref else 0) + min(len(favorites), 6) * 8 + min(len(views), 4) * 7 + (10 if ui_pref and ui_pref.mobile_action_bar else 0) + (10 if ui_pref and ui_pref.default_start_code else 0), 0, 100))),
        'integrations': int(round(_clamp(15 + connected_integrations * 18 + enabled_integrations * 6 + (10 if settings and settings.default_payment_method else 0), 0, 100))),
        'operations': int(round(_clamp(15 + min(customer_count, 10) * 3 + min(supplier_count, 10) * 2 + min(invoice_count, 20) * 2 + min(expense_count, 20) * 1.5 + min(quote_count, 20) * 1.5, 0, 100))),
    }
    overall = int(round(sum(scores.values()) / max(len(scores), 1)))

    actions: List[Dict[str, Any]] = []
    if not brand_snapshot['checks']['brand_ready']:
        actions.append({'key': 'brand', 'tone': 'warning', 'title': 'Branding schärfen', 'text': 'Logo, Farben und White-Label-Texte festlegen, damit PDFs und Portal durchgehend premium wirken.'})
    if pending_invites:
        actions.append({'key': 'invites', 'tone': 'info', 'title': 'Einladungen nachfassen', 'text': f'{pending_invites} offene Team-Einladungen warten noch auf Annahme oder erneutes Senden.'})
    if pending_approvals:
        actions.append({'key': 'approvals', 'tone': 'danger', 'title': 'Freigaben räumen', 'text': f'{pending_approvals} offene Freigaben blockieren gerade Workflows oder Zahlungen.'})
    if len(favorites) < 4:
        actions.append({'key': 'favorites', 'tone': 'primary', 'title': 'Quick Launch erweitern', 'text': 'Lege Favoriten für deine Kernmodule an, damit Team und Mobile Bar schneller werden.'})
    if connected_integrations < 2:
        actions.append({'key': 'integrations', 'tone': 'warning', 'title': 'Integrationen absichern', 'text': 'Mindestens Bank/Payment und E-Mail oder API verbinden, damit Workflows sauber durchlaufen.'})
    if not billing_snapshot['plan_active']:
        actions.append({'key': 'billing', 'tone': 'secondary', 'title': 'Planstatus prüfen', 'text': 'Abo oder Zahlungsstatus ist noch nicht vollständig aktiv. Das bremst Premium-Funktionen.'})
    actions = actions[:6]

    category_counts = Counter([(x.category or 'other') for x in integrations])

    return {
        'company': company,
        'user': user,
        'settings': settings,
        'ui_pref': ui_pref,
        'brand': brand_snapshot,
        'billing': billing_snapshot,
        'scores': {k: {'value': v, 'bucket': readiness_bucket(v), 'tone': readiness_tone(v)} for k, v in scores.items()},
        'overall_score': overall,
        'overall_bucket': readiness_bucket(overall),
        'overall_tone': readiness_tone(overall),
        'overview': {
            'team_size': team_size,
            'pending_invites': pending_invites,
            'pending_approvals': pending_approvals,
            'active_responsibilities': active_responsibilities,
            'favorites': len(favorites),
            'favorites_recent': recently_used_favorites,
            'saved_views': len(views),
            'saved_views_default': default_views,
            'saved_views_shared': shared_views,
            'saved_views_recent': recently_used_views,
            'enabled_integrations': enabled_integrations,
            'connected_integrations': connected_integrations,
            'integration_categories': dict(category_counts),
            'customers': customer_count,
            'suppliers': supplier_count,
            'quotes': quote_count,
            'invoices': invoice_count,
            'expenses': expense_count,
        },
        'actions': actions,
    }
