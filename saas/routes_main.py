from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, send_from_directory, current_app, Response
from flask_login import login_required, current_user
from typing import Optional, List, Tuple, Dict

import hashlib
import csv
import io
import os
from datetime import datetime, timedelta, date
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl

from werkzeug.utils import secure_filename

from sqlalchemy import func, case

from .extensions import db
from .billing_guard import can_activate_without_provider, plan_requires_provider
from .models import Customer, Expense, Transaction, IncomeEntry, BankAccount, BankAccountDetails, Company, CompanyMember, CompanySettings, CompanyKpiGoals, CompanyInvoiceProfile, CompanyModuleConfig, Document, BankMovement, Supplier, OpenItem, LedgerEntry, AuditEvent, WorkspaceTask, CustomerReminderEvent, Quote, QuoteItem, Invoice, InvoiceItem, TeamInvitation, User, WorkspaceUiPreference, WorkspaceModuleFavorite, WorkspaceSavedView
from .utils import ensure_csrf_token, validate_csrf, safe_float, get_active_company_id, ensure_default_company, audit_event, generate_number, get_or_create_numbering_config, peek_next_number, format_number_preview, hash_token
from .premium_structure import PREMIUM_SECTIONS, flatten_premium_sections
from .onboarding_presets import list_branch_presets, guess_branch_preset, apply_branch_preset, get_current_branch_profile, build_setup_studio_context
from .services.page_metrics import build_customers_summary, build_expense_summary, build_money_kpis
from .services.page_state import clamp_allowed, compute_income_stats, normalize_choice, normalize_page, parse_flexible_date, parse_int_arg
from .services.premium_control import THEME_PRESETS, build_brand_studio_snapshot, build_billing_control_snapshot, build_premium_control_snapshot, merge_brand_extras, upsert_brand_extras

bp = Blueprint("main", __name__)


@bp.app_context_processor
def inject_csrf_token():
    """Make csrf_token available in all templates.

    Required for global UI actions (company switch/create) embedded in base.html.
    """
    try:
        return {"csrf_token": ensure_csrf_token()}
    except Exception:
        return {}


@bp.get('/healthz')
def healthz():
    """Health check (for Docker/K8s/Load balancers)."""
    ok = True
    db_ok = True
    try:
        # lightweight DB ping
        db.session.execute(db.text('SELECT 1'))
    except Exception:
        db_ok = False
        ok = False
    return ({'ok': bool(ok), 'db': bool(db_ok)}, 200 if ok else 500)


# ===== helpers (embed / 3D portal compatible redirects) =====

def _embed_args():
    try:
        is_embed = (request.args.get('embed') or '') in ('1','true','yes')
        is_kmu3d = (request.args.get('kmu3d') or '') in ('1','true','yes')
    except Exception:
        is_embed = False
        is_kmu3d = False

    vals = {}
    if is_embed:
        vals['embed'] = 1
        if is_kmu3d:
            vals['kmu3d'] = 1
    return vals


def _redir(endpoint: str, **values):
    """Redirect while preserving ?embed=1&kmu3d=1 when present."""
    try:
        for k, v in _embed_args().items():
            values.setdefault(k, v)
    except Exception:
        pass
    return redirect(url_for(endpoint, **values))


def _redir_top(endpoint: str, **values):
    """Redirect the *top* window when running inside a 3D portal iframe (kmu3d=1).

    Onboarding completion should reload the parent 3D space, otherwise the cockpit
    stays in the previous auth_state (e.g. still 'onboarding').
    """
    try:
        is_embed = (request.args.get('embed') or '') in ('1','true','yes')
        is_kmu3d = (request.args.get('kmu3d') or '') in ('1','true','yes')
    except Exception:
        is_embed = False
        is_kmu3d = False

    target = url_for(endpoint, **values)
    if is_embed and is_kmu3d:
        return render_template("embed_top_redirect.html", target=target)
    return redirect(target)


@bp.app_context_processor
def inject_company_branding():
    """Inject active company + branding defaults into all templates.

    Used by Design/Theme (company presets) and 3D cockpit portal layouts.
    Safe: returns empty dict for anonymous users.
    """
    try:
        if not current_user.is_authenticated:
            return {}
    except Exception:
        return {}

    try:
        # Only after onboarding; before that, company may not exist yet.
        if not getattr(current_user, 'is_onboarded', False):
            return {}
    except Exception:
        return {}

    try:
        ensure_default_company(db.session, current_user)
        cid = get_active_company_id(db.session, current_user)
        c = Company.query.filter_by(id=cid).first()
        if not c:
            return {}

        # Company Setup ("Company Brain") completeness – best-effort
        setup = {
            'completed': False,
            'percent': 0,
            'missing': [],
        }
        try:
            s = CompanySettings.query.filter_by(company_id=int(cid)).first()
            if s is None:
                s = CompanySettings(company_id=int(cid))
                db.session.add(s)
                db.session.commit()

            prof = CompanyInvoiceProfile.query.filter_by(company_id=int(cid)).first()
            if prof is None:
                prof = CompanyInvoiceProfile(company_id=int(cid))
                db.session.add(prof)
                db.session.commit()

            goals = CompanyKpiGoals.query.filter_by(company_id=int(cid)).first()
            if goals is None:
                goals = CompanyKpiGoals(company_id=int(cid))
                db.session.add(goals)
                db.session.commit()

            missing = []
            # Basics
            if not (c.name or '').strip():
                missing.append('Firmenname')
            # Structured address: if not present, fallback to legacy address
            if not ((getattr(s, 'street', '') or '').strip() and (getattr(s, 'postal_code', '') or '').strip() and (getattr(s, 'city', '') or '').strip()) and not (c.address or '').strip():
                missing.append('Adresse')
            if not ((c.vat_id or '').strip() or (c.tax_number or '').strip()):
                missing.append('USt-IdNr. / Steuernummer')

            # Tax defaults
            dtm = (getattr(s, 'default_tax_mode', '') or 'standard').strip().lower()
            if dtm not in ('standard','small_business','reverse_charge','eu_b2b','export'):
                missing.append('Steuerfall (Default)')

            # Payments
            pm = getattr(s, 'payment_methods_json', None)
            if not pm:
                missing.append('Zahlungsarten')
            if not (prof.iban or '').strip():
                missing.append('IBAN (Rechnung)')

            # KPIs
            try:
                if float(getattr(goals, 'monthly_revenue_target', 0.0) or 0.0) <= 0:
                    missing.append('Umsatzziel')
            except Exception:
                missing.append('Umsatzziel')

            # Score: simple weighted
            total = 5
            done = max(0, total - min(len(missing), total))
            percent = int(round(done / total * 100))
            setup = {
                'completed': bool(getattr(s, 'setup_completed_at', None)) or percent >= 80,
                'percent': percent,
                'missing': missing,
                'skipped': bool(getattr(s, 'setup_skipped_at', None)),
            }
        except Exception:
            setup = setup
        branding = {
            "logo_url": (getattr(c, 'brand_logo_url', '') or '').strip(),
            "accent": (getattr(c, 'brand_accent', '') or '').strip(),
            "accent2": (getattr(c, 'brand_accent2', '') or '').strip(),
            "font": (getattr(c, 'brand_font', '') or '').strip(),
            "theme": (getattr(c, 'brand_theme', '') or '').strip(),
            "preset": (getattr(c, 'brand_preset', '') or '').strip(),
            "company_id": int(getattr(c, 'id', 0) or 0),
        }
        return {
            "active_company": c,
            "active_company_id": int(cid),
            "company_branding": branding,
            "company_setup": setup,
        }
    except Exception:
        return {}





def _append_query_string(base_url: str, query_string: str) -> str:
    if not base_url or not query_string:
        return base_url
    try:
        parts = urlsplit(base_url)
        existing = parse_qsl(parts.query, keep_blank_values=True)
        extra = parse_qsl((query_string or '').lstrip('?'), keep_blank_values=True)
        merged = existing + [(k, v) for k, v in extra if k not in {'embed', 'kmu3d'}]
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(merged, doseq=True), parts.fragment))
    except Exception:
        return base_url


def _workspace_internal_arg_keys() -> set[str]:
    return {'view_id', 'favorite', 'return_to', 'section'}


def _workspace_forward_query_string() -> str:
    try:
        pairs: List[Tuple[str, str]] = []
        for key in request.args.keys():
            if key in _workspace_internal_arg_keys():
                continue
            for value in request.args.getlist(key):
                pairs.append((key, value))
        return urlencode(pairs, doseq=True)
    except Exception:
        return ''


def _get_workspace_ui_preference(company_id: Optional[int], create: bool = True) -> Optional[WorkspaceUiPreference]:
    if not company_id or not getattr(current_user, 'is_authenticated', False):
        return None
    row = WorkspaceUiPreference.query.filter_by(user_id=current_user.id, company_id=int(company_id)).first()
    if row or not create:
        return row
    row = WorkspaceUiPreference(user_id=current_user.id, company_id=int(company_id))
    db.session.add(row)
    db.session.commit()
    return row


def _workspace_favorite_rows(company_id: Optional[int], by_code: Optional[dict] = None, limit: Optional[int] = None):
    if not company_id or not getattr(current_user, 'is_authenticated', False):
        return []
    q = WorkspaceModuleFavorite.query.filter_by(user_id=current_user.id, company_id=int(company_id)).order_by(WorkspaceModuleFavorite.sort_order.asc(), WorkspaceModuleFavorite.updated_at.desc())
    rows = q.all()
    out = []
    for row in rows:
        meta = dict((by_code or {}).get((row.module_code or '').strip(), {}))
        module_code = (row.module_code or '').strip()
        workspace_href = meta.get('workspace_href') or (url_for('main.workspace_page', page_code=module_code) if module_code else '#')
        out.append({
            'id': row.id,
            'module_code': module_code,
            'title': (row.title or meta.get('title') or module_code),
            'section_key': row.section_key or meta.get('section_key') or '',
            'desc': meta.get('desc') or row.note or '',
            'workspace_href': workspace_href,
            'live_href': meta.get('live_href') or '',
            'is_live': bool(meta.get('status') == 'implemented' or meta.get('endpoint')),
            'last_opened_at': row.last_opened_at,
            'open_count': int(row.open_count or 0),
        })
    if limit:
        out = out[: max(0, int(limit))]
    return out


def _workspace_saved_view_rows(company_id: Optional[int], by_code: Optional[dict] = None, module_code: Optional[str] = None, limit: Optional[int] = None):
    if not company_id or not getattr(current_user, 'is_authenticated', False):
        return []
    q = WorkspaceSavedView.query.filter_by(user_id=current_user.id, company_id=int(company_id))
    if module_code:
        q = q.filter_by(module_code=(module_code or '').strip())
    rows = q.order_by(WorkspaceSavedView.is_default.desc(), WorkspaceSavedView.sort_order.asc(), WorkspaceSavedView.updated_at.desc()).all()
    out = []
    for row in rows:
        meta = dict((by_code or {}).get((row.module_code or '').strip(), {}))
        out.append({
            'id': row.id,
            'module_code': row.module_code,
            'module_title': meta.get('title') or row.module_code,
            'section_key': meta.get('section_key') or '',
            'name': row.name,
            'description': row.description or '',
            'query_string': row.query_string or '',
            'filters_json': row.filters_json or {},
            'is_default': bool(row.is_default),
            'is_shared': bool(row.is_shared),
            'open_count': int(row.open_count or 0),
            'last_used_at': row.last_used_at,
            'open_href': url_for('main.workspace_open_saved_view', view_id=row.id),
        })
    if limit:
        out = out[: max(0, int(limit))]
    return out


def _workspace_quick_action_rows(code: str, by_code: Optional[Dict[str, dict]] = None):
    code = (code or '').strip()
    by_code = by_code or {}
    actions: list[dict] = []
    related_map = {
        'sales/quotes': ['sales/orders', 'sales/invoices', 'documents/templates'],
        'sales/orders': ['sales/quotes', 'sales/invoices', 'work/projects'],
        'sales/invoices': ['sales/credit-notes', 'dashboard/open-items', 'documents/email-templates'],
        'documents/upload-inbox': ['documents/contracts', 'documents/templates', 'purchases/receipts-inbox'],
        'documents/contracts': ['documents/upload-inbox', 'documents/email-templates', 'sales/customers'],
        'reports/profit': ['dashboard/executive', 'reports/custom', 'finance/cashflow'],
        'reports/projects': ['work/projects', 'work/project-reports', 'finance/cost-centers'],
        'settings/users-roles': ['settings/team-invitations', 'settings/approvals', 'settings/team-activity'],
        'work/appointments': ['work/resources', 'work/booking-settings', 'work/calendar'],
        'work/resources': ['work/appointments', 'work/booking-settings', 'work/projects'],
    }
    for rel_code in related_map.get(code, [])[:4]:
        meta = by_code.get(rel_code) or {}
        if not meta:
            continue
        actions.append({
            'code': rel_code,
            'title': meta.get('title') or rel_code,
            'desc': meta.get('desc') or '',
            'href': meta.get('workspace_href') or url_for('main.workspace_page', page_code=rel_code),
            'is_live': bool(meta.get('status') == 'implemented' or meta.get('endpoint')),
        })
    return actions


@bp.app_context_processor
def inject_workspace_experience():
    try:
        if not current_user.is_authenticated or not getattr(current_user, 'is_onboarded', False):
            return {}
        ensure_default_company(db.session, current_user)
        active_company_id = get_active_company_id(db.session, current_user)
        pref = _get_workspace_ui_preference(active_company_id, create=True)
        _, by_code = flatten_premium_sections()
        sections, flat, by_code_with_urls, _stats = _premium_sections_with_urls()
        favorites = _workspace_favorite_rows(active_company_id, by_code_with_urls, limit=6)
        views = _workspace_saved_view_rows(active_company_id, by_code_with_urls, limit=8)
        dynamic_commands = []
        for fav in favorites[:5]:
            dynamic_commands.append({
                'title': fav['title'],
                'hint': f"Favorit · {fav['section_key'] or 'workspace'}",
                'href': fav['workspace_href'],
                'keywords': f"favorit {fav['title']} {fav['section_key']} workspace",
            })
        for view in views[:5]:
            dynamic_commands.append({
                'title': f"View · {view['name']}",
                'hint': f"{view['module_title']} · gespeicherter Filter",
                'href': view['open_href'],
                'keywords': f"view filter {view['module_title']} {view['name']}",
            })
        return {
            'workspace_ui_pref': pref,
            'workspace_favorites_nav': favorites,
            'workspace_saved_views_nav': views,
            'workspace_dynamic_commands': dynamic_commands,
        }
    except Exception:
        return {}

@bp.get("/sw.js")
def service_worker():
    # Must be served from root for full scope
    resp = current_app.send_static_file("sw.js")
    resp.headers["Content-Type"] = "application/javascript"
    return resp

@bp.get("/manifest.webmanifest")
def webmanifest():
    resp = current_app.send_static_file("manifest.webmanifest")
    resp.headers["Content-Type"] = "application/manifest+json"
    return resp

@bp.get("/")
def home():
    return render_template("home.html")

@bp.get("/pricing")
def pricing():
    return render_template("pricing.html")

@bp.get("/buy/<plan>")
@login_required
def buy_plan(plan: str):
    plan = (plan or "").lower()
    if plan not in ("basic", "pro", "premium"):
        abort(404)

    if not can_activate_without_provider(plan):
        flash("Direkte Aktivierung bezahlter Pläne ist in dieser Umgebung deaktiviert. Bitte nutze den Billing-Checkout.", "warning")
        return _redir("main.billing")

    current_user.plan = plan
    current_user.plan_active = True
    db.session.commit()

    flash(f"Plan aktiviert: {plan.upper()}", "success")
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    return _redir("main.dashboard")

@bp.route("/onboarding", methods=["GET", "POST"])
@login_required
def onboarding():
    csrf_token = ensure_csrf_token()
    preset_summaries = list_branch_presets()
    suggested_preset = guess_branch_preset((getattr(current_user, 'business_type', '') or '').strip())

    if request.method == "POST":
        validate_csrf()
        company_name = (request.form.get("company_name") or "").strip()
        business_type = (request.form.get("business_type") or "").strip()
        preset_code = (request.form.get('preset_code') or '').strip().lower()

        if not company_name or not business_type:
            flash("Bitte Firmenname und Betriebsart angeben.", "danger")
            return _redir("main.onboarding")

        current_user.company_name = company_name
        current_user.business_type = business_type
        db.session.commit()

        # Ensure default company exists immediately (multi-mandant) and precreate setup tables
        try:
            ensure_default_company(db.session, current_user)
            cid = get_active_company_id(db.session, current_user)
            _get_or_create_company_settings(cid)
            _get_or_create_company_goals(cid)
            _get_or_create_company_invoice_profile(cid)
            if cid:
                chosen_code = preset_code or guess_branch_preset(business_type)
                if chosen_code:
                    try:
                        apply_branch_preset(
                            cid,
                            current_user.id,
                            chosen_code,
                            overwrite_nonempty=False,
                            apply_modules=True,
                            apply_custom_fields=True,
                            apply_workflows=True,
                            apply_settings=True,
                            apply_numbering=True,
                            apply_payment_methods=True,
                            apply_tax_rules=True,
                            apply_templates=True,
                            apply_booking_types=True,
                            apply_workspace=True,
                            apply_account_mappings=True,
                            merge_custom_fields_mode='merge',
                        )
                        db.session.commit()
                    except Exception:
                        db.session.rollback()
        except Exception:
            db.session.rollback()

        current_user.is_onboarded = True
        db.session.commit()
        return _redir("main.company_setup", step=1)

    return render_template(
        "onboarding.html",
        csrf_token=csrf_token,
        user=current_user,
        preset_summaries=preset_summaries,
        suggested_preset=suggested_preset,
    )


def _get_or_create_company_settings(company_id: int) -> CompanySettings:
    s = CompanySettings.query.filter_by(company_id=int(company_id)).first()
    if s:
        return s
    s = CompanySettings(company_id=int(company_id))
    db.session.add(s)
    db.session.commit()
    return s


def _get_or_create_company_goals(company_id: int) -> CompanyKpiGoals:
    g = CompanyKpiGoals.query.filter_by(company_id=int(company_id)).first()
    if g:
        return g
    g = CompanyKpiGoals(company_id=int(company_id))
    db.session.add(g)
    db.session.commit()
    return g


def _get_or_create_company_invoice_profile(company_id: int) -> CompanyInvoiceProfile:
    p = CompanyInvoiceProfile.query.filter_by(company_id=int(company_id)).first()
    if p:
        return p
    p = CompanyInvoiceProfile(company_id=int(company_id))
    db.session.add(p)
    db.session.commit()
    return p


def _format_company_address(settings: CompanySettings) -> str:
    """Build legacy formatted address string from structured fields."""
    parts = []
    street = (getattr(settings, 'street', '') or '').strip()
    street2 = (getattr(settings, 'street2', '') or '').strip()
    if street:
        parts.append(street)
    if street2:
        parts.append(street2)
    pc = (getattr(settings, 'postal_code', '') or '').strip()
    city = (getattr(settings, 'city', '') or '').strip()
    if pc or city:
        parts.append((pc + ' ' + city).strip())
    state = (getattr(settings, 'state', '') or '').strip()
    if state:
        parts.append(state)
    country = (getattr(settings, 'country', '') or '').strip()
    if country:
        parts.append(country)
    return "\n".join([p for p in parts if p])[:255]


def _company_setup_summary(company: Company, settings: CompanySettings, prof: CompanyInvoiceProfile, goals: CompanyKpiGoals) -> dict:
    missing = []
    # Required-ish
    if not (company.name or '').strip():
        missing.append('Firmenname')
    if not ((getattr(settings, 'street', '') or '').strip() and (getattr(settings, 'postal_code', '') or '').strip() and (getattr(settings, 'city', '') or '').strip()) and not (company.address or '').strip():
        missing.append('Adresse')
    if not ((company.vat_id or '').strip() or (company.tax_number or '').strip()):
        missing.append('USt-IdNr. / Steuernummer')

    # Tax defaults
    dtm = (getattr(settings, 'default_tax_mode', '') or 'standard').strip().lower()
    if dtm not in ('standard','small_business','reverse_charge','eu_b2b','export'):
        missing.append('Default‑Steuerfall')
    vr = getattr(settings, 'vat_rates_json', None) or []
    if dtm == 'standard' and not vr:
        missing.append('USt‑Sätze (Standard)')

    # Payments
    if not (prof.iban or '').strip():
        missing.append('IBAN')
    pms = getattr(settings, 'payment_methods_json', None)
    if not pms:
        missing.append('Zahlungsarten')

    # Goals
    try:
        if float(getattr(goals, 'monthly_revenue_target', 0.0) or 0.0) <= 0:
            missing.append('Umsatzziel (Monat)')
    except Exception:
        missing.append('Umsatzziel (Monat)')

    # A simple percentage: 6 fields -> 100
    total = 6
    done = max(0, total - min(len(missing), total))
    pct = int(round(done / total * 100))

    return {
        'missing': missing,
        'percent': pct,
        'completed': bool(getattr(settings, 'setup_completed_at', None)) or pct >= 80,
    }


@bp.route('/setup/company', methods=['GET', 'POST'])
@login_required
def company_setup():
    """Company Setup Wizard (Step 1: "Company Brain").

    Multi-step, saves progress to Company + CompanyInvoiceProfile + CompanySettings + CompanyKpiGoals.
    Never blocks existing features: can be skipped and can be re-opened later.
    """

    csrf_token = ensure_csrf_token()

    if not current_user.is_onboarded:
        return _redir('main.onboarding')

    ensure_default_company(db.session, current_user)
    cid = get_active_company_id(db.session, current_user)
    company = Company.query.filter_by(id=cid).first()
    if not company:
        flash('Keine aktive Firma gefunden.', 'danger')
        return _redir('main.settings')

    settings = _get_or_create_company_settings(cid)
    goals = _get_or_create_company_goals(cid)
    prof = _get_or_create_company_invoice_profile(cid)

    # Step
    try:
        step = int(request.args.get('step') or 1)
    except Exception:
        step = 1
    step = max(1, min(step, 5))

    # Utility: parse floats safely
    def _f(name: str, default: float = 0.0) -> float:
        return safe_float(request.form.get(name), default)

    def _i(name: str, default: int = 0) -> int:
        try:
            return int(request.form.get(name) or default)
        except Exception:
            return int(default)

    # POST
    if request.method == 'POST':
        validate_csrf()
        action = (request.form.get('action') or 'next').strip().lower()
        try:
            step_post = int(request.form.get('step') or step)
        except Exception:
            step_post = step
        step_post = max(1, min(step_post, 5))

        # Skip (non-destructive)
        if action == 'skip':
            try:
                settings.setup_skipped_at = datetime.utcnow()
                db.session.commit()
            except Exception:
                db.session.rollback()
            flash('Setup übersprungen. Du kannst es jederzeit wieder öffnen (Workspace → Setup‑Wizard).', 'info')
            try:
                is_embed = (request.args.get('embed') or '') in ('1','true','yes')
                is_kmu3d = (request.args.get('kmu3d') or '') in ('1','true','yes')
            except Exception:
                is_embed = False
                is_kmu3d = False
            if is_embed and is_kmu3d:
                return _redir_top('main.mode_3d')
            return _redir('main.dashboard')

        # Save per step
        try:
            if step_post == 1:
                # Basics
                company.name = (request.form.get('company_name') or company.name or '').strip()[:160]
                company.business_type = (request.form.get('business_type') or company.business_type or '').strip()[:120]
                company.vat_id = (request.form.get('vat_id') or company.vat_id or '').strip()[:80]
                company.tax_number = (request.form.get('tax_number') or company.tax_number or '').strip()[:80]

                settings.legal_form = (request.form.get('legal_form') or '').strip()[:80]
                settings.website = (request.form.get('website') or '').strip()[:255]
                settings.country = (request.form.get('country') or settings.country or 'DE').strip()[:20]
                settings.language = (request.form.get('language') or settings.language or 'de').strip()[:20]
                settings.currency = (request.form.get('currency') or settings.currency or 'EUR').strip()[:10]
                settings.timezone = (request.form.get('timezone') or settings.timezone or 'Europe/Berlin').strip()[:64]

                settings.street = (request.form.get('street') or '').strip()[:160]
                settings.street2 = (request.form.get('street2') or '').strip()[:160]
                settings.postal_code = (request.form.get('postal_code') or '').strip()[:20]
                settings.city = (request.form.get('city') or '').strip()[:80]
                settings.state = (request.form.get('state') or '').strip()[:80]

                # Keep legacy address in sync for PDFs
                formatted = _format_company_address(settings)
                if formatted:
                    company.address = formatted

                # Keep user legacy fields in sync (some screens still read user.company_name)
                try:
                    current_user.company_name = company.name
                    current_user.business_type = company.business_type
                except Exception:
                    pass

                preset_code = (request.form.get('preset_code') or '').strip().lower()
                current_profile = get_current_branch_profile(cid)
                chosen_code = preset_code or (current_profile.get('code') if current_profile else '') or guess_branch_preset(company.business_type)
                if chosen_code:
                    apply_branch_preset(
                        cid,
                        current_user.id,
                        chosen_code,
                        overwrite_nonempty=False,
                        apply_modules=True,
                        apply_custom_fields=True,
                        apply_workflows=True,
                        apply_settings=True,
                        apply_numbering=True,
                        apply_payment_methods=True,
                        apply_tax_rules=True,
                        apply_templates=True,
                        apply_booking_types=True,
                        apply_workspace=True,
                        apply_account_mappings=True,
                        merge_custom_fields_mode='merge',
                    )

            elif step_post == 2:
                # Tax defaults + e-invoice
                dtm = (request.form.get('default_tax_mode') or 'standard').strip().lower()
                if dtm not in ('standard','small_business','reverse_charge','eu_b2b','export'):
                    dtm = 'standard'
                settings.default_tax_mode = dtm

                fy = _i('fiscal_year_start_month', 1)
                if fy < 1 or fy > 12:
                    fy = 1
                settings.fiscal_year_start_month = fy

                # VAT rates list (comma separated)
                raw_rates = (request.form.get('vat_rates') or '').strip()
                rates = []
                if raw_rates:
                    for part in raw_rates.replace(';', ',').split(','):
                        p = part.strip().replace('%','')
                        if not p:
                            continue
                        try:
                            rr = float(p.replace(',', '.'))
                            if 0.0 <= rr <= 50.0:
                                rates.append(round(rr, 2))
                        except Exception:
                            continue
                if not rates and dtm == 'standard':
                    rates = [19.0, 7.0]
                settings.vat_rates_json = rates

                sb = (request.form.get('small_business') or '').strip().lower() in ('1','true','yes','on')
                prof.small_business = bool(sb)
                prof.small_business_note = (request.form.get('small_business_note') or '').strip()[:255]

                prof.issuer_endpoint_scheme = (request.form.get('issuer_endpoint_scheme') or 'EM').strip()[:10]
                prof.issuer_endpoint_id = (request.form.get('issuer_endpoint_id') or '').strip()[:255]

            elif step_post == 3:
                # Payments + bank details
                prof.bank_name = (request.form.get('bank_name') or '').strip()[:160]
                prof.iban = (request.form.get('iban') or '').strip()[:50]
                prof.bic = (request.form.get('bic') or '').strip()[:30]
                prof.payment_terms_days = _i('payment_terms_days', 14)
                if prof.payment_terms_days < 0 or prof.payment_terms_days > 365:
                    prof.payment_terms_days = 14
                prof.issuer_email = (request.form.get('issuer_email') or '').strip()[:255]
                prof.issuer_phone = (request.form.get('issuer_phone') or '').strip()[:80]

                # Payment methods
                pm = request.form.getlist('payment_methods')
                allowed = {
                    'bank_transfer','cash','paypal','card','sepa','stripe','invoice','crypto','other'
                }
                pm_norm = []
                for x in pm:
                    x = (x or '').strip().lower()
                    if x in allowed and x not in pm_norm:
                        pm_norm.append(x)
                if not pm_norm:
                    pm_norm = ['bank_transfer']
                settings.payment_methods_json = pm_norm

                dpm = (request.form.get('default_payment_method') or 'bank_transfer').strip().lower()
                if dpm not in allowed:
                    dpm = 'bank_transfer'
                settings.default_payment_method = dpm

                # Optional: create/update up to 3 bank accounts
                for idx in (1, 2, 3):
                    nm = (request.form.get(f'ba{idx}_name') or '').strip()[:120]
                    ib = (request.form.get(f'ba{idx}_iban') or '').strip()[:50]
                    bn = (request.form.get(f'ba{idx}_bank_name') or '').strip()[:120]
                    cur = (request.form.get(f'ba{idx}_currency') or settings.currency or 'EUR').strip()[:10]
                    at = (request.form.get(f'ba{idx}_type') or 'Geschäftskonto').strip()[:40]
                    bic2 = (request.form.get(f'ba{idx}_bic') or '').strip()[:30]
                    opening = _f(f'ba{idx}_opening_balance', 0.0)

                    if not (nm or ib or bn):
                        continue

                    # Find existing by IBAN (preferred) else by name
                    q = BankAccount.query.filter(
                        BankAccount.user_id == current_user.id,
                        (BankAccount.company_id == cid) | (BankAccount.company_id.is_(None)),
                    )
                    existing = None
                    if ib:
                        existing = q.filter_by(iban=ib).first()
                    if existing is None and nm:
                        existing = q.filter_by(name=nm).first()
                    if existing is None:
                        existing = BankAccount(user_id=current_user.id, company_id=cid, name=(nm or 'Konto')[:120], iban=ib, bank_name=bn, currency=cur)
                        db.session.add(existing)
                        db.session.commit()
                    else:
                        existing.name = (nm or existing.name or 'Konto')[:120]
                        if ib:
                            existing.iban = ib
                        if bn:
                            existing.bank_name = bn
                        existing.currency = cur

                    det = BankAccountDetails.query.filter_by(bank_account_id=int(existing.id)).first()
                    if det is None:
                        det = BankAccountDetails(bank_account_id=int(existing.id))
                        db.session.add(det)
                    det.bic = bic2
                    det.account_type = at
                    # Only set opening balance if details are new (avoid overwriting)
                    if getattr(det, 'created_at', None) is None:
                        det.opening_balance = opening
                        det.last_known_balance = opening
                    db.session.commit()

            elif step_post == 4:
                goals.monthly_revenue_target = _f('monthly_revenue_target', 0.0)
                goals.target_profit_margin_pct = _f('target_profit_margin_pct', 0.0)
                goals.monthly_expense_cap = _f('monthly_expense_cap', 0.0)
                goals.liquidity_buffer = _f('liquidity_buffer', 0.0)
                goals.runway_min_days = _i('runway_min_days', 0)
                if goals.runway_min_days < 0:
                    goals.runway_min_days = 0

            elif step_post == 5:
                # Finish
                settings.setup_completed_at = datetime.utcnow()

            db.session.commit()
        except Exception:
            db.session.rollback()
            flash('Speichern fehlgeschlagen. Bitte prüfen und erneut versuchen.', 'danger')

        # Navigation
        if action == 'prev':
            return _redir('main.company_setup', step=max(1, step_post - 1))
        if action == 'finish' or step_post >= 5:
            flash('Setup gespeichert. Dein Workspace ist jetzt sauber vorkonfiguriert.', 'success')
            try:
                is_embed = (request.args.get('embed') or '') in ('1','true','yes')
                is_kmu3d = (request.args.get('kmu3d') or '') in ('1','true','yes')
            except Exception:
                is_embed = False
                is_kmu3d = False
            if is_embed and is_kmu3d:
                return _redir_top('main.mode_3d')
            return _redir('main.dashboard')

        # default: next
        return _redir('main.company_setup', step=min(5, step_post + 1))

    # GET
    summary = _company_setup_summary(company, settings, prof, goals)
    bank_accounts = []
    try:
        bank_accounts = BankAccount.query.filter(
            BankAccount.user_id == current_user.id,
            (BankAccount.company_id == cid) | (BankAccount.company_id.is_(None)),
        ).order_by(BankAccount.created_at.desc()).limit(10).all()
    except Exception:
        bank_accounts = []

    current_profile = get_current_branch_profile(cid)
    preset_summaries = list_branch_presets()
    setup_studio = build_setup_studio_context(cid, current_user.id)
    suggested_preset = (current_profile.get('code') if current_profile else '') or guess_branch_preset(company.business_type or '')

    return render_template(
        'company_setup.html',
        user=current_user,
        csrf_token=csrf_token,
        step=step,
        company=company,
        settings=settings,
        prof=prof,
        goals=goals,
        summary=summary,
        bank_accounts=bank_accounts,
        current_profile=current_profile,
        preset_summaries=preset_summaries,
        setup_studio=setup_studio,
        suggested_preset=suggested_preset,
    )




def _workspace_scope_filter(model, active_company_id: Optional[int]):
    return [
        model.user_id == current_user.id,
        (model.company_id == active_company_id) | (model.company_id.is_(None)),
    ]


def _fmt_eur_compact(v: float) -> str:
    try:
        return f"{float(v or 0.0):,.2f} €".replace(',', 'X').replace('.', ',').replace('X', '.')
    except Exception:
        return "0,00 €"


def _parse_date(val: Optional[str]):
    return _parse_date_input(val)


def _next_sequence(company_id: int, key: str) -> int:
    from .models import NumberSequence
    year = datetime.utcnow().date().year
    seq = NumberSequence.query.filter_by(company_id=int(company_id), key=(key or '').strip(), year=year).first()
    if not seq:
        seq = NumberSequence(company_id=int(company_id), key=(key or '').strip(), year=year, current_no=0)
        db.session.add(seq)
        db.session.flush()
    seq.current_no = int(seq.current_no or 0) + 1
    db.session.flush()
    return int(seq.current_no)


def _sales_actor_label() -> str:
    try:
        return (getattr(current_user, 'email', '') or getattr(current_user, 'name', '') or 'System').strip()[:255] or 'System'
    except Exception:
        return 'System'


def _quote_status_label(v: str) -> str:
    m = {'draft': 'Entwurf', 'sent': 'Versendet', 'accepted': 'Angenommen', 'declined': 'Abgelehnt', 'converted': 'Konvertiert'}
    return m.get((v or '').strip().lower(), (v or '—'))


def _order_status_label(v: str) -> str:
    m = {'draft': 'Entwurf', 'open': 'Offen', 'partial_invoiced': 'Teilfakturiert', 'invoiced': 'Voll fakturiert', 'completed': 'Abgeschlossen', 'cancelled': 'Storniert'}
    return m.get((v or '').strip().lower(), (v or '—'))


def _append_quote_event(quote_id: int, event_type: str, title: str, body: str = ''):
    from .models import QuoteEvent
    db.session.add(QuoteEvent(quote_id=int(quote_id), event_type=(event_type or 'update')[:40], title=(title or '')[:160], body=(body or '').strip(), actor=_sales_actor_label()))


def _append_order_event(order_id: int, event_type: str, title: str, body: str = ''):
    from .models import SalesOrderEvent
    db.session.add(SalesOrderEvent(order_id=int(order_id), event_type=(event_type or 'update')[:40], title=(title or '')[:160], body=(body or '').strip(), actor=_sales_actor_label()))


def _recalc_sales_order_progress(order_id: int):
    from .models import SalesOrder, SalesOrderItem
    order = SalesOrder.query.filter_by(id=int(order_id)).first()
    if not order:
        return None
    items = SalesOrderItem.query.filter_by(order_id=order.id).order_by(SalesOrderItem.id.asc()).all()
    invoiced_net = 0.0
    invoiced_vat = 0.0
    invoiced_gross = 0.0
    fully_done = bool(items)
    any_done = False
    for it in items:
        qty_ordered = float(getattr(it, 'qty_ordered', 0.0) or 0.0)
        qty_invoiced = max(0.0, float(getattr(it, 'qty_invoiced', 0.0) or 0.0))
        unit = float(getattr(it, 'unit_price_net', 0.0) or 0.0)
        vat_rate = float(getattr(it, 'vat_rate', 0.0) or 0.0)
        qty_bill = min(qty_invoiced, qty_ordered) if qty_ordered > 0 else qty_invoiced
        net = qty_bill * unit
        vat = net * (vat_rate / 100.0)
        gross = net + vat
        invoiced_net += net
        invoiced_vat += vat
        invoiced_gross += gross
        if qty_bill > 0.00001:
            any_done = True
        if qty_ordered > 0.00001 and qty_bill + 0.00001 < qty_ordered:
            fully_done = False
    order.invoiced_net_total = round(invoiced_net, 2)
    order.invoiced_vat_total = round(invoiced_vat, 2)
    order.invoiced_gross_total = round(invoiced_gross, 2)
    status = (getattr(order, 'status', '') or 'open').strip().lower()
    if status not in {'cancelled', 'completed'}:
        if items and fully_done and any_done:
            order.status = 'invoiced'
        elif any_done:
            order.status = 'partial_invoiced'
        elif status not in {'draft'}:
            order.status = 'open'
    return order




def _build_sales_workflow_snapshot(active_company_id: Optional[int]):
    from .models import SalesOrder, InvoicePayment, InvoiceReminder, QuoteEvent, SalesOrderEvent

    today = datetime.utcnow().date()
    quotes = Quote.query.filter(*_workspace_scope_filter(Quote, active_company_id)).order_by(Quote.created_at.desc()).all()
    orders = SalesOrder.query.filter(*_workspace_scope_filter(SalesOrder, active_company_id)).order_by(SalesOrder.created_at.desc()).all()
    invoices = Invoice.query.filter(*_workspace_scope_filter(Invoice, active_company_id), Invoice.doc_type != 'credit').order_by(Invoice.invoice_date.desc().nullslast(), Invoice.id.desc()).all()

    inv_ids = [int(x.id) for x in invoices]
    paid_map = {}
    reminder_map = {}
    reminder_last_map = {}
    credited_map = {}
    if inv_ids:
        pay_rows = db.session.query(InvoicePayment.invoice_id, func.coalesce(func.sum(InvoicePayment.amount), 0.0)).filter(InvoicePayment.invoice_id.in_(inv_ids)).group_by(InvoicePayment.invoice_id).all()
        paid_map = {int(r[0]): float(r[1] or 0.0) for r in pay_rows}
        reminder_rows = InvoiceReminder.query.filter(InvoiceReminder.invoice_id.in_(inv_ids)).order_by(InvoiceReminder.created_at.asc()).all()
        for r in reminder_rows:
            iid = int(getattr(r, 'invoice_id', 0) or 0)
            reminder_map[iid] = max(int(reminder_map.get(iid, 0) or 0), int(getattr(r, 'stage', 0) or 0))
            if getattr(r, 'created_at', None):
                reminder_last_map[iid] = r.created_at
        credit_rows = db.session.query(Invoice.original_invoice_id, func.coalesce(func.sum(Invoice.gross_total), 0.0)).filter(*_workspace_scope_filter(Invoice, active_company_id), Invoice.doc_type == 'credit', Invoice.original_invoice_id.isnot(None)).group_by(Invoice.original_invoice_id).all()
        credited_map = {int(r[0]): abs(float(r[1] or 0.0)) for r in credit_rows if r[0] is not None}

    def _open_amount_for_invoice(inv):
        gross = float(getattr(inv, 'gross_total', 0.0) or 0.0)
        paid = float(paid_map.get(int(inv.id), 0.0) or 0.0)
        credited = float(credited_map.get(int(inv.id), 0.0) or 0.0)
        return max(0.0, round(gross - paid - credited, 2))

    quote_queue = []
    quote_counts = {'draft': 0, 'sent': 0, 'accepted': 0, 'declined': 0, 'converted': 0}
    for q in quotes:
        st = (getattr(q, 'status', 'draft') or 'draft').strip().lower()
        quote_counts[st] = quote_counts.get(st, 0) + 1
        valid_until = getattr(q, 'valid_until', None)
        days = (valid_until - today).days if valid_until else None
        is_openish = st in {'draft', 'sent', 'accepted'}
        if not is_openish:
            continue
        urgency_rank = 9
        next_step = 'Status pflegen'
        note = 'Angebot aktiv im Vertriebsprozess.'
        if st == 'draft':
            urgency_rank = 3
            next_step = 'Versenden oder intern freigeben'
            note = 'Entwurf ist noch nicht beim Kunden.'
        elif st == 'sent':
            if days is not None and days < 0:
                urgency_rank = 0
                next_step = 'Sofort nachfassen oder Angebot verlängern'
                note = f'Seit {abs(days)} Tagen abgelaufen.'
            elif days is not None and days <= 3:
                urgency_rank = 1
                next_step = 'Follow-up vor Ablauf'
                note = f'Gültig noch {days} Tage.'
            else:
                urgency_rank = 2
                next_step = 'Follow-up terminieren'
                note = 'Kundenreaktion prüfen.'
        elif st == 'accepted':
            urgency_rank = 1
            next_step = 'In Auftrag oder Rechnung umwandeln'
            note = 'Annahme liegt vor, Umsatz kann realisiert werden.'
        quote_queue.append({
            'id': int(q.id),
            'quote_no': (getattr(q, 'quote_no', '') or '').strip() or f'ANG-{int(q.id)}',
            'customer': (getattr(q, 'customer_name', '') or '').strip() or '—',
            'status_label': _quote_status_label(st),
            'gross_total_fmt': _fmt_eur_compact(float(getattr(q, 'gross_total', 0.0) or 0.0)),
            'valid_until_label': valid_until.strftime('%d.%m.%Y') if valid_until else '—',
            'next_step': next_step,
            'note': note,
            'urgency_rank': urgency_rank,
            'days_to_valid_until': days,
        })
    quote_queue.sort(key=lambda x: (int(x.get('urgency_rank', 99)), float((x.get('days_to_valid_until') if x.get('days_to_valid_until') is not None else 9999)), x.get('quote_no') or ''))

    order_counts = {'draft': 0, 'open': 0, 'partial_invoiced': 0, 'invoiced': 0, 'completed': 0, 'cancelled': 0}
    order_backlog = []
    for o in orders:
        st = (getattr(o, 'status', 'open') or 'open').strip().lower()
        order_counts[st] = order_counts.get(st, 0) + 1
        gross = float(getattr(o, 'gross_total', 0.0) or 0.0)
        invoiced = float(getattr(o, 'invoiced_gross_total', 0.0) or 0.0)
        remaining = max(0.0, round(gross - invoiced, 2))
        completion_pct = int(round((invoiced / gross) * 100)) if gross > 0 else 0
        if st in {'cancelled', 'completed'} or remaining <= 0.009:
            continue
        if st == 'draft':
            next_step = 'Freigeben und für Fakturierung öffnen'
        elif completion_pct <= 0:
            next_step = 'Erste Rechnung planen'
        elif completion_pct < 100:
            next_step = 'Restleistung abrechnen'
        else:
            next_step = 'Abschluss prüfen'
        order_backlog.append({
            'id': int(o.id),
            'order_no': (getattr(o, 'order_no', '') or '').strip() or f'AUF-{int(o.id)}',
            'customer': (getattr(o, 'customer_name', '') or '').strip() or '—',
            'status_label': _order_status_label(st),
            'gross_total_fmt': _fmt_eur_compact(gross),
            'remaining_fmt': _fmt_eur_compact(remaining),
            'completion_pct': max(0, min(100, completion_pct)),
            'next_step': next_step,
            'order_date_label': getattr(o, 'order_date', None).strftime('%d.%m.%Y') if getattr(o, 'order_date', None) else '—',
        })
    order_backlog.sort(key=lambda x: (x.get('completion_pct', 0), -(float((x.get('remaining_fmt') or '0').split(' ')[0].replace('.', '').replace(',', '.')) if x.get('remaining_fmt') else 0.0)))
    order_backlog = sorted(order_backlog, key=lambda x: (int(x.get('completion_pct', 0)) >= 100, -(float(getattr(next((o for o in orders if int(o.id) == int(x['id'])), None), 'gross_total', 0.0) or 0.0)), x.get('order_no') or ''))

    invoice_counts = {'draft': 0, 'open': 0, 'partial': 0, 'paid': 0, 'cancelled': 0}
    invoice_collection = []
    open_receivables_amount = 0.0
    overdue_receivables_amount = 0.0
    overdue_receivables_count = 0
    due_7d_count = 0
    for inv in invoices:
        st = (getattr(inv, 'status', 'open') or 'open').strip().lower()
        invoice_counts[st] = invoice_counts.get(st, 0) + 1
        open_amt = _open_amount_for_invoice(inv)
        if st in {'paid', 'cancelled'} or open_amt <= 0.009:
            continue
        open_receivables_amount += open_amt
        due = getattr(inv, 'due_date', None)
        days = (due - today).days if due else None
        reminder_stage = int(reminder_map.get(int(inv.id), 0) or 0)
        is_overdue = bool(days is not None and days < 0)
        if is_overdue:
            overdue_receivables_amount += open_amt
            overdue_receivables_count += 1
        elif days is not None and days <= 7:
            due_7d_count += 1
        if st == 'draft':
            next_step = 'Finalisieren und versenden'
            urgency_rank = 2
        elif is_overdue and reminder_stage <= 0:
            next_step = '1. Erinnerung senden'
            urgency_rank = 0
        elif is_overdue:
            next_step = f'Mahnstufe {min(3, reminder_stage + 1)} vorbereiten'
            urgency_rank = 0
        elif days is not None and days <= 3:
            next_step = 'Zahlungseingang aktiv prüfen'
            urgency_rank = 1
        elif st == 'partial':
            next_step = 'Restzahlung nachverfolgen'
            urgency_rank = 1
        else:
            next_step = 'Fälligkeit im Blick behalten'
            urgency_rank = 3
        invoice_collection.append({
            'id': int(inv.id),
            'invoice_no': (getattr(inv, 'invoice_no', '') or '').strip() or f'RE-{int(inv.id)}',
            'customer': (getattr(inv, 'customer_name', '') or '').strip() or '—',
            'status_label': (st or 'open').replace('_', ' '),
            'invoice_date_label': getattr(inv, 'invoice_date', None).strftime('%d.%m.%Y') if getattr(inv, 'invoice_date', None) else '—',
            'due_date_label': due.strftime('%d.%m.%Y') if due else '—',
            'open_amount_fmt': _fmt_eur_compact(open_amt),
            'open_amount': round(open_amt, 2),
            'reminder_stage': reminder_stage,
            'is_overdue': is_overdue,
            'days_to_due': days,
            'next_step': next_step,
            'urgency_rank': urgency_rank,
        })
    invoice_collection.sort(key=lambda x: (int(x.get('urgency_rank', 99)), x.get('days_to_due') if x.get('days_to_due') is not None else 9999, -(float(x.get('open_amount') or 0.0))))

    payment_30d = 0.0
    if inv_ids:
        since = today - timedelta(days=30)
        payment_30d = float(db.session.query(func.coalesce(func.sum(InvoicePayment.amount), 0.0)).join(Invoice, InvoicePayment.invoice_id == Invoice.id).filter(*_workspace_scope_filter(Invoice, active_company_id), InvoicePayment.date.isnot(None), InvoicePayment.date >= since, Invoice.doc_type != 'credit').scalar() or 0.0)

    recent_events = []
    quote_events = QuoteEvent.query.join(Quote, QuoteEvent.quote_id == Quote.id).filter(*_workspace_scope_filter(Quote, active_company_id)).order_by(QuoteEvent.created_at.desc(), QuoteEvent.id.desc()).limit(12).all()
    for e in quote_events:
        recent_events.append({'created_at': getattr(e, 'created_at', None), 'label': 'Angebot', 'title': (getattr(e, 'title', '') or '').strip() or 'Update', 'note': (getattr(e, 'body', '') or '').strip(), 'actor': (getattr(e, 'actor', '') or '').strip() or 'System'})
    order_events = SalesOrderEvent.query.join(SalesOrder, SalesOrderEvent.order_id == SalesOrder.id).filter(*_workspace_scope_filter(SalesOrder, active_company_id)).order_by(SalesOrderEvent.created_at.desc(), SalesOrderEvent.id.desc()).limit(12).all()
    for e in order_events:
        recent_events.append({'created_at': getattr(e, 'created_at', None), 'label': 'Auftrag', 'title': (getattr(e, 'title', '') or '').strip() or 'Update', 'note': (getattr(e, 'body', '') or '').strip(), 'actor': (getattr(e, 'actor', '') or '').strip() or 'System'})
    reminder_events = InvoiceReminder.query.join(Invoice, InvoiceReminder.invoice_id == Invoice.id).filter(*_workspace_scope_filter(Invoice, active_company_id), Invoice.doc_type != 'credit').order_by(InvoiceReminder.created_at.desc(), InvoiceReminder.id.desc()).limit(12).all()
    for r in reminder_events:
        recent_events.append({'created_at': getattr(r, 'created_at', None), 'label': 'Mahnwesen', 'title': f'Rechnung {getattr(getattr(r, "invoice", None), "invoice_no", "") or "Erinnerung"}', 'note': f'Mahnstufe {int(getattr(r, "stage", 0) or 0)} · Kanal: {(getattr(r, "channel", "internal") or "internal")}', 'actor': 'System'})
    recent_events.sort(key=lambda x: x.get('created_at') or datetime.min, reverse=True)

    return {
        'kpis': {
            'quote_followup_count': int(len(quote_queue)),
            'order_backlog_count': int(len(order_backlog)),
            'open_receivables_amount': round(open_receivables_amount, 2),
            'overdue_receivables_amount': round(overdue_receivables_amount, 2),
            'overdue_receivables_count': int(overdue_receivables_count),
            'due_7d_count': int(due_7d_count),
            'payments_30d': round(payment_30d, 2),
        },
        'quote_counts': quote_counts,
        'order_counts': order_counts,
        'invoice_counts': invoice_counts,
        'quote_queue': quote_queue[:14],
        'order_backlog': order_backlog[:14],
        'invoice_collection': invoice_collection[:14],
        'recent_events': recent_events[:18],
    }


def _build_purchase_workflow_snapshot(active_company_id: Optional[int]):
    from .models import ExpenseWorkflowEvent, SupplierPaymentRun, SupplierPaymentRunItem

    today = datetime.utcnow().date()
    expenses = Expense.query.filter(*_workspace_scope_filter(Expense, active_company_id)).order_by(Expense.created_at.desc()).all()
    payables = OpenItem.query.filter(*_workspace_scope_filter(OpenItem, active_company_id), OpenItem.item_type == 'payable', OpenItem.status == 'open').order_by(OpenItem.due_date.is_(None).asc(), OpenItem.due_date.asc(), OpenItem.id.desc()).all()
    suppliers = Supplier.query.filter(*_workspace_scope_filter(Supplier, active_company_id)).all()
    supplier_by_name = {(getattr(s, 'name', '') or '').strip().lower(): s for s in suppliers if (getattr(s, 'name', '') or '').strip()}
    supplier_by_id = {int(getattr(s, 'id', 0) or 0): s for s in suppliers if int(getattr(s, 'id', 0) or 0) > 0}

    review_queue = []
    status_counts = {'draft': 0, 'in_review': 0, 'approved': 0, 'open': 0, 'partial': 0, 'paid': 0, 'canceled': 0}
    for e in expenses:
        st = (getattr(e, 'status', 'open') or 'open').strip().lower()
        status_counts[st] = status_counts.get(st, 0) + 1
        if st not in {'draft', 'in_review', 'approved'}:
            continue
        due = getattr(e, 'due_date', None)
        days = (due - today).days if due else None
        if st == 'draft':
            next_step = 'Pflichtfelder/Beleg vervollständigen'
            urgency_rank = 2
        elif st == 'in_review':
            next_step = 'Freigabe entscheiden'
            urgency_rank = 0 if (days is not None and days <= 3) else 1
        else:
            next_step = 'An Verbindlichkeiten/Zahlungslauf übergeben'
            urgency_rank = 1 if (days is not None and days <= 7) else 3
        review_queue.append({
            'id': int(e.id),
            'supplier_name': (getattr(e, 'supplier_name', '') or '').strip() or '—',
            'invoice_number': (getattr(e, 'invoice_number', '') or '').strip() or f'BELEG-{int(e.id)}',
            'status_label': st.replace('_', ' '),
            'gross_amount_fmt': _fmt_eur_compact(float(getattr(e, 'gross_amount', 0.0) or 0.0)),
            'invoice_date_label': getattr(e, 'invoice_date', None).strftime('%d.%m.%Y') if getattr(e, 'invoice_date', None) else '—',
            'due_date_label': due.strftime('%d.%m.%Y') if due else '—',
            'next_step': next_step,
            'days_to_due': days,
            'urgency_rank': urgency_rank,
        })
    review_queue.sort(key=lambda x: (int(x.get('urgency_rank', 99)), x.get('days_to_due') if x.get('days_to_due') is not None else 9999, x.get('supplier_name') or ''))

    payables_due = []
    overdue_amount = 0.0
    bank_ready_count = 0
    for oi in payables:
        due = getattr(oi, 'due_date', None)
        days = (due - today).days if due else None
        supplier = None
        sid = int(getattr(oi, 'supplier_id', 0) or 0) if hasattr(oi, 'supplier_id') else 0
        if sid > 0:
            supplier = supplier_by_id.get(sid)
        if supplier is None:
            supplier = supplier_by_name.get((getattr(oi, 'partner_name', '') or '').strip().lower())
        has_bank = bool((getattr(supplier, 'iban', '') or '').strip())
        if has_bank:
            bank_ready_count += 1
        is_overdue = bool(days is not None and days < 0)
        open_amt = float(getattr(oi, 'amount_open', 0.0) or 0.0)
        if is_overdue:
            overdue_amount += open_amt
        payables_due.append({
            'id': int(getattr(oi, 'id', 0) or 0),
            'partner_name': (getattr(oi, 'partner_name', '') or '').strip() or '—',
            'doc_no': (getattr(oi, 'doc_no', '') or '').strip() or f'OPOS-{int(getattr(oi, "id", 0) or 0)}',
            'due_date_label': due.strftime('%d.%m.%Y') if due else '—',
            'days_to_due': days,
            'is_overdue': is_overdue,
            'open_amount_fmt': _fmt_eur_compact(open_amt),
            'open_amount': round(open_amt, 2),
            'has_bank': has_bank,
            'next_step': 'Im Zahlungslauf bündeln' if has_bank else 'Bankdaten beim Lieferanten ergänzen',
        })
    payables_due.sort(key=lambda x: (0 if x.get('is_overdue') else 1, x.get('days_to_due') if x.get('days_to_due') is not None else 9999, -(float(x.get('open_amount') or 0.0))))

    runs = SupplierPaymentRun.query.filter(*_workspace_scope_filter(SupplierPaymentRun, active_company_id)).order_by(SupplierPaymentRun.created_at.desc(), SupplierPaymentRun.id.desc()).limit(12).all()
    run_ids = [int(getattr(r, 'id', 0) or 0) for r in runs]
    run_item_rows = SupplierPaymentRunItem.query.filter(SupplierPaymentRunItem.run_id.in_(run_ids)).all() if run_ids else []
    run_item_counts = {}
    unmatched_executed = 0
    unmatched_executed_amount = 0.0
    for it in run_item_rows:
        rid = int(getattr(it, 'run_id', 0) or 0)
        run_item_counts[rid] = int(run_item_counts.get(rid, 0) or 0) + 1
        st = (getattr(it, 'status', 'planned') or 'planned').strip().lower()
        if st == 'executed' and not getattr(it, 'bank_movement_id', None):
            unmatched_executed += 1
            unmatched_executed_amount += float(getattr(it, 'amount', 0.0) or 0.0)
    run_rows = []
    for r in runs:
        run_rows.append({
            'id': int(r.id),
            'run_no': (getattr(r, 'run_no', '') or '').strip() or f'RUN-{int(r.id)}',
            'title': (getattr(r, 'title', '') or '').strip() or 'Zahlungslauf',
            'status': (getattr(r, 'status', 'planned') or 'planned').strip().lower(),
            'payment_date_label': getattr(r, 'payment_date', None).strftime('%d.%m.%Y') if getattr(r, 'payment_date', None) else '—',
            'total_amount_fmt': _fmt_eur_compact(float(getattr(r, 'total_amount', 0.0) or 0.0)),
            'item_count': int(run_item_counts.get(int(r.id), 0) or 0),
        })

    bank_gaps = []
    seen_suppliers = set()
    for row in payables_due:
        name_key = (row.get('partner_name') or '').strip().lower()
        if not name_key or row.get('has_bank'):
            continue
        if name_key in seen_suppliers:
            continue
        seen_suppliers.add(name_key)
        sup = supplier_by_name.get(name_key)
        if sup:
            target_href = url_for('main.workspace_live_supplier_detail', supplier_id=int(getattr(sup, 'id', 0) or 0))
        else:
            target_href = url_for('main.workspace_live_suppliers')
        bank_gaps.append({
            'supplier_name': row.get('partner_name') or '—',
            'open_amount_fmt': row.get('open_amount_fmt') or _fmt_eur_compact(0.0),
            'due_date_label': row.get('due_date_label') or '—',
            'target_href': target_href,
        })

    recent_events = []
    event_rows = ExpenseWorkflowEvent.query.join(Expense, ExpenseWorkflowEvent.expense_id == Expense.id).filter(*_workspace_scope_filter(Expense, active_company_id)).order_by(ExpenseWorkflowEvent.created_at.desc(), ExpenseWorkflowEvent.id.desc()).limit(18).all()
    for e in event_rows:
        recent_events.append({
            'created_at': getattr(e, 'created_at', None),
            'label': 'Eingangsrechnung',
            'title': (getattr(e, 'action', '') or 'update').replace('_', ' ').title(),
            'note': (getattr(e, 'note', '') or '').strip() or f'Beleg #{int(getattr(e, "expense_id", 0) or 0)}',
            'actor': (getattr(e, 'actor', '') or '').strip() or 'System',
        })
    for r in runs:
        recent_events.append({
            'created_at': getattr(r, 'updated_at', None) or getattr(r, 'created_at', None),
            'label': 'Zahlungslauf',
            'title': (getattr(r, 'title', '') or getattr(r, 'run_no', '') or 'Zahlungslauf').strip() or 'Zahlungslauf',
            'note': f'Status: {(getattr(r, "status", "planned") or "planned").strip()} · Summe { _fmt_eur_compact(float(getattr(r, "total_amount", 0.0) or 0.0)) }',
            'actor': 'System',
        })
    recent_events.sort(key=lambda x: x.get('created_at') or datetime.min, reverse=True)

    return {
        'kpis': {
            'review_count': int(sum(1 for x in review_queue if x.get('status_label') in {'draft', 'in review', 'approved'})),
            'payables_open_count': int(len(payables_due)),
            'payables_open_amount': round(sum(float(x.get('open_amount') or 0.0) for x in payables_due), 2),
            'overdue_amount': round(overdue_amount, 2),
            'bank_ready_count': int(bank_ready_count),
            'bank_missing_count': int(max(0, len(payables_due) - bank_ready_count)),
            'queued_run_count': int(sum(1 for r in run_rows if r.get('status') == 'planned')),
            'unmatched_executed': int(unmatched_executed),
            'unmatched_executed_amount': round(unmatched_executed_amount, 2),
        },
        'status_counts': status_counts,
        'review_queue': review_queue[:14],
        'payables_due': payables_due[:14],
        'run_rows': run_rows[:10],
        'bank_gaps': bank_gaps[:10],
        'recent_events': recent_events[:18],
    }

def _parse_date_input(val: Optional[str]):
    s = (val or '').strip()
    if not s:
        return None
    for fmt in ('%Y-%m-%d', '%d.%m.%Y'):
        try:
            return datetime.strptime(s, fmt).date()
        except Exception:
            pass
    return None


def _serialize_task_row(t: WorkspaceTask):
    today = datetime.utcnow().date()
    due = getattr(t, 'due_date', None)
    days = None
    if due:
        try:
            days = (due - today).days
        except Exception:
            days = None
    due_bucket = 'ohne Datum'
    if due:
        if days is None:
            due_bucket = due.strftime('%d.%m.%Y')
        elif days < 0:
            due_bucket = f"{abs(days)}d überfällig"
        elif days == 0:
            due_bucket = 'heute'
        else:
            due_bucket = f"in {days}d"
    return {
        'id': int(t.id),
        'title': (t.title or '').strip() or f"Aufgabe #{int(t.id)}",
        'category': (t.task_type or 'todo'),
        'source': (t.source_module or 'workspace'),
        'entity': (t.entity_label or '').strip() or ('Open Item #' + str(t.open_item_id) if getattr(t, 'open_item_id', None) else '—'),
        'due_bucket': due_bucket,
        'priority': (t.priority or 'normal'),
        'status': (t.status or 'open'),
        'channel': (t.channel or 'In-App'),
        'next_step': (t.notes or '').strip()[:120] or ('Status weiterführen' if (t.status or 'open') not in ('done','archived') else 'Archiv / Verlauf'),
        'owner_role': (t.owner_role or '').strip() or '—',
        'created_at': t.created_at,
        'updated_at': getattr(t, 'updated_at', None),
        'due_date': due,
        'due_label': due.strftime('%d.%m.%Y') if due else '—',
        'open_item_id': getattr(t, 'open_item_id', None),
    }


def _build_workspace_runtime_data(page_code: str, active_company_id: Optional[int]):
    code = (page_code or '').strip('/')
    today = datetime.utcnow().date()
    data = {'code': code}

    if code == 'dashboard/open-items':
        q = (request.args.get('q') or '').strip()
        type_f = (request.args.get('type') or 'all').strip().lower()
        status_f = (request.args.get('status') or 'open').strip().lower()
        due_f = (request.args.get('due') or 'all').strip().lower()
        priority_f = (request.args.get('priority') or 'all').strip().lower()
        owner_f = (request.args.get('owner') or 'all').strip().lower()
        sort_f = (request.args.get('sort') or 'due_asc').strip().lower()
        view_f = (request.args.get('view') or 'list').strip().lower()

        query = OpenItem.query.filter(*_workspace_scope_filter(OpenItem, active_company_id))
        if status_f != 'all':
            query = query.filter(OpenItem.status == status_f)
        if type_f in {'receivable','payable'}:
            query = query.filter(OpenItem.item_type == type_f)
        if q:
            like = f"%{q}%"
            query = query.filter((OpenItem.partner_name.ilike(like)) | (OpenItem.doc_no.ilike(like)))

        if sort_f == 'amount_desc':
            query = query.order_by(OpenItem.amount_open.desc(), OpenItem.due_date.asc().nulls_last(), OpenItem.created_at.desc())
        elif sort_f == 'amount_asc':
            query = query.order_by(OpenItem.amount_open.asc(), OpenItem.due_date.asc().nulls_last(), OpenItem.created_at.desc())
        elif sort_f == 'created_desc':
            query = query.order_by(OpenItem.created_at.desc(), OpenItem.due_date.asc().nulls_last())
        elif sort_f == 'partner_asc':
            query = query.order_by(OpenItem.partner_name.asc(), OpenItem.due_date.asc().nulls_last(), OpenItem.created_at.desc())
        elif sort_f == 'due_desc':
            query = query.order_by(OpenItem.due_date.desc().nulls_last(), OpenItem.created_at.desc())
        else:
            sort_f = 'due_asc'
            query = query.order_by(OpenItem.due_date.asc().nulls_last(), OpenItem.created_at.desc())

        rows = query.limit(240).all()

        active_task_links = set()
        try:
            active_task_links = {
                int(x[0]) for x in db.session.query(WorkspaceTask.open_item_id)
                .filter(*_workspace_scope_filter(WorkspaceTask, active_company_id))
                .filter(WorkspaceTask.open_item_id.isnot(None), WorkspaceTask.status.in_(['open','planned','in_progress','waiting']))
                .all() if x[0] is not None
            }
        except Exception:
            active_task_links = set()

        def _priority_for(days, typ, reminder_stage):
            if days is None:
                return 'datencheck'
            if days < 0:
                if typ == 'receivable':
                    return 'kritisch' if int(reminder_stage or 0) >= 1 else 'hoch'
                return 'hoch'
            if days == 0:
                return 'hoch'
            if days <= 7:
                return 'mittel'
            if days <= 30:
                return 'normal'
            return 'niedrig'

        def _next_step_for(typ, days, stage, status, owner_role):
            if (status or '').strip().lower() != 'open':
                return 'Kein nächster Schritt'
            if days is None:
                return 'Fälligkeit ergänzen / prüfen'
            if typ == 'payable':
                if days < 0:
                    return 'Zahlung/Freigabe sofort prüfen'
                if days <= 7:
                    return 'Freigabe & Liquidität planen'
                return 'Zahlung einplanen'
            # receivable
            if days < 0:
                return 'Mahnstufe prüfen' if int(stage or 0) > 0 else 'Zahlungserinnerung senden'
            if days <= 7:
                return 'Erinnerung vorbereiten / Monitoring'
            return 'Status beobachten'

        filtered = []
        stats = {
            'count': 0,
            'count_all_query': len(rows),
            'receivable_count': 0,
            'payable_count': 0,
            'receivable_open': 0.0,
            'payable_open': 0.0,
            'overdue_count': 0,
            'due_today_count': 0,
            'due_7d_count': 0,
            'due_30d_count': 0,
            'no_due_count': 0,
            'paid_count': 0,
            'cancelled_count': 0,
            'reminder_stage_gt0': 0,
            'reminder_stage_ge2': 0,
            'task_linked_count': 0,
            'net_exposure': 0.0,
        }
        aging_order = ['overdue','today','next7','next30','later','no_due']
        aging = {
            'overdue': {'key': 'overdue', 'label': 'Überfällig', 'count': 0, 'amount': 0.0},
            'today': {'key': 'today', 'label': 'Heute fällig', 'count': 0, 'amount': 0.0},
            'next7': {'key': 'next7', 'label': 'Nächste 7 Tage', 'count': 0, 'amount': 0.0},
            'next30': {'key': 'next30', 'label': '8–30 Tage', 'count': 0, 'amount': 0.0},
            'later': {'key': 'later', 'label': '>30 Tage', 'count': 0, 'amount': 0.0},
            'no_due': {'key': 'no_due', 'label': 'Ohne Fälligkeit', 'count': 0, 'amount': 0.0},
        }
        lanes = {
            'kritisch': {'label': 'Kritisch', 'count': 0},
            'heute_7': {'label': 'Heute / 7 Tage', 'count': 0},
            'geplant': {'label': 'Geplant', 'count': 0},
            'datencheck': {'label': 'Datencheck', 'count': 0},
        }
        partner_mix = {}

        for r in rows:
            due = r.due_date
            days = None if not due else (due - today).days
            typ = ((r.item_type or 'receivable').strip().lower())
            stage = int(getattr(r, 'reminder_stage', 0) or 0)
            owner_role = (getattr(r, 'assignee_role', '') or '').strip()
            prio = _priority_for(days, typ, stage)

            # python-only filters (depend on computed fields)
            if due_f == 'overdue' and not (days is not None and days < 0):
                continue
            if due_f == 'today' and not (days == 0):
                continue
            if due_f == 'next7' and not (days is not None and 0 <= days <= 7):
                continue
            if due_f == 'next30' and not (days is not None and 0 <= days <= 30):
                continue
            if due_f == 'no_due' and due is not None:
                continue
            if priority_f != 'all' and prio != priority_f:
                continue
            if owner_f == 'assigned' and not owner_role:
                continue
            if owner_f == 'unassigned' and owner_role:
                continue

            amt = float(r.amount_open or 0.0)
            partner = (r.partner_name or '').strip() or '—'
            doc_no = (r.doc_no or '').strip() or f"OP-{int(r.id):05d}"
            st = (r.status or 'open').strip().lower()

            stats['count'] += 1
            if st == 'paid':
                stats['paid_count'] += 1
            elif st == 'cancelled':
                stats['cancelled_count'] += 1
            if typ == 'payable':
                stats['payable_count'] += 1
                stats['payable_open'] += amt
                stats['net_exposure'] -= amt
            else:
                stats['receivable_count'] += 1
                stats['receivable_open'] += amt
                stats['net_exposure'] += amt
            if due is None:
                stats['no_due_count'] += 1
                bucket_key = 'no_due'
            elif days < 0:
                stats['overdue_count'] += 1
                bucket_key = 'overdue'
            elif days == 0:
                stats['due_today_count'] += 1
                stats['due_7d_count'] += 1
                bucket_key = 'today'
            elif days <= 7:
                stats['due_7d_count'] += 1
                bucket_key = 'next7'
            elif days <= 30:
                stats['due_30d_count'] += 1
                bucket_key = 'next30'
            else:
                bucket_key = 'later'
            aging[bucket_key]['count'] += 1
            aging[bucket_key]['amount'] += amt

            if prio == 'kritisch':
                lanes['kritisch']['count'] += 1
            elif prio in {'hoch', 'mittel'}:
                lanes['heute_7']['count'] += 1
            elif prio == 'datencheck':
                lanes['datencheck']['count'] += 1
            else:
                lanes['geplant']['count'] += 1

            if stage > 0:
                stats['reminder_stage_gt0'] += 1
            if stage >= 2:
                stats['reminder_stage_ge2'] += 1
            has_task = int(r.id) in active_task_links
            if has_task:
                stats['task_linked_count'] += 1

            partner_mix.setdefault(partner, 0.0)
            partner_mix[partner] += amt

            if prio == 'kritisch':
                prio_label, prio_badge = 'Kritisch', 'danger'
            elif prio == 'hoch':
                prio_label, prio_badge = 'Hoch', 'warning'
            elif prio == 'mittel':
                prio_label, prio_badge = 'Mittel', 'info'
            elif prio == 'datencheck':
                prio_label, prio_badge = 'Datencheck', 'secondary'
            elif prio == 'niedrig':
                prio_label, prio_badge = 'Niedrig', 'light'
            else:
                prio_label, prio_badge = 'Normal', 'secondary'

            due_bucket_label = 'Ohne Fälligkeit'
            if days is not None:
                if days < 0:
                    due_bucket_label = 'Überfällig'
                elif days == 0:
                    due_bucket_label = 'Heute'
                elif days <= 7:
                    due_bucket_label = '≤7 Tage'
                elif days <= 30:
                    due_bucket_label = '8–30 Tage'
                else:
                    due_bucket_label = '>30 Tage'

            filtered.append({
                'id': int(r.id),
                'type': typ,
                'type_label': 'Forderung' if typ != 'payable' else 'Verbindlichkeit',
                'partner': partner,
                'doc_no': doc_no,
                'status': st,
                'status_label': ((st or 'open').replace('_',' ')).title(),
                'amount_open': amt,
                'amount_fmt': _fmt_eur_compact(amt),
                'amount_total_fmt': _fmt_eur_compact(float(r.amount_total or 0.0)),
                'currency': (r.currency or 'EUR').strip() or 'EUR',
                'due_date': due,
                'due_label': due.strftime('%d.%m.%Y') if due else '—',
                'doc_date': r.doc_date,
                'doc_date_label': r.doc_date.strftime('%d.%m.%Y') if r.doc_date else '—',
                'days_to_due': days,
                'due_bucket_label': due_bucket_label,
                'reminder_stage': stage,
                'last_reminder_at': getattr(r, 'last_reminder_at', None),
                'assignee_role': owner_role,
                'priority': prio,
                'priority_label': prio_label,
                'priority_badge': prio_badge,
                'next_step': _next_step_for(typ, days, stage, st, owner_role),
                'has_task': has_task,
            })

        filtered = filtered[:120]
        aging_rows = []
        for k in aging_order:
            b = aging[k]
            aging_rows.append({
                'key': b['key'],
                'label': b['label'],
                'count': int(b['count']),
                'amount': float(b['amount']),
                'amount_fmt': _fmt_eur_compact(float(b['amount'])),
            })

        lanes_rows = [
            {'key': 'kritisch', 'label': lanes['kritisch']['label'], 'count': int(lanes['kritisch']['count']), 'tone': 'danger'},
            {'key': 'heute_7', 'label': lanes['heute_7']['label'], 'count': int(lanes['heute_7']['count']), 'tone': 'warning'},
            {'key': 'geplant', 'label': lanes['geplant']['label'], 'count': int(lanes['geplant']['count']), 'tone': 'info'},
            {'key': 'datencheck', 'label': lanes['datencheck']['label'], 'count': int(lanes['datencheck']['count']), 'tone': 'secondary'},
        ]

        top_partners = [
            {'label': name, 'amount': amt, 'amount_fmt': _fmt_eur_compact(amt)}
            for name, amt in sorted(partner_mix.items(), key=lambda kv: (-kv[1], kv[0]))[:6]
        ]

        kpi_cards = [
            {'label': 'Gefilterte OPOS', 'value': str(stats['count']), 'note': f"Aus {stats['count_all_query']} Datensätzen (Query)", 'tone': 'secondary'},
            {'label': 'Forderungen offen', 'value': _fmt_eur_compact(stats['receivable_open']), 'note': f"{stats['receivable_count']} Positionen", 'tone': 'info'},
            {'label': 'Verbindlichkeiten offen', 'value': _fmt_eur_compact(stats['payable_open']), 'note': f"{stats['payable_count']} Positionen", 'tone': 'secondary'},
            {'label': 'Netto-Exposure', 'value': _fmt_eur_compact(stats['net_exposure']), 'note': 'Forderungen − Verbindlichkeiten', 'tone': 'dark'},
            {'label': 'Überfällig', 'value': str(stats['overdue_count']), 'note': f"Heute: {stats['due_today_count']} · ≤7 Tage: {stats['due_7d_count']}", 'tone': 'warning' if stats['overdue_count'] else 'secondary'},
            {'label': 'Workflow aktiv', 'value': str(stats['task_linked_count']), 'note': f"Mahnstufe >0: {stats['reminder_stage_gt0']} · ≥2: {stats['reminder_stage_ge2']}", 'tone': 'success' if stats['task_linked_count'] else 'secondary'},
        ]

        section_nav = [
            {'anchor': 'opos-overview', 'label': 'Übersicht'},
            {'anchor': 'opos-filters', 'label': 'Filter'},
            {'anchor': 'opos-list', 'label': 'Liste'},
            {'anchor': 'opos-aging', 'label': 'Aging'},
            {'anchor': 'opos-workflow', 'label': 'Workflow'},
            {'anchor': 'opos-next', 'label': 'Nächste Schritte'},
        ]

        quick_links = [
            {'label': 'Aufgaben / Erinnerungen', 'href': url_for('main.workspace_page', page_code='dashboard/tasks-reminders'), 'code': 'dashboard/tasks-reminders'},
            {'label': 'Letzte Aktivitäten', 'href': url_for('main.workspace_page', page_code='dashboard/recent-activity'), 'code': 'dashboard/recent-activity'},
            {'label': 'Mahnwesen (Plan)', 'href': url_for('main.workspace_page', page_code='sales/dunning'), 'code': 'sales/dunning'},
            {'label': 'Verbindlichkeiten (Plan)', 'href': url_for('main.workspace_page', page_code='purchases/payables'), 'code': 'purchases/payables'},
            {'label': 'Matching / Bank', 'href': url_for('main.workspace_page', page_code='finance/matching'), 'code': 'finance/matching'},
        ]

        data.update({
            'filters': {
                'q': q, 'type': type_f, 'status': status_f, 'due': due_f,
                'priority': priority_f, 'owner': owner_f, 'sort': sort_f, 'view': view_f,
            },
            'stats': stats,
            'rows': filtered,
            'kpi_cards': kpi_cards,
            'aging_rows': aging_rows,
            'lanes_rows': lanes_rows,
            'top_partners': top_partners,
            'section_nav': section_nav,
            'quick_links': quick_links,
            'branch_presets': ['Dienstleistung', 'Handel / E‑Com', 'Handwerk', 'Agentur', 'Bau/Projekt', 'Praxis/Studio', 'Vermietung', 'Beratung'],
            'compatibility_notes': [
                'Partner = Kunde oder Lieferant (branchenneutral)',
                'Freie Belegnummern / externe Referenzen möglich',
                'Teilzahlungen & Mehrwährung später ausbaubar ohne Strukturbruch',
                'OPOS eignet sich für Dienstleistung, Handel, Projektgeschäft und hybride Modelle',
            ],
            'summary_badges': [
                f"Forderungen: {_fmt_eur_compact(stats['receivable_open'])}",
                f"Verbindlichkeiten: {_fmt_eur_compact(stats['payable_open'])}",
                f"Überfällig: {stats['overdue_count']}",
                f"≤7 Tage: {stats['due_7d_count']}",
                f"Mahnstufe >0: {stats['reminder_stage_gt0']}",
                f"Tasks verknüpft: {stats['task_linked_count']}",
            ],
            'export_open_items_csv_href': url_for('main.workspace_export_open_items_csv', page_code='dashboard/open-items', q=q, type=type_f, status=status_f, due=due_f, priority=priority_f, owner=owner_f, sort=sort_f, view=view_f),
        })
        return data

    if code == 'dashboard/tasks-reminders':
        q = (request.args.get('q') or '').strip()
        status_f = (request.args.get('status') or 'active').strip().lower()
        type_f = (request.args.get('type') or 'all').strip().lower()
        prio_f = (request.args.get('priority') or 'all').strip().lower()

        query = WorkspaceTask.query.filter(*_workspace_scope_filter(WorkspaceTask, active_company_id))
        if status_f != 'all':
            if status_f == 'active':
                query = query.filter(WorkspaceTask.status.in_(['open','planned','in_progress','waiting']))
            else:
                query = query.filter(WorkspaceTask.status == status_f)
        if type_f != 'all':
            query = query.filter(WorkspaceTask.task_type == type_f)
        if prio_f != 'all':
            query = query.filter(WorkspaceTask.priority == prio_f)
        if q:
            like = f"%{q}%"
            query = query.filter((WorkspaceTask.title.ilike(like)) | (WorkspaceTask.entity_label.ilike(like)) | (WorkspaceTask.notes.ilike(like)))
        tasks = query.order_by(WorkspaceTask.due_date.asc().nulls_last(), WorkspaceTask.created_at.desc()).limit(150).all()
        rows = [_serialize_task_row(t) for t in tasks]

        counts = {
            'all': len(rows),
            'active': sum(1 for r in rows if r['status'] in ('open','planned','in_progress','waiting')),
            'done': sum(1 for r in rows if r['status'] == 'done'),
            'high': sum(1 for r in rows if r['priority'] in ('hoch','kritisch')),
            'overdue': sum(1 for r in rows if 'überfällig' in str(r['due_bucket'])),
            'today': sum(1 for r in rows if str(r['due_bucket']) == 'heute'),
            'without_due': sum(1 for r in rows if 'ohne' in str(r['due_bucket']).lower()),
            'dunning': sum(1 for r in rows if r['category'] == 'dunning'),
        }

        lanes = {
            'inbox': {'label': 'Inbox / Neu', 'count': 0, 'tone': 'secondary'},
            'heute': {'label': 'Heute / Überfällig', 'count': 0, 'tone': 'warning'},
            'woche': {'label': 'Diese Woche', 'count': 0, 'tone': 'info'},
            'warten': {'label': 'Warten / Rückfrage', 'count': 0, 'tone': 'dark'},
            'done': {'label': 'Erledigt / Archiv', 'count': 0, 'tone': 'success'},
        }
        type_mix = {}
        source_mix = {}
        owner_mix = {}

        for r in rows:
            st = (r.get('status') or '').lower()
            due = r.get('due_date')
            days = None
            try:
                if due:
                    days = (due - today).days
            except Exception:
                days = None

            if st in {'done', 'archived'}:
                lane_key = 'done'
            elif st == 'waiting':
                lane_key = 'warten'
            elif days is not None and days <= 0:
                lane_key = 'heute'
            elif days is not None and days <= 7:
                lane_key = 'woche'
            else:
                lane_key = 'inbox'
            lanes[lane_key]['count'] += 1

            typ = (r.get('category') or 'todo')
            src = (r.get('source') or 'workspace')
            owner = (r.get('owner_role') or '—')
            type_mix[typ] = type_mix.get(typ, 0) + 1
            source_mix[src] = source_mix.get(src, 0) + 1
            owner_mix[owner] = owner_mix.get(owner, 0) + 1

        lanes_rows = [
            {'key': 'inbox', 'label': lanes['inbox']['label'], 'count': lanes['inbox']['count'], 'tone': lanes['inbox']['tone']},
            {'key': 'heute', 'label': lanes['heute']['label'], 'count': lanes['heute']['count'], 'tone': lanes['heute']['tone']},
            {'key': 'woche', 'label': lanes['woche']['label'], 'count': lanes['woche']['count'], 'tone': lanes['woche']['tone']},
            {'key': 'warten', 'label': lanes['warten']['label'], 'count': lanes['warten']['count'], 'tone': lanes['warten']['tone']},
            {'key': 'done', 'label': lanes['done']['label'], 'count': lanes['done']['count'], 'tone': lanes['done']['tone']},
        ]

        def _top_mix(m: dict, n: int = 6):
            return [
                {'label': str(k), 'count': int(v)}
                for k, v in sorted(m.items(), key=lambda kv: (-kv[1], str(kv[0]).lower()))[:n]
            ]

        kpi_cards = [
            {'label': 'Queue gesamt', 'value': str(counts['all']), 'note': 'Aufgaben / Erinnerungen'},
            {'label': 'Aktiv', 'value': str(counts['active']), 'note': 'Open / Planned / In Progress / Waiting'},
            {'label': 'Heute + überfällig', 'value': str(counts['today'] + counts['overdue']), 'note': 'Daily Fokus für alle Branchen'},
            {'label': 'Hoch/Kritisch', 'value': str(counts['high']), 'note': 'Priorisierte Aufgaben'},
            {'label': 'Mahnungen', 'value': str(counts['dunning']), 'note': 'Task-Typ = Dunning'},
            {'label': 'Ohne Datum', 'value': str(counts['without_due']), 'note': 'Nachpflege / flexible Prozesse'},
        ]

        section_nav = [
            {'anchor': 'tasks-overview', 'label': 'Übersicht'},
            {'anchor': 'tasks-create', 'label': 'Neu'},
            {'anchor': 'tasks-filters', 'label': 'Filter'},
            {'anchor': 'tasks-queue', 'label': 'Queue'},
            {'anchor': 'tasks-lanes', 'label': 'Arbeitskörbe'},
            {'anchor': 'tasks-next', 'label': 'Nächste Schritte'},
        ]
        quick_links = [
            {'label': 'Offene Posten', 'href': url_for('main.workspace_page', page_code='dashboard/open-items'), 'code': 'dashboard/open-items'},
            {'label': 'Letzte Aktivitäten', 'href': url_for('main.workspace_page', page_code='dashboard/recent-activity'), 'code': 'dashboard/recent-activity'},
            {'label': 'Mahnwesen (Plan)', 'href': url_for('main.workspace_page', page_code='sales/dunning'), 'code': 'sales/dunning'},
            {'label': 'Projekte / Aufgaben', 'href': url_for('main.workspace_page', page_code='work/tasks'), 'code': 'work/tasks'},
            {'label': 'Automationen', 'href': url_for('main.workspace_page', page_code='automation/rules'), 'code': 'automation/rules'},
        ]

        data.update({
            'filters': {'q': q, 'status': status_f, 'type': type_f, 'priority': prio_f},
            'rows': rows[:100],
            'counts': counts,
            'kpi_cards': kpi_cards,
            'lanes_rows': lanes_rows,
            'type_mix_rows': _top_mix(type_mix),
            'source_mix_rows': _top_mix(source_mix),
            'owner_mix_rows': _top_mix(owner_mix),
            'section_nav': section_nav,
            'quick_links': quick_links,
            'summary_badges': [
                f"Queue: {counts['all']}",
                f"Aktiv: {counts['active']}",
                f"Hoch/Kritisch: {counts['high']}",
                f"Heute/Überfällig: {counts['today'] + counts['overdue']}",
                f"Mahnungen: {counts['dunning']}",
            ],
            'branch_presets': ['Freelancer', 'Agentur/Team', 'Handwerk', 'E‑Com', 'Praxis/Studio', 'Beratung', 'Bau/Projekt', 'Hybrid'],
            'compatibility_notes': [
                'Tasks referenzieren Kunden, Lieferanten, Projekte oder freie Entitäten (branchenneutral).',
                'Fälligkeit optional – geeignet für kreative, operative und terminbasierte Workflows.',
                'Quelle-Modul frei definierbar (z. B. OPOS, Vertrieb, Support, Einkauf, Compliance).',
                'Prioritäten + Rollen statt starre Branchenprozesse – dadurch flexibel für viele Nischen.',
            ],
            'status_action_links': [
                {'anchor': 'tasks-status', 'label': 'Status'},
                {'anchor': 'tasks-priority', 'label': 'Priorität'},
                {'anchor': 'tasks-task-actions', 'label': 'Task-Aktionen'},
            ],
        })
        return data

    if code == 'dashboard/recent-activity':
        q = (request.args.get('q') or '').strip()
        action_f = (request.args.get('action') or 'all').strip().lower()
        entity_f = (request.args.get('entity') or 'all').strip()
        actor_f = (request.args.get('actor') or '').strip()
        days_f = (request.args.get('days') or '30').strip()
        try:
            days_n = max(1, min(365, int(days_f)))
        except Exception:
            days_n = 30

        query = AuditEvent.query.filter(*_workspace_scope_filter(AuditEvent, active_company_id))
        query = query.filter(AuditEvent.created_at >= (datetime.utcnow() - timedelta(days=days_n)))
        if action_f != 'all':
            query = query.filter(AuditEvent.action == action_f)
        if entity_f != 'all':
            query = query.filter(AuditEvent.entity_type == entity_f)
        if actor_f:
            like = f"%{actor_f}%"
            query = query.filter(AuditEvent.actor.ilike(like))
        if q:
            like = f"%{q}%"
            query = query.filter((AuditEvent.entity_type.ilike(like)) | (AuditEvent.action.ilike(like)) | (AuditEvent.actor.ilike(like)))

        aud = query.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(300).all()
        rows = []
        action_mix = {}
        entity_mix = {}
        actor_mix = {}
        hash_count = 0
        no_hash_count = 0
        changed_total = 0
        for a in aud:
            before = a.before_json or {}
            after = a.after_json or {}
            changed = []
            if isinstance(before, dict) and isinstance(after, dict):
                keys = sorted(set(before.keys()) | set(after.keys()))
                changed = [k for k in keys if before.get(k) != after.get(k)]
            action_key = ((a.action or '').strip() or 'event').lower()
            entity_key = (a.entity_type or '').strip() or 'Objekt'
            actor_key = (a.actor or '').strip() or 'System'
            action_mix[action_key] = action_mix.get(action_key, 0) + 1
            entity_mix[entity_key] = entity_mix.get(entity_key, 0) + 1
            actor_mix[actor_key] = actor_mix.get(actor_key, 0) + 1
            changed_total += len(changed)
            is_hashed = bool((a.event_hash or '').strip())
            if is_hashed:
                hash_count += 1
            else:
                no_hash_count += 1

            action_label = (action_key.replace('_', ' ').title() if action_key else 'Event')
            action_tone = 'secondary'
            if action_key in {'delete', 'reverse', 'storno', 'cancel'}:
                action_tone = 'danger'
            elif action_key in {'update', 'edit', 'change'}:
                action_tone = 'warning'
            elif action_key in {'create', 'insert'}:
                action_tone = 'success'
            elif action_key in {'post', 'lock', 'approve'}:
                action_tone = 'info'

            day_key = a.created_at.strftime('%d.%m.%Y') if a.created_at else 'Unbekannt'
            rows.append({
                'id': int(a.id),
                'ts': a.created_at,
                'ts_label': a.created_at.strftime('%d.%m.%Y %H:%M') if a.created_at else '—',
                'day_label': day_key,
                'action': action_key,
                'action_label': action_label,
                'action_tone': action_tone,
                'entity_type': entity_key,
                'entity_id': a.entity_id,
                'title': f"{action_label} · {entity_key}",
                'actor': actor_key,
                'meta': actor_key,
                'changed_fields': changed[:8],
                'changed_fields_count': len(changed),
                'changed_fields_text': ', '.join(changed[:5]) if changed else ('Hash-Chain / Audit-Metadaten' if is_hashed else '—'),
                'hash_state': 'Hash' if is_hashed else 'Basis',
                'hash_state_long': 'Hash-Chain aktiv' if is_hashed else 'Ohne Event-Hash',
                'event_hash': (a.event_hash or ''),
                'has_hash': is_hashed,
            })

        entity_options = []
        try:
            entity_options = [x[0] for x in db.session.query(AuditEvent.entity_type).filter(*_workspace_scope_filter(AuditEvent, active_company_id)).filter(AuditEvent.entity_type.isnot(None), AuditEvent.entity_type != '').distinct().order_by(AuditEvent.entity_type.asc()).all()]
        except Exception:
            entity_options = []
        action_options = []
        try:
            action_options = [x[0] for x in db.session.query(AuditEvent.action).filter(*_workspace_scope_filter(AuditEvent, active_company_id)).filter(AuditEvent.action.isnot(None), AuditEvent.action != '').distinct().order_by(AuditEvent.action.asc()).all()]
        except Exception:
            action_options = []

        # Fallback Timeline (branchenneutral) wenn AuditEvent leer ist
        if not rows:
            fallback_rows = []
            try:
                for c in Customer.query.filter(*_workspace_scope_filter(Customer, active_company_id)).order_by(Customer.created_at.desc()).limit(6).all():
                    fallback_rows.append({
                        'id': int(getattr(c, 'id', 0) or 0),
                        'ts': c.created_at,
                        'ts_label': c.created_at.strftime('%d.%m.%Y %H:%M') if c.created_at else '—',
                        'day_label': c.created_at.strftime('%d.%m.%Y') if c.created_at else 'Unbekannt',
                        'action': 'create',
                        'action_label': 'Create',
                        'action_tone': 'success',
                        'entity_type': 'Kunde',
                        'entity_id': getattr(c, 'id', None),
                        'title': f"Create · Kunde",
                        'actor': (current_user.email or 'System'),
                        'meta': (current_user.email or 'System'),
                        'changed_fields': ['Stammdaten'],
                        'changed_fields_count': 1,
                        'changed_fields_text': 'Stammdaten',
                        'hash_state': 'Basis',
                        'hash_state_long': 'Fallback',
                        'event_hash': '',
                        'has_hash': False,
                    })
                for e in Expense.query.filter(*_workspace_scope_filter(Expense, active_company_id)).order_by(Expense.created_at.desc()).limit(8).all():
                    fallback_rows.append({
                        'id': int(getattr(e, 'id', 0) or 0),
                        'ts': e.created_at,
                        'ts_label': e.created_at.strftime('%d.%m.%Y %H:%M') if e.created_at else '—',
                        'day_label': e.created_at.strftime('%d.%m.%Y') if e.created_at else 'Unbekannt',
                        'action': 'create',
                        'action_label': 'Create',
                        'action_tone': 'success',
                        'entity_type': 'Ausgabe',
                        'entity_id': getattr(e, 'id', None),
                        'title': f"Create · Ausgabe",
                        'actor': (current_user.email or 'System'),
                        'meta': (getattr(e, 'vendor', '') or getattr(e, 'category', '') or current_user.email or 'System'),
                        'changed_fields': ['Betrag', 'Kategorie'],
                        'changed_fields_count': 2,
                        'changed_fields_text': 'Betrag, Kategorie',
                        'hash_state': 'Basis',
                        'hash_state_long': 'Fallback',
                        'event_hash': '',
                        'has_hash': False,
                    })
                for t in Transaction.query.filter(*_workspace_scope_filter(Transaction, active_company_id)).order_by(Transaction.created_at.desc()).limit(10).all():
                    fallback_rows.append({
                        'id': int(getattr(t, 'id', 0) or 0),
                        'ts': t.created_at,
                        'ts_label': t.created_at.strftime('%d.%m.%Y %H:%M') if t.created_at else '—',
                        'day_label': t.created_at.strftime('%d.%m.%Y') if t.created_at else 'Unbekannt',
                        'action': 'create',
                        'action_label': 'Create',
                        'action_tone': 'success',
                        'entity_type': 'Transaktion',
                        'entity_id': getattr(t, 'id', None),
                        'title': f"Create · Transaktion",
                        'actor': (current_user.email or 'System'),
                        'meta': (getattr(t, 'description', '') or 'Finanzen'),
                        'changed_fields': ['Betrag', 'Text'],
                        'changed_fields_count': 2,
                        'changed_fields_text': 'Betrag, Text',
                        'hash_state': 'Basis',
                        'hash_state_long': 'Fallback',
                        'event_hash': '',
                        'has_hash': False,
                    })
            except Exception:
                fallback_rows = []

            fallback_rows = sorted(fallback_rows, key=lambda x: x.get('ts') or datetime.utcnow(), reverse=True)[:150]
            rows = fallback_rows
            action_mix = {}
            entity_mix = {}
            actor_mix = {}
            hash_count = 0
            no_hash_count = 0
            changed_total = 0
            for r in rows:
                action_mix[r.get('action') or 'event'] = action_mix.get(r.get('action') or 'event', 0) + 1
                entity_mix[r.get('entity_type') or 'Objekt'] = entity_mix.get(r.get('entity_type') or 'Objekt', 0) + 1
                actor_mix[r.get('actor') or 'System'] = actor_mix.get(r.get('actor') or 'System', 0) + 1
                changed_total += int(r.get('changed_fields_count') or 0)
                if r.get('has_hash'):
                    hash_count += 1
                else:
                    no_hash_count += 1

        def _mix_rows(m: dict[str, int], limit: int = 8):
            rows_mix = [{'label': str(k), 'count': int(v)} for k, v in m.items()]
            rows_mix.sort(key=lambda x: (-x['count'], x['label'].lower()))
            return rows_mix[:limit]

        rows_sorted = sorted(rows, key=lambda x: x.get('ts') or datetime.utcnow(), reverse=True)[:150]
        timeline_days = []
        grouped = {}
        for r in rows_sorted:
            grouped.setdefault(r.get('day_label') or 'Unbekannt', []).append(r)
        for day, items in list(grouped.items())[:7]:
            timeline_days.append({'day': day, 'count': len(items), 'items': items[:8]})

        total_rows = len(rows_sorted)
        distinct_entities = len({(r.get('entity_type') or '').strip() for r in rows_sorted if (r.get('entity_type') or '').strip()})
        distinct_actions = len({(r.get('action') or '').strip() for r in rows_sorted if (r.get('action') or '').strip()})
        distinct_actors = len({(r.get('actor') or '').strip() for r in rows_sorted if (r.get('actor') or '').strip()})
        avg_changed = (changed_total / total_rows) if total_rows else 0.0
        hash_pct = int(round((hash_count / total_rows) * 100)) if total_rows else 0

        section_nav = [
            {'anchor': 'activity-overview', 'label': 'Übersicht'},
            {'anchor': 'activity-filters', 'label': 'Filter'},
            {'anchor': 'activity-timeline', 'label': 'Timeline'},
            {'anchor': 'activity-actions', 'label': 'Aktionen'},
            {'anchor': 'activity-entities', 'label': 'Entitäten'},
            {'anchor': 'activity-actors', 'label': 'Actor'},
            {'anchor': 'activity-audit', 'label': 'Audit/Hash'},
            {'anchor': 'activity-next', 'label': 'Weiter'},
        ]
        quick_links = [
            {'label': 'Aufgaben / Erinnerungen', 'href': url_for('main.workspace_page', page_code='dashboard/tasks-reminders'), 'code': 'dashboard/tasks-reminders'},
            {'label': 'Offene Posten', 'href': url_for('main.workspace_page', page_code='dashboard/open-items'), 'code': 'dashboard/open-items'},
            {'label': 'Dashboard Übersicht', 'href': url_for('main.dashboard'), 'code': 'dashboard/overview'},
            {'label': 'Finanzen / Audit Log', 'href': url_for('main.workspace_page', page_code='finance/audit-log'), 'code': 'finance/audit-log'},
        ]

        data.update({
            'filters': {'q': q, 'action': action_f, 'entity': entity_f, 'actor': actor_f, 'days': str(days_n)},
            'rows': rows_sorted,
            'timeline_days': timeline_days,
            'action_options': action_options,
            'entity_options': entity_options,
            'action_mix_rows': _mix_rows(action_mix),
            'entity_mix_rows': _mix_rows(entity_mix),
            'actor_mix_rows': _mix_rows(actor_mix),
            'counts': {
                'total': total_rows,
                'hashed': hash_count,
                'no_hash': no_hash_count,
                'distinct_actions': distinct_actions,
                'distinct_entities': distinct_entities,
                'distinct_actors': distinct_actors,
            },
            'kpi_cards': [
                {'label': 'Events (Filter)', 'value': str(total_rows), 'note': f'Letzte {days_n} Tage', 'icon': 'bi-clock-history'},
                {'label': 'Hash-Chain', 'value': f'{hash_pct} %', 'note': f'{hash_count} / {total_rows or 0} mit Event-Hash', 'icon': 'bi-shield-check'},
                {'label': 'Aktionen', 'value': str(distinct_actions), 'note': 'unterschiedliche Action-Typen', 'icon': 'bi-lightning-charge'},
                {'label': 'Entitäten', 'value': str(distinct_entities), 'note': 'Modul-/Objektmix', 'icon': 'bi-diagram-3'},
                {'label': 'Actor', 'value': str(distinct_actors), 'note': 'Benutzer/Systemquellen', 'icon': 'bi-people'},
                {'label': 'Δ-Felder Ø', 'value': f"{avg_changed:.1f}".replace('.', ','), 'note': 'geänderte Felder pro Event', 'icon': 'bi-list-check'},
            ],
            'section_nav': section_nav,
            'quick_links': quick_links,
            'summary_badges': [
                f'Events: {total_rows}',
                f'Hash: {hash_count}',
                f'Aktionen: {distinct_actions}',
                f'Entitäten: {distinct_entities}',
                f'Actor: {distinct_actors}',
            ],
            'audit_features': [
                'Timeline + Audit-Log in einer Ansicht',
                'Filter nach Zeitraum / Aktion / Entität / Actor',
                'Hash-Status sichtbar je Event',
                'CSV-Export der gefilterten Ansicht',
                'Branchenneutral (CRM, Finanzen, Aufgaben, Stammdaten, etc.)',
            ],
            'retention_notes': [
                'Schnellansicht für operative Prüfung (z. B. 7 / 30 / 90 Tage)',
                'Export pro Zeitraum für Steuerberater/Compliance',
                'Später erweiterbar um JSON/PDF-Protokoll & Saved Filters',
            ],
            'compatibility_notes': [
                'Audit-Ansicht funktioniert für Einzelunternehmer, Teams und Multi-Mandant.',
                'Filter arbeiten auf generischen Feldern (Aktion/Entität/Actor) statt branchenspezifischen Prozessnamen.',
                'Fallback-Timeline zeigt trotzdem Aktivität, auch wenn AuditEvent noch leer ist.',
                'Geeignet für operative Transparenz + GoBD-orientierte Nachvollziehbarkeit.',
            ],
            'branch_presets': ['Finanzfokus', 'Team-Transparenz', 'Compliance', 'Projekt-Historie', 'Support/Operations', 'Freelancer'],
            'activity_action_links': [
                {'anchor': 'activity-filters', 'label': 'Filter'},
                {'anchor': 'activity-actions', 'label': 'Aktionen'},
                {'anchor': 'activity-entities', 'label': 'Entitäten'},
                {'anchor': 'activity-actors', 'label': 'Actor'},
                {'anchor': 'activity-audit', 'label': 'Audit/Hash'},
            ],
        })
        return data


    if code == 'sales/quotes':
        q = (request.args.get('q') or '').strip()
        status_f = (request.args.get('status') or 'all').strip().lower()
        validity_f = (request.args.get('validity') or 'all').strip().lower()
        owner_f = (request.args.get('owner') or 'all').strip().lower()
        sort_f = (request.args.get('sort') or 'created_desc').strip().lower()
        view_f = (request.args.get('view') or 'list').strip().lower()

        today = datetime.utcnow().date()
        rows_raw = []
        try:
            qy = Quote.query.filter(*_workspace_scope_filter(Quote, active_company_id))
            if status_f != 'all':
                qy = qy.filter(Quote.status == status_f)
            if owner_f == 'assigned':
                qy = qy.filter(Quote.customer_id.isnot(None))
            elif owner_f == 'unassigned':
                qy = qy.filter(Quote.customer_id.is_(None))
            if q:
                like = f"%{q}%"
                qy = qy.filter(
                    (Quote.quote_no.ilike(like))
                    | (Quote.customer_name.ilike(like))
                    | (Quote.customer_email.ilike(like))
                )

            if sort_f == 'valid_asc':
                qy = qy.order_by(Quote.valid_until.asc().nulls_last(), Quote.created_at.desc())
            elif sort_f == 'valid_desc':
                qy = qy.order_by(Quote.valid_until.desc().nulls_last(), Quote.created_at.desc())
            elif sort_f == 'gross_desc':
                qy = qy.order_by(Quote.gross_total.desc(), Quote.created_at.desc())
            elif sort_f == 'gross_asc':
                qy = qy.order_by(Quote.gross_total.asc(), Quote.created_at.desc())
            elif sort_f == 'quote_date_desc':
                qy = qy.order_by(Quote.quote_date.desc().nulls_last(), Quote.created_at.desc())
            elif sort_f == 'status':
                qy = qy.order_by(Quote.status.asc(), Quote.created_at.desc())
            else:
                qy = qy.order_by(Quote.created_at.desc(), Quote.id.desc())
            rows_raw = qy.limit(250).all()
        except Exception:
            rows_raw = []

        status_counts = {k: 0 for k in ['draft', 'sent', 'accepted', 'declined', 'converted']}
        validity_counts = {k: {'label': v, 'count': 0, 'amount': 0.0} for k, v in {
            'expired': 'Abgelaufen', 'today': 'Heute', 'next7': '1–7 Tage', 'next30': '8–30 Tage', 'later': '>30 Tage', 'no_date': 'Ohne Datum'
        }.items()}
        customer_mix = {}
        tax_mode_mix = {}
        total_gross = 0.0
        total_open_conversion = 0
        converted_count = 0
        expiring_7d_count = 0
        rows = []

        def _status_meta(s: str):
            m = {
                'draft': ('Entwurf', 'secondary'),
                'sent': ('Gesendet', 'info'),
                'accepted': ('Angenommen', 'success'),
                'declined': ('Abgelehnt', 'danger'),
                'converted': ('Konvertiert', 'dark'),
            }
            return m.get((s or '').strip().lower(), ((s or 'Unbekannt').title(), 'secondary'))

        def _validity_bucket(valid_until):
            if not valid_until:
                return 'no_date', 'Ohne Datum', None
            try:
                days = (valid_until - today).days
            except Exception:
                return 'no_date', 'Ohne Datum', None
            if days < 0:
                return 'expired', f"{abs(days)}d abgelaufen", days
            if days == 0:
                return 'today', 'läuft heute ab', days
            if days <= 7:
                return 'next7', f"in {days}d", days
            if days <= 30:
                return 'next30', f"in {days}d", days
            return 'later', f"in {days}d", days

        for qrow in rows_raw:
            status_key = (getattr(qrow, 'status', '') or 'draft').strip().lower()
            if status_key not in status_counts:
                status_key = 'draft'
            valid_key, valid_label, valid_days = _validity_bucket(getattr(qrow, 'valid_until', None))
            if validity_f != 'all' and valid_key != validity_f:
                continue

            gross = float(getattr(qrow, 'gross_total', 0.0) or 0.0)
            total_gross += gross
            status_counts[status_key] += 1
            validity_counts[valid_key]['count'] += 1
            validity_counts[valid_key]['amount'] += gross
            if valid_key in {'today', 'next7'}:
                expiring_7d_count += 1
            if status_key != 'converted':
                total_open_conversion += 1
            else:
                converted_count += 1

            customer_label = (getattr(qrow, 'customer_name', '') or '').strip() or ('Kunde verknüpft' if getattr(qrow, 'customer_id', None) else 'Freitextkunde')
            customer_mix[customer_label] = customer_mix.get(customer_label, 0) + 1
            tax_mode_label = (getattr(qrow, 'tax_mode', '') or 'standard').strip() or 'standard'
            tax_mode_mix[tax_mode_label] = tax_mode_mix.get(tax_mode_label, 0) + 1

            status_label, status_tone = _status_meta(status_key)
            item_count = 0
            try:
                item_count = len(getattr(qrow, 'items', []) or [])
            except Exception:
                item_count = 0
            quote_date = getattr(qrow, 'quote_date', None)
            valid_until = getattr(qrow, 'valid_until', None)
            is_converted = bool(getattr(qrow, 'converted_invoice_id', None) or status_key == 'converted')
            recommended = 'Versand prüfen'
            if status_key == 'draft':
                recommended = 'Freigabe/Versand'
            elif status_key == 'sent':
                recommended = 'Nachfassen'
            elif status_key == 'accepted':
                recommended = 'In Rechnung umwandeln'
            elif status_key == 'declined':
                recommended = 'Grund dokumentieren'
            elif is_converted:
                recommended = 'Rechnungsstatus prüfen'

            rows.append({
                'id': int(getattr(qrow, 'id', 0) or 0),
                'quote_no': (getattr(qrow, 'quote_no', '') or '').strip() or f"ANG-{getattr(qrow,'id',0) or 0}",
                'customer': customer_label,
                'customer_email': (getattr(qrow, 'customer_email', '') or '').strip(),
                'quote_date': quote_date,
                'quote_date_label': quote_date.strftime('%d.%m.%Y') if quote_date else '—',
                'valid_until': valid_until,
                'valid_until_label': valid_until.strftime('%d.%m.%Y') if valid_until else '—',
                'validity_bucket': valid_key,
                'validity_label': valid_label,
                'valid_days': valid_days,
                'status': status_key,
                'status_label': status_label,
                'status_tone': status_tone,
                'currency': (getattr(qrow, 'currency', '') or 'EUR').strip() or 'EUR',
                'gross_total': gross,
                'gross_total_fmt': _fmt_eur_compact(gross),
                'net_total_fmt': _fmt_eur_compact(float(getattr(qrow, 'net_total', 0.0) or 0.0)),
                'vat_total_fmt': _fmt_eur_compact(float(getattr(qrow, 'vat_total', 0.0) or 0.0)),
                'item_count': item_count,
                'tax_mode': tax_mode_label,
                'converted_invoice_id': int(getattr(qrow, 'converted_invoice_id', 0) or 0),
                'converted': is_converted,
                'created_at': getattr(qrow, 'created_at', None),
                'created_label': getattr(qrow, 'created_at', None).strftime('%d.%m.%Y %H:%M') if getattr(qrow, 'created_at', None) else '—',
                'recommended_action': recommended,
                'owner_state': 'Zugewiesen' if getattr(qrow, 'customer_id', None) else 'Freitext',
                'can_convert': (status_key in {'accepted', 'sent'}) and (not is_converted),
            })

        # Enrich rows with line-item previews + domain-specific quote cockpit queues
        quote_ids = [int(r.get('id') or 0) for r in rows if int(r.get('id') or 0) > 0]
        item_map = {}
        try:
            if quote_ids:
                item_rows = (
                    QuoteItem.query
                    .filter(QuoteItem.quote_id.in_(quote_ids))
                    .order_by(QuoteItem.quote_id.asc(), QuoteItem.id.asc())
                    .all()
                )
            else:
                item_rows = []
        except Exception:
            item_rows = []

        for it in item_rows:
            qid = int(getattr(it, 'quote_id', 0) or 0)
            if qid <= 0:
                continue
            entry = item_map.setdefault(qid, {'count': 0, 'gross_sum': 0.0, 'categories': set(), 'previews': []})
            entry['count'] += 1
            entry['gross_sum'] += float(getattr(it, 'gross', 0.0) or 0.0)
            cat = (getattr(it, 'category', '') or '').strip()
            if cat:
                entry['categories'].add(cat)
            desc = (getattr(it, 'description', '') or '').strip()
            if desc and len(entry['previews']) < 3:
                entry['previews'].append(desc[:90])

        today_dt = datetime.utcnow()
        followup_queue = []
        conversion_queue = []
        expiring_cards = []
        stale_drafts = []
        quality_rows = []
        value_buckets = {
            'lt_500': {'label': '< 500 €', 'count': 0, 'amount': 0.0},
            '500_2k': {'label': '500–2.000 €', 'count': 0, 'amount': 0.0},
            '2k_10k': {'label': '2.000–10.000 €', 'count': 0, 'amount': 0.0},
            '10k_plus': {'label': '> 10.000 €', 'count': 0, 'amount': 0.0},
        }
        customer_type_mix = {'Verknüpft': 0, 'Freitext': 0}
        status_tones = {'draft': 'secondary', 'sent': 'info', 'accepted': 'success', 'declined': 'danger', 'converted': 'dark'}

        for r in rows:
            qid = int(r.get('id') or 0)
            im = item_map.get(qid) or {}
            previews = list(im.get('previews') or [])
            cats = sorted(list(im.get('categories') or []))
            r['item_preview_lines'] = previews
            r['item_categories'] = cats[:4]
            r['line_gross_sum_fmt'] = _fmt_eur_compact(float(im.get('gross_sum', 0.0) or 0.0))
            r['has_customer_email'] = bool((r.get('customer_email') or '').strip())
            r['is_freitext_customer'] = (r.get('owner_state') == 'Freitext')
            r['missing_valid_until'] = (r.get('valid_until') is None)
            r['zero_total'] = float(r.get('gross_total') or 0.0) <= 0.0

            created_at = r.get('created_at')
            created_days = None
            if created_at:
                try:
                    created_days = (today_dt - created_at).days
                except Exception:
                    created_days = None
            r['created_age_days'] = created_days
            r['is_stale_draft'] = bool(r.get('status') == 'draft' and (created_days is not None and created_days >= 14))

            if r.get('is_freitext_customer'):
                customer_type_mix['Freitext'] += 1
            else:
                customer_type_mix['Verknüpft'] += 1

            gross_v = float(r.get('gross_total') or 0.0)
            if gross_v < 500:
                bk = 'lt_500'
            elif gross_v < 2000:
                bk = '500_2k'
            elif gross_v <= 10000:
                bk = '2k_10k'
            else:
                bk = '10k_plus'
            value_buckets[bk]['count'] += 1
            value_buckets[bk]['amount'] += gross_v

            valid_bucket = r.get('validity_bucket')
            status_key = r.get('status')
            if status_key in {'draft', 'sent', 'accepted'} and valid_bucket in {'expired', 'today', 'next7'}:
                urgency_rank = {'expired': 0, 'today': 1, 'next7': 2}.get(valid_bucket, 9)
                followup_queue.append({
                    'id': qid,
                    'quote_no': r.get('quote_no'),
                    'customer': r.get('customer'),
                    'status': status_key,
                    'status_label': r.get('status_label'),
                    'status_tone': r.get('status_tone') or status_tones.get(status_key, 'secondary'),
                    'validity_label': r.get('validity_label'),
                    'valid_until_label': r.get('valid_until_label'),
                    'gross_total_fmt': r.get('gross_total_fmt'),
                    'recommended_action': r.get('recommended_action'),
                    'urgency_rank': urgency_rank,
                })
            if r.get('can_convert'):
                conversion_queue.append({
                    'id': qid,
                    'quote_no': r.get('quote_no'),
                    'customer': r.get('customer'),
                    'status_label': r.get('status_label'),
                    'status_tone': r.get('status_tone'),
                    'gross_total': gross_v,
                    'gross_total_fmt': r.get('gross_total_fmt'),
                    'validity_label': r.get('validity_label'),
                    'item_count': int(r.get('item_count') or 0),
                    'tax_mode': r.get('tax_mode') or '',
                })

            if valid_bucket in {'expired', 'today', 'next7'} and status_key in {'draft', 'sent', 'accepted'}:
                expiring_cards.append({
                    'quote_no': r.get('quote_no'), 'customer': r.get('customer'), 'status_label': r.get('status_label'),
                    'status_tone': r.get('status_tone'), 'validity_label': r.get('validity_label'), 'gross_total_fmt': r.get('gross_total_fmt')
                })

            qissues = []
            if r.get('missing_valid_until'):
                qissues.append('Kein Ablaufdatum')
            if r.get('is_freitext_customer'):
                qissues.append('Freitextkunde')
            if not r.get('has_customer_email'):
                qissues.append('Keine Kunden-E-Mail')
            if int(r.get('item_count') or 0) <= 0:
                qissues.append('Keine Positionen')
            if r.get('zero_total'):
                qissues.append('0 € Gesamt')
            if r.get('is_stale_draft'):
                qissues.append('Alter Draft (14d+)')
                stale_drafts.append(r)
            if qissues:
                quality_rows.append({
                    'id': qid,
                    'quote_no': r.get('quote_no'),
                    'customer': r.get('customer'),
                    'issues': qissues[:4],
                    'issue_count': len(qissues),
                    'status_label': r.get('status_label'),
                    'status_tone': r.get('status_tone'),
                    'gross_total_fmt': r.get('gross_total_fmt'),
                })

        followup_queue.sort(key=lambda x: (x.get('urgency_rank', 99), x.get('quote_no') or ''))
        conversion_queue.sort(key=lambda x: (-float(x.get('gross_total') or 0.0), x.get('quote_no') or ''))
        quality_rows.sort(key=lambda x: (-int(x.get('issue_count') or 0), x.get('quote_no') or ''))

        pipeline_defs = [
            ('draft', 'Entwürfe', 'Noch nicht versendet', 'secondary'),
            ('sent', 'Versendet', 'Nachfassen / Entscheidung', 'info'),
            ('accepted', 'Angenommen', 'Rechnungsbereit', 'success'),
            ('declined', 'Abgelehnt', 'Grund dokumentieren', 'danger'),
            ('converted', 'Konvertiert', 'Rechnung angelegt', 'dark'),
        ]
        by_status_rows = {}
        for r in rows:
            by_status_rows.setdefault(r.get('status') or 'draft', []).append(r)
        for k in by_status_rows:
            by_status_rows[k].sort(key=lambda rr: (0 if rr.get('validity_bucket') == 'expired' else 1 if rr.get('validity_bucket') == 'today' else 2 if rr.get('validity_bucket') == 'next7' else 3, -(float(rr.get('gross_total') or 0.0))))

        pipeline_columns = []
        for key, label, subtitle, tone in pipeline_defs:
            src = by_status_rows.get(key, [])
            amount_sum = sum(float(x.get('gross_total') or 0.0) for x in src)
            pipeline_columns.append({
                'key': key, 'label': label, 'subtitle': subtitle, 'tone': tone,
                'count': len(src), 'amount_fmt': _fmt_eur_compact(amount_sum),
                'rows': [
                    {
                        'id': int(x.get('id') or 0),
                        'quote_no': x.get('quote_no'),
                        'customer': x.get('customer'),
                        'gross_total_fmt': x.get('gross_total_fmt'),
                        'validity_label': x.get('validity_label'),
                        'can_convert': bool(x.get('can_convert')),
                    } for x in src[:5]
                ]
            })

        quality_summary = {
            'total_flagged': len(quality_rows),
            'missing_validity': sum(1 for r in rows if r.get('missing_valid_until')),
            'freitext_customer': sum(1 for r in rows if r.get('is_freitext_customer')),
            'missing_email': sum(1 for r in rows if not r.get('has_customer_email')),
            'stale_draft': sum(1 for r in rows if r.get('is_stale_draft')),
            'zero_total': sum(1 for r in rows if r.get('zero_total')),
            'no_items': sum(1 for r in rows if int(r.get('item_count') or 0) <= 0),
        }

        tax_mode_volume_rows = []
        for tm in (tax_mode_mix or {}).keys():
            pass
        _tax_vol = {}
        for r in rows:
            tm = (r.get('tax_mode') or 'standard').strip() or 'standard'
            entry = _tax_vol.setdefault(tm, {'label': tm, 'count': 0, 'amount': 0.0})
            entry['count'] += 1
            entry['amount'] += float(r.get('gross_total') or 0.0)
        tax_mode_volume_rows = list(_tax_vol.values())
        tax_mode_volume_rows.sort(key=lambda x: (-x['count'], x['label']))
        for x in tax_mode_volume_rows:
            x['amount_fmt'] = _fmt_eur_compact(x['amount'])

        quote_action_center = [
            {'label': 'Follow-up Queue', 'value': str(len(followup_queue)), 'note': 'Ablauf heute / 7 Tage / abgelaufen', 'icon': 'bi-bell'},
            {'label': 'Konvertierungs-Queue', 'value': str(len(conversion_queue)), 'note': 'Sent/Accepted und noch nicht konvertiert', 'icon': 'bi-arrow-left-right'},
            {'label': 'Qualitätsfälle', 'value': str(len(quality_rows)), 'note': 'Hygienechecks für Angebotsdaten', 'icon': 'bi-shield-exclamation'},
            {'label': 'Alte Drafts', 'value': str(quality_summary.get('stale_draft', 0)), 'note': '>=14 Tage alt', 'icon': 'bi-hourglass-split'},
        ]

        view_options = [
            {'value': 'list', 'label': 'Liste'},
            {'value': 'pipeline', 'label': 'Pipeline'},
            {'value': 'followup', 'label': 'Follow-up'},
            {'value': 'conversion', 'label': 'Konvertierung'},
            {'value': 'quality', 'label': 'Qualität'},
        ]

        def _mix_rows(m: dict, limit: int = 8):
            out = [{'label': str(k), 'count': int(v)} for k, v in m.items()]
            out.sort(key=lambda x: (-x['count'], x['label'].lower()))
            return out[:limit]

        total_count = len(rows)
        accepted_count = status_counts.get('accepted', 0)
        sent_count = status_counts.get('sent', 0)
        draft_count = status_counts.get('draft', 0)
        declined_count = status_counts.get('declined', 0)
        conversion_ready = accepted_count
        conversion_rate = int(round((converted_count / total_count) * 100)) if total_count else 0
        avg_quote = (total_gross / total_count) if total_count else 0.0

        section_nav = [
            {'anchor': 'quotes-overview', 'label': 'Übersicht'},
            {'anchor': 'quotes-filters', 'label': 'Filter'},
            {'anchor': 'quotes-list', 'label': 'Liste'},
            {'anchor': 'quotes-pipeline', 'label': 'Pipeline'},
            {'anchor': 'quotes-followup', 'label': 'Follow-up'},
            {'anchor': 'quotes-convert', 'label': 'Konvertierung'},
            {'anchor': 'quotes-quality', 'label': 'Qualität'},
            {'anchor': 'quotes-actions', 'label': 'Aktionen'},
        ]

        export_args = {
            'q': q,
            'status': status_f,
            'validity': validity_f,
            'owner': owner_f,
            'sort': sort_f,
            'view': view_f,
        }
        export_open = url_for('main.workspace_export_quotes_csv', **{k: v for k, v in export_args.items() if v not in ('', None)})

        quick_links = [
            {'label': 'Kunden (CRM)', 'href': url_for('main.workspace_page', page_code='sales/customers'), 'code': 'sales/customers'},
            {'label': 'Rechnungen', 'href': url_for('main.workspace_page', page_code='sales/invoices'), 'code': 'sales/invoices'},
            {'label': 'Aufgaben / Erinnerungen', 'href': url_for('main.workspace_page', page_code='dashboard/tasks-reminders'), 'code': 'dashboard/tasks-reminders'},
            {'label': 'Dashboard Übersicht', 'href': url_for('main.dashboard'), 'code': 'dashboard/overview'},
        ]

        data.update({
            'filters': {'q': q, 'status': status_f, 'validity': validity_f, 'owner': owner_f, 'sort': sort_f, 'view': view_f},
            'rows': rows,
            'counts': {
                'total': total_count,
                'draft': draft_count,
                'sent': sent_count,
                'accepted': accepted_count,
                'declined': declined_count,
                'converted': converted_count,
                'expiring_7d': expiring_7d_count,
                'conversion_ready': conversion_ready,
                'followup_due': len(followup_queue),
                'quality_flagged': len(quality_rows),
                'expired_open': int(validity_counts.get('expired', {}).get('count', 0) or 0),
                'missing_validity': int(quality_summary.get('missing_validity', 0) or 0),
                'stale_draft': int(quality_summary.get('stale_draft', 0) or 0),
            },
            'kpi_cards': [
                {'label': 'Angebote (Filter)', 'value': str(total_count), 'note': 'Liste / Vollseite / Workspace', 'icon': 'bi-card-list'},
                {'label': 'Angebotsvolumen', 'value': _fmt_eur_compact(total_gross), 'note': 'Brutto gesamt (gefiltert)', 'icon': 'bi-cash-stack'},
                {'label': 'Ø Angebotswert', 'value': _fmt_eur_compact(avg_quote), 'note': 'Brutto pro Angebot', 'icon': 'bi-calculator'},
                {'label': 'Konvertiert', 'value': f'{conversion_rate} %', 'note': f'{converted_count} von {total_count or 0}', 'icon': 'bi-arrow-left-right'},
                {'label': 'Ablauf ≤7 Tage', 'value': str(expiring_7d_count), 'note': 'Heute + nächste 7 Tage', 'icon': 'bi-alarm'},
                {'label': 'Rechnungsbereit', 'value': str(conversion_ready), 'note': 'Angenommen (noch nicht konvertiert)', 'icon': 'bi-file-earmark-check'},
            ],
            'section_nav': section_nav,
            'summary_badges': [
                f'Angebote: {total_count}', f'Volumen: {_fmt_eur_compact(total_gross)}', f'Sent: {sent_count}', f'Accepted: {accepted_count}', f'Converted: {converted_count}'
            ],
            'status_mix_rows': _mix_rows({
                'Draft': draft_count,
                'Sent': sent_count,
                'Accepted': accepted_count,
                'Declined': declined_count,
                'Converted': converted_count,
            }, limit=6),
            'validity_mix_rows': [
                {'key': k, 'label': v['label'], 'count': int(v['count']), 'amount_fmt': _fmt_eur_compact(v['amount'])}
                for k, v in validity_counts.items()
            ],
            'customer_mix_rows': _mix_rows(customer_mix, limit=10),
            'tax_mode_mix_rows': _mix_rows(tax_mode_mix, limit=6),
            'view_options': view_options,
            'pipeline_columns': pipeline_columns,
            'followup_queue': followup_queue[:30],
            'conversion_queue': conversion_queue[:30],
            'quality_rows': quality_rows[:40],
            'quality_summary': quality_summary,
            'expiring_cards': expiring_cards[:12],
            'value_bucket_rows': [
                {'key': k, 'label': v['label'], 'count': int(v['count']), 'amount_fmt': _fmt_eur_compact(v['amount'])}
                for k, v in value_buckets.items()
            ],
            'tax_mode_volume_rows': tax_mode_volume_rows[:8],
            'customer_type_mix_rows': [
                {'label': k, 'count': int(v)} for k, v in sorted(customer_type_mix.items(), key=lambda x: (-x[1], x[0]))
            ],
            'quote_action_center': quote_action_center,
            'quote_action_urls': {
                'followup_bulk': url_for('main.workspace_action_quote_generate_followups'),
                'followup_single': url_for('main.workspace_action_quote_create_followup_task'),
                'duplicate': url_for('main.workspace_action_quote_duplicate'),
                'status': url_for('main.workspace_action_quote_status'),
                'open_base': url_for('main.quote_detail', quote_id=0),
                'pdf_base': url_for('main.quote_pdf', quote_id=0),
                'convert_base': url_for('main.quote_convert_to_invoice', quote_id=0),
            },
            'section_links': [
                {'anchor': 'quotes-status', 'label': 'Status'},
                {'anchor': 'quotes-validity', 'label': 'Gültigkeit'},
                {'anchor': 'quotes-actions', 'label': 'Aktionen'},
                {'anchor': 'quotes-convert', 'label': 'Konvertierung'},
            ],
            'quick_links': quick_links,
            'export_quotes_csv_href': export_open,
            'branch_presets': ['Freelancer', 'Agentur', 'Handwerk', 'Beratung', 'E-Commerce B2B', 'SaaS/Service', 'Bau/Projektgeschäft'],
            'default_views': ['Liste', 'Pipeline', 'Follow-up', 'Konvertierung', 'Qualität'],
            'status_options': ['draft', 'sent', 'accepted', 'declined', 'converted'],
            'workflow_notes': [
                'Entwurf → Versand → Entscheidung → Konvertierung ist als eigener Vertriebsworkflow sichtbar.',
                'Follow-up Queue priorisiert ablaufende Angebote automatisch (heute / 7 Tage / abgelaufen).',
                'Freitextkunden bleiben möglich, aber Qualitätschecks zeigen Bereinigungspotenzial für CRM an.',
                'Konvertierungs-Queue bündelt sent/accepted-Angebote für saubere Übergabe ins Rechnungsmodul.',
            ],
            'compatibility_notes': [
                'Angebote funktionieren für Produkte, Dienstleistungen, Projekte, Pakete und individuelle Leistungen.',
                'Keine branchenspezifischen Pflichtfelder – stattdessen generische Kunden-, Status- und Betragslogik.',
                'Status-/Ablaufsteuerung bleibt mit CRM, Rechnungen und Aufgaben kombinierbar.',
            ],
            'action_tiles': [
                {'title': 'Vertriebspipeline', 'items': ['Drafts fertigstellen', 'Sent-Angebote nachfassen', 'Ablaufkritische Fälle zuerst']},
                {'title': 'Abschluss & Übergabe', 'items': ['Accepted-Angebote bündeln', 'Konvertierungs-Queue priorisieren', 'Rechnungsprozess anschieben']},
                {'title': 'Datenqualität', 'items': ['Ablaufdaten ergänzen', 'Kunden verknüpfen / E-Mail pflegen', 'Positionen & Beträge plausibilisieren']},
            ],
        })
        return data

    return data


def _build_dashboard_ops_plan_data(active_company_id: Optional[int]):
    """Build expanded dashboard/workspace plan data for OPOS, tasks/reminders and activity.

    Branchenübergreifend by design: mixes live signals (if available) with safe fallback
    structures so placeholder/workspace pages stay useful even without dedicated tables yet.
    """
    now_dt = datetime.utcnow()
    today = now_dt.date()
    seven_days = today + timedelta(days=7)
    fourteen_days = today + timedelta(days=14)
    thirty_days = today + timedelta(days=30)

    def _base_filter(model):
        return [
            model.user_id == current_user.id,
            (model.company_id == active_company_id) | (model.company_id.is_(None)),
        ]

    open_rows = []
    try:
        open_rows = (
            OpenItem.query
            .filter(*_base_filter(OpenItem), OpenItem.status == "open")
            .order_by(OpenItem.due_date.asc().nulls_last(), OpenItem.created_at.desc())
            .all()
        )
    except Exception:
        open_rows = []

    open_stats = {
        "receivable_count": 0,
        "receivable_open": 0.0,
        "payable_count": 0,
        "payable_open": 0.0,
        "overdue_count": 0,
        "due_7d_count": 0,
        "without_due_count": 0,
        "total_count": 0,
        "net_exposure": 0.0,
    }
    aging_map = {
        "overdue": {"label": "Überfällig", "count": 0, "amount": 0.0},
        "due_0_7": {"label": "0–7 Tage", "count": 0, "amount": 0.0},
        "due_8_14": {"label": "8–14 Tage", "count": 0, "amount": 0.0},
        "due_15_30": {"label": "15–30 Tage", "count": 0, "amount": 0.0},
        "due_30_plus": {"label": ">30 Tage", "count": 0, "amount": 0.0},
        "no_due": {"label": "Ohne Fälligkeit", "count": 0, "amount": 0.0},
    }
    status_lanes = {
        "kritisch": [],
        "heute_naechste_7": [],
        "geplant": [],
        "ohne_faelligkeit": [],
    }

    def _fmt_eur(v: float) -> str:
        try:
            return f"{float(v or 0.0):,.2f} €".replace(',', 'X').replace('.', ',').replace('X', '.')
        except Exception:
            return "0,00 €"

    top_open_rows = []
    for r in open_rows:
        typ = (r.item_type or "receivable").strip().lower()
        amt = float(r.amount_open or 0.0)
        partner = (r.partner_name or "").strip() or ("Kunde/Lieferant" if typ == "receivable" else "Lieferant/Kunde")
        due_date = r.due_date
        days_to_due = None
        bucket_key = "no_due"
        priority = "normal"
        lane_key = "ohne_faelligkeit"
        status_badge = "Plan"
        if due_date:
            days_to_due = (due_date - today).days
            if days_to_due < 0:
                bucket_key = "overdue"
                priority = "kritisch"
                lane_key = "kritisch"
                status_badge = "Überfällig"
            elif days_to_due <= 7:
                bucket_key = "due_0_7"
                priority = "hoch"
                lane_key = "heute_naechste_7"
                status_badge = "Fällig ≤7d"
            elif days_to_due <= 14:
                bucket_key = "due_8_14"
                priority = "mittel"
                lane_key = "geplant"
                status_badge = "Fällig 8–14d"
            elif days_to_due <= 30:
                bucket_key = "due_15_30"
                priority = "normal"
                lane_key = "geplant"
                status_badge = "Fällig 15–30d"
            else:
                bucket_key = "due_30_plus"
                priority = "niedrig"
                lane_key = "geplant"
                status_badge = ">30d"
        aging_map[bucket_key]["count"] += 1
        aging_map[bucket_key]["amount"] += amt

        open_stats["total_count"] += 1
        if typ == "payable":
            open_stats["payable_count"] += 1
            open_stats["payable_open"] += amt
            open_stats["net_exposure"] -= amt
        else:
            open_stats["receivable_count"] += 1
            open_stats["receivable_open"] += amt
            open_stats["net_exposure"] += amt
        if due_date is None:
            open_stats["without_due_count"] += 1
        else:
            if due_date < today:
                open_stats["overdue_count"] += 1
            elif today <= due_date <= seven_days:
                open_stats["due_7d_count"] += 1

        row = {
            "id": int(getattr(r, 'id', 0) or 0),
            "item_type": typ,
            "item_type_label": "Forderung" if typ != "payable" else "Verbindlichkeit",
            "partner": partner,
            "doc_no": (r.doc_no or "").strip() or f"OP-{int(getattr(r,'id',0) or 0):05d}",
            "amount": round(amt, 2),
            "amount_fmt": _fmt_eur(amt),
            "due_date": due_date,
            "due_label": due_date.strftime('%d.%m.%Y') if due_date else "—",
            "days_to_due": days_to_due,
            "priority": priority,
            "bucket_key": bucket_key,
            "status_badge": status_badge,
            "reminder_stage": int(getattr(r, "reminder_stage", 0) or 0),
            "source_module": "Vertrieb" if typ != "payable" else "Einkauf",
            "recommended_action": (
                "Mahnstufe prüfen" if (typ != "payable" and due_date and days_to_due is not None and days_to_due < 0)
                else "Zahlung freigeben" if (typ == "payable" and due_date and days_to_due is not None and days_to_due <= 7)
                else "Erinnerung setzen" if due_date else "Fälligkeit ergänzen"
            ),
        }
        status_lanes[lane_key].append(row)
        top_open_rows.append(row)

    # Sort for operational focus (overdue first, then nearest due, then amount desc)
    def _open_sort_key(x):
        d = x.get('days_to_due')
        due_rank = d if d is not None else 99999
        overdue_boost = -10000 if (d is not None and d < 0) else 0
        type_rank = 0 if x.get('item_type') == 'receivable' else 1
        return (overdue_boost + due_rank, type_rank, -(x.get('amount') or 0.0))
    top_open_rows = sorted(top_open_rows, key=_open_sort_key)[:10]
    for key in status_lanes:
        status_lanes[key] = sorted(status_lanes[key], key=_open_sort_key)[:5]

    aging_buckets = []
    for key in ["overdue", "due_0_7", "due_8_14", "due_15_30", "due_30_plus", "no_due"]:
        b = aging_map[key]
        aging_buckets.append({
            "key": key,
            "label": b["label"],
            "count": int(b["count"]),
            "amount": round(float(b["amount"]), 2),
            "amount_fmt": _fmt_eur(b["amount"]),
        })

    # Tasks / reminders: build queue from open items + recurring operational templates
    task_queue = []
    for row in top_open_rows[:6]:
        item_type = row.get("item_type")
        days = row.get("days_to_due")
        if item_type == "receivable":
            category = "Mahnung" if (days is not None and days < 0) else "Forderung"
            action = "Mahnung vorbereiten" if (days is not None and days < 0) else "Zahlungserinnerung planen"
            owner_role = "Backoffice / Vertrieb"
        else:
            category = "Verbindlichkeit"
            action = "Zahlung einplanen" if (days is not None and days <= 7) else "Freigabe prüfen"
            owner_role = "Inhaber / Einkauf"
        if days is None:
            due_bucket = "ohne Datum"
            prio = "mittel"
        elif days < 0:
            due_bucket = f"{abs(days)}d überfällig"
            prio = "hoch"
        elif days == 0:
            due_bucket = "heute"
            prio = "hoch"
        elif days <= 7:
            due_bucket = f"in {days}d"
            prio = "mittel"
        else:
            due_bucket = f"in {days}d"
            prio = "normal"
        task_queue.append({
            "title": f"{action}: {row.get('doc_no')}",
            "category": category,
            "source": row.get('source_module'),
            "entity": row.get('partner'),
            "due_bucket": due_bucket,
            "priority": prio,
            "status": "open",
            "channel": "In-App",
            "next_step": row.get('recommended_action'),
        })

    # Merge real Workspace tasks/reminders if present (prioritize actual user data)
    try:
        real_task_rows = (
            WorkspaceTask.query
            .filter(*_base_filter(WorkspaceTask))
            .filter(WorkspaceTask.status.in_(["open", "planned", "in_progress", "waiting"]))
            .order_by(WorkspaceTask.due_date.asc().nulls_last(), WorkspaceTask.created_at.desc())
            .limit(8)
            .all()
        )
        for t in real_task_rows:
            task_queue.insert(0, _serialize_task_row(t))
    except Exception:
        pass

    # Ensure cross-industry planning items even without OPOS data
    templates = [
        {"title": "Wiederkehrende Kosten prüfen", "category": "To-do", "source": "Einkauf", "entity": "Miete / SaaS / Versicherungen", "due_bucket": "monatlich", "priority": "normal", "status": "open", "channel": "In-App", "next_step": "Automationsregel definieren"},
        {"title": "Steuer-/Abgabefrist vormerken", "category": "Fälligkeit", "source": "Finanzen", "entity": "USt / Lohn / Beitragsfristen", "due_bucket": "kalenderbasiert", "priority": "hoch", "status": "open", "channel": "In-App + E-Mail", "next_step": "Fristenkalender pflegen"},
        {"title": "Termin-/Aufgaben-Sync prüfen", "category": "Erinnerung", "source": "Workspace", "entity": "Kalender / Projekte", "due_bucket": "wöchentlich", "priority": "normal", "status": "planned", "channel": "In-App", "next_step": "Kanäle & Zuständigkeiten festlegen"},
        {"title": "Bankabgleich Restposten", "category": "To-do", "source": "Finanzen", "entity": "Nicht zugeordnete Buchungen", "due_bucket": "täglich", "priority": "mittel", "status": "open", "channel": "In-App", "next_step": "Matching-Regeln erweitern"},
    ]
    for t in templates:
        if len(task_queue) >= 10:
            break
        task_queue.append(t)

    # Deduplicate + cap queue for dashboard previews
    seen_task_signatures = set()
    normalized_queue = []
    for t in task_queue:
        sig = (str(t.get('title','')).strip().lower(), str(t.get('entity','')).strip().lower(), str(t.get('status','')).strip().lower())
        if sig in seen_task_signatures:
            continue
        seen_task_signatures.add(sig)
        normalized_queue.append(t)
    task_queue = normalized_queue[:12]

    task_summary = {
        "total": len(task_queue),
        "open": sum(1 for t in task_queue if t.get('status') == 'open'),
        "planned": sum(1 for t in task_queue if t.get('status') == 'planned'),
        "high": sum(1 for t in task_queue if t.get('priority') == 'hoch'),
        "due_today_or_overdue": sum(1 for t in task_queue if any(x in str(t.get('due_bucket')) for x in ['überfällig', 'heute'])),
    }
    task_lanes = [
        {"label": "Inbox", "count": sum(1 for t in task_queue if t.get('status') in ('open','planned'))},
        {"label": "Heute", "count": sum(1 for t in task_queue if 'heute' in str(t.get('due_bucket')))},
        {"label": "Diese Woche", "count": sum(1 for t in task_queue if ((('in ' in str(t.get('due_bucket'))) and ('d' in str(t.get('due_bucket')))) or ('wöchentlich' in str(t.get('due_bucket')))))},
        {"label": "Mahnungen", "count": sum(1 for t in task_queue if t.get('category') in ('Mahnung','Forderung'))},
        {"label": "Freigaben", "count": sum(1 for t in task_queue if t.get('category') == 'Verbindlichkeit')},
    ]

    # Activity timeline / audit data
    activity_rows = []
    try:
        aud = (
            AuditEvent.query
            .filter(*_base_filter(AuditEvent))
            .order_by(AuditEvent.created_at.desc())
            .limit(16)
            .all()
        )
    except Exception:
        aud = []

    for a in aud:
        action = (a.action or "event").strip().lower()
        entity_type = (a.entity_type or "Objekt").strip()
        entity_label = entity_type.replace('_', ' ').title() if entity_type else "Objekt"
        action_label_map = {
            "create": "Erstellt",
            "update": "Geändert",
            "delete": "Gelöscht",
            "post": "Verbucht",
            "reverse": "Storniert",
            "lock": "Gesperrt",
        }
        action_label = action_label_map.get(action, action.title() or "Event")
        scope = "Fachlich" if action in {"create","update","delete"} else "Buchhalterisch"
        changed_fields = []
        try:
            before = a.before_json or {}
            after = a.after_json or {}
            keys = sorted(set(before.keys()) | set(after.keys()))
            changed_fields = [k for k in keys if before.get(k) != after.get(k)][:4]
        except Exception:
            changed_fields = []
        activity_rows.append({
            "ts": a.created_at,
            "ts_label": a.created_at.strftime('%d.%m.%Y %H:%M') if a.created_at else "—",
            "title": f"{action_label} · {entity_label}",
            "meta": (a.actor or current_user.email or 'System'),
            "entity": entity_label,
            "action": action,
            "scope": scope,
            "changed_fields": changed_fields,
            "changed_fields_text": ", ".join(changed_fields) if changed_fields else ("Hash-Chain / Audit-Metadaten" if (a.event_hash or a.prev_hash) else "—"),
            "hash_state": "verkettet" if (a.event_hash and a.prev_hash) else ("start" if a.event_hash else "n/a"),
        })

    if len(activity_rows) < 10:
        fallback = []
        try:
            for c in Customer.query.filter(*_base_filter(Customer)).order_by(Customer.created_at.desc()).limit(4).all():
                fallback.append({"ts": c.created_at, "ts_label": c.created_at.strftime('%d.%m.%Y %H:%M') if c.created_at else '—', "title": f"Kunde angelegt · {(c.name or '—')}", "meta": "CRM", "entity": "Kunde", "action": "create", "scope": "Fachlich", "changed_fields": ["Stammdaten"], "changed_fields_text": "Stammdaten", "hash_state": "n/a"})
            for e in Expense.query.filter(*_base_filter(Expense)).order_by(Expense.created_at.desc()).limit(4).all():
                label = (getattr(e, 'vendor', '') or getattr(e, 'category', '') or 'Ausgabe').strip()
                fallback.append({"ts": e.created_at, "ts_label": e.created_at.strftime('%d.%m.%Y %H:%M') if e.created_at else '—', "title": f"Ausgabe erfasst · {label}", "meta": "Ausgaben", "entity": "Ausgabe", "action": "create", "scope": "Fachlich", "changed_fields": ["Betrag","Kategorie"], "changed_fields_text": "Betrag, Kategorie", "hash_state": "n/a"})
            for t in Transaction.query.filter(*_base_filter(Transaction)).order_by(Transaction.created_at.desc()).limit(6).all():
                fallback.append({"ts": t.created_at, "ts_label": t.created_at.strftime('%d.%m.%Y %H:%M') if t.created_at else '—', "title": f"Transaktion · {_fmt_eur(float(t.amount or 0))}", "meta": (getattr(t, 'description', '') or 'Geld'), "entity": "Transaktion", "action": "create", "scope": "Finanzen", "changed_fields": ["Betrag","Text"], "changed_fields_text": "Betrag, Text", "hash_state": "n/a"})
        except Exception:
            fallback = []
        fallback.sort(key=lambda x: x.get('ts') or now_dt, reverse=True)
        activity_rows.extend(fallback)

    # dedupe-ish and cap
    seen_keys = set()
    deduped = []
    for r in sorted(activity_rows, key=lambda x: x.get('ts') or now_dt, reverse=True):
        k = (r.get('title'), r.get('ts_label'))
        if k in seen_keys:
            continue
        seen_keys.add(k)
        deduped.append(r)
        if len(deduped) >= 14:
            break
    activity_rows = deduped

    entity_mix_map = {}
    for r in activity_rows:
        entity = r.get('entity') or 'Sonstiges'
        entity_mix_map.setdefault(entity, 0)
        entity_mix_map[entity] += 1
    entity_mix = [{"label": k, "count": v} for k, v in sorted(entity_mix_map.items(), key=lambda kv: (-kv[1], kv[0]))[:6]]

    dashboard_cards = {
        "open_items": {
            "aging_buckets": aging_buckets,
            "top_rows": top_open_rows,
            "status_lanes": [
                {"key": "kritisch", "label": "Kritisch", "count": len(status_lanes['kritisch'])},
                {"key": "heute_naechste_7", "label": "Heute/7 Tage", "count": len(status_lanes['heute_naechste_7'])},
                {"key": "geplant", "label": "Geplant", "count": len(status_lanes['geplant'])},
                {"key": "ohne_faelligkeit", "label": "Ohne Fälligkeit", "count": len(status_lanes['ohne_faelligkeit'])},
            ],
            "default_views": ["Aging-Board", "Forderungen vs Verbindlichkeiten", "Mahnstufe", "Nach Partner", "Nach Projekt", "Nach Fälligkeit"],
            "filters": ["Mandant", "Typ", "Status", "Fälligkeitsfenster", "Branche/Profitcenter", "Währung", "Projekt", "Kunde/Lieferant"],
            "branch_presets": ["Dienstleistung", "Handel / E‑Com", "Handwerk", "Gastro", "Agentur", "Bau/Projektgeschäft", "Praxis/Studio", "Vermietung"],
            "automations": ["Auto-Erinnerung X Tage vor Fälligkeit", "Mahnstufen-Timer", "Freigabe-Workflow für Verbindlichkeiten", "Eskalation bei >N Tagen überfällig"],
        },
        "tasks_reminders": {
            "summary": task_summary,
            "queue": task_queue,
            "lanes": task_lanes,
            "default_views": ["Meine Aufgaben", "Team / Rolle", "Mahnungen", "Fälligkeiten", "Wiedervorlagen", "Kalenderansicht"],
            "channels": ["In-App", "E-Mail", "Push/Web", "Dashboard-Widget", "Kalender-Feed (später)", "Webhook (Pro)"],
            "sla_rules": ["Täglich", "Wöchentlich", "Monatlich", "Zum Monatsende", "Vor Steuerfrist", "Vor Zahlungstermin", "Nach Mahnstufe"],
            "branch_presets": ["Einzelselbstständig", "Team/Agentur", "Handwerk mit Baustellen", "Online-Shop", "Beratung/Coach", "Praxis/Termine"],
        },
        "recent_activity": {
            "timeline": activity_rows,
            "entity_mix": entity_mix,
            "default_views": ["Timeline", "Audit-Log", "Nur Finanzänderungen", "Nur Stammdaten", "Nach Benutzer", "Nach Modul"],
            "filters": ["Zeitraum", "Modul", "Entität", "Aktion", "Benutzer", "Mandant", "Hash-Status", "Exportierbar"],
            "audit_features": ["Wer / Was / Wann", "Vorher/Nachher JSON", "Hash-Chain", "Filter & Export", "GoBD-orientierte Nachvollziehbarkeit", "Mandantenbezug"],
            "retention": ["90 Tage Schnellansicht", "12 Monate Standard", "Archiv / Export", "CSV / JSON / PDF-Protokoll (Plan)"],
            "branch_presets": ["Finanzfokus", "Team-Transparenz", "Compliance", "Projekt-Historie", "Support/Operations"],
        },
    }

    workspace_specs = {
        "dashboard/open-items": {
            "title": "Offene Posten · Ausbauplan (branchenübergreifend)",
            "subtitle": "Forderungen / Verbindlichkeiten Übersicht mit Aging, Workflow, Mahnungen und Zahlungsplanung.",
            "summary_cards": [
                {"label": "OPOS gesamt", "value": str(open_stats['total_count']), "note": "offene Posten", "icon": "bi-card-checklist"},
                {"label": "Forderungen", "value": _fmt_eur(open_stats['receivable_open']), "note": f"{open_stats['receivable_count']} Positionen", "icon": "bi-arrow-up-right-circle"},
                {"label": "Verbindlichkeiten", "value": _fmt_eur(open_stats['payable_open']), "note": f"{open_stats['payable_count']} Positionen", "icon": "bi-arrow-down-left-circle"},
                {"label": "Netto-Exposure", "value": _fmt_eur(open_stats['net_exposure']), "note": "Forderungen − Verbindlichkeiten", "icon": "bi-activity"},
                {"label": "Überfällig", "value": str(open_stats['overdue_count']), "note": "Priorität für Mahnung/Abgleich", "icon": "bi-exclamation-triangle"},
                {"label": "Ohne Fälligkeit", "value": str(open_stats['without_due_count']), "note": "Datenqualität / Nachpflege", "icon": "bi-shield-check"},
            ],
            "views": dashboard_cards['open_items']['default_views'],
            "filters": dashboard_cards['open_items']['filters'],
            "statuses": ["Offen", "Teilbezahlt", "Fällig bald", "Überfällig", "In Mahnung", "In Klärung", "Zur Zahlung freigegeben", "Bezahlt"],
            "automations": dashboard_cards['open_items']['automations'],
            "required_fields": ["Typ (Forderung/Verbindlichkeit)", "Partner", "Belegnummer", "Belegdatum", "Fälligkeit", "Offener Betrag", "Währung", "Status", "Quelle (Rechnung/Beleg/Bank)"],
            "optional_fields": ["Projekt", "Kostenstelle", "Mahnstufe", "Zahlungsbedingung", "Sachbearbeiter", "Freigabestatus", "Skonto", "Tags", "Referenznummer"],
            "branch_presets": dashboard_cards['open_items']['branch_presets'],
            "table_columns": ["Typ", "Partner", "Beleg", "Fällig", "Offen", "Priorität", "Nächster Schritt"],
            "table_rows": [
                [r['item_type_label'], r['partner'], r['doc_no'], r['due_label'], r['amount_fmt'], r['priority'].title(), r['recommended_action']]
                for r in top_open_rows[:8]
            ] or [["—", "Keine offenen Posten", "—", "—", "0,00 €", "—", "Struktur bereit"]],
            "secondary_blocks": [
                {"title": "Aging Buckets", "items": [f"{b['label']}: {b['count']} · {b['amount_fmt']}" for b in aging_buckets]},
                {"title": "Workflow-Lanes", "items": [f"{x['label']}: {x['count']}" for x in dashboard_cards['open_items']['status_lanes']]},
                {"title": "Kompatibilität", "items": ["B2B/B2C", "Dienstleistung/Produkt", "Projektgeschäft", "Teilzahlungen", "Mehrwährung (Plan)", "Mandantenfähig"]},
            ],
            "integrations": ["Rechnungen/Angebote", "Einkauf/Eingangsrechnungen", "Bank-Matching", "Mahnwesen", "Berichte / Liquidität", "Automationen"],
            "permissions": ["Nur lesen", "Mahnung auslösen", "Zahlung freigeben", "Storno/Korrektur", "Export"],
            "roadmap": ["Teilzahlungs-Logik pro OP", "Skonto-Regeln", "Mass-Update & Sammelaktionen", "SEPA-Datei/Payment-Export", "Inkasso/Statusübergänge"],
        },
        "dashboard/tasks-reminders": {
            "title": "Aufgaben / Erinnerungen · Ausbauplan (branchenübergreifend)",
            "subtitle": "To-dos, Mahnungen, Fälligkeiten, Wiedervorlagen und Rollen-Zuständigkeiten in einem Arbeitskorb.",
            "summary_cards": [
                {"label": "Queue gesamt", "value": str(task_summary['total']), "note": "Aufgaben/Erinnerungen", "icon": "bi-list-task"},
                {"label": "Offen", "value": str(task_summary['open']), "note": "sofort sichtbar", "icon": "bi-inbox"},
                {"label": "Geplant", "value": str(task_summary['planned']), "note": "regel-/zeitbasiert", "icon": "bi-calendar3"},
                {"label": "Hochprio", "value": str(task_summary['high']), "note": "eskalierbar", "icon": "bi-flag"},
                {"label": "Heute/Überfällig", "value": str(task_summary['due_today_or_overdue']), "note": "daily focus", "icon": "bi-alarm"},
                {"label": "Kanban-Lanes", "value": str(len(task_lanes)), "note": "Inbox/Heute/Woche/...", "icon": "bi-kanban"},
            ],
            "views": dashboard_cards['tasks_reminders']['default_views'],
            "filters": ["Status", "Priorität", "Typ", "Quelle-Modul", "Zuständigkeit", "Fälligkeitsfenster", "Mandant", "Projekt/Kunde"],
            "statuses": ["Inbox", "Offen", "Geplant", "In Bearbeitung", "Warten auf Rückmeldung", "Erledigt", "Archiviert"],
            "automations": [
                "Reminder aus OPOS erzeugen",
                "Mahnstufe → Aufgabe + E-Mail-Vorlage",
                "Wiederkehrende Aufgabe nach Intervall",
                "Fälligkeit → Dashboard Alert",
                "Eskalation an Rolle/Team",
                "Sammelübersicht morgens 08:00",
            ],
            "required_fields": ["Titel", "Typ", "Quelle-Modul", "Status", "Priorität", "Fälligkeitslogik", "Zuständigkeit/Rolle", "Mandant"],
            "optional_fields": ["Kunde/Lieferant", "Projekt", "Notizen", "Checkliste", "Benachrichtigungskanal", "SLA", "Abhängigkeiten", "Wiederholung"],
            "branch_presets": dashboard_cards['tasks_reminders']['branch_presets'],
            "table_columns": ["Typ", "Titel", "Quelle", "Bezug", "Fälligkeit", "Priorität", "Nächster Schritt"],
            "table_rows": [
                [q['category'], q['title'], q['source'], q['entity'], q['due_bucket'], q['priority'].title(), q['next_step']]
                for q in task_queue[:10]
            ] or [["—", "Noch keine Queue", "—", "—", "—", "—", "Struktur bereit"]],
            "secondary_blocks": [
                {"title": "Kanban / Arbeitskörbe", "items": [f"{l['label']}: {l['count']}" for l in task_lanes]},
                {"title": "Benachrichtigungskanäle", "items": dashboard_cards['tasks_reminders']['channels']},
                {"title": "Trigger/SLA", "items": dashboard_cards['tasks_reminders']['sla_rules']},
            ],
            "integrations": ["OPOS/Mahnwesen", "Kalender/Termine", "Projekte/Tasks", "E-Mail-Vorlagen", "Automationen", "Dashboard Widgets"],
            "permissions": ["Eigene Aufgaben", "Team-Aufgaben", "Mahnungen auslösen", "Reminder-Regeln ändern", "Audit/Export"],
            "roadmap": ["Checklisten-Templates", "Abhängigkeiten & Sequenzen", "Kalender-2-Wege-Sync", "Mobile Push", "Snooze/Delegieren"],
        },
        "dashboard/recent-activity": {
            "title": "Letzte Aktivitäten · Ausbauplan (Timeline / Audit / Änderungen)",
            "subtitle": "Nachvollziehbare Historie über Module, Benutzer und Änderungen – operativ + compliance-tauglich.",
            "summary_cards": [
                {"label": "Timeline-Events", "value": str(len(activity_rows)), "note": "aktuelle Ansicht", "icon": "bi-clock-history"},
                {"label": "Entitäts-Typen", "value": str(len(entity_mix)), "note": "Mischung aus Modulen", "icon": "bi-diagram-3"},
                {"label": "Audit-Quelle", "value": "Ja" if len(aud) else "Fallback", "note": "AuditEvent bevorzugt", "icon": "bi-shield-check"},
                {"label": "Filtersets", "value": str(len(dashboard_cards['recent_activity']['filters'])), "note": "für Team/Compliance", "icon": "bi-funnel"},
                {"label": "Export", "value": "Plan + Basis", "note": "CSV/JSON/PDF-Log", "icon": "bi-download"},
                {"label": "Mandantenfähig", "value": "Ja", "note": "company_id Scope", "icon": "bi-buildings"},
            ],
            "views": dashboard_cards['recent_activity']['default_views'],
            "filters": dashboard_cards['recent_activity']['filters'],
            "statuses": ["Info", "Erstellt", "Geändert", "Gelöscht", "Verbucht", "Storniert", "Gesperrt", "Warnung"],
            "automations": ["Audit-Alarm bei kritischen Aktionen", "Daily Digest der Änderungen", "Export bei Periodenabschluss", "Benachrichtigung bei Rollen-/Stammdatenänderung"],
            "required_fields": ["Zeitpunkt", "Aktion", "Entität", "Benutzer/Actor", "Mandant", "Quelle-Modul"],
            "optional_fields": ["Vorher/Nachher JSON", "Hash-Chain", "IP/User-Agent", "Kommentar", "Freigabebeleg", "Tags", "Korrelation-ID"],
            "branch_presets": dashboard_cards['recent_activity']['branch_presets'],
            "table_columns": ["Zeit", "Ereignis", "Modul/Entität", "Actor", "Änderungsfelder", "Audit"],
            "table_rows": [
                [r['ts_label'], r['title'], r['entity'], r['meta'], r['changed_fields_text'], r['hash_state']]
                for r in activity_rows[:10]
            ] or [["—", "Noch keine Aktivität", "—", "—", "—", "—"]],
            "secondary_blocks": [
                {"title": "Entitäts-Mix", "items": [f"{e['label']}: {e['count']}" for e in entity_mix] or ["Noch keine Daten"]},
                {"title": "Audit-Funktionen", "items": dashboard_cards['recent_activity']['audit_features']},
                {"title": "Retention / Export", "items": dashboard_cards['recent_activity']['retention']},
            ],
            "integrations": ["Alle Module (CRM, Ausgaben, Geld, Umsatz)", "Periodenabschluss", "Rollen/Rechte", "Exports", "Search / globale Suche"],
            "permissions": ["Eigene Aktivitäten", "Team-Timeline", "Audit-Details", "Export", "Archivzugriff"],
            "roadmap": ["Delta-Viewer (Vorher/Nachher UI)", "Signaturen/Approval-Chain", "Saved Filters", "Anomalie-Hinweise", "Externe Webhooks"],
        },
    }

    return {
        "open_stats": open_stats,
        "dashboard_cards": dashboard_cards,
        "workspace_specs": workspace_specs,
    }


def _build_sales_quotes_plan_data(active_company_id: Optional[int]):
    """Plan + preview data for Phase 2 / Punkt 4 (Angebote) using live quote signals when available."""
    runtime = _build_workspace_runtime_data('sales/quotes', active_company_id) or {}
    rows = list(runtime.get('rows') or [])
    counts = dict(runtime.get('counts') or {})
    status_mix = list(runtime.get('status_mix_rows') or [])
    validity_mix = list(runtime.get('validity_mix_rows') or [])
    customer_mix = list(runtime.get('customer_mix_rows') or [])
    kpis = list(runtime.get('kpi_cards') or [])

    dashboard_card = {
        'summary': {
            'total': int(counts.get('total', 0) or 0),
            'sent': int(counts.get('sent', 0) or 0),
            'accepted': int(counts.get('accepted', 0) or 0),
            'converted': int(counts.get('converted', 0) or 0),
            'expiring_7d': int(counts.get('expiring_7d', 0) or 0),
            'conversion_ready': int(counts.get('conversion_ready', 0) or 0),
            'followup_due': int(counts.get('followup_due', 0) or 0),
            'quality_flagged': int(counts.get('quality_flagged', 0) or 0),
        },
        'status_mix': status_mix,
        'validity_mix': validity_mix,
        'top_rows': rows[:4],
        'default_views': list(runtime.get('default_views') or []),
        'workflow_notes': list(runtime.get('workflow_notes') or []),
        'branch_presets': list(runtime.get('branch_presets') or []),
    }

    def _safe_kpi(i, fallback_label, fallback_value='0', fallback_note=''):
        try:
            c = kpis[i]
            return {
                'label': c.get('label', fallback_label),
                'value': c.get('value', fallback_value),
                'note': c.get('note', fallback_note),
                'icon': c.get('icon', 'bi-dot'),
            }
        except Exception:
            return {'label': fallback_label, 'value': fallback_value, 'note': fallback_note, 'icon': 'bi-dot'}

    workspace_spec = {
        'title': 'Phase 2 · Punkt 4 · Angebote (Angebotsliste & Status) · Workspace-Ausbau',
        'subtitle': 'Branchenneutrale Angebotssteuerung mit Listenansicht, Status-Workflow, Ablauf-/Follow-up-Fokus und Konvertierungsübersicht (Dashboard + Workspace).',
        'summary_cards': [
            _safe_kpi(0, 'Angebote (Filter)'),
            _safe_kpi(1, 'Angebotsvolumen'),
            _safe_kpi(3, 'Konvertiert'),
            _safe_kpi(4, 'Ablauf ≤7 Tage'),
            _safe_kpi(5, 'Rechnungsbereit'),
            _safe_kpi(2, 'Ø Angebotswert'),
        ],
        'views': list(runtime.get('default_views') or ['Liste', 'Pipeline', 'Ablauf-Fokus', 'Konvertierung']),
        'filters': ['Suche', 'Status', 'Gültigkeit', 'Zuständigkeit', 'Sortierung', 'Ansicht'],
        'statuses': ['draft', 'sent', 'accepted', 'declined', 'converted'],
        'entities': ['Angebot', 'Kunde (verknüpft/Freitext)', 'Positionen', 'Konvertierte Rechnung'],
        'automation': ['Ablauf-Erinnerung', 'Follow-up Aufgabenerzeugung', 'Status-Wechsel', 'Konvertierungs-Queue'],
        'exports': ['CSV Angebotsliste', 'Status-/Ablauf-Filter', 'Später: PDF Paket / DATEV-Referenz via Rechnung'],
        'integrations': ['Kunden (CRM)', 'Rechnungen/Umsatz', 'Aufgaben/Erinnerungen', 'Dashboard Widgets'],
        'permissions': ['Eigene Angebote', 'Team-Vertrieb', 'Status ändern', 'Konvertieren', 'Export'],
        'roadmap': ['Kanban-Pipeline', 'Vorlagen & Freigaben', 'Rabatt-/Versionierung', 'E-Signatur/Portal'],
    }

    return {
        'runtime': runtime,
        'dashboard_card': dashboard_card,
        'workspace_spec': workspace_spec,
    }


@bp.get("/dashboard")
@login_required
def dashboard():
    # NOTE: 3D Cockpit is allowed even before onboarding.
    # Portals that require onboarding will redirect inside their frames.
    # Multi‑Mandant: ensure at least one company exists and resolve active company
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    companies = (
        Company.query
        .join(CompanyMember, CompanyMember.company_id == Company.id)
        .filter(CompanyMember.user_id == current_user.id)
        .order_by(Company.created_at.desc())
        .all()
    )
    active_company = Company.query.filter_by(id=active_company_id).first()

    # Keep legacy rows (company_id NULL) visible for backward compatibility
    cust_count = Customer.query.filter(
        Customer.user_id == current_user.id,
        (Customer.company_id == active_company_id) | (Customer.company_id.is_(None)),
    ).count()
    exp_count = Expense.query.filter(
        Expense.user_id == current_user.id,
        (Expense.company_id == active_company_id) | (Expense.company_id.is_(None)),
    ).count()
    tx_count = Transaction.query.filter(
        Transaction.user_id == current_user.id,
        (Transaction.company_id == active_company_id) | (Transaction.company_id.is_(None)),
    ).count()

    # Performance: avoid loading *all* transactions into Python just to compute totals.
    totals = (
        db.session.query(
            func.coalesce(func.sum(case((Transaction.amount > 0, Transaction.amount), else_=0.0)), 0.0),
            func.coalesce(func.sum(case((Transaction.amount < 0, -Transaction.amount), else_=0.0)), 0.0),
        )
        .filter(
            Transaction.user_id == current_user.id,
            (Transaction.company_id == active_company_id) | (Transaction.company_id.is_(None)),
        )
        .first()
    )
    total_income = float((totals[0] if totals else 0.0) or 0.0)
    total_expense = float((totals[1] if totals else 0.0) or 0.0)

    # Premium dashboard: open items, reminders and recent activity (branchenübergreifende Struktur)
    open_items_stats = {
        "receivable_count": 0,
        "receivable_open": 0.0,
        "payable_count": 0,
        "payable_open": 0.0,
        "overdue_count": 0,
        "due_7d_count": 0,
    }
    reminder_items = []
    recent_activity = []

    try:
        open_rows = OpenItem.query.filter(
            OpenItem.user_id == current_user.id,
            (OpenItem.company_id == active_company_id) | (OpenItem.company_id.is_(None)),
            OpenItem.status == "open",
        ).all()
        now_dt = datetime.utcnow()
        today = now_dt.date()
        in_7d = (now_dt + timedelta(days=7)).date()
        for r in open_rows:
            typ = (r.item_type or "receivable").strip()
            amt = float(r.amount_open or 0.0)
            if typ == "payable":
                open_items_stats["payable_count"] += 1
                open_items_stats["payable_open"] += amt
            else:
                open_items_stats["receivable_count"] += 1
                open_items_stats["receivable_open"] += amt
            if r.due_date:
                if r.due_date < today:
                    open_items_stats["overdue_count"] += 1
                elif today <= r.due_date <= in_7d:
                    open_items_stats["due_7d_count"] += 1

        # Reminder seeds (fallback-friendly; can later be replaced by a real task table)
        reminder_items = [
            {"title": "Offene Posten prüfen", "meta": f"{open_items_stats['overdue_count']} überfällig · {open_items_stats['due_7d_count']} in 7 Tagen", "level": "warn" if open_items_stats['overdue_count'] else "info"},
            {"title": "Bankabgleich", "meta": "Nicht zugeordnete Bewegungen im Geld-Modul prüfen", "level": "info"},
            {"title": "Beleg-Inbox aufräumen", "meta": "Uploads & OCR-Vorschläge sichten (Platzhalterstruktur vorbereitet)", "level": "info"},
            {"title": "Wiederkehrende Rechnungen / Ausgaben", "meta": "Module angelegt (provisorisch) – später aktivierbar", "level": "muted"},
        ]
    except Exception:
        pass

    try:
        # Audit-Events bevorzugen, falls vorhanden
        aud = AuditEvent.query.filter(
            AuditEvent.user_id == current_user.id,
            (AuditEvent.company_id == active_company_id) | (AuditEvent.company_id.is_(None)),
        ).order_by(AuditEvent.created_at.desc()).limit(8).all()
        for a in aud:
            recent_activity.append({
                "ts": a.created_at,
                "title": f"{(a.action or 'event').title()} · {(a.entity_type or 'Objekt')}",
                "meta": (a.actor or current_user.email or 'System'),
                "icon": "bi-shield-check",
            })
    except Exception:
        recent_activity = []

    if len(recent_activity) < 8:
        try:
            samples = []
            for c in Customer.query.filter(
                Customer.user_id == current_user.id,
                (Customer.company_id == active_company_id) | (Customer.company_id.is_(None)),
            ).order_by(Customer.created_at.desc()).limit(3).all():
                samples.append((c.created_at, {"ts": c.created_at, "title": f"Kunde angelegt: {c.name or '—'}", "meta": "CRM", "icon": "bi-people"}))
            for e in Expense.query.filter(
                Expense.user_id == current_user.id,
                (Expense.company_id == active_company_id) | (Expense.company_id.is_(None)),
            ).order_by(Expense.created_at.desc()).limit(3).all():
                samples.append((e.created_at, {"ts": e.created_at, "title": f"Ausgabe erfasst: {getattr(e, 'vendor', '') or getattr(e, 'category', '') or 'Ausgabe'}", "meta": "Ausgaben", "icon": "bi-receipt"}))
            for t in Transaction.query.filter(
                Transaction.user_id == current_user.id,
                (Transaction.company_id == active_company_id) | (Transaction.company_id.is_(None)),
            ).order_by(Transaction.created_at.desc()).limit(4).all():
                samples.append((t.created_at, {"ts": t.created_at, "title": f"Transaktion: {float(t.amount or 0):,.2f} EUR".replace(',', 'X').replace('.', ',').replace('X', '.'), "meta": (getattr(t, 'description', '') or 'Geld'), "icon": "bi-cash-coin"}))
            samples.sort(key=lambda x: x[0] or datetime.utcnow(), reverse=True)
            for _, row in samples:
                if len(recent_activity) >= 8:
                    break
                recent_activity.append(row)
        except Exception:
            pass

    premium_dashboard_blocks = {
        "widget_blueprint": [
            "Umsatz heute", "Umsatz Monat", "Umsatz Jahr",
            "Ausgaben heute", "Ausgaben Monat", "Ausgaben Jahr",
            "Gewinn / Marge", "Offene Rechnungen", "Offene Verbindlichkeiten",
            "Cashflow", "Top-Kunden", "Top-Ausgabenkategorien",
            "Termine heute", "To-dos", "Mahnungen", "Fälligkeiten"
        ],
        "module_links": [
            {"title": "Vertrieb / Einnahmen", "url": url_for('main.workspace_os', section='sales')},
            {"title": "Einkauf / Ausgaben", "url": url_for('main.workspace_os', section='purchases')},
            {"title": "Finanzen / Buchhaltung", "url": url_for('main.workspace_os', section='finance')},
            {"title": "Projekte / Arbeit", "url": url_for('main.workspace_os', section='work')},
        ],
    }

    dashboard_ops_plan = _build_dashboard_ops_plan_data(active_company_id)
    try:
        sales_quotes_plan = _build_sales_quotes_plan_data(active_company_id)
    except Exception:
        sales_quotes_plan = None

    return render_template(
        "dashboard.html",
        user=current_user,
        companies=companies,
        active_company=active_company,
        active_company_id=active_company_id,
        cust_count=cust_count,
        exp_count=exp_count,
        tx_count=tx_count,
        total_income=total_income,
        total_expense=total_expense,
        open_items_stats=open_items_stats,
        reminder_items=reminder_items,
        recent_activity=recent_activity,
        premium_dashboard_blocks=premium_dashboard_blocks,
        dashboard_ops_plan=dashboard_ops_plan,
        sales_quotes_plan=sales_quotes_plan,
    )


@bp.get("/dashboard/open-items")
@login_required
def dashboard_open_items():
    # Externe Vollseiten-Ansicht für Workspace Phase 1 / Punkt 1 (OPOS)
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    companies = (
        Company.query
        .join(CompanyMember, CompanyMember.company_id == Company.id)
        .filter(CompanyMember.user_id == current_user.id)
        .order_by(Company.created_at.desc())
        .all()
    )
    active_company = Company.query.filter_by(id=active_company_id).first()

    sections, flat, by_code, stats = _premium_sections_with_urls()
    active_page = dict(by_code.get("dashboard/open-items") or {})
    workspace_runtime_data = _build_workspace_runtime_data("dashboard/open-items", active_company_id)

    return render_template(
        "dashboard_open_items.html",
        user=current_user,
        companies=companies,
        active_company=active_company,
        active_company_id=active_company_id,
        sections=sections,
        flat_pages=flat,
        structure_stats=stats,
        active_page=active_page,
        active_page_code="dashboard/open-items",
        workspace_runtime_data=workspace_runtime_data,
        csrf_token=ensure_csrf_token(),
    )


@bp.get("/dashboard/tasks-reminders")
@login_required
def dashboard_tasks_reminders():
    # Externe Vollseiten-Ansicht für Workspace Phase 1 / Punkt 2 (Tasks / Erinnerungen)
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    companies = (
        Company.query
        .join(CompanyMember, CompanyMember.company_id == Company.id)
        .filter(CompanyMember.user_id == current_user.id)
        .order_by(Company.created_at.desc())
        .all()
    )
    active_company = Company.query.filter_by(id=active_company_id).first()

    sections, flat, by_code, stats = _premium_sections_with_urls()
    active_page = dict(by_code.get("dashboard/tasks-reminders") or {})
    workspace_runtime_data = _build_workspace_runtime_data("dashboard/tasks-reminders", active_company_id)

    return render_template(
        "dashboard_tasks_reminders.html",
        user=current_user,
        companies=companies,
        active_company=active_company,
        active_company_id=active_company_id,
        sections=sections,
        flat_pages=flat,
        structure_stats=stats,
        active_page=active_page,
        active_page_code="dashboard/tasks-reminders",
        workspace_runtime_data=workspace_runtime_data,
        csrf_token=ensure_csrf_token(),
    )


@bp.get("/dashboard/recent-activity")
@login_required
def dashboard_recent_activity():
    # Externe Vollseiten-Ansicht für Workspace Phase 1 / Punkt 3 (Letzte Aktivitäten / Audit)
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    companies = (
        Company.query
        .join(CompanyMember, CompanyMember.company_id == Company.id)
        .filter(CompanyMember.user_id == current_user.id)
        .order_by(Company.created_at.desc())
        .all()
    )
    active_company = Company.query.filter_by(id=active_company_id).first()

    sections, flat, by_code, stats = _premium_sections_with_urls()
    active_page = dict(by_code.get("dashboard/recent-activity") or {})
    workspace_runtime_data = _build_workspace_runtime_data("dashboard/recent-activity", active_company_id)

    return render_template(
        "dashboard_recent_activity.html",
        user=current_user,
        companies=companies,
        active_company=active_company,
        active_company_id=active_company_id,
        sections=sections,
        flat_pages=flat,
        structure_stats=stats,
        active_page=active_page,
        active_page_code="dashboard/recent-activity",
        workspace_runtime_data=workspace_runtime_data,
        csrf_token=ensure_csrf_token(),
    )



@bp.get("/dashboard/quotes")
@login_required
def dashboard_quotes():
    # Externe Vollseiten-Ansicht für Workspace Phase 2 / Punkt 4 (Angebote)
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    companies = (
        Company.query
        .join(CompanyMember, CompanyMember.company_id == Company.id)
        .filter(CompanyMember.user_id == current_user.id)
        .order_by(Company.created_at.desc())
        .all()
    )
    active_company = Company.query.filter_by(id=active_company_id).first()

    sections, flat, by_code, stats = _premium_sections_with_urls()
    active_page = dict(by_code.get("sales/quotes") or {})
    workspace_runtime_data = _build_workspace_runtime_data("sales/quotes", active_company_id)

    return render_template(
        "dashboard_quotes.html",
        user=current_user,
        companies=companies,
        active_company=active_company,
        active_company_id=active_company_id,
        sections=sections,
        flat_pages=flat,
        structure_stats=stats,
        active_page=active_page,
        active_page_code="sales/quotes",
        workspace_runtime_data=workspace_runtime_data,
        csrf_token=ensure_csrf_token(),
    )




# ===== Quotes: Detail / Edit / PDF / Convert (Priority 1: Angebot -> Rechnung) =====

def _recalc_lines(items: list[dict]) -> tuple[list[dict], float, float, float]:
    norm = []
    for it in (items or []):
        try:
            desc = (it.get("description") or "").strip()
            if not desc:
                continue
            qty = float(it.get("qty") or 0) or 1.0
            unit = float(it.get("unit_price_net") or 0.0) or 0.0
            vr = float(it.get("vat_rate") or 0.0)
            cat = (it.get("category") or "").strip()[:120]
            net = qty * unit
            vat = net * (vr / 100.0)
            gross = net + vat
            norm.append({
                "description": desc[:255],
                "category": cat,
                "qty": qty,
                "unit_price_net": unit,
                "vat_rate": vr,
                "net": net,
                "vat": vat,
                "gross": gross,
            })
        except Exception:
            continue
    net_total = float(sum(x["net"] for x in norm))
    vat_total = float(sum(x["vat"] for x in norm))
    gross_total = float(sum(x["gross"] for x in norm))
    return norm, net_total, vat_total, gross_total


@bp.get("/quote/<int:quote_id>")
@login_required
def quote_detail(quote_id: int):
    if not current_user.is_onboarded:
        return _redir_top("main.onboarding")
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import QuoteEvent, SalesOrder

    q = Quote.query.filter(*_workspace_scope_filter(Quote, active_company_id), Quote.id == quote_id).first()
    if not q:
        abort(404)

    companies = (
        Company.query
        .join(CompanyMember, CompanyMember.company_id == Company.id)
        .filter(CompanyMember.user_id == current_user.id)
        .order_by(Company.created_at.desc())
        .all()
    )
    active_company = Company.query.filter_by(id=active_company_id).first()

    customers = Customer.query.filter_by(user_id=current_user.id).order_by(Customer.created_at.desc()).limit(500).all()
    items = QuoteItem.query.filter_by(quote_id=q.id).order_by(QuoteItem.id.asc()).all()
    history = QuoteEvent.query.filter_by(quote_id=q.id).order_by(QuoteEvent.created_at.desc(), QuoteEvent.id.desc()).limit(12).all()
    linked_orders = SalesOrder.query.filter(*_workspace_scope_filter(SalesOrder, active_company_id), SalesOrder.source_quote_id == q.id).order_by(SalesOrder.created_at.desc()).all()

    order_rows = []
    for o in linked_orders:
        try:
            completion = 0
            if float(getattr(o, 'gross_total', 0.0) or 0.0) > 0:
                completion = int(round((float(getattr(o, 'invoiced_gross_total', 0.0) or 0.0) / float(getattr(o, 'gross_total', 0.0) or 1.0)) * 100))
            order_rows.append({
                'id': int(o.id),
                'order_no': (o.order_no or '').strip() or f'AUF-{o.id}',
                'status': _order_status_label(getattr(o, 'status', 'open')),
                'status_key': (getattr(o, 'status', 'open') or 'open'),
                'gross_total_fmt': _fmt_eur_compact(float(getattr(o, 'gross_total', 0.0) or 0.0)),
                'invoiced_gross_fmt': _fmt_eur_compact(float(getattr(o, 'invoiced_gross_total', 0.0) or 0.0)),
                'completion_pct': max(0, min(100, completion)),
            })
        except Exception:
            continue

    history_rows = [{
        'title': (h.title or '').strip() or 'Ereignis',
        'body': (h.body or '').strip(),
        'event_type': (h.event_type or 'update'),
        'actor': (h.actor or '').strip() or 'System',
        'created_at': h.created_at,
        'created_label': h.created_at.strftime('%d.%m.%Y %H:%M') if getattr(h, 'created_at', None) else '—',
    } for h in history]

    return render_template(
        "quote_detail.html",
        user=current_user,
        companies=companies,
        active_company=active_company,
        active_company_id=active_company_id,
        quote=q,
        customers=customers,
        items=items,
        order_rows=order_rows,
        history_rows=history_rows,
        items_payload=[{'description':x.description,'category':x.category,'qty':x.qty,'unit_price_net':x.unit_price_net,'vat_rate':x.vat_rate} for x in (items or [])],
        csrf_token=ensure_csrf_token(),
    )


@bp.post("/quote/<int:quote_id>/save")
@login_required
def quote_save(quote_id: int):
    if not current_user.is_onboarded:
        return _redir_top("main.onboarding")
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    q = Quote.query.filter(*_workspace_scope_filter(Quote, active_company_id), Quote.id == quote_id).first()
    if not q:
        abort(404)

    import json
    items_json = (request.form.get("items_json") or "[]").strip()
    try:
        items_in = json.loads(items_json)
    except Exception:
        items_in = []

    norm, net_total, vat_total, gross_total = _recalc_lines(items_in)
    if not norm:
        flash("Bitte mindestens eine Position angeben.", "warning")
        return _redir("main.quote_detail", quote_id=quote_id)

    before_status = (q.status or 'draft').strip().lower()
    before_total = float(getattr(q, 'gross_total', 0.0) or 0.0)
    before_valid_until = q.valid_until

    q.quote_no = (request.form.get("quote_no") or q.quote_no or "").strip()[:80] or (q.quote_no or "")
    q.quote_date = _parse_date(request.form.get("quote_date")) or q.quote_date
    q.valid_until = _parse_date(request.form.get("valid_until"))
    q.currency = (request.form.get("currency") or q.currency or "EUR").strip().upper()[:10] or "EUR"

    new_status = (request.form.get("status") or q.status or "draft").strip().lower()
    if new_status not in {"draft","sent","accepted","declined","converted"}:
        new_status = q.status or "draft"
    q.status = new_status

    try:
        cid = int(request.form.get("customer_id") or 0)
    except Exception:
        cid = 0
    if cid > 0:
        c = Customer.query.filter_by(id=cid, user_id=current_user.id).first()
        if c:
            q.customer_id = c.id
            q.customer_name = (c.name or "").strip()[:160]
            q.customer_email = (c.email or "").strip()[:255]
            q.customer_phone = (c.phone or "").strip()[:80]
            q.customer_address = (getattr(c, "address", "") or "").strip()[:255]
    else:
        q.customer_id = None
        q.customer_name = (request.form.get("customer_name") or q.customer_name or "").strip()[:160]
        q.customer_email = (request.form.get("customer_email") or q.customer_email or "").strip()[:255]
        q.customer_phone = (request.form.get("customer_phone") or q.customer_phone or "").strip()[:80]
        q.customer_address = (request.form.get("customer_address") or q.customer_address or "").strip()[:255]

    q.tax_mode = (request.form.get("tax_mode") or q.tax_mode or "standard").strip()[:20] or "standard"
    if q.tax_mode not in ("standard","small_business","reverse_charge","eu_b2b","export"):
        q.tax_mode = "standard"

    q.notes = (request.form.get("notes") or "").strip()
    q.net_total = net_total
    q.vat_total = vat_total
    q.gross_total = gross_total

    QuoteItem.query.filter_by(quote_id=q.id).delete()
    for it in norm:
        db.session.add(QuoteItem(
            quote_id=q.id,
            description=it["description"],
            category=it["category"],
            qty=it["qty"],
            unit_price_net=it["unit_price_net"],
            vat_rate=it["vat_rate"],
            net=it["net"],
            vat=it["vat"],
            gross=it["gross"],
        ))

    change_bits = []
    if before_status != new_status:
        change_bits.append(f'Status: {_quote_status_label(before_status)} → {_quote_status_label(new_status)}')
    if round(before_total, 2) != round(float(gross_total or 0.0), 2):
        change_bits.append(f'Gesamt: {_fmt_eur_compact(before_total)} → {_fmt_eur_compact(gross_total)}')
    if before_valid_until != q.valid_until:
        old_v = before_valid_until.strftime('%d.%m.%Y') if before_valid_until else '—'
        new_v = q.valid_until.strftime('%d.%m.%Y') if q.valid_until else '—'
        change_bits.append(f'Gültig bis: {old_v} → {new_v}')
    if not change_bits:
        change_bits.append('Header und Positionen aktualisiert.')
    _append_quote_event(q.id, 'update', 'Angebot gespeichert', ' · '.join(change_bits))

    db.session.commit()
    flash("Angebot gespeichert.", "success")
    return _redir("main.quote_detail", quote_id=q.id)


@bp.post("/quote/<int:quote_id>/convert-to-order")
@login_required
def quote_convert_to_order(quote_id: int):
    if not current_user.is_onboarded:
        return _redir_top("main.onboarding")
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import SalesOrder, SalesOrderItem

    q = Quote.query.filter(*_workspace_scope_filter(Quote, active_company_id), Quote.id == quote_id).first()
    if not q:
        abort(404)

    items = QuoteItem.query.filter_by(quote_id=q.id).order_by(QuoteItem.id.asc()).all()
    if not items:
        flash("Keine Positionen im Angebot vorhanden.", "warning")
        return _redir("main.quote_detail", quote_id=q.id)

    order_no = (request.form.get('order_no') or '').strip()
    if not order_no:
        order_no = generate_number(db.session, active_company_id, 'sales_order', when=_parse_date(request.form.get('order_date')) or datetime.utcnow().date())

    order = SalesOrder(
        user_id=current_user.id,
        company_id=active_company_id,
        order_no=order_no[:80],
        order_date=_parse_date(request.form.get('order_date')) or datetime.utcnow().date(),
        source_quote_id=q.id,
        customer_id=getattr(q, 'customer_id', None),
        customer_name=(getattr(q, 'customer_name', '') or '')[:160],
        customer_address=(getattr(q, 'customer_address', '') or '')[:255],
        customer_email=(getattr(q, 'customer_email', '') or '')[:255],
        customer_phone=(getattr(q, 'customer_phone', '') or '')[:80],
        currency=(getattr(q, 'currency', '') or 'EUR')[:10],
        status='open',
        tax_mode=(getattr(q, 'tax_mode', '') or 'standard')[:20],
        notes=(request.form.get('order_notes') or getattr(q, 'notes', '') or '').strip(),
        net_total=float(getattr(q, 'net_total', 0.0) or 0.0),
        vat_total=float(getattr(q, 'vat_total', 0.0) or 0.0),
        gross_total=float(getattr(q, 'gross_total', 0.0) or 0.0),
    )
    db.session.add(order)
    db.session.flush()

    for it in items:
        db.session.add(SalesOrderItem(
            order_id=order.id,
            source_quote_item_id=int(getattr(it, 'id', 0) or 0) or None,
            description=(getattr(it, 'description', '') or '')[:255],
            category=(getattr(it, 'category', '') or '')[:120],
            item_type='service',
            qty_ordered=float(getattr(it, 'qty', 0.0) or 0.0),
            qty_invoiced=0.0,
            unit_price_net=float(getattr(it, 'unit_price_net', 0.0) or 0.0),
            vat_rate=float(getattr(it, 'vat_rate', 0.0) or 0.0),
            net=float(getattr(it, 'net', 0.0) or 0.0),
            vat=float(getattr(it, 'vat', 0.0) or 0.0),
            gross=float(getattr(it, 'gross', 0.0) or 0.0),
        ))

    _append_quote_event(q.id, 'conversion', 'Auftrag erstellt', f'Auftrag {order.order_no} aus Angebot {q.quote_no}.')
    _append_order_event(order.id, 'create', 'Auftrag angelegt', f'Aus Angebot {q.quote_no} übernommen.')
    db.session.commit()
    flash(f"Auftrag erstellt: {order.order_no}", "success")
    return _redir("main.sales_order_detail", order_id=order.id)


@bp.post("/quote/<int:quote_id>/convert")
@login_required
def quote_convert_to_invoice(quote_id: int):
    """Convert a quote into an invoice (server-side), then redirect to invoice detail."""
    if not current_user.is_onboarded:
        return _redir_top("main.onboarding")
    validate_csrf()
    from datetime import timedelta
    from .models import CustomerBillingProfile, CustomerTaxProfile, CustomerAddress
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    q = Quote.query.filter(*_workspace_scope_filter(Quote, active_company_id), Quote.id == quote_id).first()
    if not q:
        abort(404)

    if getattr(q, "converted_invoice_id", None):
        flash("Dieses Angebot wurde bereits konvertiert.", "info")
        return _redir("main.invoice_detail", invoice_id=int(q.converted_invoice_id))

    its = QuoteItem.query.filter_by(quote_id=q.id).order_by(QuoteItem.id.asc()).all()
    if not its:
        flash("Keine Positionen vorhanden.", "warning")
        return _redir("main.quote_detail", quote_id=q.id)

    inv_no = (request.form.get("invoice_no") or "").strip()
    if not inv_no:
        inv_no = generate_number(db.session, active_company_id, 'invoice', when=_parse_date(request.form.get("invoice_date")) or datetime.utcnow().date())

    inv_date = _parse_date(request.form.get("invoice_date")) or datetime.utcnow().date()

    due = None
    c = Customer.query.filter_by(id=int(q.customer_id or 0), user_id=current_user.id).first() if q.customer_id else None
    bp = CustomerBillingProfile.query.filter_by(customer_id=int(c.id)).first() if c else None
    if bp and int(bp.payment_terms_days or 0) > 0:
        try:
            due = inv_date + timedelta(days=int(bp.payment_terms_days or 0))
        except Exception:
            due = None

    addr = (getattr(q, "customer_address", "") or "").strip()
    if c and not addr:
        try:
            a = (
                CustomerAddress.query.filter_by(customer_id=c.id, is_default_billing=True)
                .order_by(CustomerAddress.created_at.desc()).first()
            )
            if a:
                addr = ", ".join([x for x in [a.line1, a.line2, f"{a.postal_code} {a.city}".strip(), a.country] if x])
        except Exception:
            addr = (getattr(c, "address", "") or "").strip()

    tp = CustomerTaxProfile.query.filter_by(customer_id=int(c.id)).first() if c else None
    buyer_scheme = (getattr(tp, "buyer_endpoint_scheme", "") or "EM")[:10]
    buyer_id = (getattr(tp, "buyer_endpoint_id", "") or "")[:255]
    buyer_ref = (getattr(tp, "buyer_reference", "") or "")[:80]

    inv = Invoice(
        user_id=current_user.id,
        company_id=active_company_id,
        invoice_no=inv_no[:80],
        invoice_date=inv_date,
        due_date=due,
        customer_name=(getattr(q, 'customer_name', '') or '').strip()[:160],
        customer_address=(addr or '')[:255],
        customer_email=(getattr(q, 'customer_email', '') or '').strip()[:255],
        customer_phone=(getattr(q, 'customer_phone', '') or '').strip()[:80],
        buyer_endpoint_scheme=buyer_scheme,
        buyer_endpoint_id=buyer_id,
        buyer_reference=buyer_ref,
        currency=(getattr(q, 'currency', '') or 'EUR').strip()[:10] or 'EUR',
        net_total=float(getattr(q, 'net_total', 0.0) or 0.0),
        vat_total=float(getattr(q, 'vat_total', 0.0) or 0.0),
        gross_total=float(getattr(q, 'gross_total', 0.0) or 0.0),
        status='open',
        tax_mode=(getattr(q, 'tax_mode', '') or 'standard')[:20],
        notes=(f"Konvertiert aus Angebot {getattr(q,'quote_no','') or ''}.\n\n" + (getattr(q,'notes','') or '')).strip(),
    )
    db.session.add(inv)
    db.session.flush()

    for it in its:
        db.session.add(InvoiceItem(
            invoice_id=inv.id,
            description=(getattr(it, 'description', '') or '')[:255],
            category=(getattr(it, 'category', '') or '')[:120],
            qty=float(getattr(it, 'qty', 0.0) or 0.0),
            unit_price_net=float(getattr(it, 'unit_price_net', 0.0) or 0.0),
            vat_rate=float(getattr(it, 'vat_rate', 0.0) or 0.0),
            net=float(getattr(it, 'net', 0.0) or 0.0),
            vat=float(getattr(it, 'vat', 0.0) or 0.0),
            gross=float(getattr(it, 'gross', 0.0) or 0.0),
            item_type='service',
        ))

    q.status = 'converted'
    q.converted_invoice_id = inv.id
    _append_quote_event(q.id, 'conversion', 'In Rechnung umgewandelt', f'Rechnung {inv.invoice_no} erstellt.')
    db.session.commit()

    flash(f"Angebot konvertiert → Rechnung {inv.invoice_no}", "success")
    return _redir("main.invoice_detail", invoice_id=inv.id)


@bp.get("/quote/<int:quote_id>/pdf")
@login_required
def quote_pdf(quote_id: int):
    """Download quote PDF (Offer / Angebot)."""
    from io import BytesIO
    from flask import send_file
    from types import SimpleNamespace
    from .models import Company, CompanyInvoiceProfile
    from .pdf_invoice import IssuerProfile, render_invoice_pdf

    if not current_user.is_onboarded:
        return _redir_top("main.onboarding")
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    q = Quote.query.filter(*_workspace_scope_filter(Quote, active_company_id), Quote.id == quote_id).first()
    if not q:
        abort(404)

    items = QuoteItem.query.filter_by(quote_id=q.id).order_by(QuoteItem.id.asc()).all()

    comp = Company.query.filter_by(id=active_company_id).first()
    prof = CompanyInvoiceProfile.query.filter_by(company_id=active_company_id).first()
    issuer = IssuerProfile(
        company_name=(getattr(comp, 'name', '') or getattr(current_user, 'company_name', '') or '').strip(),
        company_address=(getattr(prof, 'issuer_address', '') or '').strip(),
        vat_id=(getattr(prof, 'issuer_vat_id', '') or '').strip(),
        tax_number=(getattr(prof, 'issuer_tax_number', '') or '').strip(),
        issuer_email=(getattr(prof, 'issuer_email', '') or '').strip(),
        issuer_phone=(getattr(prof, 'issuer_phone', '') or '').strip(),
        bank_name=(getattr(prof, 'bank_name', '') or '').strip(),
        iban=(getattr(prof, 'iban', '') or '').strip(),
        bic=(getattr(prof, 'bic', '') or '').strip(),
        payment_terms_days=int(getattr(prof, 'payment_terms_days', 14) or 14),
        footer_text=(getattr(prof, 'footer_text', '') or '').strip(),
        small_business=(getattr(q, 'tax_mode', '') == 'small_business'),
        small_business_note=(getattr(prof, 'small_business_note', '') or '').strip(),
    )

    adapter = SimpleNamespace(
        invoice_no=(getattr(q,'quote_no','') or ''),
        invoice_date=getattr(q,'quote_date', None),
        service_date=None,
        due_date=getattr(q,'valid_until', None),
        customer_name=(getattr(q,'customer_name','') or ''),
        customer_address=(getattr(q,'customer_address','') or ''),
        customer_email=(getattr(q,'customer_email','') or ''),
        customer_phone=(getattr(q,'customer_phone','') or ''),
        currency=(getattr(q,'currency','') or 'EUR'),
        net_total=float(getattr(q,'net_total',0.0) or 0.0),
        vat_total=float(getattr(q,'vat_total',0.0) or 0.0),
        gross_total=float(getattr(q,'gross_total',0.0) or 0.0),
        tax_mode=(getattr(q,'tax_mode','') or 'standard'),
        is_small_amount=False,
    )
    pdf_bytes = render_invoice_pdf(invoice=adapter, items=items, issuer=issuer, is_draft=(getattr(q,'status','draft')!='converted'), document_label="Angebot")
    return send_file(BytesIO(pdf_bytes), mimetype='application/pdf', as_attachment=True, download_name=f"{getattr(q,'quote_no','angebot') or 'angebot'}.pdf")


# ===== Invoice detail + Credit note (Gutschrift) =====

@bp.get("/invoice/<int:invoice_id>/view")
@login_required
def invoice_detail(invoice_id: int):
    if not current_user.is_onboarded:
        return _redir_top("main.onboarding")
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import InvoicePayment, SalesOrderInvoiceLink, SalesOrder, InvoiceReminder, InvoiceInstallment, OpenItem

    inv = Invoice.query.filter(*_workspace_scope_filter(Invoice, active_company_id), Invoice.id == invoice_id).first()
    if not inv:
        abort(404)

    companies = (
        Company.query
        .join(CompanyMember, CompanyMember.company_id == Company.id)
        .filter(CompanyMember.user_id == current_user.id)
        .order_by(Company.created_at.desc())
        .all()
    )
    active_company = Company.query.filter_by(id=active_company_id).first()

    items = InvoiceItem.query.filter_by(invoice_id=inv.id).order_by(InvoiceItem.id.asc()).all()
    payments = InvoicePayment.query.filter_by(invoice_id=inv.id).order_by(InvoicePayment.date.desc().nullslast(), InvoicePayment.id.desc()).all()
    reminders = InvoiceReminder.query.filter_by(invoice_id=inv.id).order_by(InvoiceReminder.created_at.desc(), InvoiceReminder.id.desc()).all()
    installments = InvoiceInstallment.query.filter_by(invoice_id=inv.id).order_by(InvoiceInstallment.due_date.asc().nullslast(), InvoiceInstallment.id.asc()).all()
    credit_notes = Invoice.query.filter(*_workspace_scope_filter(Invoice, active_company_id), Invoice.doc_type == 'credit', Invoice.original_invoice_id == inv.id).order_by(Invoice.invoice_date.desc().nullslast(), Invoice.id.desc()).all() if (getattr(inv, 'doc_type', 'invoice') or 'invoice') != 'credit' else []
    orig_invoice = Invoice.query.filter(*_workspace_scope_filter(Invoice, active_company_id), Invoice.id == int(getattr(inv, 'original_invoice_id', 0) or 0)).first() if getattr(inv, 'original_invoice_id', None) else None
    open_item = OpenItem.query.filter_by(id=int(getattr(inv, 'open_item_id', 0) or 0), user_id=current_user.id, company_id=active_company_id).first() if getattr(inv, 'open_item_id', None) else None

    links = SalesOrderInvoiceLink.query.filter_by(invoice_id=inv.id).all()
    order_ids = [int(x.order_id) for x in links]
    orders_by = {int(o.id): o for o in SalesOrder.query.filter(*_workspace_scope_filter(SalesOrder, active_company_id), SalesOrder.id.in_(order_ids)).all()} if order_ids else {}

    order_links = []
    quote_ids = []
    for link in links:
        o = orders_by.get(int(link.order_id))
        if not o:
            continue
        sqid = int(getattr(o, 'source_quote_id', 0) or 0)
        if sqid > 0:
            quote_ids.append(sqid)
        order_links.append({
            'id': int(o.id),
            'order_no': (o.order_no or '').strip() or f'AUF-{o.id}',
            'status_label': _order_status_label(getattr(o, 'status', 'open')),
            'amount_fmt': _fmt_eur_compact(float(getattr(link, 'invoice_amount_gross', 0.0) or 0.0)),
            'percent': int(round(float(getattr(link, 'billed_percent', 0.0) or 0.0))),
            'source_quote_id': sqid or None,
        })

    quotes_by = {int(q.id): q for q in Quote.query.filter(*_workspace_scope_filter(Quote, active_company_id), Quote.id.in_(quote_ids)).all()} if quote_ids else {}
    quote_links = []
    for qid in sorted(set(quote_ids)):
        q = quotes_by.get(int(qid))
        if not q:
            continue
        quote_links.append({
            'id': int(q.id),
            'quote_no': (getattr(q, 'quote_no', '') or '').strip() or f'ANG-{int(q.id)}',
            'status_label': _quote_status_label(getattr(q, 'status', 'draft')),
            'gross_total_fmt': _fmt_eur_compact(float(getattr(q, 'gross_total', 0.0) or 0.0)),
        })

    credited_total = sum(float(getattr(x, 'gross_total', 0.0) or 0.0) for x in credit_notes)
    paid_total = sum(float(getattr(x, 'amount', 0.0) or 0.0) for x in payments)
    open_total = max(0.0, float(getattr(inv, 'gross_total', 0.0) or 0.0) - paid_total - abs(float(credited_total or 0.0)))
    payment_pct = int(round((paid_total / float(getattr(inv, 'gross_total', 0.0) or 1.0)) * 100)) if float(getattr(inv, 'gross_total', 0.0) or 0.0) > 0 else 0
    due_date = getattr(inv, 'due_date', None)
    today = datetime.utcnow().date()
    days_to_due = (due_date - today).days if due_date else None
    is_overdue = bool(days_to_due is not None and days_to_due < 0 and open_total > 0.009)
    reminder_stage = max([int(getattr(r, 'stage', 0) or 0) for r in reminders] or [0])
    next_action = 'Abgeschlossen'
    if (getattr(inv, 'status', 'open') or 'open') == 'draft':
        next_action = 'Rechnung finalisieren und versenden'
    elif open_total <= 0.009:
        next_action = 'Keine Aktion offen – Zahlung abgeschlossen'
    elif is_overdue and reminder_stage <= 0:
        next_action = 'Mahnstufe 1 vorbereiten oder Zahlung manuell nachfassen'
    elif is_overdue:
        next_action = f'Mahnstufe {min(3, reminder_stage + 1)} vorbereiten / Eskalation prüfen'
    elif paid_total > 0:
        next_action = 'Restzahlung verfolgen und Zahlungseingänge abgleichen'
    else:
        next_action = 'Zahlungseingang beobachten oder Teilzahlung erfassen'

    workflow_steps = []
    if quote_links:
        workflow_steps.append({'label': 'Angebot', 'state': 'done', 'note': quote_links[0]['quote_no']})
    if order_links:
        workflow_steps.append({'label': 'Auftrag', 'state': 'done', 'note': order_links[0]['order_no']})
    workflow_steps.extend([
        {'label': 'Rechnung', 'state': 'done' if (getattr(inv, 'status', 'open') or 'open') != 'draft' else 'current', 'note': (getattr(inv, 'invoice_no', '') or '').strip() or f'RE-{int(inv.id)}'},
        {'label': 'Zahlung', 'state': 'done' if open_total <= 0.009 else ('current' if paid_total > 0 else 'todo'), 'note': f'{payment_pct}% bezahlt'},
        {'label': 'Mahnung', 'state': 'done' if reminder_stage > 0 else ('current' if is_overdue and open_total > 0.009 else 'todo'), 'note': f'Stufe {int(reminder_stage)}' if reminder_stage > 0 else ('überfällig' if is_overdue else 'noch nicht aktiv')},
    ])

    reminder_rows = [{
        'stage': int(getattr(r, 'stage', 0) or 0),
        'channel': (getattr(r, 'channel', '') or 'internal').strip(),
        'note': (getattr(r, 'note', '') or '').strip(),
        'created_label': getattr(r, 'created_at', None).strftime('%d.%m.%Y %H:%M') if getattr(r, 'created_at', None) else '—',
    } for r in reminders]
    installment_rows = [{
        'amount_fmt': _fmt_eur_compact(float(getattr(it, 'amount', 0.0) or 0.0)),
        'due_label': getattr(it, 'due_date', None).strftime('%d.%m.%Y') if getattr(it, 'due_date', None) else '—',
        'status': (getattr(it, 'status', 'open') or 'open').strip(),
        'paid_amount_fmt': _fmt_eur_compact(float(getattr(it, 'paid_amount', 0.0) or 0.0)),
    } for it in installments]

    return render_template(
        "invoice_detail.html",
        user=current_user,
        companies=companies,
        active_company=active_company,
        active_company_id=active_company_id,
        invoice=inv,
        items=items,
        payments=payments,
        order_links=order_links,
        quote_links=quote_links,
        credit_notes=credit_notes,
        original_invoice=orig_invoice,
        credited_total=credited_total,
        paid_total=paid_total,
        open_total=open_total,
        payment_pct=payment_pct,
        due_date=due_date,
        days_to_due=days_to_due,
        is_overdue=is_overdue,
        reminder_stage=reminder_stage,
        next_action=next_action,
        workflow_steps=workflow_steps,
        reminder_rows=reminder_rows,
        installment_rows=installment_rows,
        open_item=open_item,
        items_payload=[{'description':x.description,'category':x.category,'qty':x.qty,'unit_price_net':x.unit_price_net,'vat_rate':x.vat_rate} for x in (items or [])],
        csrf_token=ensure_csrf_token(),
    )


@bp.post("/invoice/<int:invoice_id>/credit-note/create")
@login_required
def invoice_create_credit_note(invoice_id: int):
    if not current_user.is_onboarded:
        return _redir_top("main.onboarding")
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    inv = Invoice.query.filter(*_workspace_scope_filter(Invoice, active_company_id), Invoice.id == invoice_id).first()
    if not inv:
        abort(404)

    items = InvoiceItem.query.filter_by(invoice_id=inv.id).order_by(InvoiceItem.id.asc()).all()
    if not items:
        flash("Keine Positionen in der Rechnung.", "warning")
        return _redir("main.invoice_detail", invoice_id=inv.id)

    reason = (request.form.get('credit_reason') or '').strip()
    any_manual = False
    neg_items = []
    for it in items:
        try:
            qty_total = abs(float(getattr(it,'qty',0.0) or 0.0))
            manual_val = (request.form.get(f'credit_qty_{int(it.id)}') or '').strip()
            qty_sel = None
            if manual_val != '':
                any_manual = True
                try:
                    qty_sel = max(0.0, min(qty_total, float(manual_val or 0.0)))
                except Exception:
                    qty_sel = 0.0
            else:
                qty_sel = qty_total
            if qty_sel <= 0.00001:
                continue
            unit = float(getattr(it,'unit_price_net',0.0) or 0.0)
            vr = float(getattr(it,'vat_rate',0.0) or 0.0)
            qty_n = -abs(qty_sel)
            net = qty_n * unit
            vat = net * (vr/100.0)
            gross = net + vat
            neg_items.append((it, qty_n, unit, vr, net, vat, gross))
        except Exception:
            continue

    if any_manual and not neg_items:
        flash("Bitte mindestens eine Menge > 0 für die Teilgutschrift angeben.", "warning")
        return _redir("main.invoice_detail", invoice_id=inv.id)

    if not any_manual:
        neg_items = []
        for it in items:
            try:
                qty = float(getattr(it,'qty',0.0) or 0.0)
                unit = float(getattr(it,'unit_price_net',0.0) or 0.0)
                vr = float(getattr(it,'vat_rate',0.0) or 0.0)
                qty_n = -abs(qty) if qty != 0 else -1.0
                net = qty_n * unit
                vat = net * (vr/100.0)
                gross = net + vat
                neg_items.append((it, qty_n, unit, vr, net, vat, gross))
            except Exception:
                continue

    if not neg_items:
        flash("Konnte keine Gutschrift erzeugen.", "warning")
        return _redir("main.invoice_detail", invoice_id=inv.id)

    credit_no = generate_number(db.session, active_company_id, 'credit_note', when=datetime.utcnow().date())
    body_note = reason or f"Gutschrift zu Rechnung {getattr(inv,'invoice_no','') or ''}."

    credit = Invoice(
        user_id=current_user.id,
        company_id=active_company_id,
        invoice_no=credit_no[:80],
        invoice_date=datetime.utcnow().date(),
        due_date=None,
        customer_name=(getattr(inv,'customer_name','') or '')[:160],
        customer_address=(getattr(inv,'customer_address','') or '')[:255],
        customer_email=(getattr(inv,'customer_email','') or '')[:255],
        customer_phone=(getattr(inv,'customer_phone','') or '')[:80],
        currency=(getattr(inv,'currency','') or 'EUR')[:10],
        net_total=float(sum(x[4] for x in neg_items)),
        vat_total=float(sum(x[5] for x in neg_items)),
        gross_total=float(sum(x[6] for x in neg_items)),
        status='open',
        tax_mode=(getattr(inv,'tax_mode','') or 'standard')[:20],
        doc_type='credit',
        original_invoice_id=inv.id,
        notes=body_note[:2000],
    )
    db.session.add(credit)
    db.session.flush()

    for it, qty_n, unit, vr, net, vat, gross in neg_items:
        db.session.add(InvoiceItem(
            invoice_id=credit.id,
            description=(getattr(it,'description','') or '')[:255],
            category=(getattr(it,'category','') or '')[:120],
            item_type=(getattr(it,'item_type','') or 'service')[:40],
            qty=qty_n,
            unit_price_net=unit,
            vat_rate=vr,
            net=net,
            vat=vat,
            gross=gross,
        ))

    db.session.commit()
    flash(f"Gutschrift erstellt: {credit.invoice_no}", "success")
    return _redir("main.invoice_detail", invoice_id=credit.id)


@bp.get("/workspace-live/sales/orders")
@login_required
def workspace_live_sales_orders():
    if not current_user.is_onboarded:
        return _redir_top("main.onboarding")
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import SalesOrder

    q = (request.args.get('q') or '').strip()
    status_f = (request.args.get('status') or 'all').strip().lower()
    query = SalesOrder.query.filter(*_workspace_scope_filter(SalesOrder, active_company_id))
    if status_f != 'all':
        query = query.filter(SalesOrder.status == status_f)
    if q:
        like = f"%{q}%"
        query = query.filter((SalesOrder.order_no.ilike(like)) | (SalesOrder.customer_name.ilike(like)) | (SalesOrder.reference.ilike(like)))
    rows = query.order_by(SalesOrder.created_at.desc()).limit(200).all()

    status_counts = {k: 0 for k in ['open','partial_invoiced','invoiced','completed','cancelled','draft']}
    order_rows = []
    gross_total = 0.0
    open_total = 0.0
    for o in rows:
        st = (getattr(o, 'status', 'open') or 'open').strip().lower()
        status_counts[st] = status_counts.get(st, 0) + 1
        gross = float(getattr(o, 'gross_total', 0.0) or 0.0)
        invoiced = float(getattr(o, 'invoiced_gross_total', 0.0) or 0.0)
        remaining = max(0.0, gross - invoiced)
        gross_total += gross
        open_total += remaining
        pct = int(round((invoiced / gross) * 100)) if gross > 0 else 0
        order_rows.append({
            'id': int(o.id),
            'order_no': (o.order_no or '').strip() or f'AUF-{o.id}',
            'order_date': o.order_date.strftime('%d.%m.%Y') if getattr(o, 'order_date', None) else '—',
            'customer_name': (o.customer_name or '').strip() or '—',
            'status': _order_status_label(st),
            'status_key': st,
            'gross_total_fmt': _fmt_eur_compact(gross),
            'invoiced_total_fmt': _fmt_eur_compact(invoiced),
            'remaining_total_fmt': _fmt_eur_compact(remaining),
            'progress_pct': max(0, min(100, pct)),
            'source_quote_id': int(getattr(o, 'source_quote_id', 0) or 0),
        })

    return render_template('workspace_live_sales_orders.html',
        user=current_user,
        active_company_id=active_company_id,
        rows=order_rows,
        filters={'q': q, 'status': status_f},
        counts={'total': len(order_rows), **status_counts},
        gross_total_fmt=_fmt_eur_compact(gross_total),
        open_total_fmt=_fmt_eur_compact(open_total),
        csrf_token=ensure_csrf_token(),
    )


@bp.get("/sales-order/<int:order_id>")
@login_required
def sales_order_detail(order_id: int):
    if not current_user.is_onboarded:
        return _redir_top("main.onboarding")
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import SalesOrder, SalesOrderItem, SalesOrderEvent, SalesOrderInvoiceLink

    order = SalesOrder.query.filter(*_workspace_scope_filter(SalesOrder, active_company_id), SalesOrder.id == order_id).first()
    if not order:
        abort(404)
    _recalc_sales_order_progress(order.id)
    db.session.commit()

    items = SalesOrderItem.query.filter_by(order_id=order.id).order_by(SalesOrderItem.id.asc()).all()
    events = SalesOrderEvent.query.filter_by(order_id=order.id).order_by(SalesOrderEvent.created_at.desc(), SalesOrderEvent.id.desc()).limit(20).all()
    links = SalesOrderInvoiceLink.query.filter_by(order_id=order.id).order_by(SalesOrderInvoiceLink.created_at.desc(), SalesOrderInvoiceLink.id.desc()).all()
    invoice_ids = [int(x.invoice_id) for x in links]
    invoices_by = {int(x.id): x for x in Invoice.query.filter(Invoice.id.in_(invoice_ids)).all()} if invoice_ids else {}
    quote = Quote.query.filter(*_workspace_scope_filter(Quote, active_company_id), Quote.id == int(getattr(order, 'source_quote_id', 0) or 0)).first() if getattr(order, 'source_quote_id', None) else None

    item_rows = []
    remaining_gross_total = 0.0
    for it in items:
        qty_ordered = float(getattr(it, 'qty_ordered', 0.0) or 0.0)
        qty_invoiced = max(0.0, float(getattr(it, 'qty_invoiced', 0.0) or 0.0))
        remaining_qty = max(0.0, qty_ordered - qty_invoiced)
        remaining_total = (remaining_qty * float(getattr(it, 'unit_price_net', 0.0) or 0.0)) * (1.0 + (float(getattr(it, 'vat_rate', 0.0) or 0.0) / 100.0))
        remaining_gross_total += remaining_total
        item_rows.append({
            'id': int(it.id),
            'description': (it.description or '').strip() or '—',
            'category': (it.category or '').strip() or '—',
            'qty_ordered': qty_ordered,
            'qty_invoiced': qty_invoiced,
            'qty_remaining': remaining_qty,
            'unit_price_net': float(getattr(it, 'unit_price_net', 0.0) or 0.0),
            'vat_rate': float(getattr(it, 'vat_rate', 0.0) or 0.0),
            'gross_total_fmt': _fmt_eur_compact(float(getattr(it, 'gross', 0.0) or 0.0)),
            'remaining_total_fmt': _fmt_eur_compact(remaining_total),
        })

    invoice_rows = []
    for link in links:
        inv2 = invoices_by.get(int(link.invoice_id))
        if not inv2:
            continue
        invoice_rows.append({
            'id': int(inv2.id),
            'invoice_no': (inv2.invoice_no or '').strip() or f'RE-{inv2.id}',
            'invoice_date': inv2.invoice_date.strftime('%d.%m.%Y') if getattr(inv2, 'invoice_date', None) else '—',
            'status': (inv2.status or 'open'),
            'gross_total_fmt': _fmt_eur_compact(float(getattr(link, 'invoice_amount_gross', 0.0) or 0.0)),
            'percent': int(round(float(getattr(link, 'billed_percent', 0.0) or 0.0))),
        })

    gross_total = float(getattr(order, 'gross_total', 0.0) or 0.0)
    invoiced_gross_total = float(getattr(order, 'invoiced_gross_total', 0.0) or 0.0)
    remaining_gross_total = max(0.0, round(gross_total - invoiced_gross_total, 2))
    completion_pct = int(round((invoiced_gross_total / gross_total) * 100)) if gross_total > 0 else 0
    status_key = (getattr(order, 'status', 'open') or 'open').strip().lower()
    if status_key == 'draft':
        next_action = 'Auftrag prüfen/freigeben und für Fakturierung öffnen'
    elif remaining_gross_total <= 0.009 and status_key not in {'completed', 'cancelled'}:
        next_action = 'Abschluss prüfen und Auftrag abschließen'
    elif completion_pct <= 0:
        next_action = 'Erste Rechnung aus Auftrag erstellen'
    else:
        next_action = 'Restleistung abrechnen oder Schlussrechnung planen'

    workflow_steps = []
    if quote:
        workflow_steps.append({'label': 'Angebot', 'state': 'done', 'note': (getattr(quote, 'quote_no', '') or '').strip() or f'ANG-{int(quote.id)}'})
    workflow_steps.extend([
        {'label': 'Auftrag', 'state': 'current' if status_key in {'draft', 'open', 'partial_invoiced'} else 'done', 'note': (getattr(order, 'order_no', '') or '').strip() or f'AUF-{int(order.id)}'},
        {'label': 'Fakturierung', 'state': 'done' if remaining_gross_total <= 0.009 else ('current' if completion_pct > 0 else 'todo'), 'note': f'{completion_pct}% fakturiert'},
        {'label': 'Abschluss', 'state': 'done' if status_key in {'completed', 'invoiced'} and remaining_gross_total <= 0.009 else ('current' if remaining_gross_total <= 0.009 else 'todo'), 'note': _order_status_label(status_key)},
    ])

    return render_template('sales_order_detail.html',
        user=current_user,
        active_company_id=active_company_id,
        order=order,
        item_rows=item_rows,
        invoice_rows=invoice_rows,
        quote=quote,
        remaining_gross_total=remaining_gross_total,
        completion_pct=completion_pct,
        next_action=next_action,
        workflow_steps=workflow_steps,
        event_rows=[{'title': (e.title or '').strip() or 'Ereignis', 'body': (e.body or '').strip(), 'created_label': e.created_at.strftime('%d.%m.%Y %H:%M') if getattr(e, 'created_at', None) else '—', 'actor': (e.actor or '').strip() or 'System'} for e in events],
        status_label=_order_status_label(getattr(order, 'status', 'open')),
        csrf_token=ensure_csrf_token(),
    )


@bp.post("/sales-order/<int:order_id>/save")
@login_required
def sales_order_save(order_id: int):
    if not current_user.is_onboarded:
        return _redir_top("main.onboarding")
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import SalesOrder
    order = SalesOrder.query.filter(*_workspace_scope_filter(SalesOrder, active_company_id), SalesOrder.id == order_id).first()
    if not order:
        abort(404)
    before_status = (order.status or 'open')
    order.order_date = _parse_date(request.form.get('order_date')) or order.order_date
    order.status = ((request.form.get('status') or order.status or 'open').strip().lower())[:30] or 'open'
    if order.status not in {'draft','open','partial_invoiced','invoiced','completed','cancelled'}:
        order.status = before_status
    order.project = (request.form.get('project') or order.project or '').strip()[:160]
    order.reference = (request.form.get('reference') or order.reference or '').strip()[:120]
    order.notes = (request.form.get('notes') or order.notes or '').strip()
    _append_order_event(order.id, 'update', 'Auftrag aktualisiert', f'Status: {_order_status_label(before_status)} → {_order_status_label(order.status)}')
    db.session.commit()
    flash('Auftrag gespeichert.', 'success')
    return _redir('main.sales_order_detail', order_id=order.id)


@bp.post("/sales-order/<int:order_id>/create-invoice")
@login_required
def sales_order_create_invoice(order_id: int):
    if not current_user.is_onboarded:
        return _redir_top("main.onboarding")
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import SalesOrder, SalesOrderItem, SalesOrderInvoiceLink

    order = SalesOrder.query.filter(*_workspace_scope_filter(SalesOrder, active_company_id), SalesOrder.id == order_id).first()
    if not order:
        abort(404)
    items = SalesOrderItem.query.filter_by(order_id=order.id).order_by(SalesOrderItem.id.asc()).all()
    if not items:
        flash('Keine Auftragspositionen vorhanden.', 'warning')
        return _redir('main.sales_order_detail', order_id=order.id)

    inv_no = (request.form.get('invoice_no') or '').strip()
    if not inv_no:
        inv_no = generate_number(db.session, active_company_id, 'invoice', when=_parse_date(request.form.get('invoice_date')) or datetime.utcnow().date())
    inv_date = _parse_date(request.form.get('invoice_date')) or datetime.utcnow().date()

    pct_raw = (request.form.get('billing_percent') or '').strip()
    try:
        billing_percent = max(0.0, min(100.0, float(pct_raw or 0.0)))
    except Exception:
        billing_percent = 0.0

    invoice_lines = []
    for it in items:
        remaining_qty = max(0.0, float(getattr(it, 'qty_ordered', 0.0) or 0.0) - float(getattr(it, 'qty_invoiced', 0.0) or 0.0))
        if remaining_qty <= 0.00001:
            continue
        manual_key = f'qty_to_invoice_{int(it.id)}'
        manual_raw = (request.form.get(manual_key) or '').strip()
        qty_bill = 0.0
        if manual_raw != '':
            try:
                qty_bill = max(0.0, min(remaining_qty, float(manual_raw or 0.0)))
            except Exception:
                qty_bill = 0.0
        elif billing_percent > 0:
            qty_bill = min(remaining_qty, round(remaining_qty * (billing_percent / 100.0), 4))
        else:
            qty_bill = remaining_qty
        if qty_bill <= 0.00001:
            continue
        unit = float(getattr(it, 'unit_price_net', 0.0) or 0.0)
        vr = float(getattr(it, 'vat_rate', 0.0) or 0.0)
        net = qty_bill * unit
        vat = net * (vr / 100.0)
        gross = net + vat
        invoice_lines.append((it, qty_bill, unit, vr, net, vat, gross))

    if not invoice_lines:
        flash('Keine abrechenbare Menge ausgewählt.', 'warning')
        return _redir('main.sales_order_detail', order_id=order.id)

    invoice = Invoice(
        user_id=current_user.id,
        company_id=active_company_id,
        invoice_no=inv_no[:80],
        invoice_date=inv_date,
        due_date=None,
        customer_name=(order.customer_name or '')[:160],
        customer_address=(order.customer_address or '')[:255],
        customer_email=(order.customer_email or '')[:255],
        customer_phone=(order.customer_phone or '')[:80],
        currency=(order.currency or 'EUR')[:10],
        net_total=round(sum(x[4] for x in invoice_lines), 2),
        vat_total=round(sum(x[5] for x in invoice_lines), 2),
        gross_total=round(sum(x[6] for x in invoice_lines), 2),
        status='open',
        tax_mode=(getattr(order, 'tax_mode', '') or 'standard')[:20],
        notes=(f"Erstellt aus Auftrag {order.order_no}.\n\n" + (getattr(order, 'notes', '') or '')).strip(),
    )
    db.session.add(invoice)
    db.session.flush()

    for it, qty_bill, unit, vr, net, vat, gross in invoice_lines:
        db.session.add(InvoiceItem(
            invoice_id=invoice.id,
            description=(getattr(it, 'description', '') or '')[:255],
            category=(getattr(it, 'category', '') or '')[:120],
            item_type=(getattr(it, 'item_type', '') or 'service')[:40],
            qty=qty_bill,
            unit_price_net=unit,
            vat_rate=vr,
            net=net,
            vat=vat,
            gross=gross,
        ))
        it.qty_invoiced = round(float(getattr(it, 'qty_invoiced', 0.0) or 0.0) + qty_bill, 4)

    gross_total = round(sum(x[6] for x in invoice_lines), 2)
    order_total = float(getattr(order, 'gross_total', 0.0) or 0.0)
    billed_percent = ((gross_total / order_total) * 100.0) if order_total > 0 else 0.0
    db.session.add(SalesOrderInvoiceLink(order_id=order.id, invoice_id=invoice.id, billed_percent=billed_percent, invoice_amount_net=round(sum(x[4] for x in invoice_lines),2), invoice_amount_vat=round(sum(x[5] for x in invoice_lines),2), invoice_amount_gross=gross_total, note='Teilrechnung' if gross_total + 0.01 < order_total else 'Schlussrechnung'))
    _recalc_sales_order_progress(order.id)
    _append_order_event(order.id, 'invoice', 'Rechnung erstellt', f'Rechnung {invoice.invoice_no} über {_fmt_eur_compact(gross_total)} angelegt.')
    db.session.commit()
    flash(f'Rechnung erstellt: {invoice.invoice_no}', 'success')
    return _redir('main.invoice_detail', invoice_id=invoice.id)


@bp.get("/workspace-live/sales/credit-notes")
@login_required
def workspace_live_sales_credit_notes():
    if not current_user.is_onboarded:
        return _redir_top("main.onboarding")
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    q = (request.args.get('q') or '').strip()
    query = Invoice.query.filter(*_workspace_scope_filter(Invoice, active_company_id), Invoice.doc_type == 'credit')
    if q:
        like = f"%{q}%"
        query = query.filter((Invoice.invoice_no.ilike(like)) | (Invoice.customer_name.ilike(like)))
    credits = query.order_by(Invoice.invoice_date.desc().nullslast(), Invoice.created_at.desc()).limit(200).all()
    original_ids = [int(getattr(x, 'original_invoice_id', 0) or 0) for x in credits if getattr(x, 'original_invoice_id', None)]
    originals = {int(i.id): i for i in Invoice.query.filter(Invoice.id.in_(original_ids)).all()} if original_ids else {}

    rows = []
    gross_total = 0.0
    for c in credits:
        gross = float(getattr(c, 'gross_total', 0.0) or 0.0)
        gross_total += gross
        orig = originals.get(int(getattr(c, 'original_invoice_id', 0) or 0))
        rows.append({
            'id': int(c.id),
            'invoice_no': (c.invoice_no or '').strip() or f'GS-{c.id}',
            'invoice_date': c.invoice_date.strftime('%d.%m.%Y') if getattr(c, 'invoice_date', None) else '—',
            'customer_name': (c.customer_name or '').strip() or '—',
            'gross_total_fmt': _fmt_eur_compact(gross),
            'status': (c.status or 'open'),
            'original_invoice_no': (orig.invoice_no if orig else '—'),
            'original_invoice_id': int(getattr(c, 'original_invoice_id', 0) or 0),
        })

    return render_template('workspace_live_sales_credit_notes.html', user=current_user, active_company_id=active_company_id, rows=rows, filters={'q': q}, counts={'total': len(rows)}, gross_total_fmt=_fmt_eur_compact(gross_total), csrf_token=ensure_csrf_token())


@bp.post("/workspace/actions/quote-status")
@login_required
def workspace_action_quote_status():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    try:
        quote_id = int(request.form.get('quote_id') or 0)
    except Exception:
        quote_id = 0
    new_status = (request.form.get('status') or '').strip().lower()
    allowed = {'draft', 'sent', 'accepted', 'declined', 'converted'}
    if quote_id <= 0 or new_status not in allowed:
        flash('Ungültige Angebots-Aktion.', 'warning')
        return _workspace_redirect_back(default_code='sales/quotes')

    q = Quote.query.filter(*_workspace_scope_filter(Quote, active_company_id), Quote.id == quote_id).first()
    if not q:
        flash('Angebot nicht gefunden.', 'warning')
        return _workspace_redirect_back(default_code='sales/quotes')

    before = {
        'status': (q.status or ''),
        'converted_invoice_id': int(getattr(q, 'converted_invoice_id', 0) or 0),
    }
    q.status = new_status
    try:
        audit_event(db.session, current_user, 'quote', q.id, 'update', before, {
            'status': new_status,
            'converted_invoice_id': int(getattr(q, 'converted_invoice_id', 0) or 0),
        })
    except Exception:
        pass
    db.session.commit()
    flash('Angebotsstatus aktualisiert.', 'success')
    return _workspace_redirect_back(default_code='sales/quotes')


@bp.post("/workspace/actions/quote-create-followup-task")
@login_required
def workspace_action_quote_create_followup_task():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    try:
        quote_id = int(request.form.get('quote_id') or 0)
    except Exception:
        quote_id = 0
    q = Quote.query.filter(*_workspace_scope_filter(Quote, active_company_id), Quote.id == quote_id).first() if quote_id > 0 else None
    if not q:
        flash('Angebot nicht gefunden.', 'warning')
        return _workspace_redirect_back(default_code='sales/quotes')

    qno = ((getattr(q, 'quote_no', '') or '').strip() or f"ANG-{q.id}")[:80]
    cust = ((getattr(q, 'customer_name', '') or '').strip() or 'Kunde')[:120]
    status_key = (getattr(q, 'status', '') or 'draft').strip().lower()
    today = datetime.utcnow().date()
    due = getattr(q, 'valid_until', None)
    days = None
    if due:
        try:
            days = (due - today).days
        except Exception:
            days = None
    if status_key == 'accepted':
        title = f"Konvertierung prüfen · {qno}"
        task_type = 'followup'
        prio = 'hoch'
    elif days is not None and days < 0:
        title = f"Angebot nachfassen (abgelaufen) · {qno}"
        task_type = 'followup'
        prio = 'hoch'
    elif days is not None and days <= 7:
        title = f"Angebot nachfassen · {qno}"
        task_type = 'followup'
        prio = 'mittel'
    else:
        title = f"Angebot prüfen / nächster Schritt · {qno}"
        task_type = 'todo'
        prio = 'normal'

    entity_label = f"{qno} · {cust}"[:180]
    existing = WorkspaceTask.query.filter(
        * _workspace_scope_filter(WorkspaceTask, active_company_id),
        WorkspaceTask.source_module == 'quotes',
        WorkspaceTask.entity_label == entity_label,
        WorkspaceTask.status.in_(['open','planned','in_progress','waiting'])
    ).first()
    if existing:
        flash('Es existiert bereits eine aktive Quote-Follow-up Aufgabe.', 'info')
        return _workspace_redirect_back(default_code='sales/quotes')

    notes = []
    if getattr(q, 'valid_until', None):
        notes.append(f"Ablauf: {q.valid_until.strftime('%d.%m.%Y')}")
    notes.append(f"Status: {(getattr(q, 'status', '') or 'draft')}")
    notes.append(f"Betrag: {float(getattr(q, 'gross_total', 0.0) or 0.0):.2f} {(getattr(q, 'currency', '') or 'EUR')}")

    t = WorkspaceTask(
        user_id=current_user.id,
        company_id=active_company_id,
        title=title[:200],
        task_type=task_type,
        source_module='quotes',
        entity_label=entity_label,
        customer_id=getattr(q, 'customer_id', None),
        status='open',
        priority=prio,
        owner_role='Vertrieb / Inhaber',
        channel='In-App',
        due_date=due or today,
        notes=' · '.join(notes)[:1000],
    )
    db.session.add(t)
    try:
        audit_event(db.session, current_user, 'quote', q.id, 'followup_task_create', None, {'task_title': t.title, 'due_date': t.due_date.isoformat() if t.due_date else ''})
    except Exception:
        pass
    db.session.commit()
    flash('Follow-up Aufgabe aus Angebot erstellt.', 'success')
    return _workspace_redirect_back(default_code='sales/quotes')


@bp.post("/workspace/actions/quote-generate-followups")
@login_required
def workspace_action_quote_generate_followups():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    today = datetime.utcnow().date()
    horizon = today + timedelta(days=7)
    quote_rows = (
        Quote.query
        .filter(*_workspace_scope_filter(Quote, active_company_id))
        .filter(Quote.status.in_(['draft','sent','accepted']))
        .order_by(Quote.valid_until.asc().nulls_last(), Quote.created_at.desc())
        .limit(200)
        .all()
    )
    active_quote_entities = {
        x[0] for x in db.session.query(WorkspaceTask.entity_label)
        .filter(*_workspace_scope_filter(WorkspaceTask, active_company_id), WorkspaceTask.source_module == 'quotes')
        .filter(WorkspaceTask.status.in_(['open','planned','in_progress','waiting']))
        .all()
        if x and x[0]
    }

    created = 0
    for q in quote_rows:
        qno = ((getattr(q, 'quote_no', '') or '').strip() or f"ANG-{q.id}")[:80]
        cust = ((getattr(q, 'customer_name', '') or '').strip() or 'Kunde')[:120]
        entity_label = f"{qno} · {cust}"[:180]
        if entity_label in active_quote_entities:
            continue

        status_key = (getattr(q, 'status', '') or 'draft').strip().lower()
        valid_until = getattr(q, 'valid_until', None)
        should_create = False
        prio = 'normal'
        title = f"Angebot prüfen / nächster Schritt · {qno}"
        due_date = valid_until or today

        if status_key == 'accepted':
            should_create = True
            prio = 'hoch'
            title = f"Konvertierung prüfen · {qno}"
            due_date = valid_until or today
        elif valid_until is not None:
            try:
                days = (valid_until - today).days
            except Exception:
                days = None
            if days is not None and days <= 7:
                should_create = True
                prio = 'hoch' if days <= 0 else 'mittel'
                title = (f"Angebot nachfassen (abgelaufen) · {qno}" if days < 0 else f"Angebot nachfassen · {qno}")
        elif status_key == 'sent':
            should_create = True
            prio = 'mittel'
            title = f"Angebot nachfassen (ohne Ablaufdatum) · {qno}"

        if not should_create:
            continue

        t = WorkspaceTask(
            user_id=current_user.id,
            company_id=active_company_id,
            title=title[:200],
            task_type='followup',
            source_module='quotes',
            entity_label=entity_label,
            customer_id=getattr(q, 'customer_id', None),
            status='open',
            priority=prio,
            owner_role='Vertrieb / Inhaber',
            channel='In-App',
            due_date=due_date,
            notes=(f"Auto aus Angebots-Cockpit · Status {(status_key or 'draft')} · Betrag {float(getattr(q,'gross_total',0.0) or 0.0):.2f} {(getattr(q,'currency','') or 'EUR')}")[:1000],
        )
        db.session.add(t)
        active_quote_entities.add(entity_label)
        created += 1
        if created >= 40:
            break

    if created:
        try:
            audit_event(db.session, current_user, 'workspace_task', None, 'bulk_create', None, {'source': 'quotes', 'count': created})
        except Exception:
            pass
    db.session.commit()
    flash(f"{created} Follow-up Aufgaben aus Angeboten erzeugt.", 'success' if created else 'info')
    return _workspace_redirect_back(default_code='sales/quotes')


@bp.post("/workspace/actions/quote-duplicate")
@login_required
def workspace_action_quote_duplicate():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    try:
        quote_id = int(request.form.get('quote_id') or 0)
    except Exception:
        quote_id = 0
    src = Quote.query.filter(*_workspace_scope_filter(Quote, active_company_id), Quote.id == quote_id).first() if quote_id > 0 else None
    if not src:
        flash('Angebot nicht gefunden.', 'warning')
        return _workspace_redirect_back(default_code='sales/quotes')

    ts = datetime.utcnow().strftime('%Y%m%d-%H%M%S')
    base_no = ((getattr(src, 'quote_no', '') or '').strip() or f"ANG-{src.id}")[:55]
    new_no = f"{base_no}-KOPIE-{ts[-6:]}"[:80]

    today = datetime.utcnow().date()
    clone = Quote(
        user_id=current_user.id,
        company_id=active_company_id,
        quote_no=new_no,
        quote_date=today,
        valid_until=(today + timedelta(days=14)),
        customer_id=getattr(src, 'customer_id', None),
        customer_name=(getattr(src, 'customer_name', '') or '')[:160],
        customer_address=(getattr(src, 'customer_address', '') or '')[:255],
        customer_email=(getattr(src, 'customer_email', '') or '')[:255],
        customer_phone=(getattr(src, 'customer_phone', '') or '')[:80],
        currency=(getattr(src, 'currency', '') or 'EUR')[:10],
        net_total=float(getattr(src, 'net_total', 0.0) or 0.0),
        vat_total=float(getattr(src, 'vat_total', 0.0) or 0.0),
        gross_total=float(getattr(src, 'gross_total', 0.0) or 0.0),
        status='draft',
        notes=((getattr(src, 'notes', '') or '')[:3500] + ("\n\n(Kopie erstellt im Angebots-Cockpit)" if (getattr(src, 'notes', '') or '') else "Kopie erstellt im Angebots-Cockpit"))[:4000],
        tax_mode=(getattr(src, 'tax_mode', '') or 'standard')[:20],
        converted_invoice_id=None,
    )
    db.session.add(clone)
    db.session.commit()

    cloned_items = 0
    try:
        for it in (getattr(src, 'items', None) or []):
            db.session.add(QuoteItem(
                quote_id=clone.id,
                description=(getattr(it, 'description', '') or '')[:255],
                category=(getattr(it, 'category', '') or '')[:120],
                qty=float(getattr(it, 'qty', 0.0) or 0.0),
                unit_price_net=float(getattr(it, 'unit_price_net', 0.0) or 0.0),
                vat_rate=float(getattr(it, 'vat_rate', 0.0) or 0.0),
                net=float(getattr(it, 'net', 0.0) or 0.0),
                vat=float(getattr(it, 'vat', 0.0) or 0.0),
                gross=float(getattr(it, 'gross', 0.0) or 0.0),
            ))
            cloned_items += 1
    except Exception:
        cloned_items = 0
    try:
        audit_event(db.session, current_user, 'quote', clone.id, 'duplicate', {'source_quote_id': src.id}, {'quote_no': clone.quote_no, 'cloned_items': cloned_items})
    except Exception:
        pass
    db.session.commit()
    flash(f"Angebot dupliziert ({clone.quote_no}).", 'success')
    return _workspace_redirect_back(default_code='sales/quotes')


@bp.get("/workspace/export/quotes.csv")
@login_required
def workspace_export_quotes_csv():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    runtime = _build_workspace_runtime_data('sales/quotes', active_company_id) or {}
    rows = list(runtime.get('rows') or [])

    output = io.StringIO()
    writer = csv.writer(output, delimiter=';')
    writer.writerow(['quote_id', 'quote_no', 'customer', 'quote_date', 'valid_until', 'status', 'gross_total', 'item_count', 'tax_mode', 'converted_invoice_id'])
    for r in rows:
        writer.writerow([
            r.get('id') or '',
            r.get('quote_no') or '',
            r.get('customer') or '',
            r.get('quote_date_label') or '',
            r.get('valid_until_label') or '',
            r.get('status') or '',
            str(r.get('gross_total') or 0),
            r.get('item_count') or 0,
            r.get('tax_mode') or '',
            r.get('converted_invoice_id') or '',
        ])
    csv_text = output.getvalue()
    output.close()
    filename = f"angebote_export_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        csv_text,
        mimetype='text/csv; charset=utf-8',
        headers={'Content-Disposition': f'attachment; filename={filename}'},
    )


@bp.get("/modules")
@login_required
def modules():
    """Branchenmodule / Add-ons (Punkt 10)."""
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first()
    companies = (
        Company.query
        .join(CompanyMember, CompanyMember.company_id == Company.id)
        .filter(CompanyMember.user_id == current_user.id)
        .order_by(Company.created_at.desc())
        .all()
    )
    return render_template(
        "modules.html",
        user=current_user,
        companies=companies,
        active_company=active_company,
        active_company_id=active_company_id,
    )

@bp.get("/customers")
@login_required
def customers():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()

    page = max(1, parse_int_arg(request.args.get("page"), 1))
    per_page = clamp_allowed(parse_int_arg(request.args.get("per_page"), 50), (25, 50, 100, 200), 50)
    q = (request.args.get("q") or "").strip()

    status_f = normalize_choice(request.args.get("status"), ("active", "at_risk", "inactive", ""), "")
    type_f = normalize_choice(request.args.get("type") or request.args.get("customer_type"), ("b2b", "b2c", ""), "")
    sort = normalize_choice(request.args.get("sort") or "created_at", ("created_at", "name", "status", "updated_at"), "created_at")
    direction = normalize_choice(request.args.get("dir") or "desc", ("asc", "desc"), "desc")

    from sqlalchemy import or_
    base_scope = Customer.query.filter_by(user_id=current_user.id)
    if q:
        like = f"%{q}%"
        base_scope = base_scope.filter(
            or_(
                Customer.name.ilike(like),
                Customer.email.ilike(like),
                Customer.phone.ilike(like),
                Customer.tags.ilike(like),
            )
        )

    filtered_q = base_scope
    if status_f:
        filtered_q = filtered_q.filter(Customer.status == status_f)
    if type_f:
        filtered_q = filtered_q.filter(Customer.customer_type == type_f)

    overall_scope = Customer.query.filter_by(user_id=current_user.id)
    overall_count = int(overall_scope.count())
    total_count = int(filtered_q.count())
    page = normalize_page(page, per_page, total_count)

    order_col = Customer.created_at
    if sort == "name":
        order_col = func.lower(Customer.name)
    elif sort == "status":
        order_col = Customer.status
    elif sort == "updated_at":
        order_col = Customer.updated_at

    if direction == "asc":
        order_by = (order_col.asc(), Customer.id.asc())
    else:
        order_by = (order_col.desc(), Customer.id.desc())

    rows = (
        filtered_q.order_by(*order_by)
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    has_more = (page * per_page) < total_count

    customers_summary = build_customers_summary(overall_scope, Customer)

    return render_template(
        "customers.html",
        user=current_user,
        rows=rows,
        csrf_token=csrf_token,
        page=page,
        per_page=per_page,
        total_count=total_count,
        overall_count=overall_count,
        has_more=has_more,
        q=q,
        status_f=status_f,
        type_f=type_f,
        sort=sort,
        direction=direction,
        customers_summary=customers_summary,
    )



@bp.post("/customers/create")
@login_required
def customers_create():
    """Fallback POST endpoint for customer creation.

    The UI normally submits via fetch to /api/customer/create.
    If JS is blocked, stale, or errors out, this route ensures the form still works.
    """
    if not current_user.is_onboarded:
        return _redir("main.onboarding")

    validate_csrf()
    data = request.form
    name = (data.get("name") or "").strip()
    if not name:
        flash("Name fehlt", "danger")
        return _redir("main.customers")

    ensure_default_company(db.session, current_user)
    active_cid = get_active_company_id(db.session, current_user)

    customer_no = (data.get("customer_no") or "").strip()
    if not customer_no:
        customer_no = generate_number(db.session, active_cid, 'customer')

    c = Customer(
        user_id=current_user.id,
        company_id=active_cid,
        name=name,
        email=(data.get("email") or "").strip(),
        phone=(data.get("phone") or "").strip(),
        address=(data.get("address") or "").strip(),
        tags=(data.get("tags") or "").strip(),
        notes=(data.get("notes") or "").strip(),
        customer_no=customer_no,
        customer_type=(data.get("customer_type") or "b2b").strip(),
        status=(data.get("status") or "active").strip(),
        industry=(data.get("industry") or "").strip(),
        source=(data.get("source") or "").strip(),
        legal_form=(data.get("legal_form") or "").strip(),
        website=(data.get("website") or "").strip(),
        vat_id=(data.get("vat_id") or "").strip(),
        country=(data.get("country") or "DE").strip(),
        language=(data.get("language") or "de").strip(),
        currency=(data.get("currency") or "EUR").strip(),
        company_size=(data.get("company_size") or "").strip(),
        contact_pref=(data.get("contact_pref") or "").strip(),
    )
    db.session.add(c)
    db.session.commit()

    flash("Kunde angelegt", "success")
    # Auto-open drawer after redirect
    return _redir("main.customers", open=str(int(c.id)))

@bp.get("/expenses")
@login_required
def expenses():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    page = max(1, parse_int_arg(request.args.get("page"), 1))
    per_page = clamp_allowed(parse_int_arg(request.args.get("per_page"), 50), (25, 50, 100, 200), 50)
    q = (request.args.get("q") or "").strip()

    status_f = normalize_choice(request.args.get("status"), ("draft", "open", "partial", "paid", "canceled", ""), "")
    due_f = normalize_choice(request.args.get("due"), ("overdue", "due7", "due30", "nodue", "hasdue", ""), "")
    due_from = parse_flexible_date(request.args.get("due_from"))
    due_to = parse_flexible_date(request.args.get("due_to"))
    sort = normalize_choice(request.args.get("sort") or "created_at", ("created_at", "invoice_date", "due_date", "gross_amount", "supplier_name", "status"), "created_at")
    direction = normalize_choice(request.args.get("dir") or "desc", ("asc", "desc"), "desc")

    from sqlalchemy import or_
    scope_all = Expense.query.filter(
        Expense.user_id == current_user.id,
        (Expense.company_id == active_company_id) | (Expense.company_id.is_(None)),
    )
    base_q = scope_all
    if q:
        like = f"%{q}%"
        base_q = base_q.filter(
            or_(
                Expense.supplier_name.ilike(like),
                Expense.invoice_number.ilike(like),
                Expense.category.ilike(like),
                Expense.description.ilike(like),
            )
        )

    filtered_q = base_q
    today = datetime.utcnow().date()
    if status_f:
        filtered_q = filtered_q.filter(Expense.status == status_f)
    if due_f:
        if due_f == "nodue":
            filtered_q = filtered_q.filter(Expense.due_date.is_(None))
        elif due_f == "hasdue":
            filtered_q = filtered_q.filter(Expense.due_date.isnot(None))
        else:
            filtered_q = filtered_q.filter(Expense.due_date.isnot(None))
            if not status_f:
                filtered_q = filtered_q.filter(Expense.status.in_(("open", "partial")))
            if due_f == "overdue":
                filtered_q = filtered_q.filter(Expense.due_date < today)
            elif due_f == "due7":
                filtered_q = filtered_q.filter(Expense.due_date >= today, Expense.due_date <= (today + timedelta(days=7)))
            elif due_f == "due30":
                filtered_q = filtered_q.filter(Expense.due_date >= today, Expense.due_date <= (today + timedelta(days=30)))
    if due_from:
        filtered_q = filtered_q.filter(Expense.due_date.isnot(None), Expense.due_date >= due_from)
    if due_to:
        filtered_q = filtered_q.filter(Expense.due_date.isnot(None), Expense.due_date <= due_to)

    total_count = int(filtered_q.count())
    overall_count = int(scope_all.count())
    page = normalize_page(page, per_page, total_count)

    order_col = Expense.created_at
    if sort == "invoice_date":
        order_col = Expense.invoice_date
    elif sort == "due_date":
        order_col = Expense.due_date
    elif sort == "gross_amount":
        order_col = Expense.gross_amount
    elif sort == "supplier_name":
        order_col = func.lower(Expense.supplier_name)
    elif sort == "status":
        order_col = Expense.status

    if direction == "asc":
        primary = order_col.asc()
        tie = Expense.id.asc()
    else:
        primary = order_col.desc()
        tie = Expense.id.desc()

    try:
        if sort in ("invoice_date", "due_date"):
            primary = primary.nullslast()
    except Exception:
        pass

    rows = (
        filtered_q.order_by(primary, tie)
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    has_more = (page * per_page) < total_count

    expense_bundle = build_expense_summary(current_user.id, active_company_id, today)
    docs = expense_bundle["docs"]
    bank_unmatched = expense_bundle["bank_unmatched"]
    expense_summary = dict(expense_bundle["summary"] or {})
    expense_summary["overall_count"] = overall_count

    return render_template(
        "expenses.html",
        user=current_user,
        rows=rows,
        csrf_token=csrf_token,
        active_company_id=active_company_id,
        docs=docs,
        bank_unmatched=bank_unmatched,
        page=page,
        per_page=per_page,
        total_count=total_count,
        overall_count=overall_count,
        has_more=has_more,
        q=q,
        status_f=status_f,
        due_f=due_f,
        due_from=(due_from.isoformat() if due_from else ""),
        due_to=(due_to.isoformat() if due_to else ""),
        sort=sort,
        direction=direction,
        expense_summary=expense_summary,
    )



@bp.get("/einnahmen")
@login_required
def einnahmen():
    """Einnahmen (Cash-In) – neue Premium-Seite.

    Punkte 1-3:
    1) Grundstruktur als Tab-Suite
    2) Übersicht / Analytics
    3) Einzel-Einnahme erfassen
    """
    if not current_user.is_onboarded:
        return _redir("main.onboarding")

    from datetime import date

    csrf_token = ensure_csrf_token()

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    today = date.today()
    default_start = date(today.year, today.month, 1)
    start = parse_flexible_date(request.args.get("start")) or default_start
    end = parse_flexible_date(request.args.get("end")) or today
    if end < start:
        start, end = end, start

    # Customers for selection
    customers = Customer.query.filter(
        Customer.user_id == current_user.id,
        (Customer.company_id == active_company_id) | (Customer.company_id.is_(None)),
    ).order_by(Customer.name.asc()).all()

    # Incomes (Cash-In)
    rows = IncomeEntry.query.filter(
        IncomeEntry.user_id == current_user.id,
        (IncomeEntry.company_id == active_company_id) | (IncomeEntry.company_id.is_(None)),
        IncomeEntry.date.isnot(None),
        IncomeEntry.date >= start,
        IncomeEntry.date <= end,
    ).order_by(IncomeEntry.date.desc().nullslast(), IncomeEntry.created_at.desc()).all()

    stats = compute_income_stats(rows, customers)

    return render_template(
        "income.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company_id=active_company_id,
        start=start,
        end=end,
        rows=rows,
        customers=customers,
        customers_json=[{
            'id': c.id,
            'name': (c.name or ''),
            'email': (getattr(c, 'email', '') or ''),
            'address': (getattr(c, 'address', '') or ''),
            'vat_id': (getattr(c, 'vat_id', '') or ''),
            'country': (getattr(c, 'country', '') or 'DE'),
        } for c in customers],
        customer_map={c.id: c.name for c in customers},
        stats=stats,
    )

@bp.get("/expense/<int:expense_id>/attachment")
@login_required
def expense_attachment(expense_id: int):
    e = Expense.query.filter_by(id=expense_id, user_id=current_user.id).first()
    if not e or not e.attachment_name:
        abort(404)
    if (current_user.plan or "basic") != "premium":
        abort(403)
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], e.attachment_name, as_attachment=True)

@bp.get("/document/version/<int:version_id>/download")
@login_required
def document_version_download(version_id: int):
    # Download GoBD Dokument-Version (Premium)
    from .models import DocumentVersion, Document
    v = DocumentVersion.query.filter_by(id=version_id).first()
    if not v:
        abort(404)
    doc = Document.query.filter_by(id=v.document_id, user_id=current_user.id).first()
    if not doc:
        abort(404)
    if (current_user.plan or "basic") != "premium":
        abort(403)
    if not v.stored_filename:
        abort(404)
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], v.stored_filename, as_attachment=True)


@bp.get("/document/version/<int:version_id>/view")
@login_required
def document_version_view(version_id: int):
    """Inline view of a GoBD document version (for previews in Beleg-Inbox etc.)."""
    from .models import DocumentVersion, Document
    v = DocumentVersion.query.filter_by(id=version_id).first()
    if not v:
        abort(404)
    doc = Document.query.filter_by(id=v.document_id, user_id=current_user.id).first()
    if not doc:
        abort(404)
    if (current_user.plan or "basic") != "premium":
        abort(403)
    if not v.stored_filename:
        abort(404)
    # Inline
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], v.stored_filename, as_attachment=False)


# ===== Customer Portal (Punkt 12) =====

def _sha256_str(s: str) -> str:
    return hashlib.sha256((s or '').encode('utf-8')).hexdigest()


def _resolve_portal_token(token: str):
    """Return (portal_token, customer) or (None, None)."""
    try:
        from .models import CustomerPortalToken
        th = _sha256_str(token)
        pt = CustomerPortalToken.query.filter_by(token_hash=th, revoked_at=None).first()
        if not pt:
            return None, None
        if pt.expires_at and pt.expires_at < datetime.utcnow():
            return None, None
        c = Customer.query.filter_by(id=int(pt.customer_id), user_id=int(pt.user_id)).first()
        if not c:
            return None, None
        return pt, c
    except Exception:
        return None, None


@bp.get('/portal/<token>')
def customer_portal(token: str):
    from .models import (
        Invoice, InvoicePayment, CustomerDocumentLink, Document, DocumentVersion,
        Company, CompanyInvoiceProfile
    )

    pt, c = _resolve_portal_token(token)
    if not pt or not c:
        return render_template('portal_customer.html', ok=False, error='Link ungültig oder abgelaufen.', customer=None)

    company_id = int(pt.company_id or c.company_id or 0)
    invs = (
        Invoice.query
        .filter(
            Invoice.user_id == int(pt.user_id),
            Invoice.company_id == company_id,
            Invoice.customer_name == c.name
        )
        .order_by(Invoice.invoice_date.desc().nullslast(), Invoice.created_at.desc())
        .limit(40)
        .all()
    )

    inv_ids = [x.id for x in invs]
    pay_rows = InvoicePayment.query.filter(InvoicePayment.invoice_id.in_(inv_ids)).all() if inv_ids else []
    pay_by = {}
    for p in pay_rows:
        pay_by.setdefault(p.invoice_id, []).append(p)

    # Documents linked to customer
    link_rows = CustomerDocumentLink.query.filter_by(customer_id=c.id).order_by(CustomerDocumentLink.created_at.desc()).all()
    doc_ids = [r.document_id for r in link_rows]
    docs = Document.query.filter(Document.user_id == int(pt.user_id), Document.id.in_(doc_ids)).order_by(Document.created_at.desc()).limit(40).all() if doc_ids else []
    vers = DocumentVersion.query.filter(DocumentVersion.document_id.in_([d.id for d in docs]), DocumentVersion.is_current==True).all() if docs else []
    ver_by = {v.document_id: v for v in vers}

    company = Company.query.filter_by(id=company_id).first() if company_id else None
    prof = CompanyInvoiceProfile.query.filter_by(company_id=company_id).first() if company_id else None

    return render_template(
        'portal_customer.html',
        ok=True,
        error='',
        customer=c,
        token=token,
        invoices=invs,
        pay_by=pay_by,
        documents=docs,
        ver_by=ver_by,
        company=company,
        prof=prof,
    )


@bp.get('/portal/<token>/invoice/<int:invoice_id>/pdf')
def portal_invoice_pdf(token: str, invoice_id: int):
    """PDF download via portal token (no login)."""
    from io import BytesIO
    from flask import send_file
    from .models import Invoice, InvoiceItem, DocumentVersion, Company, CompanyInvoiceProfile
    from .pdf_invoice import IssuerProfile, render_invoice_pdf

    pt, c = _resolve_portal_token(token)
    if not pt or not c:
        abort(404)

    company_id = int(pt.company_id or c.company_id or 0)
    inv = Invoice.query.filter(
        Invoice.id == invoice_id,
        Invoice.user_id == int(pt.user_id),
        Invoice.company_id == company_id,
        Invoice.customer_name == c.name
    ).first()
    if not inv:
        abort(404)

    # If stored current PDF exists, serve it
    if getattr(inv, 'document_id', None):
        v = DocumentVersion.query.filter_by(document_id=int(inv.document_id), is_current=True).first()
        if v and (v.original_filename or '').lower().endswith('.pdf') and v.stored_filename:
            return send_from_directory(current_app.config["UPLOAD_FOLDER"], v.stored_filename, as_attachment=True, download_name=v.original_filename)

    items = InvoiceItem.query.filter_by(invoice_id=inv.id).order_by(InvoiceItem.id.asc()).all()
    company = Company.query.filter_by(id=company_id).first() if company_id else None
    prof = CompanyInvoiceProfile.query.filter_by(company_id=company_id).first() or CompanyInvoiceProfile(company_id=company_id)
    if not getattr(prof, 'id', None):
        db.session.add(prof)
        db.session.commit()

    issuer = IssuerProfile(
        company_name=(company.name or '') if company else '',
        company_address=(company.address or '') if company else '',
        vat_id=(company.vat_id or '') if company else '',
        tax_number=(company.tax_number or '') if company else '',
        issuer_email=(prof.issuer_email or ''),
        issuer_phone=(prof.issuer_phone or ''),
        bank_name=(prof.bank_name or ''),
        iban=(prof.iban or ''),
        bic=(prof.bic or ''),
        payment_terms_days=int(getattr(prof, 'payment_terms_days', 14) or 14),
        footer_text=(prof.footer_text or ''),
        small_business=bool(getattr(prof, 'small_business', False)),
        small_business_note=(prof.small_business_note or ''),
    )

    is_draft = (not bool(getattr(inv, 'is_final', False)))
    doc_label = 'Gutschrift' if (getattr(inv, 'doc_type', '') or 'invoice') == 'credit' else 'Rechnung'
    pdf_bytes = render_invoice_pdf(invoice=inv, items=items, issuer=issuer, is_draft=is_draft, document_label=doc_label)
    return send_file(BytesIO(pdf_bytes), mimetype='application/pdf', as_attachment=True, download_name=f"{inv.invoice_no or 'invoice'}.pdf")


@bp.get('/portal/<token>/doc/<int:version_id>/download')
def portal_document_download(token: str, version_id: int):
    from .models import DocumentVersion, CustomerDocumentLink
    pt, c = _resolve_portal_token(token)
    if not pt or not c:
        abort(404)

    v = DocumentVersion.query.filter_by(id=version_id, is_current=True).first()
    if not v or not v.stored_filename:
        abort(404)

    # Ensure the document belongs to the customer
    if CustomerDocumentLink.query.filter_by(customer_id=c.id, document_id=int(v.document_id)).first() is None:
        abort(403)

    return send_from_directory(current_app.config["UPLOAD_FOLDER"], v.stored_filename, as_attachment=True, download_name=(v.original_filename or 'document'))

@bp.get("/money")
@login_required
def money():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    accounts = BankAccount.query.filter(BankAccount.user_id==current_user.id, (BankAccount.company_id==active_company_id) | (BankAccount.company_id.is_(None))).order_by(BankAccount.created_at.desc()).all()

    # Performance: large tables can freeze the browser. We keep full access via "Alle".
    tx_all = (request.args.get('tx_all') or '') in ('1','true','yes')
    try:
        tx_limit = int(request.args.get('tx_limit') or 800)
    except Exception:
        tx_limit = 800
    tx_limit = max(100, min(5000, int(tx_limit)))

    tx_query = Transaction.query.filter(
        Transaction.user_id==current_user.id,
        (Transaction.company_id==active_company_id) | (Transaction.company_id.is_(None))
    ).order_by(Transaction.created_at.desc())

    if tx_all:
        txs = tx_query.all()
        tx_has_more = False
    else:
        txs = tx_query.limit(tx_limit + 1).all()
        tx_has_more = len(txs) > tx_limit
        if tx_has_more:
            txs = txs[:tx_limit]

    # Enterprise / GoBD finance data (append-only, auditfähig)
    from .models import (
        BankAccountDetails, BankImportBatch, BankMovement,
        Document, DocumentVersion, LedgerEntry, OpenItem, CashBookEntry, AuditEvent, ChartAccount
    )

    account_ids = [a.id for a in accounts]
    details = BankAccountDetails.query.filter(BankAccountDetails.bank_account_id.in_(account_ids)).all() if account_ids else []
    details_by_acc = {d.bank_account_id: d for d in details}

    imports = BankImportBatch.query.filter(BankImportBatch.user_id==current_user.id, (BankImportBatch.company_id==active_company_id) | (BankImportBatch.company_id.is_(None))).order_by(BankImportBatch.imported_at.desc()).limit(10).all()
    movements = BankMovement.query.filter(BankMovement.user_id==current_user.id, (BankMovement.company_id==active_company_id) | (BankMovement.company_id.is_(None))).order_by(BankMovement.created_at.desc()).limit(50).all()

    documents = Document.query.filter(Document.user_id==current_user.id, (Document.company_id==active_company_id) | (Document.company_id.is_(None))).order_by(Document.created_at.desc()).limit(25).all()
    doc_ids = [d.id for d in documents]
    doc_versions = DocumentVersion.query.filter(DocumentVersion.document_id.in_(doc_ids), DocumentVersion.is_current==True).all() if doc_ids else []
    doc_ver_by_doc = {v.document_id: v for v in doc_versions}

    ledger = LedgerEntry.query.filter(LedgerEntry.user_id==current_user.id, (LedgerEntry.company_id==active_company_id) | (LedgerEntry.company_id.is_(None))).order_by(LedgerEntry.id.desc()).limit(50).all()
    open_items = OpenItem.query.filter(OpenItem.user_id==current_user.id, (OpenItem.company_id==active_company_id) | (OpenItem.company_id.is_(None))).order_by(OpenItem.created_at.desc()).limit(50).all()
    cashbook = CashBookEntry.query.filter(CashBookEntry.user_id==current_user.id, (CashBookEntry.company_id==active_company_id) | (CashBookEntry.company_id.is_(None))).order_by(CashBookEntry.id.desc()).limit(50).all()
    audits = AuditEvent.query.filter(AuditEvent.user_id==current_user.id, (AuditEvent.company_id==active_company_id) | (AuditEvent.company_id.is_(None))).order_by(AuditEvent.id.desc()).limit(50).all()

    # Companies (Multi-Mandant)
    from .models import CompanyMember, Company
    memberships = CompanyMember.query.filter_by(user_id=current_user.id).all()
    cids = [m.company_id for m in memberships]
    companies = Company.query.filter(Company.id.in_(cids)).order_by(Company.id.asc()).all() if cids else []
    active_company = Company.query.filter_by(id=active_company_id).first()

    # Kontenrahmen für Dropdowns
    chart_accounts = ChartAccount.query.filter((ChartAccount.user_id==None) | (ChartAccount.user_id==current_user.id)).order_by(ChartAccount.skr.asc(), ChartAccount.code.asc()).all()

    # KPIs (aggregated in DB — stays fast even with many rows)
    kpis = build_money_kpis(current_user.id, active_company_id)

    return render_template(
        "money.html",
        user=current_user,
        companies=companies,
        active_company=active_company,
        active_company_id=active_company_id,
        accounts=accounts,
        account_details=details_by_acc,
        txs=txs,
        tx_limit=tx_limit,
        tx_all=tx_all,
        tx_has_more=tx_has_more,
        imports=imports,
        movements=movements,
        documents=documents,
        doc_versions=doc_ver_by_doc,
        ledger=ledger,
        open_items=open_items,
        cashbook=cashbook,
        audits=audits,
        chart_accounts=chart_accounts,
        kpis=kpis,
        csrf_token=csrf_token
    )


@bp.get('/steuer')
@login_required
def tax_center():
    """Steuercenter (USt) – konsolidierte USt-Übersicht + Exporte."""
    if not current_user.is_onboarded:
        return _redir('main.onboarding')

    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import Company
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None

    return render_template(
        'tax_center.html',
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )

@bp.get('/abschluss')
@login_required
def period_closing():
    """Periodenabschluss (Monat/Quartal) – Checks, Lock, Export-Paket."""
    if not current_user.is_onboarded:
        return _redir('main.onboarding')

    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import Company
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None

    return render_template(
        'period_closing.html',
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )


@bp.get('/konten-mapping')
@login_required
def account_mapping():
    """Konten-Mapping (SKR03/SKR04) – Regeln & Defaults für Buchung/DATEV."""
    if not current_user.is_onboarded:
        return _redir('main.onboarding')

    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import Company
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None

    return render_template(
        'account_mapping.html',
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )


@bp.get("/invoice/<int:invoice_id>/pdf")
@login_required
def invoice_pdf(invoice_id: int):
    """Download invoice PDF.

    If a finalized PDF is stored as a DocumentVersion, serve it.
    Otherwise, generate a PDF on-the-fly (draft watermark for non-final).
    """
    from io import BytesIO
    from flask import send_from_directory, send_file
    from .models import Invoice, InvoiceItem, DocumentVersion, Document, Company, CompanyInvoiceProfile
    from .pdf_invoice import IssuerProfile, render_invoice_pdf

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    inv = Invoice.query.filter_by(id=invoice_id, user_id=current_user.id).first()
    if not inv:
        abort(404)

    # Ensure user is within the correct tenant
    if inv.company_id and int(inv.company_id) != int(active_company_id):
        abort(403)

    # Try serving stored current PDF
    if getattr(inv, 'document_id', None):
        v = DocumentVersion.query.filter_by(document_id=int(inv.document_id), is_current=True).first()
        if v and (v.original_filename or '').lower().endswith('.pdf') and v.stored_filename:
            return send_from_directory(current_app.config["UPLOAD_FOLDER"], v.stored_filename, as_attachment=True, download_name=v.original_filename)

    # Generate on the fly
    items = InvoiceItem.query.filter_by(invoice_id=inv.id).order_by(InvoiceItem.id.asc()).all()
    company = Company.query.filter_by(id=active_company_id).first()
    prof = CompanyInvoiceProfile.query.filter_by(company_id=active_company_id).first() or CompanyInvoiceProfile(company_id=active_company_id)
    if not getattr(prof, 'id', None):
        db.session.add(prof)
        db.session.commit()

    issuer = IssuerProfile(
        company_name=(company.name or '') if company else '',
        company_address=(company.address or '') if company else '',
        vat_id=(company.vat_id or '') if company else '',
        tax_number=(company.tax_number or '') if company else '',
        issuer_email=(prof.issuer_email or ''),
        issuer_phone=(prof.issuer_phone or ''),
        bank_name=(prof.bank_name or ''),
        iban=(prof.iban or ''),
        bic=(prof.bic or ''),
        payment_terms_days=int(getattr(prof, 'payment_terms_days', 14) or 14),
        footer_text=(prof.footer_text or ''),
        small_business=bool(getattr(prof, 'small_business', False)),
        small_business_note=(prof.small_business_note or ''),
    )

    is_draft = (not bool(getattr(inv, 'is_final', False)))
    doc_label = 'Gutschrift' if (getattr(inv, 'doc_type', '') or 'invoice') == 'credit' else 'Rechnung'
    pdf_bytes = render_invoice_pdf(invoice=inv, items=items, issuer=issuer, is_draft=is_draft, document_label=doc_label)

    return send_file(BytesIO(pdf_bytes), mimetype='application/pdf', as_attachment=True, download_name=f"{inv.invoice_no or 'invoice'}.pdf")



@bp.get("/invoice/<int:invoice_id>/xrechnung.xml")
@login_required
def invoice_xrechnung_xml(invoice_id: int):
    """Download XRechnung (UBL) XML for an invoice (on-demand)."""
    from io import BytesIO
    from flask import send_file
    from .models import Invoice, InvoiceItem, Company, CompanyInvoiceProfile
    from .einvoice import build_xrechnung_ubl

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    inv = Invoice.query.filter_by(id=invoice_id, user_id=current_user.id).first()
    if not inv:
        abort(404)
    if inv.company_id and int(inv.company_id) != int(active_company_id):
        abort(403)

    items = InvoiceItem.query.filter_by(invoice_id=inv.id).order_by(InvoiceItem.id.asc()).all()
    company = Company.query.filter_by(id=active_company_id).first()
    prof = CompanyInvoiceProfile.query.filter_by(company_id=active_company_id).first() or CompanyInvoiceProfile(company_id=active_company_id)

    xml_bytes = build_xrechnung_ubl(inv, items, company, prof)
    fn = f"{(inv.invoice_no or 'invoice')}_XRechnung.xml"
    return send_file(BytesIO(xml_bytes), mimetype='application/xml', as_attachment=True, download_name=fn)


@bp.get("/invoice/<int:invoice_id>/zugferd.xml")
@login_required
def invoice_zugferd_xml(invoice_id: int):
    """Download ZUGFeRD/Factur‑X XML (CII) for an invoice (on-demand)."""
    from io import BytesIO
    from flask import send_file
    from .models import Invoice, InvoiceItem, Company, CompanyInvoiceProfile
    from .einvoice import build_zugferd_cii

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    inv = Invoice.query.filter_by(id=invoice_id, user_id=current_user.id).first()
    if not inv:
        abort(404)
    if inv.company_id and int(inv.company_id) != int(active_company_id):
        abort(403)

    items = InvoiceItem.query.filter_by(invoice_id=inv.id).order_by(InvoiceItem.id.asc()).all()
    company = Company.query.filter_by(id=active_company_id).first()
    prof = CompanyInvoiceProfile.query.filter_by(company_id=active_company_id).first() or CompanyInvoiceProfile(company_id=active_company_id)

    xml_bytes = build_zugferd_cii(inv, items, company, prof)
    fn = f"{(inv.invoice_no or 'invoice')}_ZUGFeRD.xml"
    return send_file(BytesIO(xml_bytes), mimetype='application/xml', as_attachment=True, download_name=fn)


@bp.get("/invoice/<int:invoice_id>/zugferd.pdf")
@login_required
def invoice_zugferd_pdf(invoice_id: int):
    """Download a hybrid PDF with embedded ZUGFeRD XML attachment (pragmatic).

    Note: PDF/A-3 is not enforced by this generator.
    """
    from io import BytesIO
    from flask import send_file
    from .models import Invoice, InvoiceItem, DocumentVersion, Company, CompanyInvoiceProfile, Document
    from .einvoice import build_zugferd_cii, embed_xml_into_pdf
    from .pdf_invoice import IssuerProfile, render_invoice_pdf

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    inv = Invoice.query.filter_by(id=invoice_id, user_id=current_user.id).first()
    if not inv:
        abort(404)
    if inv.company_id and int(inv.company_id) != int(active_company_id):
        abort(403)

    items = InvoiceItem.query.filter_by(invoice_id=inv.id).order_by(InvoiceItem.id.asc()).all()
    company = Company.query.filter_by(id=active_company_id).first()
    prof = CompanyInvoiceProfile.query.filter_by(company_id=active_company_id).first() or CompanyInvoiceProfile(company_id=active_company_id)

    # Prefer stored current PDF if available
    pdf_bytes = None
    if getattr(inv, 'document_id', None):
        v = DocumentVersion.query.filter_by(document_id=int(inv.document_id), is_current=True).first()
        if v and (v.original_filename or '').lower().endswith('.pdf') and v.stored_filename:
            try:
                p = (current_app.config["UPLOAD_FOLDER"].rstrip("/\\") + "/" + v.stored_filename)
                with open(p, "rb") as f:
                    pdf_bytes = f.read()
            except Exception:
                pdf_bytes = None

    if pdf_bytes is None:
        issuer = IssuerProfile(
            company_name=(company.name or '') if company else '',
            company_address=(company.address or '') if company else '',
            vat_id=(company.vat_id or '') if company else '',
            tax_number=(company.tax_number or '') if company else '',
            bank_name=(prof.bank_name or '') if prof else '',
            iban=(prof.iban or '') if prof else '',
            bic=(prof.bic or '') if prof else '',
            issuer_email=(getattr(prof, 'issuer_email', '') or '') if prof else '',
            issuer_phone=(getattr(prof, 'issuer_phone', '') or '') if prof else '',
            footer_text=(getattr(prof, 'footer_text', '') or '') if prof else '',
            small_business=bool(getattr(prof, 'small_business', False)) if prof else False,
            small_business_note=(getattr(prof, 'small_business_note', '') or '') if prof else '',
            payment_terms_days=int(getattr(prof, 'payment_terms_days', 14) or 14) if prof else 14,
        )
        is_draft = (not bool(getattr(inv, 'is_final', False)))
        doc_label = 'Gutschrift' if (getattr(inv, 'doc_type', '') or 'invoice') == 'credit' else 'Rechnung'
    pdf_bytes = render_invoice_pdf(invoice=inv, items=items, issuer=issuer, is_draft=is_draft, document_label=doc_label)

    xml_bytes = build_zugferd_cii(inv, items, company, prof)
    hybrid = embed_xml_into_pdf(pdf_bytes, xml_bytes, xml_filename="zugferd-invoice.xml")

    fn = f"{(inv.invoice_no or 'invoice')}_ZUGFeRD.pdf"
    return send_file(BytesIO(hybrid), mimetype='application/pdf', as_attachment=True, download_name=fn)

@bp.get("/search")
@login_required
def search():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    q = (request.args.get("q") or "").strip()
    customers = []
    expenses = []
    txs = []
    suppliers = []
    documents = []
    open_items = []
    ledger = []
    bank_movements = []

    if q:
        like = f"%{q}%"

        customers = Customer.query.filter(
            Customer.user_id == current_user.id,
            (Customer.company_id == active_company_id) | (Customer.company_id.is_(None)),
            Customer.name.ilike(like)
        ).order_by(Customer.id.desc()).limit(50).all()

        expenses = Expense.query.filter(
            Expense.user_id == current_user.id,
            (Expense.company_id == active_company_id) | (Expense.company_id.is_(None)),
            (Expense.supplier_name.ilike(like) | Expense.invoice_number.ilike(like) | Expense.description.ilike(like))
        ).order_by(Expense.created_at.desc()).limit(50).all()

        txs = Transaction.query.filter(
            Transaction.user_id == current_user.id,
            (Transaction.company_id == active_company_id) | (Transaction.company_id.is_(None)),
            Transaction.description.ilike(like)
        ).order_by(Transaction.created_at.desc()).limit(50).all()

        suppliers = Supplier.query.filter(
            Supplier.user_id == current_user.id,
            (Supplier.company_id == active_company_id) | (Supplier.company_id.is_(None)),
            (Supplier.name.ilike(like) | Supplier.vat_id.ilike(like))
        ).order_by(Supplier.updated_at.desc()).limit(50).all()

        documents = Document.query.filter(
            Document.user_id == current_user.id,
            (Document.company_id == active_company_id) | (Document.company_id.is_(None)),
            (Document.title.ilike(like) | Document.partner_name.ilike(like))
        ).order_by(Document.created_at.desc()).limit(50).all()

        open_items = OpenItem.query.filter(
            OpenItem.user_id == current_user.id,
            (OpenItem.company_id == active_company_id) | (OpenItem.company_id.is_(None)),
            (OpenItem.partner_name.ilike(like) | OpenItem.doc_no.ilike(like))
        ).order_by(OpenItem.created_at.desc()).limit(50).all()

        ledger = LedgerEntry.query.filter(
            LedgerEntry.user_id == current_user.id,
            (LedgerEntry.company_id == active_company_id) | (LedgerEntry.company_id.is_(None)),
            (LedgerEntry.text.ilike(like) | LedgerEntry.doc_no.ilike(like) | LedgerEntry.konto.ilike(like) | LedgerEntry.gegenkonto.ilike(like))
        ).order_by(LedgerEntry.id.desc()).limit(50).all()

        bank_movements = BankMovement.query.filter(
            BankMovement.user_id == current_user.id,
            (BankMovement.company_id == active_company_id) | (BankMovement.company_id.is_(None)),
            (BankMovement.description.ilike(like) | BankMovement.reference.ilike(like) | BankMovement.counterparty_name.ilike(like))
        ).order_by(BankMovement.booking_date.desc().nullslast(), BankMovement.id.desc()).limit(50).all()

    return render_template(
        "search.html",
        user=current_user,
        q=q,
        customers=customers,
        expenses=expenses,
        txs=txs,
        suppliers=suppliers,
        documents=documents,
        open_items=open_items,
        ledger=ledger,
        bank_movements=bank_movements,
    )

@bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    csrf_token = ensure_csrf_token()

    # Active company context (for branding)
    active_company = None
    active_company_id = None
    try:
        if current_user.is_onboarded:
            ensure_default_company(db.session, current_user)
            active_company_id = get_active_company_id(db.session, current_user)
            active_company = Company.query.filter_by(id=active_company_id).first()
    except Exception:
        active_company = None
        active_company_id = None

    def _norm_hex(v: str) -> str:
        s = (v or '').strip()
        if not s:
            return ''
        if not s.startswith('#'):
            s = '#' + s
        s = s.strip()
        if len(s) == 4:
            s = '#' + s[1]*2 + s[2]*2 + s[3]*2
        if len(s) != 7:
            return ''
        try:
            int(s[1:], 16)
            return s.lower()
        except Exception:
            return ''

    def _norm_font(v: str) -> str:
        # Keep it simple: allow a controlled set + a "custom" safe string.
        s = (v or '').strip()
        if not s:
            return ''
        # very conservative sanitation (no ; or { } etc)
        if any(x in s for x in [';', '{', '}', '\\n']):
            return ''
        return s[:120]

    if request.method == "POST":
        validate_csrf()
        kind = (request.form.get('form_kind') or 'profile').strip().lower()

        if kind == 'branding':
            if not current_user.is_onboarded:
                flash("Bitte erst Onboarding abschließen.", "warning")
                return _redir("main.onboarding")

            if not active_company:
                flash("Keine aktive Firma gefunden.", "danger")
                return redirect(url_for("main.settings"))

            active_company.brand_logo_url = (request.form.get('brand_logo_url') or '').strip()[:255]
            active_company.brand_accent = _norm_hex(request.form.get('brand_accent') or '')
            active_company.brand_accent2 = _norm_hex(request.form.get('brand_accent2') or '')
            active_company.brand_font = _norm_font(request.form.get('brand_font') or '')

            th = (request.form.get('brand_theme') or '').strip().lower()
            pr = (request.form.get('brand_preset') or '').strip().lower()
            active_company.brand_theme = th if th in ('tesla','cyber','') else ''
            active_company.brand_preset = pr if pr in ('glass','solid','neon','') else ''

            db.session.commit()
            flash("Branding gespeichert (Firma).", "success")
            return redirect(url_for("main.settings"))

        # default: profile
        company_name = (request.form.get("company_name") or "").strip()
        business_type = (request.form.get("business_type") or "").strip()
        current_user.company_name = company_name
        current_user.business_type = business_type
        db.session.commit()
        flash("Einstellungen gespeichert.", "success")
        return redirect(url_for("main.settings"))

    return render_template(
        "settings.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )


@bp.get('/workspace-live/settings/setup-studio')
@login_required
def workspace_live_settings_setup_studio():
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    snapshot = build_setup_studio_context(active_company_id, current_user.id) if active_company_id else {}
    return render_template(
        'workspace_live_settings_setup_studio.html',
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
        csrf_token=ensure_csrf_token(),
        snapshot=snapshot,
        preset_summaries=list_branch_presets(),
    )


@bp.get('/workspace-live/settings/control-center')
@login_required
def workspace_live_settings_control_center():
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    snapshot = build_premium_control_snapshot(active_company_id, current_user.id) if active_company_id else {}
    return render_template(
        'workspace_live_settings_control_center.html',
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
        snapshot=snapshot,
    )


@bp.route('/workspace-live/settings/brand-studio', methods=['GET', 'POST'])
@login_required
def workspace_live_settings_brand_studio():
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    if not active_company_id or not active_company:
        return _redir('main.settings')

    module_cfg = CompanyModuleConfig.query.filter_by(company_id=active_company_id).first()

    def _norm_hex(v: str) -> str:
        s = (v or '').strip()
        if not s:
            return ''
        if not s.startswith('#'):
            s = '#' + s
        if len(s) == 4:
            s = '#' + s[1]*2 + s[2]*2 + s[3]*2
        if len(s) != 7:
            return ''
        try:
            int(s[1:], 16)
            return s.lower()
        except Exception:
            return ''

    def _norm_font(v: str) -> str:
        s = (v or '').strip()
        if not s:
            return ''
        if any(x in s for x in [';', '{', '}', '\n']):
            return ''
        return s[:120]

    if request.method == 'POST':
        validate_csrf()
        action = (request.form.get('action') or 'save').strip().lower()
        if action == 'apply_theme':
            preset_key = (request.form.get('theme_preset') or 'clean').strip().lower()
            theme = dict(THEME_PRESETS.get(preset_key) or THEME_PRESETS['clean'])
            active_company.brand_theme = theme.get('brand_theme', '')
            active_company.brand_preset = theme.get('brand_preset', '')
            active_company.brand_accent = theme.get('brand_accent', '')
            active_company.brand_accent2 = theme.get('brand_accent2', '')
            active_company.brand_font = theme.get('brand_font', '')
            db.session.commit()
            flash('Theme-Preset angewendet.', 'success')
            return _redir('main.workspace_live_settings_brand_studio')

        active_company.brand_logo_url = (request.form.get('brand_logo_url') or '').strip()[:255]
        active_company.brand_accent = _norm_hex(request.form.get('brand_accent') or '')
        active_company.brand_accent2 = _norm_hex(request.form.get('brand_accent2') or '')
        active_company.brand_font = _norm_font(request.form.get('brand_font') or '')
        th = (request.form.get('brand_theme') or '').strip().lower()
        pr = (request.form.get('brand_preset') or '').strip().lower()
        active_company.brand_theme = th if th in ('tesla', 'cyber', '') else ''
        active_company.brand_preset = pr if pr in ('glass', 'solid', 'neon', '') else ''

        extras = {}
        for key in ('portal_label', 'portal_headline', 'invoice_tagline', 'support_email', 'support_phone', 'custom_domain', 'email_signature', 'primary_cta_label', 'pdf_highlight'):
            val = request.form.get(key)
            if val is None:
                continue
            val = (val or '').strip()
            if key == 'email_signature':
                extras[key] = val[:1000]
            else:
                extras[key] = val[:255]
        row = upsert_brand_extras(module_cfg, extras)
        if row.company_id is None:
            row.company_id = active_company_id
        if module_cfg is None:
            row.enabled_json = row.enabled_json or []
            db.session.add(row)
            module_cfg = row
        db.session.commit()
        flash('Brand Studio gespeichert.', 'success')
        return _redir('main.workspace_live_settings_brand_studio')

    snapshot = build_brand_studio_snapshot(active_company_id, current_user.id)
    return render_template(
        'workspace_live_settings_brand_studio.html',
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
        csrf_token=ensure_csrf_token(),
        snapshot=snapshot,
    )


@bp.get('/workspace-live/settings/billing-control')
@login_required
def workspace_live_settings_billing_control():
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    snapshot = build_billing_control_snapshot(active_company_id, current_user.id) if active_company_id else {}
    return render_template(
        'workspace_live_settings_billing_control.html',
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
        snapshot=snapshot,
    )


@bp.get("/workspace-live/settings/branch-template")
@login_required
def workspace_live_branch_template():
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_branch_template.html",
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
    )


@bp.get("/workspace-live/settings/custom-fields")
@login_required
def workspace_live_custom_fields():
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_custom_fields.html",
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
    )


def _render_team_control(initial_tab: str = "team"):
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_roles_permissions.html",
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
        initial_tab=(initial_tab or "team"),
    )


@bp.get("/workspace-live/settings/roles-permissions")
@login_required
def workspace_live_roles_permissions():
    return _render_team_control("team")


@bp.get("/workspace-live/settings/team-invitations")
@login_required
def workspace_live_team_invitations():
    return _render_team_control("invites")


@bp.get("/workspace-live/settings/team-approvals")
@login_required
def workspace_live_team_approvals():
    return _render_team_control("approvals")


@bp.get("/workspace-live/settings/team-activity")
@login_required
def workspace_live_team_activity():
    return _render_team_control("activity")


@bp.route("/team-invite/<token>", methods=["GET", "POST"])
@login_required
def team_invite_accept(token: str):
    token_hash = hash_token(token)
    invite = TeamInvitation.query.filter_by(invite_token_hash=token_hash).first()
    if not invite:
        abort(404)
    company = Company.query.filter_by(id=invite.company_id).first()
    email_match = (current_user.email or '').strip().lower() == (invite.email or '').strip().lower()
    expired = bool(invite.expires_at and invite.expires_at < datetime.utcnow())
    accepted = (invite.status or '') == 'accepted'
    if request.method == 'POST':
        validate_csrf()
        if expired:
            flash('Einladung ist abgelaufen.', 'danger')
            return redirect(url_for('main.team_invite_accept', token=token))
        if not email_match:
            flash('Diese Einladung ist für eine andere E-Mail-Adresse ausgestellt.', 'danger')
            return redirect(url_for('main.team_invite_accept', token=token))
        if not accepted:
            membership = CompanyMember.query.filter_by(company_id=invite.company_id, user_id=current_user.id).first()
            if not membership:
                membership = CompanyMember(company_id=invite.company_id, user_id=current_user.id, role=(invite.role or 'staff'))
                db.session.add(membership)
            else:
                membership.role = (invite.role or membership.role or 'staff')
            invite.status = 'accepted'
            invite.accepted_at = datetime.utcnow()
            db.session.commit()
            flash('Einladung angenommen. Du bist jetzt dem Team hinzugefügt.', 'success')
        return redirect(url_for('main.workspace_live_roles_permissions'))
    return render_template('team_invite_accept.html', invite=invite, company=company, email_match=email_match, expired=expired, accepted=accepted)




@bp.route('/workspace-live/settings/workspace-experience', methods=['GET', 'POST'])
@login_required
def workspace_live_settings_workspace_experience():
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    pref = _get_workspace_ui_preference(active_company_id, create=True)
    if request.method == 'POST':
        validate_csrf()
        pref.density = (request.form.get('density') or 'comfortable').strip()[:20]
        pref.table_density = (request.form.get('table_density') or 'comfortable').strip()[:20]
        pref.nav_mode = (request.form.get('nav_mode') or 'expanded').strip()[:20]
        pref.reduce_motion = (request.form.get('reduce_motion') or '') in {'1','true','on','yes'}
        pref.sticky_filters = (request.form.get('sticky_filters') or '') in {'1','true','on','yes'}
        pref.remember_split = (request.form.get('remember_split') or '') in {'1','true','on','yes'}
        pref.show_empty_tips = (request.form.get('show_empty_tips') or '') in {'1','true','on','yes'}
        pref.mobile_action_bar = (request.form.get('mobile_action_bar') or '') in {'1','true','on','yes'}
        pref.default_per_page = max(10, min(200, int(request.form.get('default_per_page') or 25)))
        pref.split_ratio = max(30, min(70, int(request.form.get('split_ratio') or 50)))
        sections, flat, by_code, stats = _premium_sections_with_urls()
        start_code = (request.form.get('default_start_code') or 'dashboard/overview').strip().strip('/')
        pref.default_start_code = start_code if by_code.get(start_code) else 'dashboard/overview'
        db.session.commit()
        flash('Workspace-Erlebnis gespeichert.', 'success')
        return redirect(url_for('main.workspace_live_settings_workspace_experience'))
    sections, flat, by_code, stats = _premium_sections_with_urls()
    module_choices = [
        {'code': x.get('code'), 'title': x.get('title'), 'section_key': x.get('section_key')}
        for x in flat if (x.get('status') == 'implemented' or x.get('endpoint'))
    ]
    return render_template('workspace_live_settings_workspace_experience.html', user=current_user, active_company_id=active_company_id, csrf_token=ensure_csrf_token(), pref=pref, module_choices=module_choices)


@bp.get('/workspace-live/settings/workspace-favorites')
@login_required
def workspace_live_settings_workspace_favorites():
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    sections, flat, by_code, stats = _premium_sections_with_urls()
    rows = _workspace_favorite_rows(active_company_id, by_code, limit=999)
    return render_template('workspace_live_settings_workspace_favorites.html', user=current_user, active_company_id=active_company_id, csrf_token=ensure_csrf_token(), rows=rows)


@bp.get('/workspace-live/settings/saved-views')
@login_required
def workspace_live_settings_saved_views():
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    sections, flat, by_code, stats = _premium_sections_with_urls()
    rows = _workspace_saved_view_rows(active_company_id, by_code, limit=999)
    grouped = {}
    for row in rows:
        grouped.setdefault(row.get('module_title') or row.get('module_code'), []).append(row)
    return render_template('workspace_live_settings_saved_views.html', user=current_user, active_company_id=active_company_id, csrf_token=ensure_csrf_token(), rows=rows, grouped=grouped)

@bp.get("/workspace-live/settings/workflows")
@login_required
def workspace_live_workflows():
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_workflows.html",
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
    )



def _ensure_step4_defaults(active_company_id: int, settings, prof):
    from .models import CompanyTaxRule, CompanyCurrencyProfile, PaymentMethodConfig, IntegrationProfile, BankConnection

    # Numbering configs
    for key in ('quote', 'sales_order', 'invoice', 'credit_note', 'customer', 'supplier'):
        get_or_create_numbering_config(db.session, active_company_id, key)

    if CompanyTaxRule.query.filter_by(company_id=active_company_id).count() == 0:
        defaults = [
            {'code': 'DE_STD_19', 'name': 'Deutschland Standard 19%', 'tax_rate': 19.0, 'tax_mode': 'standard', 'region_scope': 'domestic', 'tax_key': '19', 'account_hint': 'USt 19%', 'note': 'Standardfall Deutschland', 'is_default': True, 'sort_order': 10},
            {'code': 'DE_RED_7', 'name': 'Deutschland reduziert 7%', 'tax_rate': 7.0, 'tax_mode': 'standard', 'region_scope': 'domestic', 'tax_key': '07', 'account_hint': 'USt 7%', 'note': 'Ermäßigter Satz / je nach Branche', 'is_default': False, 'sort_order': 20},
            {'code': 'DE_KU', 'name': 'Kleinunternehmer', 'tax_rate': 0.0, 'tax_mode': 'small_business', 'region_scope': 'domestic', 'tax_key': '', 'account_hint': '§19 UStG', 'note': 'Ohne USt-Ausweis', 'is_default': False, 'sort_order': 30},
            {'code': 'EU_B2B_RC', 'name': 'EU B2B Reverse Charge', 'tax_rate': 0.0, 'tax_mode': 'eu_b2b', 'region_scope': 'eu', 'tax_key': '', 'account_hint': 'Reverse Charge', 'note': 'Innergemeinschaftliche B2B-Leistung/Lieferung', 'is_default': False, 'sort_order': 40},
            {'code': 'EXPORT_0', 'name': 'Ausland / Export steuerfrei', 'tax_rate': 0.0, 'tax_mode': 'export', 'region_scope': 'international', 'tax_key': '', 'account_hint': 'Export', 'note': 'Drittland / steuerfrei je Vorgang', 'is_default': False, 'sort_order': 50},
        ]
        for row in defaults:
            db.session.add(CompanyTaxRule(company_id=active_company_id, is_active=True, **row))

    if CompanyCurrencyProfile.query.filter_by(company_id=active_company_id).count() == 0:
        base = ((getattr(settings, 'currency', '') or 'EUR').strip().upper() or 'EUR')[:10]
        defaults = [
            {'code': base, 'label': base, 'symbol': '€' if base == 'EUR' else base, 'rate_to_base': 1.0, 'rounding_decimals': 2, 'is_base': True, 'is_active': True, 'sort_order': 10, 'note': 'Basiswährung'},
            {'code': 'USD', 'label': 'US Dollar', 'symbol': '$', 'rate_to_base': 1.08 if base == 'EUR' else 1.0, 'rounding_decimals': 2, 'is_base': base == 'USD', 'is_active': base == 'USD', 'sort_order': 20, 'note': 'Für internationale Rechnungen'},
            {'code': 'CHF', 'label': 'Schweizer Franken', 'symbol': 'CHF', 'rate_to_base': 0.96 if base == 'EUR' else 1.0, 'rounding_decimals': 2, 'is_base': base == 'CHF', 'is_active': base == 'CHF', 'sort_order': 30, 'note': 'DACH / Schweiz'},
            {'code': 'GBP', 'label': 'Britisches Pfund', 'symbol': '£', 'rate_to_base': 0.86 if base == 'EUR' else 1.0, 'rounding_decimals': 2, 'is_base': base == 'GBP', 'is_active': False, 'sort_order': 40, 'note': 'UK / internationale Projekte'},
        ]
        seen = set()
        for row in defaults:
            code = row['code']
            if code in seen:
                continue
            seen.add(code)
            db.session.add(CompanyCurrencyProfile(company_id=active_company_id, **row))

    if PaymentMethodConfig.query.filter_by(company_id=active_company_id).count() == 0:
        defaults = [
            {'method_key': 'bank_transfer', 'label': 'Überweisung', 'category': 'bank', 'instructions': 'Bitte unter Angabe der Rechnungsnummer überweisen.', 'account_holder': '', 'iban': getattr(prof, 'iban', '') or '', 'bic': getattr(prof, 'bic', '') or '', 'provider_name': getattr(prof, 'bank_name', '') or '', 'due_days': int(getattr(prof, 'payment_terms_days', 14) or 14), 'is_default': True, 'is_active': True, 'sort_order': 10, 'checkout_hint': 'Klassischer B2B-Standard'},
            {'method_key': 'cash', 'label': 'Bar', 'category': 'cash', 'instructions': 'Barzahlung bei Leistungserbringung oder Abholung.', 'provider_name': '', 'due_days': 0, 'is_default': False, 'is_active': True, 'sort_order': 20, 'checkout_hint': 'Lokal / POS / Kasse'},
            {'method_key': 'card', 'label': 'Karte', 'category': 'card', 'instructions': 'Kartenzahlung vor Ort oder via Terminal/Link.', 'provider_name': 'Terminal / PSP', 'due_days': 0, 'fee_percent': 0.0, 'is_default': False, 'is_active': True, 'sort_order': 30, 'checkout_hint': 'Vor Ort / online'},
            {'method_key': 'sepa', 'label': 'SEPA-Lastschrift', 'category': 'sepa', 'instructions': 'SEPA-Mandat erforderlich. Einzug erfolgt fristgerecht.', 'provider_name': 'SEPA', 'due_days': 0, 'is_default': False, 'is_active': False, 'sort_order': 40, 'checkout_hint': 'Wiederkehrend / Abo'},
            {'method_key': 'paypal', 'label': 'PayPal / Wallet', 'category': 'wallet', 'instructions': 'Wallet- oder Checkout-Link nutzen.', 'provider_name': 'PayPal', 'due_days': 0, 'is_default': False, 'is_active': False, 'sort_order': 50, 'checkout_hint': 'Schnellzahlung'},
            {'method_key': 'stripe', 'label': 'Stripe / Payment Link', 'category': 'wallet', 'instructions': 'Zahlung per Stripe-Link oder Checkout.', 'provider_name': 'Stripe', 'due_days': 0, 'is_default': False, 'is_active': False, 'sort_order': 60, 'checkout_hint': 'Online-Zahlung'},
            {'method_key': 'invoice', 'label': 'Rechnung / auf Ziel', 'category': 'manual', 'instructions': 'Klassische B2B-Abrechnung auf Zahlungsziel.', 'provider_name': 'Intern', 'due_days': int(getattr(prof, 'payment_terms_days', 14) or 14), 'is_default': False, 'is_active': True, 'sort_order': 70, 'checkout_hint': 'Projekt / Dienstleistung'},
        ]
        for row in defaults:
            db.session.add(PaymentMethodConfig(company_id=active_company_id, fee_fixed=0.0, fee_percent=float(row.get('fee_percent', 0.0) or 0.0), **row))

    if IntegrationProfile.query.filter_by(company_id=active_company_id).count() == 0:
        try:
            bank_connected = BankConnection.query.filter_by(company_id=active_company_id).count() > 0
        except Exception:
            bank_connected = False
        defaults = [
            {'slug': 'stripe', 'category': 'payment', 'provider_name': 'Stripe', 'status': 'configured' if ((getattr(current_user, 'stripe_customer_id', '') or '').strip()) else 'planned', 'mode': 'live', 'enabled': bool((getattr(current_user, 'stripe_customer_id', '') or '').strip()), 'sort_order': 10, 'external_id': (getattr(current_user, 'stripe_customer_id', '') or '')[:160], 'endpoint_url': '/api/billing/stripe/webhook', 'webhook_url': '/api/billing/stripe/webhook', 'notes': 'Payments / Billing / Payment Links'},
            {'slug': 'bank', 'category': 'bank', 'provider_name': 'PSD2 / Bank Sync', 'status': 'connected' if bank_connected else 'planned', 'mode': 'live', 'enabled': bank_connected, 'sort_order': 20, 'notes': 'Bankkonten, Matching, Zahlungseingänge'},
            {'slug': 'email', 'category': 'email', 'provider_name': 'SMTP / Postfach', 'status': 'configured' if ((getattr(prof, 'issuer_email', '') or '').strip()) else 'planned', 'mode': 'manual', 'enabled': bool((getattr(prof, 'issuer_email', '') or '').strip()), 'sort_order': 30, 'inbound_address': (getattr(prof, 'issuer_email', '') or '')[:255], 'notes': 'Versand von Rechnungen / Workflows / Inbox'},
            {'slug': 'api', 'category': 'api', 'provider_name': 'REST API / Webhooks', 'status': 'configured', 'mode': 'sandbox', 'enabled': True, 'sort_order': 40, 'endpoint_url': '/api', 'webhook_url': '/api/hooks/company', 'notes': 'ERP/Shop/BI-Integration per API'},
            {'slug': 'datev', 'category': 'accounting', 'provider_name': 'DATEV / Export', 'status': 'planned', 'mode': 'manual', 'enabled': False, 'sort_order': 50, 'notes': 'Buchhaltung / Kanzlei / Exportprofile'},
            {'slug': 'lexoffice', 'category': 'accounting', 'provider_name': 'lexoffice', 'status': 'planned', 'mode': 'sandbox', 'enabled': False, 'sort_order': 60, 'notes': 'Zukünftige Connector-Vorbereitung'},
            {'slug': 'shop', 'category': 'shop', 'provider_name': 'Shop / E-Commerce', 'status': 'planned', 'mode': 'sandbox', 'enabled': False, 'sort_order': 70, 'notes': 'Bestellungen / Produkte / Zahlungsstatus'},
        ]
        for row in defaults:
            db.session.add(IntegrationProfile(company_id=active_company_id, scopes_json=[], settings_json={}, **row))

    try:
        db.session.commit()
    except Exception:
        db.session.rollback()


@bp.route("/workspace-live/settings/number-ranges", methods=["GET", "POST"])
@login_required
def workspace_live_settings_number_ranges():
    if not current_user.is_onboarded:
        return _redir_top("main.onboarding")
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    settings = CompanySettings.query.filter_by(company_id=active_company_id).first()
    if settings is None:
        settings = CompanySettings(company_id=active_company_id)
        db.session.add(settings)
        db.session.commit()
    prof = CompanyInvoiceProfile.query.filter_by(company_id=active_company_id).first()
    if prof is None:
        prof = CompanyInvoiceProfile(company_id=active_company_id)
        db.session.add(prof)
        db.session.commit()
    _ensure_step4_defaults(active_company_id, settings, prof)

    keys = [('quote', 'Angebot'), ('sales_order', 'Auftrag'), ('invoice', 'Rechnung'), ('credit_note', 'Gutschrift'), ('customer', 'Kunde'), ('supplier', 'Lieferant')]

    if request.method == 'POST':
        validate_csrf()
        action = (request.form.get('action') or 'save').strip().lower()
        from .models import NumberSequence
        try:
            if action == 'reset':
                reset_key = (request.form.get('reset_key') or '').strip().lower()
                if reset_key == 'all':
                    NumberSequence.query.filter_by(company_id=active_company_id).delete(synchronize_session=False)
                    flash('Alle Zähler wurden auf Startwerte zurückgesetzt.', 'success')
                elif reset_key:
                    NumberSequence.query.filter_by(company_id=active_company_id, key=reset_key).delete(synchronize_session=False)
                    flash('Zähler zurückgesetzt.', 'success')
                db.session.commit()
                return _redir('main.workspace_live_settings_number_ranges')

            save_key = (request.form.get('config_key') or '').strip().lower()
            if save_key not in {k for k, _ in keys}:
                flash('Konfiguration nicht erkannt.', 'warning')
                return _redir('main.workspace_live_settings_number_ranges')
            cfg = get_or_create_numbering_config(db.session, active_company_id, save_key)
            cfg.prefix = (request.form.get(f'{save_key}_prefix') or cfg.prefix or '').strip()[:40]
            cfg.suffix = (request.form.get(f'{save_key}_suffix') or '').strip()[:40]
            cfg.separator = (request.form.get(f'{save_key}_separator') or '-').strip()[:8]
            try:
                cfg.pad_length = max(1, min(12, int(request.form.get(f'{save_key}_pad_length') or cfg.pad_length or 4)))
            except Exception:
                pass
            try:
                cfg.start_no = max(1, min(99999999, int(request.form.get(f'{save_key}_start_no') or cfg.start_no or 1)))
            except Exception:
                pass
            reset_policy = (request.form.get(f'{save_key}_reset_policy') or cfg.reset_policy or 'yearly').strip().lower()
            cfg.reset_policy = reset_policy if reset_policy in ('yearly', 'never') else 'yearly'
            cfg.include_year = bool(request.form.get(f'{save_key}_include_year'))
            try:
                cfg.year_digits = int(request.form.get(f'{save_key}_year_digits') or cfg.year_digits or 4)
            except Exception:
                pass
            if cfg.year_digits not in (0, 2, 4):
                cfg.year_digits = 4
            cfg.notes = (request.form.get(f'{save_key}_notes') or '').strip()[:255]
            db.session.commit()
            flash('Nummernkreis gespeichert.', 'success')
        except Exception:
            db.session.rollback()
            flash('Nummernkreise konnten nicht gespeichert werden.', 'danger')
        return _redir('main.workspace_live_settings_number_ranges')

    rows = []
    for key, label in keys:
        cfg = get_or_create_numbering_config(db.session, active_company_id, key)
        preview, current_no, _ = peek_next_number(db.session, active_company_id, key)
        rows.append({'key': key, 'label': label, 'config': cfg, 'preview': preview, 'current_no': current_no})
    rows.sort(key=lambda x: keys.index((x['key'], x['label'])))
    return render_template('workspace_live_settings_number_ranges.html', user=current_user, active_company=active_company, active_company_id=active_company_id, csrf_token=ensure_csrf_token(), rows=rows)


@bp.route("/workspace-live/settings/tax", methods=["GET", "POST"])
@login_required
def workspace_live_settings_tax():
    if not current_user.is_onboarded:
        return _redir_top('main.onboarding')
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    settings = CompanySettings.query.filter_by(company_id=active_company_id).first()
    if settings is None:
        settings = CompanySettings(company_id=active_company_id)
        db.session.add(settings)
        db.session.commit()
    prof = CompanyInvoiceProfile.query.filter_by(company_id=active_company_id).first()
    if prof is None:
        prof = CompanyInvoiceProfile(company_id=active_company_id)
        db.session.add(prof)
        db.session.commit()
    _ensure_step4_defaults(active_company_id, settings, prof)
    from .models import CompanyTaxRule, CompanyCurrencyProfile

    if request.method == 'POST':
        validate_csrf()
        action = (request.form.get('action') or 'save_defaults').strip().lower()
        try:
            if action == 'save_defaults':
                settings.country = (request.form.get('country') or settings.country or 'DE').strip()[:20]
                settings.language = (request.form.get('language') or settings.language or 'de').strip()[:20]
                settings.currency = (request.form.get('currency') or settings.currency or 'EUR').strip().upper()[:10]
                settings.timezone = (request.form.get('timezone') or settings.timezone or 'Europe/Berlin').strip()[:64]
                dtm = (request.form.get('default_tax_mode') or settings.default_tax_mode or 'standard').strip().lower()
                settings.default_tax_mode = dtm if dtm in ('standard','small_business','reverse_charge','eu_b2b','export') else 'standard'
                try:
                    fy = int(request.form.get('fiscal_year_start_month') or settings.fiscal_year_start_month or 1)
                except Exception:
                    fy = 1
                settings.fiscal_year_start_month = max(1, min(12, fy))
                rates = []
                raw_rates = (request.form.get('vat_rates') or '').strip()
                for part in raw_rates.replace(';', ',').split(','):
                    part = part.strip().replace('%', '')
                    if not part:
                        continue
                    try:
                        rates.append(round(float(part.replace(',', '.')), 2))
                    except Exception:
                        continue
                settings.vat_rates_json = rates
                prof.small_business = bool(request.form.get('small_business'))
                prof.small_business_note = (request.form.get('small_business_note') or '').strip()[:255]
                # keep one base currency in sync
                base_row = CompanyCurrencyProfile.query.filter_by(company_id=active_company_id, code=settings.currency).first()
                if base_row is None:
                    base_row = CompanyCurrencyProfile(company_id=active_company_id, code=settings.currency, label=settings.currency, symbol=settings.currency, rate_to_base=1.0, rounding_decimals=2, is_active=True, is_base=True, sort_order=5, note='Basiswährung')
                    db.session.add(base_row)
                CompanyCurrencyProfile.query.filter_by(company_id=active_company_id).update({'is_base': False})
                base_row.is_base = True
                base_row.is_active = True
                base_row.rate_to_base = 1.0
                db.session.commit()
                flash('Steuer- und Firmen-Defaults gespeichert.', 'success')
                return _redir('main.workspace_live_settings_tax')

            if action == 'save_tax_rule':
                row_id = int(request.form.get('tax_rule_id') or 0)
                row = CompanyTaxRule.query.filter_by(company_id=active_company_id, id=row_id).first() if row_id else CompanyTaxRule(company_id=active_company_id)
                if row_id == 0:
                    db.session.add(row)
                row.code = (request.form.get('code') or '').strip()[:40] or f'RULE-{int(datetime.utcnow().timestamp())}'
                row.name = (request.form.get('name') or '').strip()[:160]
                row.tax_rate = safe_float(request.form.get('tax_rate'), 0.0)
                row.tax_mode = (request.form.get('tax_mode') or 'standard').strip()[:20]
                if row.tax_mode not in ('standard','small_business','reverse_charge','eu_b2b','export','taxfree'):
                    row.tax_mode = 'standard'
                row.region_scope = (request.form.get('region_scope') or 'domestic').strip()[:30]
                row.country_code = (request.form.get('country_code') or '').strip()[:10]
                row.account_hint = (request.form.get('account_hint') or '').strip()[:40]
                row.tax_key = (request.form.get('tax_key') or '').strip()[:10]
                row.note = (request.form.get('note') or '').strip()[:255]
                row.is_active = bool(request.form.get('is_active'))
                row.is_default = bool(request.form.get('is_default'))
                try:
                    row.sort_order = int(request.form.get('sort_order') or row.sort_order or 0)
                except Exception:
                    pass
                db.session.flush()
                if row.is_default:
                    CompanyTaxRule.query.filter(CompanyTaxRule.company_id == active_company_id, CompanyTaxRule.id != row.id).update({'is_default': False})
                db.session.commit()
                flash('Steuerregel gespeichert.', 'success')
                return _redir('main.workspace_live_settings_tax')

            if action == 'delete_tax_rule':
                row_id = int(request.form.get('tax_rule_id') or 0)
                row = CompanyTaxRule.query.filter_by(company_id=active_company_id, id=row_id).first()
                if row:
                    db.session.delete(row)
                    db.session.commit()
                    flash('Steuerregel gelöscht.', 'success')
                return _redir('main.workspace_live_settings_tax')

            if action == 'save_currency':
                row_id = int(request.form.get('currency_id') or 0)
                row = CompanyCurrencyProfile.query.filter_by(company_id=active_company_id, id=row_id).first() if row_id else CompanyCurrencyProfile(company_id=active_company_id)
                if row_id == 0:
                    db.session.add(row)
                row.code = (request.form.get('code') or 'EUR').strip().upper()[:10]
                row.label = (request.form.get('label') or row.code).strip()[:80]
                row.symbol = (request.form.get('symbol') or row.code).strip()[:10]
                row.rate_to_base = max(0.000001, safe_float(request.form.get('rate_to_base'), 1.0))
                try:
                    row.rounding_decimals = max(0, min(4, int(request.form.get('rounding_decimals') or row.rounding_decimals or 2)))
                except Exception:
                    row.rounding_decimals = 2
                row.note = (request.form.get('note') or '').strip()[:255]
                row.is_active = bool(request.form.get('is_active'))
                row.is_base = bool(request.form.get('is_base'))
                try:
                    row.sort_order = int(request.form.get('sort_order') or row.sort_order or 0)
                except Exception:
                    pass
                db.session.flush()
                if row.is_base:
                    CompanyCurrencyProfile.query.filter(CompanyCurrencyProfile.company_id == active_company_id, CompanyCurrencyProfile.id != row.id).update({'is_base': False})
                    settings.currency = row.code
                    row.rate_to_base = 1.0
                    row.is_active = True
                db.session.commit()
                flash('Währungsprofil gespeichert.', 'success')
                return _redir('main.workspace_live_settings_tax')

            if action == 'delete_currency':
                row_id = int(request.form.get('currency_id') or 0)
                row = CompanyCurrencyProfile.query.filter_by(company_id=active_company_id, id=row_id).first()
                if row and not row.is_base:
                    db.session.delete(row)
                    db.session.commit()
                    flash('Währungsprofil gelöscht.', 'success')
                else:
                    flash('Die Basiswährung kann nicht gelöscht werden.', 'warning')
                return _redir('main.workspace_live_settings_tax')
        except Exception:
            db.session.rollback()
            flash('Speichern fehlgeschlagen.', 'danger')
            return _redir('main.workspace_live_settings_tax')

    edit_tax_id = int(request.args.get('edit_tax') or 0)
    edit_currency_id = int(request.args.get('edit_currency') or 0)
    edit_tax = CompanyTaxRule.query.filter_by(company_id=active_company_id, id=edit_tax_id).first() if edit_tax_id else None
    edit_currency = CompanyCurrencyProfile.query.filter_by(company_id=active_company_id, id=edit_currency_id).first() if edit_currency_id else None
    tax_rules = CompanyTaxRule.query.filter_by(company_id=active_company_id).order_by(CompanyTaxRule.sort_order.asc(), CompanyTaxRule.name.asc()).all()
    currency_rows = CompanyCurrencyProfile.query.filter_by(company_id=active_company_id).order_by(CompanyCurrencyProfile.sort_order.asc(), CompanyCurrencyProfile.code.asc()).all()
    return render_template('workspace_live_settings_tax.html', user=current_user, active_company=active_company, active_company_id=active_company_id, csrf_token=ensure_csrf_token(), settings=settings, prof=prof, tax_rules=tax_rules, currency_rows=currency_rows, edit_tax=edit_tax, edit_currency=edit_currency)


@bp.route("/workspace-live/settings/payment-methods", methods=["GET", "POST"])
@login_required
def workspace_live_settings_payment_methods():
    if not current_user.is_onboarded:
        return _redir_top('main.onboarding')
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    settings = CompanySettings.query.filter_by(company_id=active_company_id).first()
    if settings is None:
        settings = CompanySettings(company_id=active_company_id)
        db.session.add(settings)
        db.session.commit()
    prof = CompanyInvoiceProfile.query.filter_by(company_id=active_company_id).first()
    if prof is None:
        prof = CompanyInvoiceProfile(company_id=active_company_id)
        db.session.add(prof)
        db.session.commit()
    _ensure_step4_defaults(active_company_id, settings, prof)
    from .models import PaymentMethodConfig

    if request.method == 'POST':
        validate_csrf()
        action = (request.form.get('action') or 'save_method').strip().lower()
        try:
            if action == 'save_method':
                row_id = int(request.form.get('method_id') or 0)
                row = PaymentMethodConfig.query.filter_by(company_id=active_company_id, id=row_id).first() if row_id else PaymentMethodConfig(company_id=active_company_id)
                if row_id == 0:
                    db.session.add(row)
                row.method_key = (request.form.get('method_key') or '').strip()[:60] or f'method_{int(datetime.utcnow().timestamp())}'
                row.label = (request.form.get('label') or '').strip()[:120]
                row.category = (request.form.get('category') or 'manual').strip()[:40]
                row.instructions = (request.form.get('instructions') or '').strip()[:5000]
                row.account_holder = (request.form.get('account_holder') or '').strip()[:160]
                row.iban = (request.form.get('iban') or '').strip()[:50]
                row.bic = (request.form.get('bic') or '').strip()[:30]
                row.provider_name = (request.form.get('provider_name') or '').strip()[:120]
                row.checkout_hint = (request.form.get('checkout_hint') or '').strip()[:160]
                row.due_days = max(0, min(365, int(request.form.get('due_days') or 0)))
                row.fee_fixed = safe_float(request.form.get('fee_fixed'), 0.0)
                row.fee_percent = safe_float(request.form.get('fee_percent'), 0.0)
                row.is_default = bool(request.form.get('is_default'))
                row.is_active = bool(request.form.get('is_active'))
                try:
                    row.sort_order = int(request.form.get('sort_order') or row.sort_order or 0)
                except Exception:
                    pass
                db.session.flush()
                if row.is_default:
                    PaymentMethodConfig.query.filter(PaymentMethodConfig.company_id == active_company_id, PaymentMethodConfig.id != row.id).update({'is_default': False})
                    settings.default_payment_method = row.method_key
                active_keys = [m.method_key for m in PaymentMethodConfig.query.filter_by(company_id=active_company_id, is_active=True).order_by(PaymentMethodConfig.sort_order.asc()).all()]
                settings.payment_methods_json = active_keys
                db.session.commit()
                flash('Zahlungsart gespeichert.', 'success')
                return _redir('main.workspace_live_settings_payment_methods')
            if action == 'delete_method':
                row_id = int(request.form.get('method_id') or 0)
                row = PaymentMethodConfig.query.filter_by(company_id=active_company_id, id=row_id).first()
                if row:
                    db.session.delete(row)
                    db.session.commit()
                    flash('Zahlungsart gelöscht.', 'success')
                return _redir('main.workspace_live_settings_payment_methods')
        except Exception:
            db.session.rollback()
            flash('Zahlungsart konnte nicht gespeichert werden.', 'danger')
            return _redir('main.workspace_live_settings_payment_methods')

    edit_id = int(request.args.get('edit') or 0)
    edit_row = PaymentMethodConfig.query.filter_by(company_id=active_company_id, id=edit_id).first() if edit_id else None
    rows = PaymentMethodConfig.query.filter_by(company_id=active_company_id).order_by(PaymentMethodConfig.sort_order.asc(), PaymentMethodConfig.label.asc()).all()
    return render_template('workspace_live_settings_payment_methods.html', user=current_user, active_company=active_company, active_company_id=active_company_id, csrf_token=ensure_csrf_token(), settings=settings, prof=prof, rows=rows, edit_row=edit_row)


@bp.route("/workspace-live/settings/integrations", methods=["GET", "POST"])
@login_required
def workspace_live_settings_integrations():
    if not current_user.is_onboarded:
        return _redir_top('main.onboarding')
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    settings = CompanySettings.query.filter_by(company_id=active_company_id).first()
    if settings is None:
        settings = CompanySettings(company_id=active_company_id)
        db.session.add(settings)
        db.session.commit()
    prof = CompanyInvoiceProfile.query.filter_by(company_id=active_company_id).first()
    if prof is None:
        prof = CompanyInvoiceProfile(company_id=active_company_id)
        db.session.add(prof)
        db.session.commit()
    _ensure_step4_defaults(active_company_id, settings, prof)
    from .models import IntegrationProfile, BankConnection, ReceiptInboxEmailToken

    if request.method == 'POST':
        validate_csrf()
        action = (request.form.get('action') or 'save_integration').strip().lower()
        try:
            if action == 'save_integration':
                row_id = int(request.form.get('integration_id') or 0)
                row = IntegrationProfile.query.filter_by(company_id=active_company_id, id=row_id).first() if row_id else IntegrationProfile(company_id=active_company_id)
                if row_id == 0:
                    db.session.add(row)
                row.slug = (request.form.get('slug') or '').strip()[:60] or f'integration_{int(datetime.utcnow().timestamp())}'
                row.category = (request.form.get('category') or 'other').strip()[:40]
                row.provider_name = (request.form.get('provider_name') or '').strip()[:120]
                row.status = (request.form.get('status') or 'planned').strip()[:20]
                row.mode = (request.form.get('mode') or 'sandbox').strip()[:20]
                row.enabled = bool(request.form.get('enabled'))
                row.external_id = (request.form.get('external_id') or '').strip()[:160]
                row.endpoint_url = (request.form.get('endpoint_url') or '').strip()[:255]
                row.inbound_address = (request.form.get('inbound_address') or '').strip()[:255]
                row.webhook_url = (request.form.get('webhook_url') or '').strip()[:255]
                row.webhook_secret_hint = (request.form.get('webhook_secret_hint') or '').strip()[:80]
                row.api_key_hint = (request.form.get('api_key_hint') or '').strip()[:80]
                row.notes = (request.form.get('notes') or '').strip()[:5000]
                try:
                    row.sort_order = int(request.form.get('sort_order') or row.sort_order or 0)
                except Exception:
                    pass
                db.session.commit()
                flash('Integration gespeichert.', 'success')
                return _redir('main.workspace_live_settings_integrations')
            if action == 'ping':
                row_id = int(request.form.get('integration_id') or 0)
                row = IntegrationProfile.query.filter_by(company_id=active_company_id, id=row_id).first()
                if row:
                    row.last_sync_at = datetime.utcnow()
                    if row.enabled and row.status in ('planned', 'disabled'):
                        row.status = 'configured'
                    row.last_error = ''
                    db.session.commit()
                    flash('Integrationsstatus aktualisiert.', 'success')
                return _redir('main.workspace_live_settings_integrations')
            if action == 'delete_integration':
                row_id = int(request.form.get('integration_id') or 0)
                row = IntegrationProfile.query.filter_by(company_id=active_company_id, id=row_id).first()
                if row:
                    db.session.delete(row)
                    db.session.commit()
                    flash('Integration gelöscht.', 'success')
                return _redir('main.workspace_live_settings_integrations')
        except Exception:
            db.session.rollback()
            flash('Integration konnte nicht gespeichert werden.', 'danger')
            return _redir('main.workspace_live_settings_integrations')

    edit_id = int(request.args.get('edit') or 0)
    edit_row = IntegrationProfile.query.filter_by(company_id=active_company_id, id=edit_id).first() if edit_id else None
    rows = IntegrationProfile.query.filter_by(company_id=active_company_id).order_by(IntegrationProfile.sort_order.asc(), IntegrationProfile.provider_name.asc()).all()
    bank_connections = BankConnection.query.filter_by(company_id=active_company_id).order_by(BankConnection.created_at.desc()).all()
    email_token = ReceiptInboxEmailToken.query.filter_by(company_id=active_company_id).filter(ReceiptInboxEmailToken.revoked_at.is_(None)).order_by(ReceiptInboxEmailToken.created_at.desc()).first()
    status_cards = {
        'stripe_customer_id': bool((getattr(current_user, 'stripe_customer_id', '') or '').strip()),
        'stripe_subscription_id': bool((getattr(current_user, 'stripe_subscription_id', '') or '').strip()),
        'bank_connections': len(bank_connections),
        'email_sender': (getattr(prof, 'issuer_email', '') or '').strip(),
        'receipt_email_token': (getattr(email_token, 'token', '') or '').strip(),
    }
    return render_template('workspace_live_settings_integrations.html', user=current_user, active_company=active_company, active_company_id=active_company_id, csrf_token=ensure_csrf_token(), rows=rows, edit_row=edit_row, bank_connections=bank_connections, status_cards=status_cards)

@bp.get("/workspace-live/sales/recurring-invoices")
@login_required
def workspace_live_recurring_invoices():
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_recurring_invoices.html",
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
    )




@bp.get("/workspace-live/purchases/suppliers")
@login_required
def workspace_live_suppliers():
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_suppliers.html",
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
        selected_supplier_id=(request.args.get('supplier_id') or '').strip(),
    )


@bp.get("/workspace-live/purchases/supplier-detail")
@login_required
def workspace_live_supplier_detail():
    # Same view as supplier list, but preselects a supplier when ?supplier_id=ID is passed.
    return workspace_live_suppliers()


@bp.get("/workspace-live/purchases/supplier-contacts")
@login_required
def workspace_live_supplier_contacts():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_supplier_contacts.html",
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
        csrf_token=ensure_csrf_token(),
        selected_supplier_id=(request.args.get('supplier_id') or '').strip(),
    )


@bp.get("/workspace-live/purchases/supplier-documents")
@login_required
def workspace_live_supplier_documents():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_supplier_documents.html",
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
        csrf_token=ensure_csrf_token(),
        selected_supplier_id=(request.args.get('supplier_id') or '').strip(),
    )


@bp.get("/workspace-live/finance/categories")
@login_required
def workspace_live_finance_categories():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_finance_categories.html",
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
        csrf_token=ensure_csrf_token(),
    )


@bp.get("/workspace-live/sales/workflow")
@login_required
def workspace_live_sales_workflow():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    snapshot = _build_sales_workflow_snapshot(active_company_id)
    return render_template(
        "workspace_live_sales_workflow.html",
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
        snapshot=snapshot,
        csrf_token=ensure_csrf_token(),
    )


@bp.get("/workspace-live/purchases/workflow")
@login_required
def workspace_live_purchases_workflow():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    snapshot = _build_purchase_workflow_snapshot(active_company_id)
    return render_template(
        "workspace_live_purchases_workflow.html",
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
        snapshot=snapshot,
        csrf_token=ensure_csrf_token(),
    )


@bp.get("/workspace-live/purchases/supplier-invoices")
@login_required
def workspace_live_supplier_invoices():
    """Batch 6: Eingangsrechnungen (Supplier Invoices) + Freigabe-Flow."""
    if not current_user.is_onboarded:
        return _redir("main.onboarding")

    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None

    return render_template(
        "workspace_live_supplier_invoices.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
        selected_invoice_id=(request.args.get('invoice_id') or '').strip(),
    )



@bp.get("/workspace-live/purchases/supplier-payments")
@login_required
def workspace_live_supplier_payments():
    """Batch 7: Lieferanten-Zahlungen (Zahlungslauf) + SEPA Export + Bank-Matching."""
    if not current_user.is_onboarded:
        return _redir("main.onboarding")

    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None

    return render_template(
        "workspace_live_supplier_payments.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
        selected_run_id=(request.args.get('run_id') or '').strip(),
    )



@bp.get("/workspace-live/purchases/payables")
@login_required
def workspace_live_payables():
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_payables.html",
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
    )

@bp.get("/workspace-live/purchases/recurring-expenses")
@login_required
def workspace_live_recurring_expenses():
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_recurring_expenses.html",
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
    )


@bp.get("/workspace-live/purchases/receipts-inbox")
@login_required
def workspace_live_receipts_inbox():
    """Batch 5: Beleg-Inbox (Upload → Analyse → Matching → Konvertierung)."""
    if not current_user.is_onboarded:
        return _redir("main.onboarding")

    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None

    return render_template(
        "workspace_live_receipts_inbox.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
        selected_item_id=(request.args.get('item_id') or '').strip(),
    )


@bp.get("/workspace-live/sales/dunning")
@login_required
def workspace_live_dunning():
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_dunning.html",
        user=current_user,
        active_company=active_company,
        active_company_id=active_company_id,
    )


@bp.get("/design-studio")
def design_studio():
    """Design Studio (client-only UI customization).

    Public page (works for logged-out landing pages too) because it only
    stores values locally in the browser.
    """
    csrf_token = ensure_csrf_token()
    # user may be anonymous (template handles it)
    return render_template("design_studio.html", user=current_user, csrf_token=csrf_token)


@bp.get("/mode/3d")
def mode_3d():
    """Immersive 3D Space (CSS 3D) — works before/after login.

    - Logged out: 3D Lobby with floating Login/Register portals.
    - Logged in but not onboarded: 3D Onboarding portal.
    - Logged in + onboarded: full 3D Cockpit (same-origin iframes for full parity).

    All portals use embed=1&kmu3d=1 to stay lightweight and keep navigation inside frames.
    """
    is_auth = bool(getattr(current_user, "is_authenticated", False))
    is_onboarded = bool(getattr(current_user, "is_onboarded", False)) if is_auth else False

    auth_state = "anon"
    if is_auth and not is_onboarded:
        auth_state = "onboarding"
    elif is_auth and is_onboarded:
        auth_state = "app"

    active_company_id = 0
    active_company = None
    branding = None

    if is_auth:
        # Resolve active company (used for per-company portal layouts + branding defaults)
        ensure_default_company(db.session, current_user)
        active_company_id = get_active_company_id(db.session, current_user)
        active_company = Company.query.filter_by(id=active_company_id).first()

        try:
            branding = {
                "logo_url": (getattr(active_company, 'brand_logo_url', '') or '').strip() if active_company else '',
                "accent": (getattr(active_company, 'brand_accent', '') or '').strip() if active_company else '',
                "accent2": (getattr(active_company, 'brand_accent2', '') or '').strip() if active_company else '',
                "font": (getattr(active_company, 'brand_font', '') or '').strip() if active_company else '',
                "theme": (getattr(active_company, 'brand_theme', '') or '').strip() if active_company else '',
                "preset": (getattr(active_company, 'brand_preset', '') or '').strip() if active_company else '',
                "company_id": int(active_company_id),
            }
        except Exception:
            branding = None

    return render_template(
        "mode_3d.html",
        user=current_user,
        auth_state=auth_state,
        active_company=active_company,
        active_company_id=active_company_id,
        company_branding=branding,
    )


@bp.get("/umsatz")
@login_required
def umsatz():
    """Umsatz / Einnahmen: KPI‑Cockpit + Rechnungen (Invoice v2).

    Neu (Premium, DE‑Realität):
    - Basis Umsatzerkennung: Soll (Rechnungsdatum) vs Ist (Zahlungsdatum)
    - Schnell‑Umsatz/Kasse bleibt immer Ist (direkter Zahlungseingang)
    """
    if not current_user.is_onboarded:
        return _redir("main.onboarding")

    from datetime import date, datetime
    from collections import defaultdict
    from sqlalchemy import func
    from .models import Invoice, InvoicePayment, InvoiceItem, CashRevenueEntry

    def _parse_date(s: str):
        s = (s or "").strip()
        if not s:
            return None
        for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(s, fmt).date()
            except Exception:
                pass
        return None

    def _month_start(d: date) -> date:
        return date(d.year, d.month, 1)

    def _add_months(d: date, months: int) -> date:
        y = d.year + (d.month - 1 + months) // 12
        m = (d.month - 1 + months) % 12 + 1
        return date(y, m, 1)

    def _is_excluded(inv) -> bool:
        st = (getattr(inv, "status", "") or "").strip().lower()
        return st in ("cancelled", "draft")

    def _alloc_from_payment(inv, pay_amt: float):
        """Allocate net/vat portions from an invoice for a partial payment."""
        gross = float(getattr(inv, "gross_total", 0.0) or 0.0)
        if gross <= 0.00001:
            return 0.0, 0.0
        ratio = max(0.0, min(1.5, float(pay_amt) / gross))  # allow slight overpay without blowing up
        net = float(getattr(inv, "net_total", 0.0) or 0.0) * ratio
        vat = float(getattr(inv, "vat_total", 0.0) or 0.0) * ratio
        return net, vat

    csrf_token = ensure_csrf_token()

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    companies = (
        Company.query
        .join(CompanyMember, CompanyMember.company_id == Company.id)
        .filter(CompanyMember.user_id == current_user.id)
        .order_by(Company.created_at.desc())
        .all()
    )
    active_company = Company.query.filter_by(id=active_company_id).first()

    today = date.today()

    # Filters
    default_start = _month_start(today)
    start = _parse_date(request.args.get("start")) or default_start
    end = _parse_date(request.args.get("end")) or today
    if end < start:
        start, end = end, start

    basis = (request.args.get("basis") or "soll").strip().lower()
    if basis not in ("soll", "ist"):
        basis = "soll"
    basis_label = "Soll (Rechnungsdatum)" if basis == "soll" else "Ist (Zahlungsdatum)"

    # ===== Invoices in period (list + AR KPIs) =====
    inv_q = Invoice.query.filter(
        Invoice.user_id == current_user.id,
        Invoice.company_id == active_company_id,
        Invoice.invoice_date.isnot(None),
        Invoice.invoice_date >= start,
        Invoice.invoice_date <= end,
    ).order_by(Invoice.invoice_date.desc())
    invoices_raw = inv_q.all()
    invoices = [i for i in invoices_raw if not _is_excluded(i)]
    inv_ids = [i.id for i in invoices]

    # All payments for those invoices (for Open/Overdue as of today)
    pays_all = InvoicePayment.query.filter(InvoicePayment.invoice_id.in_(inv_ids)).all() if inv_ids else []
    pays_by_inv_all = defaultdict(float)
    max_pay_date_by_inv = {}
    for p in pays_all:
        pays_by_inv_all[p.invoice_id] += float(p.amount or 0.0)
        if p.date:
            prev = max_pay_date_by_inv.get(p.invoice_id)
            if (prev is None) or (p.date > prev):
                max_pay_date_by_inv[p.invoice_id] = p.date

    # ===== Schnell-Umsatz / Kasse (always by entry date) =====
    cash_entries = (
        CashRevenueEntry.query
        .filter(
            CashRevenueEntry.user_id == current_user.id,
            CashRevenueEntry.company_id == active_company_id,
            CashRevenueEntry.date.isnot(None),
            CashRevenueEntry.date >= start,
            CashRevenueEntry.date <= end,
        )
        .order_by(CashRevenueEntry.date.desc(), CashRevenueEntry.id.desc())
        .all()
    )
    cash_net_total = sum(float(e.net_amount or 0.0) for e in cash_entries)
    cash_vat_total = sum(float(e.vat_amount or 0.0) for e in cash_entries)
    cash_gross_total = sum(float(e.gross_amount or 0.0) for e in cash_entries)

    # ===== Cash‑in in period (by payment date) =====
    pay_period = (
        InvoicePayment.query
        .join(Invoice, InvoicePayment.invoice_id == Invoice.id)
        .filter(
            Invoice.user_id == current_user.id,
            Invoice.company_id == active_company_id,
            Invoice.status.notin_(["cancelled", "draft"]),
            InvoicePayment.date.isnot(None),
            InvoicePayment.date >= start,
            InvoicePayment.date <= end,
        )
        .all()
    )
    pay_gross_period = sum(float(p.amount or 0.0) for p in pay_period)

    # ===== KPIs =====
    # Open/Overdue (invoice-based)
    open_total = 0.0
    overdue_total = 0.0
    inv_count = 0
    invoice_net_total = 0.0
    invoice_vat_total = 0.0
    invoice_gross_total = 0.0
    days_to_pay = []

    for inv in invoices:
        inv_count += 1
        invoice_net_total += float(inv.net_total or 0.0)
        invoice_vat_total += float(inv.vat_total or 0.0)
        invoice_gross_total += float(inv.gross_total or 0.0)

        paid_all = float(pays_by_inv_all.get(inv.id, 0.0))
        open_amt = max(0.0, float(inv.gross_total or 0.0) - paid_all)
        open_total += open_amt
        if inv.due_date and inv.due_date < today and open_amt > 0.01:
            overdue_total += open_amt

        # Days-to-pay (for paid invoices)
        if (inv.status or "") == "paid" and inv.invoice_date:
            pd = max_pay_date_by_inv.get(inv.id)
            if pd:
                days_to_pay.append(max(0, (pd - inv.invoice_date).days))

    # Umsatz totals (basis switch)
    if basis == "soll":
        net_total = float(invoice_net_total) + cash_net_total
        vat_total = float(invoice_vat_total) + cash_vat_total
        gross_total = float(invoice_gross_total) + cash_gross_total
    else:
        net_p = 0.0
        vat_p = 0.0
        for p in pay_period:
            inv = getattr(p, "invoice", None)
            if inv is None:
                # fallback fetch (should rarely happen)
                inv = Invoice.query.filter_by(id=p.invoice_id, user_id=current_user.id, company_id=active_company_id).first()
            if not inv or _is_excluded(inv):
                continue
            n, v = _alloc_from_payment(inv, float(p.amount or 0.0))
            net_p += n
            vat_p += v
        net_total = net_p + cash_net_total
        vat_total = vat_p + cash_vat_total
        gross_total = pay_gross_period + cash_gross_total

    # Paid KPI: cash-in in selected period (always by payment date + cash entries)
    paid_total = pay_gross_period + cash_gross_total

    avg_invoice = (float(invoice_gross_total) / inv_count) if inv_count else 0.0
    avg_days_to_pay = (sum(days_to_pay) / len(days_to_pay)) if days_to_pay else 0.0

    # ===== Series (last 12 months) =====
    m0 = _month_start(end)
    start_12m = _add_months(m0, -11)
    labels = []
    month_keys = []
    for i in range(12):
        mi = _add_months(start_12m, i)
        key = f"{mi.year:04d}-{mi.month:02d}"
        month_keys.append(key)
        labels.append(key)

    # Schnellumsatz 12m (always date-based)
    cash_12m = CashRevenueEntry.query.filter(
        CashRevenueEntry.user_id == current_user.id,
        CashRevenueEntry.company_id == active_company_id,
        CashRevenueEntry.date.isnot(None),
        CashRevenueEntry.date >= start_12m,
    ).all()

    if basis == "soll":
        inv_12m = Invoice.query.filter(
            Invoice.user_id == current_user.id,
            Invoice.company_id == active_company_id,
            Invoice.invoice_date.isnot(None),
            Invoice.invoice_date >= start_12m,
            Invoice.status.notin_(["cancelled", "draft"]),
        ).all()
        by_m_gross = defaultdict(float)
        by_m_net = defaultdict(float)
        for inv in inv_12m:
            if not inv.invoice_date:
                continue
            k = f"{inv.invoice_date.year:04d}-{inv.invoice_date.month:02d}"
            by_m_gross[k] += float(inv.gross_total or 0.0)
            by_m_net[k] += float(inv.net_total or 0.0)

        # Add cash entries to series
        for e in cash_12m:
            if not e.date:
                continue
            k = f"{e.date.year:04d}-{e.date.month:02d}"
            by_m_gross[k] += float(e.gross_amount or 0.0)
            by_m_net[k] += float(e.net_amount or 0.0)

        series_gross = [round(float(by_m_gross.get(k, 0.0)), 2) for k in month_keys]
        series_net = [round(float(by_m_net.get(k, 0.0)), 2) for k in month_keys]
    else:
        # IST: payments by payment date, allocated net/vat by invoice proportions
        pay_12m = (
            InvoicePayment.query
            .join(Invoice, InvoicePayment.invoice_id == Invoice.id)
            .filter(
                Invoice.user_id == current_user.id,
                Invoice.company_id == active_company_id,
                Invoice.status.notin_(["cancelled", "draft"]),
                InvoicePayment.date.isnot(None),
                InvoicePayment.date >= start_12m,
            )
            .all()
        )
        by_m_gross = defaultdict(float)
        by_m_net = defaultdict(float)
        for p in pay_12m:
            if not p.date:
                continue
            inv = getattr(p, "invoice", None)
            if inv is None:
                inv = Invoice.query.filter_by(id=p.invoice_id, user_id=current_user.id, company_id=active_company_id).first()
            if not inv or _is_excluded(inv):
                continue
            k = f"{p.date.year:04d}-{p.date.month:02d}"
            amt = float(p.amount or 0.0)
            by_m_gross[k] += amt
            n, _v = _alloc_from_payment(inv, amt)
            by_m_net[k] += n

        # Add cash entries to series
        for e in cash_12m:
            if not e.date:
                continue
            k = f"{e.date.year:04d}-{e.date.month:02d}"
            by_m_gross[k] += float(e.gross_amount or 0.0)
            by_m_net[k] += float(e.net_amount or 0.0)

        series_gross = [round(float(by_m_gross.get(k, 0.0)), 2) for k in month_keys]
        series_net = [round(float(by_m_net.get(k, 0.0)), 2) for k in month_keys]

    # Cash-in series (always payment date + cash entries)
    pay_12m_cash = (
        InvoicePayment.query
        .join(Invoice, InvoicePayment.invoice_id == Invoice.id)
        .filter(
            Invoice.user_id == current_user.id,
            Invoice.company_id == active_company_id,
            Invoice.status.notin_(["cancelled", "draft"]),
            InvoicePayment.date.isnot(None),
            InvoicePayment.date >= start_12m,
        )
        .all()
    )
    by_m_cash = defaultdict(float)
    for p in pay_12m_cash:
        if not p.date:
            continue
        k = f"{p.date.year:04d}-{p.date.month:02d}"
        by_m_cash[k] += float(p.amount or 0.0)
    for e in cash_12m:
        if not e.date:
            continue
        k = f"{e.date.year:04d}-{e.date.month:02d}"
        by_m_cash[k] += float(e.gross_amount or 0.0)
    series_cash = [round(float(by_m_cash.get(k, 0.0)), 2) for k in month_keys]

    # Open AR at end of each month (invoice-based)
    month_ends = []
    for k in month_keys:
        y, m = (int(k[:4]), int(k[5:7]))
        ms = date(y, m, 1)
        me = _add_months(ms, 1)
        month_ends.append(me)
    last_month_end = _add_months(_month_start(end), 1)

    inv_all = Invoice.query.filter(
        Invoice.user_id == current_user.id,
        Invoice.company_id == active_company_id,
        Invoice.invoice_date.isnot(None),
        Invoice.invoice_date < last_month_end,
        Invoice.status.notin_(["cancelled", "draft"]),
    ).all()
    inv_all_ids = [i.id for i in inv_all]
    pay_all = InvoicePayment.query.filter(
        InvoicePayment.invoice_id.in_(inv_all_ids),
        InvoicePayment.date.isnot(None),
        InvoicePayment.date < last_month_end,
    ).order_by(InvoicePayment.date.asc()).all() if inv_all_ids else []

    pays_by_inv_sorted = defaultdict(list)
    for p in pay_all:
        if p.date:
            pays_by_inv_sorted[p.invoice_id].append((p.date, float(p.amount or 0.0)))

    open_end = [0.0 for _ in month_keys]
    for inv in inv_all:
        if not inv.invoice_date:
            continue
        gross = float(inv.gross_total or 0.0)
        # find first month index where month_end > invoice_date
        start_idx = 0
        for i, me in enumerate(month_ends):
            if inv.invoice_date < me:
                start_idx = i
                break
        paid = 0.0
        plist = pays_by_inv_sorted.get(inv.id, [])
        pi = 0
        for i in range(start_idx, len(month_ends)):
            cutoff = month_ends[i]
            while pi < len(plist) and plist[pi][0] < cutoff:
                paid += plist[pi][1]
                pi += 1
            open_amt = max(0.0, gross - paid)
            open_end[i] += open_amt
    series_open_end = [round(x, 2) for x in open_end]

    # ===== Analytics (period) =====
    # Top customers
    by_customer = defaultdict(lambda: {'gross': 0.0, 'net': 0.0, 'count': 0})
    total_gross_period = 0.0

    if basis == "soll":
        for inv in invoices:
            key = (inv.customer_name or '').strip() or '(ohne Kunde)'
            by_customer[key]['gross'] += float(inv.gross_total or 0.0)
            by_customer[key]['net'] += float(inv.net_total or 0.0)
            by_customer[key]['count'] += 1
            total_gross_period += float(inv.gross_total or 0.0)
        if cash_gross_total > 0.01:
            by_customer['Kasse/Schnellumsatz']['gross'] += float(cash_gross_total)
            by_customer['Kasse/Schnellumsatz']['net'] += float(cash_net_total)
            by_customer['Kasse/Schnellumsatz']['count'] += int(len(cash_entries))
            total_gross_period += float(cash_gross_total)
    else:
        seen_inv = set()
        for p in pay_period:
            inv = getattr(p, "invoice", None)
            if inv is None:
                inv = Invoice.query.filter_by(id=p.invoice_id, user_id=current_user.id, company_id=active_company_id).first()
            if not inv or _is_excluded(inv):
                continue
            key = (inv.customer_name or '').strip() or '(ohne Kunde)'
            amt = float(p.amount or 0.0)
            n, _v = _alloc_from_payment(inv, amt)
            by_customer[key]['gross'] += amt
            by_customer[key]['net'] += n
            if inv.id not in seen_inv:
                by_customer[key]['count'] += 1
                seen_inv.add(inv.id)
            total_gross_period += amt
        if cash_gross_total > 0.01:
            by_customer['Kasse/Schnellumsatz']['gross'] += float(cash_gross_total)
            by_customer['Kasse/Schnellumsatz']['net'] += float(cash_net_total)
            by_customer['Kasse/Schnellumsatz']['count'] += int(len(cash_entries))
            total_gross_period += float(cash_gross_total)

    top_customers = sorted(
        [{'name': k, **v} for k, v in by_customer.items()],
        key=lambda x: x['gross'],
        reverse=True,
    )[:10]
    for r in top_customers:
        r['gross'] = round(r['gross'], 2)
        r['net'] = round(r['net'], 2)
        r['share'] = round((r['gross'] / total_gross_period * 100.0), 1) if total_gross_period else 0.0

    # Category / Product / VAT distribution
    by_cat = defaultdict(float)
    by_prod = defaultdict(float)
    vat_by_rate = defaultdict(float)

    if basis == "soll":
        items = (
            db.session.query(InvoiceItem, Invoice)
            .join(Invoice, InvoiceItem.invoice_id == Invoice.id)
            .filter(
                Invoice.user_id == current_user.id,
                Invoice.company_id == active_company_id,
                Invoice.invoice_date.isnot(None),
                Invoice.invoice_date >= start,
                Invoice.invoice_date <= end,
                Invoice.status.notin_(["cancelled", "draft"]),
            )
            .all()
        )
        for it, inv in items:
            net = float(getattr(it, 'net', None) or getattr(it, 'net_amount', 0.0) or 0.0)
            vat = float(getattr(it, 'vat', None) or getattr(it, 'vat_amount', 0.0) or 0.0)
            gross = float(getattr(it, 'gross', None) or (net + vat) or 0.0)
            cat = (getattr(it, 'category', '') or '').strip() or '(ohne Kategorie)'
            prod = (it.description or '').strip() or '(ohne Beschreibung)'
            by_cat[cat] += gross
            by_prod[prod] += gross

            vr = float(it.vat_rate or 0.0)
            if abs(vr - 19.0) < 0.01:
                key = '19%'
            elif abs(vr - 7.0) < 0.01:
                key = '7%'
            elif abs(vr) < 0.01:
                key = '0%'
            else:
                key = f"{vr:.2f}%"
            vat_by_rate[key] += vat
    else:
        # IST: allocate items by payment ratio per invoice within period
        pay_sum_by_inv = defaultdict(float)
        inv_map = {}
        for p in pay_period:
            pay_sum_by_inv[p.invoice_id] += float(p.amount or 0.0)
            inv = getattr(p, "invoice", None)
            if inv is not None:
                inv_map[p.invoice_id] = inv
        inv_ids_paid = list(pay_sum_by_inv.keys())
        if inv_ids_paid:
            # ensure invoice data available
            missing = [iid for iid in inv_ids_paid if iid not in inv_map]
            if missing:
                for inv in Invoice.query.filter(Invoice.id.in_(missing)).all():
                    inv_map[inv.id] = inv

            ratios = {}
            for iid, amt in pay_sum_by_inv.items():
                inv = inv_map.get(iid)
                if not inv or _is_excluded(inv):
                    continue
                gross = float(inv.gross_total or 0.0)
                if gross <= 0.00001:
                    continue
                ratios[iid] = max(0.0, min(1.0, float(amt) / gross))

            items = (
                db.session.query(InvoiceItem, Invoice)
                .join(Invoice, InvoiceItem.invoice_id == Invoice.id)
                .filter(
                    Invoice.user_id == current_user.id,
                    Invoice.company_id == active_company_id,
                    InvoiceItem.invoice_id.in_(list(ratios.keys())),
                    Invoice.status.notin_(["cancelled", "draft"]),
                )
                .all()
            )
            for it, inv in items:
                r = float(ratios.get(inv.id, 0.0) or 0.0)
                if r <= 0.00001:
                    continue
                net = float(getattr(it, 'net', None) or getattr(it, 'net_amount', 0.0) or 0.0) * r
                vat = float(getattr(it, 'vat', None) or getattr(it, 'vat_amount', 0.0) or 0.0) * r
                gross = float(getattr(it, 'gross', None) or (float(getattr(it, 'net', None) or getattr(it, 'net_amount', 0.0) or 0.0) + float(getattr(it, 'vat', None) or getattr(it, 'vat_amount', 0.0) or 0.0)) or 0.0) * r

                cat = (getattr(it, 'category', '') or '').strip() or '(ohne Kategorie)'
                prod = (it.description or '').strip() or '(ohne Beschreibung)'
                by_cat[cat] += gross
                by_prod[prod] += gross

                vr = float(it.vat_rate or 0.0)
                if abs(vr - 19.0) < 0.01:
                    key = '19%'
                elif abs(vr - 7.0) < 0.01:
                    key = '7%'
                elif abs(vr) < 0.01:
                    key = '0%'
                else:
                    key = f"{vr:.2f}%"
                vat_by_rate[key] += vat

    # Add cash entries into category & VAT (always)
    for e in cash_entries:
        gross = float(e.gross_amount or 0.0)
        vat = float(e.vat_amount or 0.0)
        cat = (e.category or '').strip() or '(ohne Kategorie)'
        by_cat[cat] += gross

        vr = float(e.vat_rate or 0.0)
        if abs(vr - 19.0) < 0.01:
            key = '19%'
        elif abs(vr - 7.0) < 0.01:
            key = '7%'
        elif abs(vr) < 0.01:
            key = '0%'
        else:
            key = f"{vr:.2f}%"
        vat_by_rate[key] += vat

    def _top_n(map_obj, n=8):
        rows = sorted(map_obj.items(), key=lambda x: x[1], reverse=True)
        top = rows[:n]
        rest = sum(v for _, v in rows[n:])
        out = [{'name': k, 'gross': round(v, 2)} for k, v in top]
        if rest > 0.01:
            out.append({'name': 'Sonstiges', 'gross': round(rest, 2)})
        return out

    by_category = _top_n(by_cat, 8)
    by_product = _top_n(by_prod, 8)
    vat_dist = [{'name': k, 'vat': round(v, 2)} for k, v in sorted(vat_by_rate.items(), key=lambda x: x[0])]

    # Seasonality: last 12 months vs same month previous year (gross)
    start_24m = _add_months(start_12m, -12)
    gross_by_month_24 = defaultdict(float)

    if basis == "soll":
        inv_24m = Invoice.query.filter(
            Invoice.user_id == current_user.id,
            Invoice.company_id == active_company_id,
            Invoice.invoice_date.isnot(None),
            Invoice.invoice_date >= start_24m,
            Invoice.invoice_date < last_month_end,
            Invoice.status.notin_(["cancelled", "draft"]),
        ).all()
        for inv in inv_24m:
            if not inv.invoice_date:
                continue
            k = f"{inv.invoice_date.year:04d}-{inv.invoice_date.month:02d}"
            gross_by_month_24[k] += float(inv.gross_total or 0.0)
    else:
        pay_24m = (
            InvoicePayment.query
            .join(Invoice, InvoicePayment.invoice_id == Invoice.id)
            .filter(
                Invoice.user_id == current_user.id,
                Invoice.company_id == active_company_id,
                Invoice.status.notin_(["cancelled", "draft"]),
                InvoicePayment.date.isnot(None),
                InvoicePayment.date >= start_24m,
                InvoicePayment.date < last_month_end,
            )
            .all()
        )
        for p in pay_24m:
            if not p.date:
                continue
            k = f"{p.date.year:04d}-{p.date.month:02d}"
            gross_by_month_24[k] += float(p.amount or 0.0)

    cash_24m = CashRevenueEntry.query.filter(
        CashRevenueEntry.user_id == current_user.id,
        CashRevenueEntry.company_id == active_company_id,
        CashRevenueEntry.date.isnot(None),
        CashRevenueEntry.date >= start_24m,
        CashRevenueEntry.date < last_month_end,
    ).all()
    for e in cash_24m:
        if not e.date:
            continue
        k = f"{e.date.year:04d}-{e.date.month:02d}"
        gross_by_month_24[k] += float(e.gross_amount or 0.0)

    seasonality = []
    for k in month_keys:
        y, m = (int(k[:4]), int(k[5:7]))
        prev_k = f"{y-1:04d}-{m:02d}"
        cur = round(float(gross_by_month_24.get(k, 0.0)), 2)
        prev = round(float(gross_by_month_24.get(prev_k, 0.0)), 2)
        delta = None
        if prev > 0.01:
            delta = round((cur - prev) / prev * 100.0, 1)
        seasonality.append({'month': k, 'gross': cur, 'prev_gross': prev, 'delta_pct': delta})

    # Customers for quick selection
    customers = Customer.query.filter(
        Customer.user_id == current_user.id,
        (Customer.company_id == active_company_id) | (Customer.company_id.is_(None)),
    ).order_by(Customer.created_at.desc()).limit(200).all()

    # Premium presets for invoice autofill (E‑Rechnung + Payment terms + default addresses)
    from .models import CustomerTaxProfile, CustomerBillingProfile, CustomerAddress

    cust_ids = [c.id for c in customers]
    tax_rows = CustomerTaxProfile.query.filter(CustomerTaxProfile.customer_id.in_(cust_ids)).all() if cust_ids else []
    bill_rows = CustomerBillingProfile.query.filter(CustomerBillingProfile.customer_id.in_(cust_ids)).all() if cust_ids else []
    addr_rows = CustomerAddress.query.filter(
        CustomerAddress.customer_id.in_(cust_ids),
        CustomerAddress.is_default_billing == True
    ).all() if cust_ids else []

    tax_by = {t.customer_id: t for t in tax_rows}
    bill_by = {b.customer_id: b for b in bill_rows}
    addr_by = {a.customer_id: a for a in addr_rows}

    def _fmt_addr(a: CustomerAddress) -> str:
        parts = []
        if a.line1: parts.append(a.line1.strip())
        if a.line2: parts.append(a.line2.strip())
        loc = " ".join([p for p in [(a.postal_code or "").strip(), (a.city or "").strip()] if p])
        if loc: parts.append(loc)
        if a.country: parts.append((a.country or "").strip())
        return ", ".join([p for p in parts if p])

    customer_map = []
    for c in customers:
        nm = (c.name or "").strip()
        if not nm:
            continue
        tp = tax_by.get(c.id)
        bp = bill_by.get(c.id)
        da = addr_by.get(c.id)

        # prefer structured default billing address, fallback to legacy single-line field
        addr_str = _fmt_addr(da) if da else (c.address or "").strip()

        customer_map.append({
            "id": int(c.id),
            "name": nm,
            "vat_id": ((tp.vat_id if tp and (tp.vat_id or "").strip() else c.vat_id) or "").strip(),
            "address": addr_str,
            "email": (c.email or "").strip(),
            "phone": (c.phone or "").strip(),

            # Tax / E‑Rechnung presets
            "tax_mode": (tp.tax_mode if tp else "").strip() or "standard",
            "buyer_endpoint_scheme": (tp.buyer_endpoint_scheme if tp else "").strip() or "EM",
            "buyer_endpoint_id": (tp.buyer_endpoint_id if tp else "").strip(),
            "buyer_reference": (tp.buyer_reference if tp else "").strip(),

            # Payment presets
            "payment_terms_days": int(bp.payment_terms_days) if bp else None,
            "discount_percent": float(bp.discount_percent) if bp else None,
            "discount_days": int(bp.discount_days) if bp else None,
            "payment_method": (bp.payment_method if bp else "").strip(),
            "on_hold": bool(bp.on_hold) if bp else False,
        })


    # ===== Punkt 6: Forecast & Ziele =====
    from .models import RevenueGoal

    m_start = _month_start(today)
    y_start = date(today.year, 1, 1)

    if basis == "soll":
        gross_mtd = float(
            db.session.query(func.coalesce(func.sum(Invoice.gross_total), 0.0))
            .filter(
                Invoice.user_id == current_user.id,
                Invoice.company_id == active_company_id,
                Invoice.invoice_date.isnot(None),
                Invoice.invoice_date >= m_start,
                Invoice.invoice_date <= today,
                Invoice.status.notin_(["cancelled", "draft"]),
            )
            .scalar()
            or 0.0
        )
        gross_ytd = float(
            db.session.query(func.coalesce(func.sum(Invoice.gross_total), 0.0))
            .filter(
                Invoice.user_id == current_user.id,
                Invoice.company_id == active_company_id,
                Invoice.invoice_date.isnot(None),
                Invoice.invoice_date >= y_start,
                Invoice.invoice_date <= today,
                Invoice.status.notin_(["cancelled", "draft"]),
            )
            .scalar()
            or 0.0
        )
    else:
        gross_mtd = float(
            db.session.query(func.coalesce(func.sum(InvoicePayment.amount), 0.0))
            .join(Invoice, InvoicePayment.invoice_id == Invoice.id)
            .filter(
                Invoice.user_id == current_user.id,
                Invoice.company_id == active_company_id,
                Invoice.status.notin_(["cancelled", "draft"]),
                InvoicePayment.date.isnot(None),
                InvoicePayment.date >= m_start,
                InvoicePayment.date <= today,
            )
            .scalar()
            or 0.0
        )
        gross_ytd = float(
            db.session.query(func.coalesce(func.sum(InvoicePayment.amount), 0.0))
            .join(Invoice, InvoicePayment.invoice_id == Invoice.id)
            .filter(
                Invoice.user_id == current_user.id,
                Invoice.company_id == active_company_id,
                Invoice.status.notin_(["cancelled", "draft"]),
                InvoicePayment.date.isnot(None),
                InvoicePayment.date >= y_start,
                InvoicePayment.date <= today,
            )
            .scalar()
            or 0.0
        )

    # Add cash entries to goals actuals (always by entry date)
    gross_mtd += float(
        db.session.query(func.coalesce(func.sum(CashRevenueEntry.gross_amount), 0.0))
        .filter(
            CashRevenueEntry.user_id == current_user.id,
            CashRevenueEntry.company_id == active_company_id,
            CashRevenueEntry.date.isnot(None),
            CashRevenueEntry.date >= m_start,
            CashRevenueEntry.date <= today,
        )
        .scalar()
        or 0.0
    )
    gross_ytd += float(
        db.session.query(func.coalesce(func.sum(CashRevenueEntry.gross_amount), 0.0))
        .filter(
            CashRevenueEntry.user_id == current_user.id,
            CashRevenueEntry.company_id == active_company_id,
            CashRevenueEntry.date.isnot(None),
            CashRevenueEntry.date >= y_start,
            CashRevenueEntry.date <= today,
        )
        .scalar()
        or 0.0
    )

    g_month = RevenueGoal.query.filter_by(user_id=current_user.id, company_id=active_company_id, year=today.year, month=today.month).first()
    g_year = RevenueGoal.query.filter_by(user_id=current_user.id, company_id=active_company_id, year=today.year, month=None).first()

    month_target = float(g_month.target_gross or 0.0) if g_month else 0.0
    year_target = float(g_year.target_gross or 0.0) if g_year else 0.0

    try:
        nm = _add_months(m_start, 1)
        days_left = max(0, (nm - today).days)
    except Exception:
        days_left = 0

    month_remaining = max(0.0, month_target - gross_mtd)
    per_day_needed = (month_remaining / days_left) if (days_left and month_remaining > 0) else 0.0

    goals = {
        'year': int(today.year),
        'month': int(today.month),
        'gross_mtd': round(gross_mtd, 2),
        'gross_ytd': round(gross_ytd, 2),
        'month_target': round(month_target, 2),
        'year_target': round(year_target, 2),
        'month_pct': round((gross_mtd / month_target * 100.0), 1) if month_target else 0.0,
        'year_pct': round((gross_ytd / year_target * 100.0), 1) if year_target else 0.0,
        'month_remaining': round(month_remaining, 2),
        'per_day_needed': round(per_day_needed, 2),
        'basis': basis,
    }

    # Forecast next 6 months based on last 6 months trend
    hist_y = [float(x or 0.0) for x in series_gross[-6:]]
    n = len(hist_y)
    if n < 2:
        slope = 0.0
        intercept = hist_y[-1] if hist_y else 0.0
    else:
        xs = list(range(n))
        xm = sum(xs)/n
        ym = sum(hist_y)/n
        denom = sum((x-xm)**2 for x in xs) or 1.0
        slope = sum((x-xm)*(y-ym) for x,y in zip(xs,hist_y)) / denom
        intercept = ym - slope*xm

    f_labels = []
    f_base = []
    for i in range(1, 7):
        mi = _add_months(_month_start(today), i)
        f_labels.append(f"{mi.year:04d}-{mi.month:02d}")
        x = n - 1 + i
        pred = max(0.0, intercept + slope * x)
        f_base.append(round(pred, 2))

    f_best = [round(v * 1.15, 2) for v in f_base]
    f_worst = [round(v * 0.85, 2) for v in f_base]

    # Pipeline: offene Rechnungen nach Fälligkeit (open amount)
    open_q = Invoice.query.filter(
        Invoice.user_id == current_user.id,
        Invoice.company_id == active_company_id,
        Invoice.status.notin_(["cancelled", "draft"]),
    ).all()
    o_ids = [i.id for i in open_q]
    paid_map2 = {}
    if o_ids:
        rows = db.session.query(InvoicePayment.invoice_id, func.coalesce(func.sum(InvoicePayment.amount),0.0)).filter(InvoicePayment.invoice_id.in_(o_ids)).group_by(InvoicePayment.invoice_id).all()
        paid_map2 = {int(r[0]): float(r[1] or 0.0) for r in rows}

    pipe_by_m = defaultdict(float)
    for inv in open_q:
        if not inv.due_date:
            continue
        if inv.due_date < today:
            continue
        key = f"{inv.due_date.year:04d}-{inv.due_date.month:02d}"
        if key not in f_labels:
            continue
        gross = float(inv.gross_total or 0.0)
        paid = float(paid_map2.get(inv.id, 0.0))
        open_amt = max(0.0, gross - paid)
        if open_amt > 0.01:
            pipe_by_m[key] += open_amt

    f_pipeline = [round(float(pipe_by_m.get(k, 0.0)), 2) for k in f_labels]

    forecast = {
        'labels': f_labels,
        'base': f_base,
        'best': f_best,
        'worst': f_worst,
        'pipeline': f_pipeline,
        'basis': basis,
    }

    return render_template(
        "umsatz.html",
        user=current_user,
        companies=companies,
        active_company=active_company,
        active_company_id=active_company_id,
        customers=customers,
        customer_map=customer_map,
        cash_entries=cash_entries[:50],
        kpis={
            "start": start.isoformat(),
            "end": end.isoformat(),
            "basis": basis,
            "basis_label": basis_label,
            "inv_count": int(inv_count),
            "net_total": round(net_total, 2),
            "vat_total": round(vat_total, 2),
            "gross_total": round(gross_total, 2),
            "paid_total": round(paid_total, 2),
            "open_total": round(open_total, 2),
            "overdue_total": round(overdue_total, 2),
            "avg_invoice": round(avg_invoice, 2),
            "avg_days_to_pay": round(avg_days_to_pay, 1),
            "cash_entry_count": int(len(cash_entries)),
            "cash_gross_total": round(cash_gross_total, 2),
            "cash_net_total": round(cash_net_total, 2),
            "cash_vat_total": round(cash_vat_total, 2),
        },
        series={"labels": labels, "gross": series_gross, "net": series_net, "cash": series_cash, "open_end": series_open_end},
        analytics={
            'top_customers': top_customers,
            'by_category': by_category,
            'by_product': by_product,
            'vat_dist': vat_dist,
            'seasonality': seasonality,
        },
        csrf_token=csrf_token,
        goals=goals,
        forecast=forecast,
    )


# ===== Premium Workspace OS (branchenübergreifende Modulstruktur / Platzhalterseiten) =====

def _premium_sections_with_urls():
    sections = []
    flat, by_code = flatten_premium_sections()

    # Precompute workspace + live URLs for all items and propagate to both section tree and flat/by_code lookup.
    for sec in PREMIUM_SECTIONS:
        sec_copy = dict(sec)
        items = []
        for item in sec.get("items", []):
            x = dict(item)
            x["section_key"] = sec.get("key")
            x["section_title"] = sec.get("title")

            code = x.get("code", "")
            endpoint = x.get("endpoint")
            workspace_href = url_for("main.workspace_page", page_code=code)
            live_href = None
            embed_live_href = None
            if endpoint:
                try:
                    live_href = url_for(endpoint)
                    # Embed mode keeps the page inside an iframe without global chrome.
                    embed_live_href = url_for(endpoint, embed=1)
                except Exception:
                    live_href = None
                    embed_live_href = None

            # Public href inside Workspace always points to the Workspace shell.
            x["workspace_href"] = workspace_href
            x["live_href"] = live_href
            x["embed_live_href"] = embed_live_href
            x["href"] = workspace_href

            if code in by_code:
                by_code[code].update({
                    "section_key": sec.get("key"),
                    "section_title": sec.get("title"),
                    "workspace_href": workspace_href,
                    "live_href": live_href,
                    "embed_live_href": embed_live_href,
                    "href": workspace_href,
                })
            items.append(x)
        sec_copy["items"] = items
        sections.append(sec_copy)

    stats = {
        "sections": len(sections),
        "pages_total": len(flat),
        "pages_ready": sum(1 for p in flat if (p.get("status") == "implemented" or p.get("endpoint"))),
        "pages_placeholder": sum(1 for p in flat if p.get("status") == "placeholder"),
    }
    return sections, flat, by_code, stats


@bp.get("/workspace")
@login_required
def workspace_os():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    sections, flat, by_code, stats = _premium_sections_with_urls()
    focus_section = (request.args.get("section") or "").strip().lower()
    workspace_pref = _get_workspace_ui_preference(active_company_id, create=True)
    favorite_rows = _workspace_favorite_rows(active_company_id, by_code, limit=10)
    saved_view_rows = _workspace_saved_view_rows(active_company_id, by_code, limit=12)
    start_code = ((getattr(workspace_pref, 'default_start_code', '') or '').strip() or 'dashboard/overview')
    start_page = by_code.get(start_code) or by_code.get('dashboard/overview') or {}
    spotlight = []
    favorite_codes = {row.get('module_code') for row in favorite_rows}
    for sec in sections:
        for item in sec.get('items', []):
            code = item.get('code')
            if code in favorite_codes:
                continue
            spotlight.append({
                'code': code,
                'title': item.get('title'),
                'desc': item.get('desc'),
                'workspace_href': item.get('workspace_href') or url_for('main.workspace_page', page_code=code),
                'section_key': sec.get('key'),
                'is_live': bool(item.get('status') == 'implemented' or item.get('endpoint')),
            })
    spotlight = spotlight[:8]

    return render_template(
        "workspace_hub.html",
        user=current_user,
        sections=sections,
        flat_pages=flat,
        structure_stats=stats,
        focus_section=focus_section,
        active_page_code="",
        active_page=None,
        active_company_id=active_company_id,
        workspace_pref=workspace_pref,
        workspace_favorites=favorite_rows,
        workspace_saved_views=saved_view_rows,
        workspace_spotlight=spotlight,
        workspace_start_page=start_page,
    )


@bp.get("/workspace/<path:page_code>")
@login_required
def workspace_page(page_code: str):
    if not current_user.is_onboarded:
        return _redir("main.onboarding")

    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    sections, flat, by_code, stats = _premium_sections_with_urls()
    code = (page_code or "").strip("/")
    page = by_code.get(code)
    if not page:
        abort(404)

    page = dict(page)

    # Lightweight placeholder fields per module type (branchenübergreifend, später ausbaubar)
    field_sets = {
        "dashboard": ["Widget-ID", "Sichtbarkeit", "Zeitraum", "Rolle", "Position / Reihenfolge"],
        "sales": ["Status", "Kunde", "Belegnummer", "Betrag", "Fälligkeit", "Projekt", "Tags"],
        "purchases": ["Lieferant", "Kategorie", "Betrag", "Steuerfall", "Fälligkeit", "Beleg", "Zahlungsstatus"],
        "catalog": ["Name", "SKU / Code", "Preis", "Steuer", "Kategorie", "Einheit", "Status"],
        "work": ["Titel", "Kunde/Projekt", "Status", "Verantwortlich", "Termin", "Budget", "Zeit"],
        "finance": ["Buchungsdatum", "Betrag", "Konto", "Gegenkonto", "Steuer", "Beleglink", "Status"],
        "documents": ["Dateiname", "Typ", "Zuordnung", "Version", "Status", "Ablagepfad", "Tags"],
        "reports": ["Zeitraum", "Filter", "Gruppierung", "Kennzahl", "Exportformat", "Empfänger"],
        "automation": ["Trigger", "Bedingung", "Aktion", "Frequenz", "Benachrichtigung", "Log"],
        "settings": ["Schlüssel", "Wert", "Mandant", "Gültig ab", "Rolle", "Beschreibung"],
    }
    suggestions = {
        "dashboard": ["Widget konfigurieren", "Rollen-Sicht definieren", "Standard-Layout speichern"],
        "sales": ["Dokumentstatus-Workflow definieren", "Nummernkreis verknüpfen", "Vorlagen/Versand anbinden"],
        "purchases": ["Lieferanten-Defaults hinterlegen", "Beleg-Upload & OCR einplanen", "Fälligkeiten-Monitor aktivieren"],
        "catalog": ["Branchenpreset wählen", "Preisliste zuweisen", "Einheiten/Varianten vorbereiten"],
        "work": ["Projekt-Typen anlegen", "Statusmodell definieren", "Zeiterfassung anbinden"],
        "finance": ["Konten-Mapping prüfen", "Abgleich-Regeln anlegen", "Exportformat abstimmen"],
        "documents": ["Ordnerlogik festlegen", "Versionierung aktivieren", "Zugriffsrechte definieren"],
        "reports": ["KPI-Definition prüfen", "Filtersets speichern", "Auto-Export planen"],
        "automation": ["Trigger priorisieren", "Testmodus nutzen", "Logs/Benachrichtigungen prüfen"],
        "settings": ["Mandanten-Defaults setzen", "Rollenrechte prüfen", "Custom Fields definieren"],
    }
    sk = page.get("section_key", "")

    workspace_plan_spec = None
    workspace_runtime_data = None
    try:
        if code in {"dashboard/open-items", "dashboard/tasks-reminders", "dashboard/recent-activity"}:
            _ops_pack = _build_dashboard_ops_plan_data(active_company_id)
            workspace_plan_spec = (_ops_pack.get("workspace_specs") or {}).get(code)
            workspace_runtime_data = _build_workspace_runtime_data(code, active_company_id)
        elif code == "sales/quotes":
            _quotes_pack = _build_sales_quotes_plan_data(active_company_id)
            workspace_plan_spec = _quotes_pack.get("workspace_spec")
            workspace_runtime_data = _quotes_pack.get("runtime")
    except Exception:
        workspace_plan_spec = None
        workspace_runtime_data = None

    live_href = page.get("live_href")
    embed_live_href = page.get("embed_live_href") or live_href
    forward_qs = _workspace_forward_query_string()
    if forward_qs:
        live_href = _append_query_string(live_href, forward_qs) if live_href else live_href
        embed_live_href = _append_query_string(embed_live_href, forward_qs) if embed_live_href else embed_live_href
    has_live_embed = bool(page.get("endpoint") and embed_live_href)
    if code in {'dashboard/open-items', 'dashboard/tasks-reminders', 'dashboard/recent-activity', 'sales/quotes'}:
        has_live_embed = False

    workspace_pref = _get_workspace_ui_preference(active_company_id, create=True)
    favorite_row = WorkspaceModuleFavorite.query.filter_by(user_id=current_user.id, company_id=active_company_id, module_code=code).first()
    if favorite_row:
        favorite_row.last_opened_at = datetime.utcnow()
        favorite_row.open_count = int(favorite_row.open_count or 0) + 1
        db.session.commit()
    page_saved_views = _workspace_saved_view_rows(active_company_id, by_code, module_code=code, limit=12)
    related_actions = _workspace_quick_action_rows(code, by_code)

    return render_template(
        "workspace_page.html",
        user=current_user,
        sections=sections,
        flat_pages=flat,
        structure_stats=stats,
        active_page_code=code,
        active_page=page,
        active_company_id=active_company_id,
        placeholder_fields=field_sets.get(sk, field_sets["settings"]),
        build_steps=suggestions.get(sk, []),
        has_live_embed=has_live_embed,
        live_href=live_href,
        embed_live_href=embed_live_href,
        workspace_plan_spec=workspace_plan_spec,
        workspace_runtime_data=workspace_runtime_data,
        workspace_pref=workspace_pref,
        workspace_is_favorite=bool(favorite_row),
        workspace_saved_views=page_saved_views,
        workspace_related_actions=related_actions,
        forwarded_query_string=forward_qs,
    )




@bp.post('/workspace/actions/favorite-toggle')
@login_required
def workspace_action_favorite_toggle():
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    sections, flat, by_code, stats = _premium_sections_with_urls()
    code = (request.form.get('module_code') or '').strip().strip('/')
    return_to = (request.form.get('return_to') or '').strip()
    page = by_code.get(code)
    if not page:
        flash('Modul konnte nicht gefunden werden.', 'warning')
        return redirect(return_to or url_for('main.workspace_os'))
    row = WorkspaceModuleFavorite.query.filter_by(user_id=current_user.id, company_id=active_company_id, module_code=code).first()
    if row:
        db.session.delete(row)
        db.session.commit()
        flash('Favorit entfernt.', 'success')
    else:
        row = WorkspaceModuleFavorite(
            user_id=current_user.id,
            company_id=active_company_id,
            module_code=code,
            title=(page.get('title') or code)[:160],
            section_key=(page.get('section_key') or '')[:40],
            note=(page.get('desc') or '')[:255],
            sort_order=int(WorkspaceModuleFavorite.query.filter_by(user_id=current_user.id, company_id=active_company_id).count() or 0),
            last_opened_at=datetime.utcnow(),
        )
        db.session.add(row)
        db.session.commit()
        flash('Favorit gespeichert.', 'success')
    return redirect(return_to or url_for('main.workspace_page', page_code=code))


@bp.post('/workspace/actions/saved-view-save')
@login_required
def workspace_action_saved_view_save():
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    sections, flat, by_code, stats = _premium_sections_with_urls()
    code = (request.form.get('module_code') or '').strip().strip('/')
    page = by_code.get(code)
    if not page:
        flash('Modul für die gespeicherte View fehlt.', 'warning')
        return redirect(url_for('main.workspace_os'))
    name = (request.form.get('name') or '').strip()
    if not name:
        flash('Bitte einen Namen für die View eingeben.', 'warning')
        return redirect(request.form.get('return_to') or url_for('main.workspace_page', page_code=code))
    query_string = (request.form.get('query_string') or '').strip().lstrip('?')
    description = (request.form.get('description') or '').strip()
    is_default = (request.form.get('is_default') or '') in {'1','true','on','yes'}
    filters_json = {k: request.form.get(k) for k in ('dataset','group_by','metric','status','q','period') if (request.form.get(k) or '').strip()}
    row = WorkspaceSavedView.query.filter_by(user_id=current_user.id, company_id=active_company_id, module_code=code, name=name).first()
    if row is None:
        row = WorkspaceSavedView(user_id=current_user.id, company_id=active_company_id, module_code=code, name=name[:120])
        db.session.add(row)
    row.description = description[:255]
    row.query_string = query_string
    row.filters_json = filters_json or None
    row.is_default = bool(is_default)
    row.last_used_at = datetime.utcnow()
    db.session.flush()
    if is_default:
        WorkspaceSavedView.query.filter(
            WorkspaceSavedView.user_id == current_user.id,
            WorkspaceSavedView.company_id == active_company_id,
            WorkspaceSavedView.module_code == code,
            WorkspaceSavedView.id != row.id,
        ).update({'is_default': False}, synchronize_session=False)
    db.session.commit()
    flash('Gespeicherte View aktualisiert.', 'success')
    return redirect(request.form.get('return_to') or url_for('main.workspace_page', page_code=code))


@bp.post('/workspace/actions/saved-view-delete')
@login_required
def workspace_action_saved_view_delete():
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    view_id = int(request.form.get('view_id') or 0)
    row = WorkspaceSavedView.query.filter_by(id=view_id, user_id=current_user.id, company_id=active_company_id).first()
    if row:
        code = row.module_code
        db.session.delete(row)
        db.session.commit()
        flash('Gespeicherte View gelöscht.', 'success')
        return redirect(request.form.get('return_to') or url_for('main.workspace_page', page_code=code))
    flash('View nicht gefunden.', 'warning')
    return redirect(request.form.get('return_to') or url_for('main.workspace_os'))


@bp.get('/workspace/views/<int:view_id>/open')
@login_required
def workspace_open_saved_view(view_id: int):
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    row = WorkspaceSavedView.query.filter_by(id=view_id, user_id=current_user.id, company_id=active_company_id).first_or_404()
    row.last_used_at = datetime.utcnow()
    row.open_count = int(row.open_count or 0) + 1
    db.session.commit()
    target = url_for('main.workspace_page', page_code=row.module_code)
    query_string = (row.query_string or '').strip().lstrip('?')
    if query_string:
        target = f"{target}?{query_string}"
    return redirect(target)


def _workspace_redirect_back(default_code: str = "dashboard/tasks-reminders"):
    return_to = (request.form.get("return_to") or request.args.get("return_to") or "").strip().lower()
    if return_to in {"dashboard-open-items", "dashboard/open-items", "opos-dashboard"}:
        return _redir("main.dashboard_open_items")
    if return_to in {"dashboard-tasks-reminders", "dashboard/tasks-reminders", "tasks-dashboard"}:
        return _redir("main.dashboard_tasks_reminders")
    if return_to in {"dashboard-quotes", "dashboard/quotes", "quotes-dashboard"}:
        return _redir("main.dashboard_quotes")
    code = (request.form.get("page_code") or request.args.get("page_code") or default_code or "dashboard/tasks-reminders").strip("/")
    if not code:
        code = default_code
    return _redir("main.workspace_page", page_code=code)


@bp.post("/workspace/actions/task-create")
@login_required
def workspace_action_task_create():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    title = (request.form.get("title") or "").strip()
    if not title:
        flash("Titel fehlt.", "warning")
        return _workspace_redirect_back("dashboard/tasks-reminders")

    due_date = _parse_date_input(request.form.get("due_date"))
    t = WorkspaceTask(
        user_id=current_user.id,
        company_id=active_company_id,
        title=title[:200],
        task_type=(request.form.get("task_type") or "todo").strip()[:30],
        source_module=(request.form.get("source_module") or "workspace").strip()[:40],
        entity_label=(request.form.get("entity_label") or "").strip()[:180],
        status=(request.form.get("status") or "open").strip()[:20],
        priority=(request.form.get("priority") or "normal").strip()[:20],
        owner_role=(request.form.get("owner_role") or "").strip()[:120],
        channel=(request.form.get("channel") or "In-App").strip()[:40],
        due_date=due_date,
        notes=(request.form.get("notes") or "").strip(),
        recurrence_rule=(request.form.get("recurrence_rule") or "").strip()[:200],
    )
    try:
        oi = int(request.form.get("open_item_id") or 0)
    except Exception:
        oi = 0
    if oi > 0:
        row = OpenItem.query.filter(*_workspace_scope_filter(OpenItem, active_company_id), OpenItem.id == oi).first()
        if row:
            t.open_item_id = row.id
            t.customer_id = row.customer_id
            if not t.entity_label:
                t.entity_label = (row.partner_name or row.doc_no or f"OP-{row.id}")[:180]
            if not t.source_module or t.source_module == 'workspace':
                t.source_module = 'open-items'
    db.session.add(t)
    audit_event(db.session, current_user, "workspace_task", None, "create", None, {
        "title": t.title, "task_type": t.task_type, "status": t.status,
        "priority": t.priority, "due_date": t.due_date.isoformat() if t.due_date else ""
    })
    db.session.commit()
    flash("Aufgabe/Erinnerung erstellt.", "success")
    return _workspace_redirect_back("dashboard/tasks-reminders")


@bp.post("/workspace/actions/task-status")
@login_required
def workspace_action_task_status():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    try:
        task_id = int(request.form.get("task_id") or 0)
    except Exception:
        task_id = 0
    new_status = (request.form.get("status") or "").strip().lower()
    if task_id <= 0 or not new_status:
        flash("Ungültige Task-Aktion.", "warning")
        return _workspace_redirect_back("dashboard/tasks-reminders")
    t = WorkspaceTask.query.filter(*_workspace_scope_filter(WorkspaceTask, active_company_id), WorkspaceTask.id == task_id).first()
    if not t:
        flash("Aufgabe nicht gefunden.", "warning")
        return _workspace_redirect_back("dashboard/tasks-reminders")
    before = {"status": t.status, "priority": t.priority, "due_date": t.due_date.isoformat() if t.due_date else ""}
    t.status = new_status[:20]
    if t.status == 'done':
        t.completed_at = datetime.utcnow()
    elif t.status != 'archived':
        t.completed_at = None
    audit_event(db.session, current_user, "workspace_task", t.id, "update", before, {"status": t.status})
    db.session.commit()
    flash("Task-Status aktualisiert.", "success")
    return _workspace_redirect_back("dashboard/tasks-reminders")


@bp.post("/workspace/actions/task-archive")
@login_required
def workspace_action_task_archive():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    try:
        task_id = int(request.form.get("task_id") or 0)
    except Exception:
        task_id = 0
    t = WorkspaceTask.query.filter(*_workspace_scope_filter(WorkspaceTask, active_company_id), WorkspaceTask.id == task_id).first() if task_id > 0 else None
    if not t:
        flash("Aufgabe nicht gefunden.", "warning")
        return _workspace_redirect_back("dashboard/tasks-reminders")
    before = {"status": t.status}
    t.status = 'archived'
    audit_event(db.session, current_user, "workspace_task", t.id, "archive", before, {"status": "archived"})
    db.session.commit()
    flash("Aufgabe archiviert.", "success")
    return _workspace_redirect_back("dashboard/tasks-reminders")


@bp.post("/workspace/actions/task-generate-opos")
@login_required
def workspace_action_task_generate_from_opos():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    today = datetime.utcnow().date()

    open_rows = OpenItem.query.filter(*_workspace_scope_filter(OpenItem, active_company_id), OpenItem.status == 'open').order_by(OpenItem.due_date.asc().nulls_last(), OpenItem.created_at.desc()).limit(120).all()
    existing_links = {x[0] for x in db.session.query(WorkspaceTask.open_item_id).filter(*_workspace_scope_filter(WorkspaceTask, active_company_id)).filter(WorkspaceTask.open_item_id.isnot(None), WorkspaceTask.status.in_(['open','planned','in_progress','waiting'])).all()}

    created = 0
    for r in open_rows:
        if r.id in existing_links:
            continue
        due = r.due_date
        if due is not None:
            days = (due - today).days
            if days > 14:
                continue
        else:
            days = None
        typ = (r.item_type or 'receivable').strip().lower()
        if typ == 'receivable':
            task_type = 'dunning' if (days is not None and days < 0) else 'reminder'
            title = f"{('Mahnung prüfen' if task_type == 'dunning' else 'Zahlungserinnerung planen')} · {(r.doc_no or f'OP-{r.id}') }"
            source_module = 'open-items'
            owner_role = 'Backoffice / Vertrieb'
        else:
            task_type = 'due'
            title = f"Zahlung/Freigabe prüfen · {(r.doc_no or f'OP-{r.id}') }"
            source_module = 'open-items'
            owner_role = 'Inhaber / Einkauf'
        prio = 'hoch' if (days is not None and days <= 0) else ('mittel' if (days is not None and days <= 7) else 'normal')
        t = WorkspaceTask(
            user_id=current_user.id,
            company_id=active_company_id,
            title=title[:200],
            task_type=task_type,
            source_module=source_module,
            entity_label=((r.partner_name or '').strip() or (r.doc_no or f"OP-{r.id}"))[:180],
            customer_id=r.customer_id,
            open_item_id=r.id,
            status='open',
            priority=prio,
            owner_role=owner_role,
            channel='In-App',
            due_date=r.due_date,
            notes=(("Auto-aus OPOS generiert" + (f" · Mahnstufe {int(getattr(r,'reminder_stage',0) or 0)}" if int(getattr(r,'reminder_stage',0) or 0) > 0 else "")))
        )
        db.session.add(t)
        created += 1
        if created >= 30:
            break
    if created:
        audit_event(db.session, current_user, "workspace_task", None, "bulk_create", None, {"source": "open_items", "count": created})
    db.session.commit()
    flash(f"{created} Aufgaben aus offenen Posten erzeugt.", "success" if created else "info")
    return _workspace_redirect_back("dashboard/tasks-reminders")


@bp.post("/workspace/actions/open-item-reminder")
@login_required
def workspace_action_open_item_reminder():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    try:
        open_item_id = int(request.form.get("open_item_id") or 0)
    except Exception:
        open_item_id = 0
    action = (request.form.get("reminder_action") or "bump").strip().lower()
    row = OpenItem.query.filter(*_workspace_scope_filter(OpenItem, active_company_id), OpenItem.id == open_item_id).first() if open_item_id > 0 else None
    if not row:
        flash("Offener Posten nicht gefunden.", "warning")
        return _workspace_redirect_back("dashboard/open-items")

    before = {"reminder_stage": int(getattr(row,'reminder_stage',0) or 0), "last_reminder_at": row.last_reminder_at.isoformat() if getattr(row,'last_reminder_at',None) else ""}
    stage = int(getattr(row, 'reminder_stage', 0) or 0)
    if action == 'reset':
        stage = 0
    elif action == 'decrease':
        stage = max(0, stage - 1)
    else:
        stage = min(3, stage + 1)
    row.reminder_stage = stage
    row.last_reminder_at = datetime.utcnow() if stage > 0 else None
    if not (getattr(row, 'assignee_role', '') or '').strip():
        row.assignee_role = 'Backoffice / Vertrieb' if (row.item_type or 'receivable') != 'payable' else 'Inhaber / Einkauf'

    if stage > 0 and getattr(row, 'customer_id', None):
        db.session.add(CustomerReminderEvent(
            customer_id=row.customer_id,
            open_item_id=row.id,
            stage=stage,
            channel=(request.form.get('channel') or 'internal')[:30],
            note=((request.form.get('note') or 'Workspace OPOS Mahnstufe')[:255]),
        ))

    if (request.form.get('create_task') or '1') in ('1','true','yes','on') and stage > 0:
        has_active = WorkspaceTask.query.filter(*_workspace_scope_filter(WorkspaceTask, active_company_id), WorkspaceTask.open_item_id == row.id, WorkspaceTask.status.in_(['open','planned','in_progress','waiting'])).first()
        if not has_active:
            db.session.add(WorkspaceTask(
                user_id=current_user.id,
                company_id=active_company_id,
                title=f"Mahnstufe {stage} prüfen · {(row.doc_no or f'OP-{row.id}')}",
                task_type='dunning',
                source_module='open-items',
                entity_label=((row.partner_name or '').strip() or (row.doc_no or f"OP-{row.id}"))[:180],
                customer_id=row.customer_id,
                open_item_id=row.id,
                status='open',
                priority='hoch' if stage >= 2 else 'mittel',
                owner_role='Backoffice / Vertrieb',
                channel='In-App',
                due_date=row.due_date,
                notes=f"Auto aus Mahnstufe {stage} erzeugt",
            ))

    audit_event(db.session, current_user, "open_item", row.id, "reminder_stage", before, {"reminder_stage": stage})
    db.session.commit()
    flash(f"Mahnstufe aktualisiert (Stufe {stage}).", "success")
    return _workspace_redirect_back("dashboard/open-items")


@bp.post("/workspace/actions/open-item-status")
@login_required
def workspace_action_open_item_status():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    try:
        open_item_id = int(request.form.get("open_item_id") or 0)
    except Exception:
        open_item_id = 0
    new_status = (request.form.get("status") or "").strip().lower()
    if new_status not in {'open','paid','cancelled'}:
        flash("Ungültiger Status.", "warning")
        return _workspace_redirect_back("dashboard/open-items")
    row = OpenItem.query.filter(*_workspace_scope_filter(OpenItem, active_company_id), OpenItem.id == open_item_id).first() if open_item_id > 0 else None
    if not row:
        flash("Offener Posten nicht gefunden.", "warning")
        return _workspace_redirect_back("dashboard/open-items")
    before = {"status": row.status, "amount_open": float(row.amount_open or 0.0), "closed_at": row.closed_at.isoformat() if row.closed_at else ""}
    row.status = new_status
    if new_status == 'paid':
        row.closed_at = datetime.utcnow()
        if float(row.amount_open or 0.0) != 0.0:
            row.amount_open = 0.0
    elif new_status == 'cancelled':
        row.closed_at = datetime.utcnow()
    else:
        row.closed_at = None
        if float(row.amount_open or 0.0) == 0.0 and float(row.amount_total or 0.0) > 0.0:
            row.amount_open = float(row.amount_total or 0.0)
    audit_event(db.session, current_user, "open_item", row.id, "status_change", before, {"status": row.status, "amount_open": float(row.amount_open or 0.0)})
    db.session.commit()
    flash("OPOS-Status aktualisiert.", "success")
    return _workspace_redirect_back("dashboard/open-items")


@bp.get("/workspace/export/open-items.csv")
@login_required
def workspace_export_open_items_csv():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    payload = _build_workspace_runtime_data('dashboard/open-items', active_company_id) or {}
    rows = payload.get('rows') or []

    out = io.StringIO()
    writer = csv.writer(out, delimiter=';')
    writer.writerow(['ID', 'Typ', 'Partner', 'Beleg', 'Belegdatum', 'Fälligkeit', 'Tage bis Fälligkeit', 'Betrag offen', 'Währung', 'Status', 'Mahnstufe', 'Priorität', 'Zuständig', 'Nächster Schritt'])
    for r in rows:
        writer.writerow([
            r.get('id') or '', r.get('type_label',''), r.get('partner',''), r.get('doc_no',''), r.get('doc_date_label',''),
            r.get('due_label',''), '' if r.get('days_to_due') is None else r.get('days_to_due'),
            f"{float(r.get('amount_open') or 0.0):.2f}", r.get('currency','EUR'), r.get('status_label',''),
            int(r.get('reminder_stage') or 0), r.get('priority_label',''), r.get('assignee_role',''), r.get('next_step',''),
        ])
    content = out.getvalue()
    resp = Response(content, mimetype='text/csv; charset=utf-8')
    resp.headers['Content-Disposition'] = 'attachment; filename=open_items_workspace_export.csv'
    return resp


@bp.get("/workspace/export/activity.csv")
@login_required
def workspace_export_activity_csv():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    payload = _build_workspace_runtime_data('dashboard/recent-activity', active_company_id) or {}
    rows = payload.get('rows') or []

    out = io.StringIO()
    writer = csv.writer(out, delimiter=';')
    writer.writerow(['Zeit', 'Aktion', 'Entität', 'Entität-ID', 'Actor', 'Geänderte Felder', 'Hash'])
    for r in rows:
        writer.writerow([
            r.get('ts_label',''), r.get('action',''), r.get('entity_type',''), r.get('entity_id') or '',
            r.get('actor',''), r.get('changed_fields_text',''), (r.get('event_hash','') or '')[:16],
        ])
    content = out.getvalue()
    resp = Response(content, mimetype='text/csv; charset=utf-8')
    resp.headers['Content-Disposition'] = 'attachment; filename=activity_export.csv'
    return resp





def _month_bounds(year: int, month: int):
    start = datetime(year, month, 1).date()
    if month == 12:
        nxt = datetime(year + 1, 1, 1).date()
    else:
        nxt = datetime(year, month + 1, 1).date()
    return start, (nxt - timedelta(days=1))


def _reporting_month_starts(start_date, end_date):
    if not start_date or not end_date or start_date > end_date:
        return []
    cur = datetime(start_date.year, start_date.month, 1).date()
    out = []
    while cur <= end_date:
        out.append(cur)
        if cur.month == 12:
            cur = datetime(cur.year + 1, 1, 1).date()
        else:
            cur = datetime(cur.year, cur.month + 1, 1).date()
    return out


def _reporting_parse_period_args(default_preset: str = 'ytd'):
    today = datetime.utcnow().date()
    preset = (request.args.get('preset') or default_preset or 'ytd').strip().lower()
    start = _parse_date_input(request.args.get('start'))
    end = _parse_date_input(request.args.get('end'))

    if preset == 'custom' and start and end and start <= end:
        label = f"{start.strftime('%d.%m.%Y')} – {end.strftime('%d.%m.%Y')}"
        return {'preset': 'custom', 'start': start, 'end': end, 'label': label}

    if preset == 'month':
        start, end = _month_bounds(today.year, today.month)
        label = today.strftime('%B %Y')
    elif preset == 'quarter':
        q_month = ((today.month - 1) // 3) * 3 + 1
        start = datetime(today.year, q_month, 1).date()
        if q_month == 10:
            nxt = datetime(today.year + 1, 1, 1).date()
        else:
            nxt = datetime(today.year, q_month + 3, 1).date()
        end = nxt - timedelta(days=1)
        label = f"Q{((today.month - 1)//3)+1} {today.year}"
    elif preset == '12m':
        end = today
        start = datetime(today.year - 1, today.month, 1).date() if today.month != 12 else datetime(today.year - 1, 12, 1).date()
        label = 'Letzte 12 Monate'
    elif preset == 'year':
        start = datetime(today.year, 1, 1).date()
        end = datetime(today.year, 12, 31).date()
        label = str(today.year)
    else:
        preset = 'ytd'
        start = datetime(today.year, 1, 1).date()
        end = today
        label = f"YTD {today.year}"
    return {'preset': preset, 'start': start, 'end': end, 'label': label}


def _period_previous(start_date, end_date):
    if not start_date or not end_date:
        return None, None
    span = max(1, (end_date - start_date).days + 1)
    prev_end = start_date - timedelta(days=1)
    prev_start = prev_end - timedelta(days=span - 1)
    return prev_start, prev_end


def _date_in_period(value, start_date, end_date):
    return bool(value and start_date and end_date and start_date <= value <= end_date)


def _fmt_pct_delta(current: float, previous: float):
    try:
        current = float(current or 0.0)
        previous = float(previous or 0.0)
    except Exception:
        return None
    if abs(previous) < 0.00001:
        if abs(current) < 0.00001:
            return 0.0
        return None
    return round(((current - previous) / abs(previous)) * 100.0, 1)


def _safe_div(num: float, den: float) -> float:
    try:
        num = float(num or 0.0)
        den = float(den or 0.0)
        if abs(den) < 0.00001:
            return 0.0
        return num / den
    except Exception:
        return 0.0


def _group_label_month(d):
    try:
        return d.strftime('%Y-%m')
    except Exception:
        return 'ohne-datum'


def _build_profit_report_data(active_company_id: int, *, start_date=None, end_date=None):
    from .models import IncomeEntry, CashRevenueEntry, RevenueGoal

    start_date = start_date or datetime.utcnow().date().replace(month=1, day=1)
    end_date = end_date or datetime.utcnow().date()
    prev_start, prev_end = _period_previous(start_date, end_date)

    invoices = Invoice.query.filter(
        Invoice.user_id == current_user.id,
        Invoice.company_id == active_company_id,
    ).order_by(Invoice.invoice_date.asc().nulls_last(), Invoice.created_at.asc()).limit(12000).all()
    incomes = IncomeEntry.query.filter(
        IncomeEntry.user_id == current_user.id,
        (IncomeEntry.company_id == active_company_id) | (IncomeEntry.company_id.is_(None)),
    ).order_by(IncomeEntry.date.asc().nulls_last(), IncomeEntry.created_at.asc()).limit(12000).all()
    cash_rows = CashRevenueEntry.query.filter(
        CashRevenueEntry.user_id == current_user.id,
        CashRevenueEntry.company_id == active_company_id,
    ).order_by(CashRevenueEntry.date.asc().nulls_last(), CashRevenueEntry.created_at.asc()).limit(12000).all()
    expenses = Expense.query.filter(
        Expense.user_id == current_user.id,
        (Expense.company_id == active_company_id) | (Expense.company_id.is_(None)),
    ).order_by(Expense.invoice_date.asc().nulls_last(), Expense.created_at.asc()).limit(12000).all()

    customer_totals, project_totals, channel_totals, country_totals = {}, {}, {}, {}
    cost_category_totals, cost_supplier_totals = {}, {}
    month_buckets = {}

    revenue_net = revenue_gross = revenue_invoice_net = revenue_cash_net = cost_net = cost_gross = 0.0
    prev_revenue_net = prev_cost_net = 0.0
    invoice_count = cash_count = expense_count = 0

    def month_bucket(key):
        if key not in month_buckets:
            month_buckets[key] = {'label': key, 'revenue_net': 0.0, 'cost_net': 0.0}
        return month_buckets[key]

    def add_metric(store, key, amount, *, gross=0.0, count=1):
        k = (key or 'Nicht zugeordnet').strip() or 'Nicht zugeordnet'
        if k not in store:
            store[k] = {'label': k, 'net': 0.0, 'gross': 0.0, 'count': 0}
        store[k]['net'] += float(amount or 0.0)
        store[k]['gross'] += float(gross or 0.0)
        store[k]['count'] += int(count or 0)

    for inv in invoices:
        if (inv.status or '').strip().lower() in {'cancelled', 'canceled'}:
            continue
        d = getattr(inv, 'invoice_date', None) or getattr(inv, 'service_date', None)
        sign = -1.0 if (getattr(inv, 'doc_type', 'invoice') or 'invoice').strip().lower() == 'credit' else 1.0
        net = sign * float(inv.net_total or 0.0)
        gross = sign * float(inv.gross_total or 0.0)
        if _date_in_period(d, start_date, end_date):
            revenue_net += net
            revenue_gross += gross
            revenue_invoice_net += net
            invoice_count += 1
            add_metric(customer_totals, getattr(inv, 'customer_name', '') or 'Ohne Kunde', net, gross=gross)
            add_metric(project_totals, getattr(inv, 'project', '') or 'Ohne Projekt', net, gross=gross)
            add_metric(channel_totals, getattr(inv, 'channel', '') or 'Nicht zugeordnet', net, gross=gross)
            add_metric(country_totals, getattr(inv, 'country', '') or 'Nicht zugeordnet', net, gross=gross)
            month_bucket(_group_label_month(d or start_date))['revenue_net'] += net
        elif _date_in_period(d, prev_start, prev_end):
            prev_revenue_net += net

    for row in incomes:
        if (row.status or '').strip().lower() == 'void':
            continue
        d = getattr(row, 'date', None)
        net = float(row.net_amount or 0.0)
        gross = float(row.gross_amount or 0.0)
        if _date_in_period(d, start_date, end_date):
            revenue_net += net
            revenue_gross += gross
            revenue_cash_net += net
            cash_count += 1
            add_metric(customer_totals, getattr(row, 'description', '') or 'Cash-In', net, gross=gross)
            add_metric(project_totals, getattr(row, 'project', '') or 'Ohne Projekt', net, gross=gross)
            add_metric(channel_totals, getattr(row, 'channel', '') or 'Nicht zugeordnet', net, gross=gross)
            add_metric(country_totals, getattr(row, 'country', '') or 'Nicht zugeordnet', net, gross=gross)
            month_bucket(_group_label_month(d or start_date))['revenue_net'] += net
        elif _date_in_period(d, prev_start, prev_end):
            prev_revenue_net += net

    for row in cash_rows:
        d = getattr(row, 'date', None)
        net = float(row.net_amount or 0.0)
        gross = float(row.gross_amount or 0.0)
        if _date_in_period(d, start_date, end_date):
            revenue_net += net
            revenue_gross += gross
            revenue_cash_net += net
            cash_count += 1
            add_metric(customer_totals, getattr(row, 'description', '') or 'Kassenumsatz', net, gross=gross)
            add_metric(project_totals, getattr(row, 'project', '') or 'Ohne Projekt', net, gross=gross)
            add_metric(channel_totals, getattr(row, 'channel', '') or 'Nicht zugeordnet', net, gross=gross)
            add_metric(country_totals, getattr(row, 'country', '') or 'Nicht zugeordnet', net, gross=gross)
            month_bucket(_group_label_month(d or start_date))['revenue_net'] += net
        elif _date_in_period(d, prev_start, prev_end):
            prev_revenue_net += net

    for ex in expenses:
        if (ex.status or '').strip().lower() in {'cancelled', 'canceled', 'void'}:
            continue
        d = getattr(ex, 'invoice_date', None) or getattr(ex, 'service_date', None) or getattr(ex, 'payment_date', None)
        net = float(ex.net_amount or 0.0)
        gross = float(ex.gross_amount or 0.0)
        if _date_in_period(d, start_date, end_date):
            cost_net += net
            cost_gross += gross
            expense_count += 1
            add_metric(cost_category_totals, getattr(ex, 'category', '') or 'Nicht zugeordnet', net, gross=gross)
            add_metric(cost_supplier_totals, getattr(ex, 'supplier_name', '') or 'Lieferant offen', net, gross=gross)
            month_bucket(_group_label_month(d or start_date))['cost_net'] += net
        elif _date_in_period(d, prev_start, prev_end):
            prev_cost_net += net

    month_rows = []
    for month_start in _reporting_month_starts(start_date, end_date):
        key = month_start.strftime('%Y-%m')
        bucket = month_buckets.get(key, {'revenue_net': 0.0, 'cost_net': 0.0})
        profit_net = round(float(bucket.get('revenue_net') or 0.0) - float(bucket.get('cost_net') or 0.0), 2)
        month_rows.append({
            'month': key,
            'label': month_start.strftime('%b %Y'),
            'revenue_net': round(float(bucket.get('revenue_net') or 0.0), 2),
            'cost_net': round(float(bucket.get('cost_net') or 0.0), 2),
            'profit_net': profit_net,
            'margin_pct': round(_safe_div(profit_net, float(bucket.get('revenue_net') or 0.0)) * 100.0, 1) if float(bucket.get('revenue_net') or 0.0) else 0.0,
        })

    profit_net = round(revenue_net - cost_net, 2)
    prev_profit_net = round(prev_revenue_net - prev_cost_net, 2)
    margin_pct = round(_safe_div(profit_net, revenue_net) * 100.0, 1) if revenue_net else 0.0
    month_count = max(1, len(month_rows))

    today = datetime.utcnow().date()
    current_goal = RevenueGoal.query.filter(
        RevenueGoal.user_id == current_user.id,
        RevenueGoal.company_id == active_company_id,
        RevenueGoal.year == today.year,
        RevenueGoal.month == today.month,
    ).first()
    yearly_goal = RevenueGoal.query.filter(
        RevenueGoal.user_id == current_user.id,
        RevenueGoal.company_id == active_company_id,
        RevenueGoal.year == today.year,
        RevenueGoal.month.is_(None),
    ).first()
    company_goals = CompanyKpiGoals.query.filter_by(company_id=active_company_id).first()

    target_revenue = float((current_goal.target_net if current_goal else 0.0) or 0.0) or float((company_goals.monthly_revenue_target if company_goals else 0.0) or 0.0)
    target_margin = float((company_goals.target_profit_margin_pct if company_goals else 0.0) or 0.0)

    def top_rows(store, *, extra_profit=False):
        rows = []
        for item in store.values():
            row = {
                'label': item['label'],
                'net': round(float(item['net'] or 0.0), 2),
                'gross': round(float(item['gross'] or 0.0), 2),
                'count': int(item['count'] or 0),
            }
            if extra_profit:
                row['share_pct'] = round(_safe_div(row['net'], revenue_net) * 100.0, 1) if revenue_net else 0.0
            rows.append(row)
        rows.sort(key=lambda x: float(x.get('net') or 0.0), reverse=True)
        return rows[:8]

    return {
        'summary': {
            'revenue_net': round(revenue_net, 2),
            'revenue_gross': round(revenue_gross, 2),
            'revenue_invoice_net': round(revenue_invoice_net, 2),
            'revenue_cash_net': round(revenue_cash_net, 2),
            'cost_net': round(cost_net, 2),
            'cost_gross': round(cost_gross, 2),
            'profit_net': profit_net,
            'margin_pct': margin_pct,
            'avg_month_revenue': round(revenue_net / month_count, 2),
            'avg_month_profit': round(profit_net / month_count, 2),
            'invoice_count': int(invoice_count),
            'cash_count': int(cash_count),
            'expense_count': int(expense_count),
        },
        'comparison': {
            'revenue_prev': round(prev_revenue_net, 2),
            'cost_prev': round(prev_cost_net, 2),
            'profit_prev': prev_profit_net,
            'revenue_delta_pct': _fmt_pct_delta(revenue_net, prev_revenue_net),
            'cost_delta_pct': _fmt_pct_delta(cost_net, prev_cost_net),
            'profit_delta_pct': _fmt_pct_delta(profit_net, prev_profit_net),
        },
        'targets': {
            'revenue_target_net': round(target_revenue, 2),
            'margin_target_pct': round(target_margin, 1),
            'goal_progress_pct': round(_safe_div(revenue_net, target_revenue) * 100.0, 1) if target_revenue else 0.0,
            'margin_gap_pct': round(margin_pct - target_margin, 1) if target_margin else 0.0,
            'year_goal_net': round(float((yearly_goal.target_net if yearly_goal else 0.0) or 0.0), 2),
        },
        'monthly_rows': month_rows,
        'top_customers': top_rows(customer_totals, extra_profit=True),
        'top_projects': top_rows(project_totals, extra_profit=True),
        'channels': top_rows(channel_totals, extra_profit=True),
        'countries': top_rows(country_totals, extra_profit=True),
        'cost_hotspots': top_rows(cost_category_totals),
        'top_suppliers': top_rows(cost_supplier_totals),
    }


def _build_project_profitability_data(active_company_id: int, *, start_date=None, end_date=None, q: str = '', status: str = 'all', overhead_pct: float = 0.0):
    from .models import Project, ProjectMeta, TimeEntry, IncomeEntry, WorkspaceTask, ProjectMilestone
    from .routes_api import _match_project_dim, _project_label, _task_json_meta

    start_date = start_date or datetime.utcnow().date().replace(month=1, day=1)
    end_date = end_date or datetime.utcnow().date()
    q = (q or '').strip().lower()
    status = (status or 'all').strip().lower()
    try:
        overhead_pct = float(overhead_pct or 0.0)
    except Exception:
        overhead_pct = 0.0

    projects_q = Project.query.filter_by(company_id=active_company_id)
    if status == 'active':
        projects_q = projects_q.filter(Project.active.is_(True))
    elif status == 'archived':
        projects_q = projects_q.filter(Project.active.is_(False))
    projects = projects_q.order_by(Project.active.desc(), Project.created_at.desc()).limit(800).all()

    metas = {int(x.project_id): (x.data_json if isinstance(x.data_json, dict) else {}) for x in ProjectMeta.query.filter_by(company_id=active_company_id).all()}

    time_rows = TimeEntry.query.filter(
        TimeEntry.user_id == current_user.id,
        (TimeEntry.company_id == active_company_id) | (TimeEntry.company_id.is_(None)),
        TimeEntry.project_id.isnot(None),
    ).order_by(TimeEntry.entry_date.asc().nulls_last(), TimeEntry.created_at.asc()).limit(25000).all()

    invoice_rows = Invoice.query.filter(
        Invoice.user_id == current_user.id,
        Invoice.company_id == active_company_id,
    ).order_by(Invoice.invoice_date.asc().nulls_last(), Invoice.created_at.asc()).limit(16000).all()
    income_rows = IncomeEntry.query.filter(
        IncomeEntry.user_id == current_user.id,
        (IncomeEntry.company_id == active_company_id) | (IncomeEntry.company_id.is_(None)),
    ).order_by(IncomeEntry.date.asc().nulls_last(), IncomeEntry.created_at.asc()).limit(12000).all()
    expense_rows = Expense.query.filter(
        Expense.user_id == current_user.id,
        (Expense.company_id == active_company_id) | (Expense.company_id.is_(None)),
    ).order_by(Expense.invoice_date.asc().nulls_last(), Expense.created_at.asc()).limit(16000).all()

    tasks = WorkspaceTask.query.filter(
        WorkspaceTask.user_id == current_user.id,
        (WorkspaceTask.company_id == active_company_id) | (WorkspaceTask.company_id.is_(None)),
        WorkspaceTask.status.in_(['open', 'planned', 'in_progress', 'waiting']),
    ).order_by(WorkspaceTask.updated_at.desc().nulls_last()).limit(5000).all()
    task_open = {}
    for t in tasks:
        try:
            meta = _task_json_meta(t)
            pid = int(meta.get('project_id') or 0)
            if pid > 0:
                task_open[pid] = int(task_open.get(pid, 0)) + 1
        except Exception:
            continue

    ms_rows = ProjectMilestone.query.filter_by(company_id=active_company_id).order_by(ProjectMilestone.due_date.asc().nulls_last()).limit(8000).all()
    ms_map = {}
    today = datetime.utcnow().date()
    for m in ms_rows:
        pid = int(m.project_id or 0)
        if pid <= 0:
            continue
        ms_map.setdefault(pid, {'open': 0, 'overdue': 0})
        if (m.status or 'planned') in {'planned', 'in_progress'}:
            ms_map[pid]['open'] += 1
            if m.due_date and m.due_date < today:
                ms_map[pid]['overdue'] += 1

    time_agg = {}
    for e in time_rows:
        pid = int(e.project_id or 0)
        if pid <= 0:
            continue
        d = getattr(e, 'entry_date', None) or (e.start_at.date() if getattr(e, 'start_at', None) else None)
        if not _date_in_period(d, start_date, end_date):
            continue
        if e.start_at and not e.end_at:
            continue
        dm = int(e.duration_min or 0)
        if dm <= 0:
            continue
        rec = time_agg.setdefault(pid, {'min': 0, 'earned_net': 0.0, 'billed_net': 0.0, 'unbilled_net': 0.0})
        rec['min'] += dm
        net = float(e.amount_net or 0.0)
        rec['earned_net'] += net
        billed = (int(e.invoice_id or 0) > 0) or ((e.status or '').strip().lower() == 'billed')
        if billed:
            rec['billed_net'] += net
        else:
            rec['unbilled_net'] += net

    out = []
    total_direct_cost = 0.0
    total_revenue = 0.0

    for p in projects:
        label = _project_label(p)
        if q and q not in label.lower() and q not in (p.code or '').lower() and q not in (p.name or '').lower():
            continue
        meta = metas.get(int(p.id), {}) or {}
        cur = ((meta or {}).get('currency') or 'EUR').strip().upper()[:10] or 'EUR'
        code = (p.code or '').strip()
        name = (p.name or '').strip()

        revenue_net = 0.0
        for inv in invoice_rows:
            if (inv.status or '').strip().lower() in {'cancelled', 'canceled'}:
                continue
            d = getattr(inv, 'invoice_date', None) or getattr(inv, 'service_date', None)
            if not _date_in_period(d, start_date, end_date):
                continue
            if not _match_project_dim(getattr(inv, 'project', '') or '', label=label, name=name, code=code):
                continue
            sign = -1.0 if (getattr(inv, 'doc_type', 'invoice') or 'invoice').strip().lower() == 'credit' else 1.0
            revenue_net += sign * float(inv.net_total or 0.0)

        for inc in income_rows:
            if (inc.status or '').strip().lower() == 'void':
                continue
            d = getattr(inc, 'date', None)
            if not _date_in_period(d, start_date, end_date):
                continue
            if not _match_project_dim(getattr(inc, 'project', '') or '', label=label, name=name, code=code):
                continue
            revenue_net += float(inc.net_amount or 0.0)

        direct_cost_net = 0.0
        for ex in expense_rows:
            if (ex.status or '').strip().lower() in {'cancelled', 'canceled', 'void'}:
                continue
            d = getattr(ex, 'invoice_date', None) or getattr(ex, 'service_date', None) or getattr(ex, 'payment_date', None)
            if not _date_in_period(d, start_date, end_date):
                continue
            if not _match_project_dim(getattr(ex, 'project', '') or '', label=label, name=name, code=code):
                continue
            direct_cost_net += float(ex.net_amount or 0.0)

        time_data = time_agg.get(int(p.id), {}) or {}
        hours_total = round(float(time_data.get('min', 0)) / 60.0, 2)
        earned_net = round(float(time_data.get('earned_net', 0.0)), 2)
        billed_net = round(float(time_data.get('billed_net', 0.0)), 2)
        unbilled_net = round(float(time_data.get('unbilled_net', 0.0)), 2)

        try:
            budget_hours = float((meta or {}).get('budget_hours') or 0.0)
        except Exception:
            budget_hours = 0.0
        try:
            budget_net = float((meta or {}).get('budget_net') or 0.0)
        except Exception:
            budget_net = 0.0
        try:
            fixed_fee_net = float((meta or {}).get('fixed_fee_net') or 0.0)
        except Exception:
            fixed_fee_net = 0.0
        billing_mode = ((meta or {}).get('billing_mode') or 'tm').strip().lower()
        if billing_mode == 'fixed' and fixed_fee_net > 0:
            budget_net = fixed_fee_net
        forecast_net = budget_net or (budget_hours * float((meta or {}).get('default_hourly_rate') or 0.0))
        pct_hours = round(_safe_div(hours_total, budget_hours) * 100.0, 1) if budget_hours else 0.0
        pct_budget = round(_safe_div(max(revenue_net, earned_net), forecast_net or budget_net) * 100.0, 1) if (forecast_net or budget_net) else 0.0
        overhead_alloc = round(revenue_net * (overhead_pct / 100.0), 2)
        profit_net = round(revenue_net - direct_cost_net - overhead_alloc, 2)
        margin_pct = round(_safe_div(profit_net, revenue_net) * 100.0, 1) if revenue_net else 0.0

        alerts = []
        if revenue_net <= 0 and earned_net > 0:
            alerts.append('Unfakturiert')
        if budget_hours and pct_hours >= 90:
            alerts.append('Stundenbudget')
        if (forecast_net or budget_net) and pct_budget >= 90:
            alerts.append('Budget Netto')
        if profit_net < 0:
            alerts.append('Negative Marge')
        if (ms_map.get(int(p.id), {}) or {}).get('overdue', 0) > 0:
            alerts.append('Meilenstein überfällig')
        if (task_open.get(int(p.id), 0) or 0) >= 5:
            alerts.append('Viele offene Tasks')

        total_direct_cost += direct_cost_net
        total_revenue += revenue_net
        out.append({
            'project_id': int(p.id),
            'label': label,
            'code': code,
            'active': bool(p.active),
            'currency': cur,
            'hours_total': hours_total,
            'earned_net': earned_net,
            'billed_net': billed_net,
            'unbilled_net': unbilled_net,
            'revenue_net': round(revenue_net, 2),
            'direct_cost_net': round(direct_cost_net, 2),
            'overhead_alloc_net': overhead_alloc,
            'profit_net': profit_net,
            'margin_pct': margin_pct,
            'budget_hours': round(budget_hours, 2),
            'budget_net': round(budget_net, 2),
            'forecast_net': round(forecast_net or 0.0, 2),
            'pct_hours': pct_hours,
            'pct_budget': pct_budget,
            'open_tasks': int(task_open.get(int(p.id), 0) or 0),
            'milestones_open': int((ms_map.get(int(p.id), {}) or {}).get('open', 0) or 0),
            'milestones_overdue': int((ms_map.get(int(p.id), {}) or {}).get('overdue', 0) or 0),
            'alerts': alerts,
            'alert_count': len(alerts),
        })

    out.sort(key=lambda x: (-(int(x.get('alert_count') or 0)), float(x.get('profit_net') or 0.0), x.get('label') or ''))
    summary = {
        'projects': len(out),
        'revenue_net': round(total_revenue, 2),
        'direct_cost_net': round(total_direct_cost, 2),
        'profit_net': round(sum(float(r.get('profit_net') or 0.0) for r in out), 2),
        'unbilled_net': round(sum(float(r.get('unbilled_net') or 0.0) for r in out), 2),
        'negative_margin_count': sum(1 for r in out if float(r.get('profit_net') or 0.0) < 0),
        'watchlist_count': sum(1 for r in out if int(r.get('alert_count') or 0) > 0),
        'overhead_pct': round(overhead_pct, 1),
    }
    return {'rows': out, 'summary': summary}


def _build_custom_report_data(active_company_id: int, *, start_date=None, end_date=None, dataset: str = 'revenue', group_by: str = 'month', metric: str = 'net', q: str = ''):
    from .models import IncomeEntry, CashRevenueEntry, ContractRecord

    start_date = start_date or datetime.utcnow().date().replace(month=1, day=1)
    end_date = end_date or datetime.utcnow().date()
    dataset = (dataset or 'revenue').strip().lower()
    group_by = (group_by or 'month').strip().lower()
    metric = (metric or 'net').strip().lower()
    q = (q or '').strip().lower()

    rows = []
    headers = ['Gruppe', 'Anzahl', 'Netto', 'Brutto', 'Offen', 'Stunden']

    def add_row(store, label, *, count=0, net=0.0, gross=0.0, open_amount=0.0, hours=0.0):
        key = (label or 'Nicht zugeordnet').strip() or 'Nicht zugeordnet'
        if q and q not in key.lower():
            return
        if key not in store:
            store[key] = {'label': key, 'count': 0, 'net': 0.0, 'gross': 0.0, 'open_amount': 0.0, 'hours': 0.0}
        store[key]['count'] += int(count or 0)
        store[key]['net'] += float(net or 0.0)
        store[key]['gross'] += float(gross or 0.0)
        store[key]['open_amount'] += float(open_amount or 0.0)
        store[key]['hours'] += float(hours or 0.0)

    bucket = {}

    if dataset == 'revenue':
        invoice_rows = Invoice.query.filter(Invoice.user_id == current_user.id, Invoice.company_id == active_company_id).order_by(Invoice.invoice_date.asc().nulls_last()).limit(16000).all()
        income_rows = IncomeEntry.query.filter(IncomeEntry.user_id == current_user.id, (IncomeEntry.company_id == active_company_id) | (IncomeEntry.company_id.is_(None))).order_by(IncomeEntry.date.asc().nulls_last()).limit(12000).all()
        cash_rows = CashRevenueEntry.query.filter(CashRevenueEntry.user_id == current_user.id, CashRevenueEntry.company_id == active_company_id).order_by(CashRevenueEntry.date.asc().nulls_last()).limit(12000).all()
        for inv in invoice_rows:
            if (inv.status or '').strip().lower() in {'cancelled', 'canceled'}:
                continue
            d = getattr(inv, 'invoice_date', None) or getattr(inv, 'service_date', None)
            if not _date_in_period(d, start_date, end_date):
                continue
            sign = -1.0 if (getattr(inv, 'doc_type', 'invoice') or 'invoice').strip().lower() == 'credit' else 1.0
            label_map = {
                'month': _group_label_month(d or start_date),
                'customer': getattr(inv, 'customer_name', '') or 'Ohne Kunde',
                'project': getattr(inv, 'project', '') or 'Ohne Projekt',
                'channel': getattr(inv, 'channel', '') or 'Nicht zugeordnet',
                'country': getattr(inv, 'country', '') or 'Nicht zugeordnet',
                'salesperson': getattr(inv, 'salesperson', '') or 'Nicht zugeordnet',
            }
            add_row(bucket, label_map.get(group_by, label_map['month']), count=1, net=sign * float(inv.net_total or 0.0), gross=sign * float(inv.gross_total or 0.0))
        for row in list(income_rows) + list(cash_rows):
            d = getattr(row, 'date', None)
            if not _date_in_period(d, start_date, end_date):
                continue
            label_map = {
                'month': _group_label_month(d or start_date),
                'customer': getattr(row, 'description', '') or 'Cash-In',
                'project': getattr(row, 'project', '') or 'Ohne Projekt',
                'channel': getattr(row, 'channel', '') or 'Nicht zugeordnet',
                'country': getattr(row, 'country', '') or 'Nicht zugeordnet',
                'salesperson': getattr(row, 'salesperson', '') or 'Nicht zugeordnet',
            }
            add_row(bucket, label_map.get(group_by, label_map['month']), count=1, net=float(getattr(row, 'net_amount', 0.0) or 0.0), gross=float(getattr(row, 'gross_amount', 0.0) or 0.0))
    elif dataset == 'costs':
        expense_rows = Expense.query.filter(Expense.user_id == current_user.id, (Expense.company_id == active_company_id) | (Expense.company_id.is_(None))).order_by(Expense.invoice_date.asc().nulls_last()).limit(16000).all()
        for ex in expense_rows:
            if (ex.status or '').strip().lower() in {'cancelled', 'canceled', 'void'}:
                continue
            d = getattr(ex, 'invoice_date', None) or getattr(ex, 'service_date', None) or getattr(ex, 'payment_date', None)
            if not _date_in_period(d, start_date, end_date):
                continue
            label_map = {
                'month': _group_label_month(d or start_date),
                'category': getattr(ex, 'category', '') or 'Nicht zugeordnet',
                'supplier': getattr(ex, 'supplier_name', '') or 'Lieferant offen',
                'project': getattr(ex, 'project', '') or 'Ohne Projekt',
                'cost_center': getattr(ex, 'cost_center', '') or 'Nicht zugeordnet',
                'status': getattr(ex, 'status', '') or 'Offen',
            }
            add_row(bucket, label_map.get(group_by, label_map['month']), count=1, net=float(ex.net_amount or 0.0), gross=float(ex.gross_amount or 0.0))
    elif dataset == 'projects':
        proj = _build_project_profitability_data(active_company_id, start_date=start_date, end_date=end_date, q=q, status='all', overhead_pct=0.0)
        for row in proj.get('rows') or []:
            label_map = {
                'project': row.get('label') or 'Projekt',
                'status': 'Aktiv' if row.get('active') else 'Archiv',
                'alert': 'Watchlist' if int(row.get('alert_count') or 0) else 'On track',
                'month': 'Zeitraum',
            }
            add_row(bucket, label_map.get(group_by, row.get('label') or 'Projekt'), count=1, net=float(row.get('profit_net') or 0.0), gross=float(row.get('revenue_net') or 0.0), open_amount=float(row.get('unbilled_net') or 0.0), hours=float(row.get('hours_total') or 0.0))
    elif dataset == 'open_items':
        open_rows = OpenItem.query.filter(OpenItem.user_id == current_user.id, (OpenItem.company_id == active_company_id) | (OpenItem.company_id.is_(None))).order_by(OpenItem.due_date.asc().nulls_last()).limit(12000).all()
        for item in open_rows:
            d = getattr(item, 'doc_date', None) or getattr(item, 'due_date', None) or getattr(item, 'created_at', None)
            d = d.date() if hasattr(d, 'date') and not isinstance(d, type(start_date)) else d
            if not _date_in_period(d, start_date, end_date):
                continue
            overdue = float(item.amount_open or 0.0) if getattr(item, 'due_date', None) and getattr(item, 'due_date', None) < datetime.utcnow().date() and (item.status or '') == 'open' else 0.0
            label_map = {
                'month': _group_label_month(d or start_date),
                'partner': getattr(item, 'partner_name', '') or 'Partner offen',
                'type': getattr(item, 'item_type', '') or 'open_item',
                'status': getattr(item, 'status', '') or 'open',
            }
            add_row(bucket, label_map.get(group_by, label_map['month']), count=1, net=float(item.amount_total or 0.0), open_amount=float(item.amount_open or 0.0) + overdue)
    else:
        contract_rows = ContractRecord.query.filter(ContractRecord.user_id == current_user.id, (ContractRecord.company_id == active_company_id) | (ContractRecord.company_id.is_(None))).order_by(ContractRecord.created_at.desc()).limit(12000).all()
        for row in contract_rows:
            d = getattr(row, 'starts_on', None) or getattr(row, 'renews_on', None) or getattr(row, 'ends_on', None) or (row.created_at.date() if getattr(row, 'created_at', None) else None)
            if not _date_in_period(d, start_date, end_date):
                continue
            expiring = 1 if getattr(row, 'ends_on', None) and 0 <= (row.ends_on - datetime.utcnow().date()).days <= 30 else 0
            label_map = {
                'month': _group_label_month(d or start_date),
                'status': getattr(row, 'status', '') or 'draft',
                'type': getattr(row, 'contract_type', '') or 'vertrag',
                'entity': getattr(row, 'entity_type', '') or 'company',
            }
            add_row(bucket, label_map.get(group_by, label_map['month']), count=1 + expiring, net=float(row.value_net or 0.0))

    rows = list(bucket.values())
    sort_key = 'net'
    if metric in {'count', 'records'}:
        sort_key = 'count'
    elif metric in {'gross'}:
        sort_key = 'gross'
    elif metric in {'open', 'open_amount'}:
        sort_key = 'open_amount'
    elif metric in {'hours'}:
        sort_key = 'hours'
    rows.sort(key=lambda x: float(x.get(sort_key) or 0.0), reverse=True)

    return {
        'dataset': dataset,
        'group_by': group_by,
        'metric': metric,
        'headers': headers,
        'rows': rows[:250],
        'summary': {
            'groups': len(rows),
            'records': sum(int(r.get('count') or 0) for r in rows),
            'net': round(sum(float(r.get('net') or 0.0) for r in rows), 2),
            'gross': round(sum(float(r.get('gross') or 0.0) for r in rows), 2),
            'open_amount': round(sum(float(r.get('open_amount') or 0.0) for r in rows), 2),
            'hours': round(sum(float(r.get('hours') or 0.0) for r in rows), 2),
        },
    }


def _build_executive_dashboard_data(active_company_id: int, *, start_date=None, end_date=None):
    from .models import BankAccountDetails, InvoicePayment, ExpensePayment, ContractRecord

    start_date = start_date or datetime.utcnow().date().replace(month=1, day=1)
    end_date = end_date or datetime.utcnow().date()
    profit_data = _build_profit_report_data(active_company_id, start_date=start_date, end_date=end_date)
    project_data = _build_project_profitability_data(active_company_id, start_date=start_date, end_date=end_date, status='all', overhead_pct=0.0)

    details = BankAccountDetails.query.join(BankAccount, BankAccount.id == BankAccountDetails.bank_account_id).filter(BankAccount.company_id == active_company_id).all()
    cash_balance = round(sum(float(getattr(d, 'last_known_balance', 0.0) or 0.0) for d in details), 2)
    if not details:
        txs = Transaction.query.filter(Transaction.user_id == current_user.id, (Transaction.company_id == active_company_id) | (Transaction.company_id.is_(None))).all()
        cash_balance = round(sum(float(t.amount or 0.0) for t in txs), 2)

    open_items = OpenItem.query.filter(OpenItem.user_id == current_user.id, (OpenItem.company_id == active_company_id) | (OpenItem.company_id.is_(None))).order_by(OpenItem.due_date.asc().nulls_last()).limit(6000).all()
    receivables_open = payables_open = overdue_receivables = overdue_payables = 0.0
    priorities = []
    today = datetime.utcnow().date()
    for item in open_items:
        amount_open = float(item.amount_open or 0.0)
        if (item.item_type or 'receivable') == 'receivable':
            receivables_open += amount_open
        else:
            payables_open += amount_open
        overdue = bool(item.due_date and item.due_date < today and (item.status or '') == 'open' and amount_open > 0)
        if overdue and (item.item_type or 'receivable') == 'receivable':
            overdue_receivables += amount_open
        if overdue and (item.item_type or 'receivable') == 'payable':
            overdue_payables += amount_open
        if overdue or (item.due_date and 0 <= (item.due_date - today).days <= 7):
            priorities.append({
                'kind': 'Open Item',
                'title': item.partner_name or item.doc_no or 'Offener Posten',
                'meta': f"{(item.doc_no or '').strip()} · offen {amount_open:.2f} {item.currency or 'EUR'}",
                'due_date': item.due_date,
                'severity': 'danger' if overdue else 'warning',
            })

    inv_payments = InvoicePayment.query.join(Invoice, Invoice.id == InvoicePayment.invoice_id).filter(Invoice.company_id == active_company_id).all()
    exp_payments = ExpensePayment.query.join(Expense, Expense.id == ExpensePayment.expense_id).filter((Expense.company_id == active_company_id) | (Expense.company_id.is_(None))).all()
    cash_in_period = sum(float(p.amount or 0.0) for p in inv_payments if _date_in_period(getattr(p, 'date', None), start_date, end_date))
    cash_out_period = sum(float(p.amount or 0.0) for p in exp_payments if _date_in_period(getattr(p, 'date', None), start_date, end_date))
    netflow = round(cash_in_period - cash_out_period, 2)

    company_goals = CompanyKpiGoals.query.filter_by(company_id=active_company_id).first()
    monthly_cost_runrate = round((profit_data['summary']['cost_net'] / max(1, len(profit_data['monthly_rows']) or 1)), 2)
    runway_days = round(_safe_div(cash_balance, monthly_cost_runrate) * 30.0, 0) if monthly_cost_runrate > 0 else 0

    alerts = []
    if overdue_receivables > 0:
        alerts.append({'level': 'danger', 'title': 'Überfällige Forderungen', 'text': f"{overdue_receivables:.2f} EUR sind überfällig."})
    if overdue_payables > 0:
        alerts.append({'level': 'warning', 'title': 'Überfällige Verbindlichkeiten', 'text': f"{overdue_payables:.2f} EUR sind fällig oder überzogen."})
    if company_goals and float(company_goals.target_profit_margin_pct or 0.0) and float(profit_data['summary']['margin_pct'] or 0.0) < float(company_goals.target_profit_margin_pct or 0.0):
        alerts.append({'level': 'warning', 'title': 'Marge unter Ziel', 'text': f"Aktuell {profit_data['summary']['margin_pct']:.1f}% vs. Ziel {float(company_goals.target_profit_margin_pct or 0.0):.1f}%."})
    if company_goals and int(company_goals.runway_min_days or 0) and runway_days and runway_days < int(company_goals.runway_min_days or 0):
        alerts.append({'level': 'danger', 'title': 'Runway unter Mindestziel', 'text': f"Aktuell {int(runway_days)} Tage vs. Ziel {int(company_goals.runway_min_days or 0)} Tage."})
    if netflow < 0:
        alerts.append({'level': 'warning', 'title': 'Negativer Netflow', 'text': f"Im Zeitraum liegt der Netflow bei {netflow:.2f} EUR."})

    contracts = ContractRecord.query.filter(ContractRecord.user_id == current_user.id, (ContractRecord.company_id == active_company_id) | (ContractRecord.company_id.is_(None))).order_by(ContractRecord.ends_on.asc().nulls_last()).limit(2000).all()
    contract_watch = []
    for c in contracts:
        next_date = getattr(c, 'renews_on', None) or getattr(c, 'ends_on', None)
        if next_date and 0 <= (next_date - today).days <= 45:
            contract_watch.append({
                'title': c.title or 'Vertrag',
                'status': c.status or 'draft',
                'next_date': next_date,
                'value_net': float(c.value_net or 0.0),
                'currency': c.currency or 'EUR',
                'auto_renew': bool(c.auto_renew),
            })
            priorities.append({
                'kind': 'Vertrag',
                'title': c.title or 'Vertrag',
                'meta': f"{c.contract_type or 'Vertrag'} · {float(c.value_net or 0.0):.2f} {c.currency or 'EUR'}",
                'due_date': next_date,
                'severity': 'warning',
            })

    watch_projects = sorted(project_data.get('rows') or [], key=lambda r: (-(int(r.get('alert_count') or 0)), float(r.get('profit_net') or 0.0)))[:8]
    for row in watch_projects[:4]:
        if int(row.get('alert_count') or 0) > 0:
            priorities.append({
                'kind': 'Projekt',
                'title': row.get('label') or 'Projekt',
                'meta': f"Marge {float(row.get('margin_pct') or 0.0):.1f}% · Unbilled {float(row.get('unbilled_net') or 0.0):.2f} {row.get('currency') or 'EUR'}",
                'due_date': None,
                'severity': 'warning' if float(row.get('profit_net') or 0.0) >= 0 else 'danger',
            })

    priorities.sort(key=lambda x: (x.get('due_date') or datetime(2099,1,1).date(), {'danger':0,'warning':1,'info':2}.get(x.get('severity') or 'info', 3)))

    return {
        'summary': {
            'revenue_net': profit_data['summary']['revenue_net'],
            'profit_net': profit_data['summary']['profit_net'],
            'margin_pct': profit_data['summary']['margin_pct'],
            'cash_balance': cash_balance,
            'netflow': netflow,
            'receivables_open': round(receivables_open, 2),
            'payables_open': round(payables_open, 2),
            'runway_days': int(runway_days or 0),
        },
        'targets': {
            'monthly_revenue_target': round(float((company_goals.monthly_revenue_target if company_goals else 0.0) or 0.0), 2),
            'profit_margin_target_pct': round(float((company_goals.target_profit_margin_pct if company_goals else 0.0) or 0.0), 1),
            'expense_cap': round(float((company_goals.monthly_expense_cap if company_goals else 0.0) or 0.0), 2),
            'liquidity_buffer': round(float((company_goals.liquidity_buffer if company_goals else 0.0) or 0.0), 2),
            'runway_min_days': int((company_goals.runway_min_days if company_goals else 0) or 0),
        },
        'alerts': alerts[:8],
        'priorities': priorities[:10],
        'contract_watch': sorted(contract_watch, key=lambda x: x.get('next_date') or datetime(2099,1,1).date())[:8],
        'project_watch': watch_projects,
        'top_customers': profit_data.get('top_customers') or [],
        'monthly_rows': profit_data.get('monthly_rows') or [],
    }


@bp.get('/workspace-live/reports/profit')
@login_required
def workspace_live_reports_profit():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    period = _reporting_parse_period_args('ytd')
    data = _build_profit_report_data(active_company_id, start_date=period['start'], end_date=period['end'])
    return render_template('workspace_live_reports_profit.html', user=current_user, csrf_token=csrf_token, active_company=active_company, active_company_id=active_company_id, period=period, data=data)


@bp.get('/workspace-live/reports/projects')
@login_required
def workspace_live_reports_projects():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    period = _reporting_parse_period_args('ytd')
    q = (request.args.get('q') or '').strip()
    status = (request.args.get('status') or 'all').strip().lower()
    overhead_pct = safe_float(request.args.get('overhead_pct') or 0.0)
    data = _build_project_profitability_data(active_company_id, start_date=period['start'], end_date=period['end'], q=q, status=status, overhead_pct=overhead_pct)
    return render_template('workspace_live_reports_projects.html', user=current_user, csrf_token=csrf_token, active_company=active_company, active_company_id=active_company_id, period=period, filters={'q': q, 'status': status, 'overhead_pct': overhead_pct}, data=data)


@bp.get('/workspace-live/reports/custom')
@login_required
def workspace_live_reports_custom():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    period = _reporting_parse_period_args('ytd')
    dataset = (request.args.get('dataset') or 'revenue').strip().lower()
    group_by = (request.args.get('group_by') or 'month').strip().lower()
    metric = (request.args.get('metric') or 'net').strip().lower()
    q = (request.args.get('q') or '').strip()
    data = _build_custom_report_data(active_company_id, start_date=period['start'], end_date=period['end'], dataset=dataset, group_by=group_by, metric=metric, q=q)
    return render_template('workspace_live_reports_custom.html', user=current_user, csrf_token=csrf_token, active_company=active_company, active_company_id=active_company_id, period=period, filters={'dataset': dataset, 'group_by': group_by, 'metric': metric, 'q': q}, data=data)


@bp.get('/workspace-live/dashboard/executive')
@login_required
def workspace_live_dashboard_executive():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    period = _reporting_parse_period_args('month')
    data = _build_executive_dashboard_data(active_company_id, start_date=period['start'], end_date=period['end'])
    return render_template('workspace_live_dashboard_executive.html', user=current_user, csrf_token=csrf_token, active_company=active_company, active_company_id=active_company_id, period=period, data=data)


@bp.get('/workspace/export/reports/profit.csv')
@login_required
def workspace_export_reports_profit_csv():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    period = _reporting_parse_period_args('ytd')
    data = _build_profit_report_data(active_company_id, start_date=period['start'], end_date=period['end'])
    out = io.StringIO()
    writer = csv.writer(out, delimiter=';')
    writer.writerow(['Monat', 'Umsatz Netto', 'Kosten Netto', 'Profit Netto', 'Marge %'])
    for row in data.get('monthly_rows') or []:
        writer.writerow([row.get('month') or '', f"{float(row.get('revenue_net') or 0.0):.2f}", f"{float(row.get('cost_net') or 0.0):.2f}", f"{float(row.get('profit_net') or 0.0):.2f}", f"{float(row.get('margin_pct') or 0.0):.1f}"])
    resp = Response(out.getvalue(), mimetype='text/csv; charset=utf-8')
    resp.headers['Content-Disposition'] = 'attachment; filename=reports_profit.csv'
    return resp


@bp.get('/workspace/export/reports/projects.csv')
@login_required
def workspace_export_reports_projects_csv():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    period = _reporting_parse_period_args('ytd')
    q = (request.args.get('q') or '').strip()
    status = (request.args.get('status') or 'all').strip().lower()
    overhead_pct = safe_float(request.args.get('overhead_pct') or 0.0)
    data = _build_project_profitability_data(active_company_id, start_date=period['start'], end_date=period['end'], q=q, status=status, overhead_pct=overhead_pct)
    out = io.StringIO()
    writer = csv.writer(out, delimiter=';')
    writer.writerow(['Projekt', 'Aktiv', 'Stunden', 'Earned Netto', 'Umsatz Netto', 'Direkte Kosten', 'Overhead', 'Profit Netto', 'Marge %', 'Unbilled Netto', 'Open Tasks', 'Meilensteine überfällig', 'Alerts'])
    for row in data.get('rows') or []:
        writer.writerow([row.get('label') or '', 1 if row.get('active') else 0, f"{float(row.get('hours_total') or 0.0):.2f}", f"{float(row.get('earned_net') or 0.0):.2f}", f"{float(row.get('revenue_net') or 0.0):.2f}", f"{float(row.get('direct_cost_net') or 0.0):.2f}", f"{float(row.get('overhead_alloc_net') or 0.0):.2f}", f"{float(row.get('profit_net') or 0.0):.2f}", f"{float(row.get('margin_pct') or 0.0):.1f}", f"{float(row.get('unbilled_net') or 0.0):.2f}", int(row.get('open_tasks') or 0), int(row.get('milestones_overdue') or 0), ', '.join(row.get('alerts') or [])])
    resp = Response(out.getvalue(), mimetype='text/csv; charset=utf-8')
    resp.headers['Content-Disposition'] = 'attachment; filename=reports_projects.csv'
    return resp


@bp.get('/workspace/export/reports/custom.csv')
@login_required
def workspace_export_reports_custom_csv():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    period = _reporting_parse_period_args('ytd')
    dataset = (request.args.get('dataset') or 'revenue').strip().lower()
    group_by = (request.args.get('group_by') or 'month').strip().lower()
    metric = (request.args.get('metric') or 'net').strip().lower()
    q = (request.args.get('q') or '').strip()
    data = _build_custom_report_data(active_company_id, start_date=period['start'], end_date=period['end'], dataset=dataset, group_by=group_by, metric=metric, q=q)
    out = io.StringIO()
    writer = csv.writer(out, delimiter=';')
    writer.writerow(['Gruppe', 'Anzahl', 'Netto', 'Brutto', 'Offen', 'Stunden'])
    for row in data.get('rows') or []:
        writer.writerow([row.get('label') or '', int(row.get('count') or 0), f"{float(row.get('net') or 0.0):.2f}", f"{float(row.get('gross') or 0.0):.2f}", f"{float(row.get('open_amount') or 0.0):.2f}", f"{float(row.get('hours') or 0.0):.2f}"])
    resp = Response(out.getvalue(), mimetype='text/csv; charset=utf-8')
    resp.headers['Content-Disposition'] = 'attachment; filename=reports_custom.csv'
    return resp


# ===== Point 6: Billing + Account Security =====

@bp.get('/billing')
@login_required
def billing():
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None

    # Stripe status
    try:
        from .billing_stripe import stripe_enabled
        stripe_on = bool(stripe_enabled())
    except Exception:
        stripe_on = False

    return render_template(
        'billing.html',
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
        stripe_enabled=stripe_on,
        success=(request.args.get('success') or '') in ('1','true','yes'),
        canceled=(request.args.get('canceled') or '') in ('1','true','yes'),
    )


@bp.post('/billing/checkout')
@login_required
def billing_checkout():
    validate_csrf()
    plan = (request.form.get('plan') or '').strip().lower()
    cycle = (request.form.get('cycle') or 'monthly').strip().lower()
    if cycle not in ('monthly','yearly'):
        cycle = 'monthly'
    if plan not in ('pro','premium'):
        flash('Ungültiger Plan.', 'danger')
        return _redir('main.billing')

    # If stripe enabled: redirect to checkout, else fallback to direct activation (dev)
    try:
        from .billing_stripe import stripe_enabled, create_checkout_session
        import os
        if stripe_enabled():
            success_url = (os.getenv('STRIPE_SUCCESS_URL') or '').strip() or (request.url_root.rstrip('/') + url_for('main.billing') + '?success=1')
            cancel_url = (os.getenv('STRIPE_CANCEL_URL') or '').strip() or (request.url_root.rstrip('/') + url_for('main.billing') + '?canceled=1')
            url = create_checkout_session(current_user, plan, cycle=cycle, success_url=success_url, cancel_url=cancel_url)
            db.session.commit()
            return redirect(url)
    except Exception as e:
        try:
            flash(f"Stripe nicht verfügbar: {e}", 'warning')
        except Exception:
            pass

    if not can_activate_without_provider(plan):
        flash('Stripe ist nicht verfügbar und der Dev-Fallback ist in dieser Umgebung deaktiviert.', 'danger')
        return _redir('main.billing')

    current_user.plan = plan
    current_user.plan_active = True
    db.session.commit()
    flash(f"Plan aktiviert (Dev): {plan.upper()}", 'success')
    return _redir('main.billing')


@bp.get('/billing/portal')
@login_required
def billing_portal():
    try:
        from .billing_stripe import stripe_enabled, create_portal_session
        if not stripe_enabled():
            flash('Stripe ist nicht konfiguriert.', 'warning')
            return _redir('main.billing')
        url = create_portal_session(current_user, return_url=(request.url_root.rstrip('/') + url_for('main.billing')))
        db.session.commit()
        return redirect(url)
    except Exception as e:
        flash(f"Portal nicht verfügbar: {e}", 'danger')
        return _redir('main.billing')


@bp.get('/account/security')
@login_required
def account_security():
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None

    return render_template(
        'account_security.html',
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )


# ============================
# Workspace Live: Catalog (Punkt 1)
# ============================

@bp.get("/workspace-live/catalog/services")
@login_required
def workspace_live_catalog_services():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_catalog_items.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
        kind="service",
        kind_title="Leistungen",
    )


@bp.get("/workspace-live/catalog/products")
@login_required
def workspace_live_catalog_products():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_catalog_items.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
        kind="product",
        kind_title="Produkte",
    )


@bp.get("/workspace-live/catalog/categories")
@login_required
def workspace_live_catalog_categories():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_catalog_categories.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )


@bp.get("/workspace-live/catalog/price-lists")
@login_required
def workspace_live_catalog_price_lists():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_catalog_price_lists.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )


@bp.get("/workspace-live/catalog/inventory")
@login_required
def workspace_live_catalog_inventory():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_catalog_inventory.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )




@bp.get("/workspace-live/catalog/import-logs")
@login_required
def workspace_live_catalog_import_logs():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_catalog_import_logs.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )



# ============================
# Workspace Live: Projekte & Kostenstellen (Punkt 2)
# ============================

@bp.get("/workspace-live/work/projects")
@login_required
def workspace_live_projects():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_projects_cost_centers.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
        entity="projects",
        entity_title="Projekte",
        entity_icon="bi-kanban",
    )


@bp.get("/workspace-live/work/projects/<int:project_id>")
@login_required
def workspace_live_project_detail(project_id: int):
    """Workspace Live: Project detail (Budget/KPIs/Tasks/Time/Billing)."""
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_project_detail.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
        project_id=int(project_id),
    )




@bp.get("/workspace-live/work/project-reports")
@login_required
def workspace_live_work_project_reports():
    'Workspace Live: Project Report Center (overview across projects).'
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_project_reports.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )



@bp.get("/workspace-live/work/project-portfolio")
@login_required
def workspace_live_work_project_portfolio():
    'Workspace Live: Portfolio Heatmap (risk × value) + drilldowns.'
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_project_portfolio_heatmap.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )

@bp.get("/workspace-live/finance/cost-centers")
@login_required
def workspace_live_cost_centers():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_projects_cost_centers.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
        entity="cost_centers",
        entity_title="Kostenstellen",
        entity_icon="bi-diagram-2",
    )

# ============================
# Workspace Live: Projekte/Arbeit (Punkt 3) – Tasks / Zeiterfassung / Kalender
# ============================

@bp.get("/workspace-live/work/tasks")
@login_required
def workspace_live_work_tasks():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_work_tasks.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )


@bp.get("/workspace-live/work/time-tracking")
@login_required
def workspace_live_work_time_tracking():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_work_time_tracking.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )


@bp.get("/workspace-live/work/calendar")
@login_required
def workspace_live_work_calendar():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_work_calendar.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )


def _parse_dt_local_main(val: Optional[str]):
    s = (val or '').strip()
    if not s:
        return None
    for fmt in ('%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M', '%Y-%m-%dT%H:%M:%S'):
        try:
            return datetime.strptime(s, fmt)
        except Exception:
            pass
    return None


def _minutes_between(start_at, end_at) -> int:
    if not start_at or not end_at:
        return 0
    try:
        return max(0, int(round((end_at - start_at).total_seconds() / 60.0)))
    except Exception:
        return 0


def _get_booking_settings_profile(active_company_id: int):
    from .models import BookingSettingsProfile

    row = BookingSettingsProfile.query.filter_by(company_id=active_company_id).first()
    if row is None:
        row = BookingSettingsProfile(company_id=active_company_id, default_reminder_offsets_json=[1440, 120, 30])
        db.session.add(row)
        db.session.commit()
    return row


def _seed_booking_types(active_company_id: int):
    from .models import BookingType

    if BookingType.query.filter_by(company_id=active_company_id).count() > 0:
        return
    seeds = [
        dict(name='Beratung / Erstgespräch', code='CONSULT', category='service', color_token='primary', duration_min=60, allow_online=True, requires_customer=True, industry_scope='all', default_location_kind='remote', default_location_label='Videocall'),
        dict(name='Serviceeinsatz / Termin vor Ort', code='ONSITE', category='onsite', color_token='warning', duration_min=120, requires_customer=True, requires_resource=True, industry_scope='all', default_location_kind='onsite', default_location_label='Beim Kunden'),
        dict(name='Support / Remote Slot', code='SUPPORT', category='support', color_token='info', duration_min=30, allow_online=True, industry_scope='all', default_location_kind='remote', default_location_label='Remote'),
        dict(name='Abholung / Lieferung', code='LOGISTICS', category='delivery', color_token='success', duration_min=45, requires_resource=True, industry_scope='all', default_location_kind='onsite', default_location_label='Logistik'),
        dict(name='Ressourcenblocker / Wartung', code='BLOCKER', category='resource_only', color_token='secondary', duration_min=120, requires_resource=True, industry_scope='all', default_location_kind='custom', default_location_label='Interner Blocker'),
    ]
    for idx, seed in enumerate(seeds, start=1):
        db.session.add(BookingType(company_id=active_company_id, sort_order=idx * 10, reminder_offsets_json=[1440, 60], **seed))
    db.session.commit()


def _appointment_resource_map(active_company_id: int, appointment_ids):
    from .models import WorkAppointmentResource, WorkResource

    ids = [int(x) for x in (appointment_ids or []) if x]
    if not ids:
        return {}
    rows = db.session.query(WorkAppointmentResource, WorkResource).join(WorkResource, WorkResource.id == WorkAppointmentResource.resource_id).filter(WorkAppointmentResource.appointment_id.in_(ids), WorkResource.company_id == active_company_id).all()
    out = {}
    for link, resource in rows:
        out.setdefault(int(link.appointment_id), []).append({'id': int(resource.id), 'name': resource.name, 'type': resource.resource_type, 'status': resource.status, 'capacity': int(resource.capacity or 1)})
    return out


def _appointment_conflict_state(active_company_id: int, appointment, resource_ids):
    from .models import WorkAppointment, WorkAppointmentResource, WorkResource

    ids = [int(x) for x in (resource_ids or []) if x]
    if not ids or not appointment.start_at or not appointment.end_at:
        return 'clear', []

    resources = WorkResource.query.filter(WorkResource.company_id == active_company_id, WorkResource.id.in_(ids)).all()
    notes = []
    state = 'clear'
    for r in resources:
        if (r.status or 'active') != 'active' or not bool(r.active):
            state = 'blocked'
            notes.append(f"{r.name}: nicht verfügbar ({r.status or 'inaktiv'})")

    q = db.session.query(WorkAppointmentResource.resource_id, func.count(WorkAppointment.id)).join(WorkAppointment, WorkAppointment.id == WorkAppointmentResource.appointment_id).filter(
        WorkAppointment.company_id == active_company_id,
        WorkAppointment.status.in_(['scheduled', 'confirmed', 'in_progress']),
        WorkAppointment.start_at.isnot(None),
        WorkAppointment.end_at.isnot(None),
        WorkAppointment.start_at < appointment.end_at,
        WorkAppointment.end_at > appointment.start_at,
        WorkAppointmentResource.resource_id.in_(ids),
    )
    if getattr(appointment, 'id', None):
        q = q.filter(WorkAppointment.id != appointment.id)
    overlaps = {int(rid): int(cnt or 0) for rid, cnt in q.group_by(WorkAppointmentResource.resource_id).all()}
    for r in resources:
        overlap = int(overlaps.get(int(r.id), 0))
        cap = max(1, int(r.capacity or 1))
        if overlap + 1 > cap:
            state = 'blocked'
            notes.append(f"{r.name}: Kapazität überschritten ({overlap + 1}/{cap})")
        elif overlap > 0 and state != 'blocked':
            state = 'warning'
            notes.append(f"{r.name}: Überschneidung mit {overlap} anderer Buchung(en)")
    return state, notes


def _appointment_meta(appointment):
    meta = appointment.meta_json if isinstance(getattr(appointment, 'meta_json', None), dict) else {}
    return dict(meta)


def _save_appointment_meta(appointment, meta: dict):
    appointment.meta_json = dict(meta or {})


@bp.get('/workspace-live/work/appointments')
@login_required
def workspace_live_work_appointments():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    from .models import WorkAppointment, BookingType, WorkResource, Project, BookingSettingsProfile, SalesOrder

    _seed_booking_types(active_company_id)
    settings_row = _get_booking_settings_profile(active_company_id)

    q_text = (request.args.get('q') or '').strip().lower()
    status = (request.args.get('status') or 'all').strip().lower()
    type_id = int(request.args.get('type_id') or 0) if str(request.args.get('type_id') or '').isdigit() else 0
    resource_id = int(request.args.get('resource_id') or 0) if str(request.args.get('resource_id') or '').isdigit() else 0
    customer_id = int(request.args.get('customer_id') or 0) if str(request.args.get('customer_id') or '').isdigit() else 0
    project_id = int(request.args.get('project_id') or 0) if str(request.args.get('project_id') or '').isdigit() else 0
    start = _parse_date(request.args.get('start') or '') or date.today()
    end = _parse_date(request.args.get('end') or '') or (date.today() + timedelta(days=21))
    edit_id = int(request.args.get('edit') or 0) if str(request.args.get('edit') or '').isdigit() else 0

    rows_q = WorkAppointment.query.filter_by(user_id=current_user.id, company_id=active_company_id).filter(WorkAppointment.start_at.isnot(None), WorkAppointment.start_at >= datetime.combine(start, datetime.min.time()), WorkAppointment.start_at <= datetime.combine(end, datetime.max.time()))
    if status != 'all':
        rows_q = rows_q.filter(WorkAppointment.status == status)
    if type_id:
        rows_q = rows_q.filter(WorkAppointment.booking_type_id == type_id)
    if customer_id:
        rows_q = rows_q.filter(WorkAppointment.customer_id == customer_id)
    if project_id:
        rows_q = rows_q.filter(WorkAppointment.project_id == project_id)
    if resource_id:
        from .models import WorkAppointmentResource
        rows_q = rows_q.join(WorkAppointmentResource, WorkAppointmentResource.appointment_id == WorkAppointment.id).filter(WorkAppointmentResource.resource_id == resource_id)
    rows = rows_q.order_by(WorkAppointment.start_at.asc(), WorkAppointment.created_at.desc()).limit(400).all()
    if q_text:
        rows = [r for r in rows if q_text in f"{r.title} {r.attendee_name} {r.location_label} {r.tags}".lower()]

    resource_map = _appointment_resource_map(active_company_id, [r.id for r in rows])
    booking_types = BookingType.query.filter_by(company_id=active_company_id).order_by(BookingType.sort_order.asc(), BookingType.name.asc()).all()
    type_by = {int(t.id): t for t in booking_types}
    resources = WorkResource.query.filter_by(company_id=active_company_id).order_by(WorkResource.active.desc(), WorkResource.name.asc()).all()
    customers = Customer.query.filter(*_workspace_scope_filter(Customer, active_company_id)).order_by(Customer.name.asc()).limit(400).all()
    projects = Project.query.filter(Project.company_id == active_company_id).order_by(Project.name.asc()).limit(400).all()
    tasks = WorkspaceTask.query.filter(*_workspace_scope_filter(WorkspaceTask, active_company_id)).order_by(WorkspaceTask.updated_at.desc()).limit(300).all()
    orders = SalesOrder.query.filter_by(company_id=active_company_id).order_by(SalesOrder.created_at.desc()).limit(250).all()

    edit_row = WorkAppointment.query.filter_by(user_id=current_user.id, company_id=active_company_id, id=edit_id).first() if edit_id else None
    edit_resource_ids = [str(x['id']) for x in resource_map.get(int(edit_id), [])] if edit_id else []

    today = date.today()
    week_end = today + timedelta(days=7)
    stats = {
        'today': sum(1 for r in rows if r.start_at and r.start_at.date() == today and r.status not in {'cancelled'}),
        'week': sum(1 for r in rows if r.start_at and today <= r.start_at.date() <= week_end and r.status not in {'cancelled'}),
        'conflicts': sum(1 for r in rows if (r.conflict_state or 'clear') != 'clear'),
        'completed': sum(1 for r in rows if r.status == 'completed'),
        'resources': sum(len(resource_map.get(int(r.id), [])) for r in rows),
    }

    return render_template('workspace_live_work_appointments.html', user=current_user, csrf_token=ensure_csrf_token(), active_company=active_company, active_company_id=active_company_id, rows=rows, stats=stats, filters={'q': q_text, 'status': status, 'type_id': type_id, 'resource_id': resource_id, 'customer_id': customer_id, 'project_id': project_id, 'start': start.isoformat(), 'end': end.isoformat()}, booking_types=booking_types, type_by=type_by, resources=resources, resource_map=resource_map, customers=customers, projects=projects, tasks=tasks, orders=orders, settings_row=settings_row, edit_row=edit_row, edit_resource_ids=edit_resource_ids)


@bp.post('/workspace-live/work/appointments/save')
@login_required
def workspace_live_work_appointments_save():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import WorkAppointment, WorkAppointmentResource, WorkResource, BookingType, TimeEntry, SalesOrder

    _seed_booking_types(active_company_id)
    settings_row = _get_booking_settings_profile(active_company_id)

    row_id = int(request.form.get('appointment_id') or 0)
    row = WorkAppointment.query.filter_by(user_id=current_user.id, company_id=active_company_id, id=row_id).first() if row_id else None
    created = row is None
    if row is None:
        row = WorkAppointment(user_id=current_user.id, company_id=active_company_id)
        db.session.add(row)

    bt_id = int(request.form.get('booking_type_id') or 0) or None
    booking_type = BookingType.query.filter_by(company_id=active_company_id, id=bt_id).first() if bt_id else None
    start_at = _parse_dt_local_main(request.form.get('start_at'))
    end_at = _parse_dt_local_main(request.form.get('end_at'))
    if start_at and not end_at:
        dur = int(request.form.get('duration_min') or 0) or int(getattr(booking_type, 'duration_min', 0) or settings_row.default_duration_min or 60)
        end_at = start_at + timedelta(minutes=max(15, dur))
    if start_at and end_at and end_at <= start_at:
        end_at = start_at + timedelta(minutes=max(15, int(request.form.get('duration_min') or 0) or settings_row.default_duration_min or 60))

    row.booking_type_id = bt_id
    row.title = (request.form.get('title') or '').strip()[:200]
    row.status = (request.form.get('status') or 'scheduled').strip()[:20]
    row.priority = (request.form.get('priority') or 'normal').strip()[:20]
    row.start_at = start_at
    row.end_at = end_at
    row.duration_min = _minutes_between(start_at, end_at)
    row.reminder_min = int(request.form.get('reminder_min') or 0) or int((getattr(booking_type, 'reminder_offsets_json', None) or settings_row.default_reminder_offsets_json or [60])[-1] or 60)
    row.prep_buffer_min = int(request.form.get('prep_buffer_min') or 0) or int(getattr(booking_type, 'buffer_before_min', 0) or settings_row.default_buffer_before_min or 0)
    row.followup_buffer_min = int(request.form.get('followup_buffer_min') or 0) or int(getattr(booking_type, 'buffer_after_min', 0) or settings_row.default_buffer_after_min or 0)

    row.customer_id = int(request.form.get('customer_id') or 0) or None
    row.project_id = int(request.form.get('project_id') or 0) or None
    row.task_id = int(request.form.get('task_id') or 0) or None
    so_id = int(request.form.get('sales_order_id') or 0) or None
    if so_id and not SalesOrder.query.filter_by(company_id=active_company_id, id=so_id).first():
        so_id = None
    row.sales_order_id = so_id

    row.location_kind = (request.form.get('location_kind') or getattr(booking_type, 'default_location_kind', None) or settings_row.default_location_kind or 'onsite').strip()[:20]
    row.location_label = (request.form.get('location_label') or getattr(booking_type, 'default_location_label', None) or settings_row.default_location_label or '').strip()[:160]
    row.meeting_url = (request.form.get('meeting_url') or '').strip()[:255]
    row.attendee_name = (request.form.get('attendee_name') or '').strip()[:160]
    row.attendee_email = (request.form.get('attendee_email') or '').strip()[:160]
    row.attendee_phone = (request.form.get('attendee_phone') or '').strip()[:80]
    row.notes = (request.form.get('notes') or '').strip()
    row.result_note = (request.form.get('result_note') or '').strip()
    row.tags = (request.form.get('tags') or '').strip()[:255]

    if not row.title:
        title_parts = [getattr(booking_type, 'name', '') or 'Termin']
        if row.attendee_name:
            title_parts.append(row.attendee_name)
        row.title = ' · '.join([x for x in title_parts if x])[:200]

    if booking_type:
        if booking_type.requires_customer and not row.customer_id:
            flash('Dieser Termin-Typ erfordert einen Kundenbezug.', 'warning')
            return _redir('main.workspace_live_work_appointments', edit=row.id or 0)
        if booking_type.requires_project and not row.project_id:
            flash('Dieser Termin-Typ erfordert ein Projekt.', 'warning')
            return _redir('main.workspace_live_work_appointments', edit=row.id or 0)

    resource_ids = [int(x) for x in request.form.getlist('resource_ids') if str(x).isdigit()]
    if not resource_ids:
        csv_ids = (request.form.get('resource_ids_csv') or '').strip()
        if csv_ids:
            resource_ids = [int(x) for x in csv_ids.split(',') if x.strip().isdigit()]
    valid_resources = WorkResource.query.filter(WorkResource.company_id == active_company_id, WorkResource.id.in_(resource_ids)).all() if resource_ids else []
    if booking_type and booking_type.requires_resource and not valid_resources:
        flash('Dieser Termin-Typ erfordert mindestens eine Ressource.', 'warning')
        return _redir('main.workspace_live_work_appointments', edit=row.id or 0)

    db.session.flush()
    WorkAppointmentResource.query.filter_by(appointment_id=row.id).delete()
    for res in valid_resources:
        db.session.add(WorkAppointmentResource(appointment_id=row.id, resource_id=res.id, allocation_units=1.0, status='reserved'))

    state, conflict_notes = _appointment_conflict_state(active_company_id, row, [r.id for r in valid_resources])
    row.conflict_state = state
    meta = _appointment_meta(row)
    meta['resource_names'] = [r.name for r in valid_resources]
    meta['conflict_notes'] = conflict_notes

    if row.status == 'completed' and not row.completed_at:
        row.completed_at = datetime.utcnow()
    if row.status == 'cancelled' and not row.cancelled_at:
        row.cancelled_at = datetime.utcnow()

    create_task_flag = bool(request.form.get('sync_task')) or (created and bool(settings_row.auto_create_task))
    if create_task_flag and not row.task_id and row.start_at:
        task = WorkspaceTask(user_id=current_user.id, company_id=active_company_id, title=(row.title or 'Termin')[:200], task_type='followup', source_module='appointments', entity_label=(row.location_label or row.attendee_name or '')[:180], status='planned' if row.status not in {'completed', 'cancelled'} else 'done', priority=row.priority or 'normal', due_date=row.start_at.date(), notes=(row.notes or '')[:500], customer_id=row.customer_id)
        db.session.add(task)
        db.session.flush()
        row.task_id = int(task.id)
        meta['task_id'] = int(task.id)

    create_time_flag = bool(request.form.get('sync_time_entry')) or (row.status == 'completed' and bool(settings_row.auto_create_time_entry))
    if create_time_flag and row.status == 'completed' and row.start_at and row.end_at:
        time_entry_id = int(meta.get('time_entry_id') or 0)
        if time_entry_id <= 0:
            te = TimeEntry(user_id=current_user.id, company_id=active_company_id, entry_date=row.start_at.date(), start_at=row.start_at, end_at=row.end_at, duration_min=row.duration_min or _minutes_between(row.start_at, row.end_at), description=(row.title or 'Termin')[:255], project_id=row.project_id, task_id=row.task_id, customer_id=row.customer_id, billable=True, hourly_rate=0.0, amount_net=0.0, vat_rate=19.0, currency='EUR', status='draft')
            db.session.add(te)
            db.session.flush()
            meta['time_entry_id'] = int(te.id)

    _save_appointment_meta(row, meta)
    db.session.commit()
    audit_event(db.session, current_user, 'work_appointment', row.id, 'create' if created else 'update', None, {'status': row.status, 'type_id': int(row.booking_type_id or 0), 'resource_count': len(valid_resources), 'conflict_state': row.conflict_state})
    db.session.commit()
    flash('Termin / Buchung gespeichert.', 'success')
    return _redir('main.workspace_live_work_appointments', edit=row.id)


@bp.get('/workspace/export/work/appointments.csv')
@login_required
def workspace_export_work_appointments_csv():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import WorkAppointment, BookingType

    rows = WorkAppointment.query.filter_by(user_id=current_user.id, company_id=active_company_id).order_by(WorkAppointment.start_at.desc().nullslast(), WorkAppointment.created_at.desc()).limit(2000).all()
    type_by = {int(t.id): t for t in BookingType.query.filter_by(company_id=active_company_id).all()}
    res_map = _appointment_resource_map(active_company_id, [r.id for r in rows])

    buf = io.StringIO()
    w = csv.writer(buf, delimiter=';')
    w.writerow(['id','titel','typ','status','start','ende','dauer_min','kunde_id','projekt_id','task_id','auftrag_id','ort','meeting_url','ressourcen','konflikt'])
    for r in rows:
        w.writerow([r.id, r.title, getattr(type_by.get(int(r.booking_type_id or 0)), 'name', ''), r.status, r.start_at.isoformat() if r.start_at else '', r.end_at.isoformat() if r.end_at else '', r.duration_min or 0, r.customer_id or '', r.project_id or '', r.task_id or '', r.sales_order_id or '', r.location_label or '', r.meeting_url or '', ', '.join(x['name'] for x in res_map.get(int(r.id), [])), r.conflict_state or ''])
    return Response(buf.getvalue(), mimetype='text/csv; charset=utf-8', headers={'Content-Disposition': 'attachment; filename=work_appointments.csv'})


@bp.get('/workspace-live/work/resources')
@login_required
def workspace_live_work_resources():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    from .models import WorkResource, WorkAppointment, WorkAppointmentResource

    q_text = (request.args.get('q') or '').strip().lower()
    status = (request.args.get('status') or 'all').strip().lower()
    rtype = (request.args.get('resource_type') or 'all').strip().lower()
    edit_id = int(request.args.get('edit') or 0) if str(request.args.get('edit') or '').isdigit() else 0

    rows = WorkResource.query.filter_by(company_id=active_company_id).order_by(WorkResource.active.desc(), WorkResource.status.asc(), WorkResource.name.asc()).limit(400).all()
    if status != 'all':
        rows = [r for r in rows if (r.status or '').lower() == status]
    if rtype != 'all':
        rows = [r for r in rows if (r.resource_type or '').lower() == rtype]
    if q_text:
        rows = [r for r in rows if q_text in f"{r.name} {r.code} {r.tags} {r.owner_name} {r.location}".lower()]

    next_30_start = datetime.combine(date.today(), datetime.min.time())
    next_30_end = datetime.combine(date.today() + timedelta(days=30), datetime.max.time())
    app_rows = db.session.query(WorkAppointmentResource, WorkAppointment).join(WorkAppointment, WorkAppointment.id == WorkAppointmentResource.appointment_id).filter(
        WorkAppointment.company_id == active_company_id,
        WorkAppointment.start_at.isnot(None),
        WorkAppointment.start_at >= next_30_start,
        WorkAppointment.start_at <= next_30_end,
        WorkAppointment.status.in_(['scheduled','confirmed','in_progress','completed']),
    ).all()
    metrics = {}
    upcoming_by_resource = {}
    for link, appt in app_rows:
        rid = int(link.resource_id)
        m = metrics.setdefault(rid, {'bookings': 0, 'hours': 0.0, 'conflicts': 0})
        m['bookings'] += 1
        m['hours'] += float((appt.duration_min or 0) / 60.0)
        if (appt.conflict_state or 'clear') != 'clear':
            m['conflicts'] += 1
        upcoming_by_resource.setdefault(rid, []).append(appt)

    resource_types = sorted({(r.resource_type or 'generic') for r in WorkResource.query.filter_by(company_id=active_company_id).all()})
    stats = {
        'total': len(rows),
        'active': sum(1 for r in rows if bool(r.active) and (r.status or 'active') == 'active'),
        'maintenance': sum(1 for r in rows if (r.status or '') == 'maintenance'),
        'booked_30': sum(int((metrics.get(int(r.id), {}) or {}).get('bookings', 0)) for r in rows),
        'conflicts': sum(int((metrics.get(int(r.id), {}) or {}).get('conflicts', 0)) for r in rows),
    }
    edit_row = WorkResource.query.filter_by(company_id=active_company_id, id=edit_id).first() if edit_id else None
    return render_template('workspace_live_work_resources.html', user=current_user, csrf_token=ensure_csrf_token(), active_company=active_company, active_company_id=active_company_id, rows=rows, stats=stats, filters={'q': q_text, 'status': status, 'resource_type': rtype}, metrics=metrics, upcoming_by_resource=upcoming_by_resource, resource_types=resource_types, edit_row=edit_row)


@bp.post('/workspace-live/work/resources/save')
@login_required
def workspace_live_work_resources_save():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import WorkResource

    row_id = int(request.form.get('resource_id') or 0)
    row = WorkResource.query.filter_by(company_id=active_company_id, id=row_id).first() if row_id else None
    created = row is None
    if row is None:
        row = WorkResource(company_id=active_company_id)
        db.session.add(row)

    row.name = (request.form.get('name') or '').strip()[:160]
    row.code = (request.form.get('code') or '').strip()[:40]
    row.resource_type = (request.form.get('resource_type') or 'generic').strip()[:30]
    row.industry_scope = (request.form.get('industry_scope') or 'all').strip()[:60]
    row.location = (request.form.get('location') or '').strip()[:160]
    row.capacity = max(1, int(request.form.get('capacity') or 1))
    row.unit_label = (request.form.get('unit_label') or 'Slot').strip()[:30]
    row.status = (request.form.get('status') or 'active').strip()[:20]
    row.active = bool(request.form.get('active'))
    row.billable = bool(request.form.get('billable'))
    row.hourly_cost = safe_float(request.form.get('hourly_cost'), 0.0)
    row.currency = (request.form.get('currency') or 'EUR').strip().upper()[:10]
    row.owner_name = (request.form.get('owner_name') or '').strip()[:120]
    row.skills_tags = (request.form.get('skills_tags') or '').strip()[:255]
    row.tags = (request.form.get('tags') or '').strip()[:255]
    row.color_token = (request.form.get('color_token') or 'secondary').strip()[:30]
    row.notes = (request.form.get('notes') or '').strip()
    row.meta_json = {'maintenance_window': (request.form.get('maintenance_window') or '').strip()[:120]}
    if not row.name:
        flash('Ressourcenname fehlt.', 'warning')
        return _redir('main.workspace_live_work_resources', edit=row.id or 0)
    db.session.commit()
    audit_event(db.session, current_user, 'work_resource', row.id, 'create' if created else 'update', None, {'type': row.resource_type, 'status': row.status, 'capacity': row.capacity})
    db.session.commit()
    flash('Ressource gespeichert.', 'success')
    return _redir('main.workspace_live_work_resources', edit=row.id)


@bp.get('/workspace/export/work/resources.csv')
@login_required
def workspace_export_work_resources_csv():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import WorkResource
    rows = WorkResource.query.filter_by(company_id=active_company_id).order_by(WorkResource.name.asc()).all()
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=';')
    w.writerow(['id','name','code','typ','status','aktiv','kapazitaet','standort','owner','kosten_stunde','waehrung','tags'])
    for r in rows:
        w.writerow([r.id, r.name, r.code, r.resource_type, r.status, int(bool(r.active)), r.capacity or 1, r.location or '', r.owner_name or '', f"{float(r.hourly_cost or 0.0):.2f}", r.currency or 'EUR', r.tags or ''])
    return Response(buf.getvalue(), mimetype='text/csv; charset=utf-8', headers={'Content-Disposition': 'attachment; filename=work_resources.csv'})


@bp.get('/workspace-live/work/booking-settings')
@login_required
def workspace_live_work_booking_settings():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    from .models import BookingType, WorkAppointment

    _seed_booking_types(active_company_id)
    settings_row = _get_booking_settings_profile(active_company_id)

    rows = BookingType.query.filter_by(company_id=active_company_id).order_by(BookingType.sort_order.asc(), BookingType.name.asc()).all()
    edit_type_id = int(request.args.get('edit_type') or 0) if str(request.args.get('edit_type') or '').isdigit() else 0
    edit_row = BookingType.query.filter_by(company_id=active_company_id, id=edit_type_id).first() if edit_type_id else None
    upcoming = db.session.query(WorkAppointment.booking_type_id, func.count(WorkAppointment.id)).filter(WorkAppointment.company_id == active_company_id, WorkAppointment.start_at.isnot(None), WorkAppointment.start_at >= datetime.combine(date.today(), datetime.min.time()), WorkAppointment.start_at <= datetime.combine(date.today() + timedelta(days=30), datetime.max.time())).group_by(WorkAppointment.booking_type_id).all()
    upcoming_map = {int(k or 0): int(v or 0) for k, v in upcoming}
    stats = {
        'types_total': len(rows),
        'types_active': sum(1 for r in rows if bool(r.active)),
        'online': sum(1 for r in rows if bool(r.allow_online)),
        'resource_required': sum(1 for r in rows if bool(r.requires_resource)),
    }
    return render_template('workspace_live_work_booking_settings.html', user=current_user, csrf_token=ensure_csrf_token(), active_company=active_company, active_company_id=active_company_id, settings_row=settings_row, rows=rows, upcoming_map=upcoming_map, edit_row=edit_row, stats=stats)


@bp.post('/workspace-live/work/booking-settings/profile-save')
@login_required
def workspace_live_work_booking_settings_profile_save():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)

    row = _get_booking_settings_profile(active_company_id)
    row.timezone = (request.form.get('timezone') or 'Europe/Berlin').strip()[:60]
    row.slot_interval_min = max(5, int(request.form.get('slot_interval_min') or 30))
    row.default_duration_min = max(15, int(request.form.get('default_duration_min') or 60))
    row.default_buffer_before_min = max(0, int(request.form.get('default_buffer_before_min') or 0))
    row.default_buffer_after_min = max(0, int(request.form.get('default_buffer_after_min') or 0))
    row.lead_time_min = max(0, int(request.form.get('lead_time_min') or 0))
    row.booking_window_days = max(1, int(request.form.get('booking_window_days') or 90))
    row.cancellation_notice_hours = max(0, int(request.form.get('cancellation_notice_hours') or 24))
    row.workday_start = (request.form.get('workday_start') or '09:00').strip()[:5]
    row.workday_end = (request.form.get('workday_end') or '17:00').strip()[:5]
    row.weekend_enabled = bool(request.form.get('weekend_enabled'))
    row.default_location_kind = (request.form.get('default_location_kind') or 'onsite').strip()[:20]
    row.default_location_label = (request.form.get('default_location_label') or '').strip()[:160]
    offsets = []
    for raw in (request.form.get('default_reminder_offsets') or '').replace(';', ',').split(','):
        raw = raw.strip()
        if raw.isdigit():
            offsets.append(int(raw))
    row.default_reminder_offsets_json = offsets or [1440, 120, 30]
    row.auto_create_task = bool(request.form.get('auto_create_task'))
    row.auto_create_time_entry = bool(request.form.get('auto_create_time_entry'))
    row.policy_notes = (request.form.get('policy_notes') or '').strip()
    db.session.commit()
    audit_event(db.session, current_user, 'booking_settings_profile', row.id, 'update', None, {'slot_interval_min': row.slot_interval_min, 'window_days': row.booking_window_days})
    db.session.commit()
    flash('Buchungs-Einstellungen gespeichert.', 'success')
    return _redir('main.workspace_live_work_booking_settings')


@bp.post('/workspace-live/work/booking-settings/type-save')
@login_required
def workspace_live_work_booking_settings_type_save():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import BookingType

    row_id = int(request.form.get('booking_type_id') or 0)
    row = BookingType.query.filter_by(company_id=active_company_id, id=row_id).first() if row_id else None
    created = row is None
    if row is None:
        row = BookingType(company_id=active_company_id)
        db.session.add(row)

    row.name = (request.form.get('name') or '').strip()[:120]
    row.code = (request.form.get('code') or '').strip()[:40]
    row.category = (request.form.get('category') or 'general').strip()[:40]
    row.industry_scope = (request.form.get('industry_scope') or 'all').strip()[:60]
    row.color_token = (request.form.get('color_token') or 'info').strip()[:30]
    row.duration_min = max(15, int(request.form.get('duration_min') or 60))
    row.buffer_before_min = max(0, int(request.form.get('buffer_before_min') or 0))
    row.buffer_after_min = max(0, int(request.form.get('buffer_after_min') or 0))
    row.lead_time_min = max(0, int(request.form.get('lead_time_min') or 0))
    row.cancellation_notice_hours = max(0, int(request.form.get('cancellation_notice_hours') or 24))
    row.requires_customer = bool(request.form.get('requires_customer'))
    row.requires_project = bool(request.form.get('requires_project'))
    row.requires_resource = bool(request.form.get('requires_resource'))
    row.allow_online = bool(request.form.get('allow_online'))
    row.active = bool(request.form.get('active'))
    row.sort_order = int(request.form.get('sort_order') or 100)
    row.default_location_kind = (request.form.get('default_location_kind') or 'onsite').strip()[:20]
    row.default_location_label = (request.form.get('default_location_label') or '').strip()[:160]
    offsets = []
    for raw in (request.form.get('reminder_offsets') or '').replace(';', ',').split(','):
        raw = raw.strip()
        if raw.isdigit():
            offsets.append(int(raw))
    row.reminder_offsets_json = offsets or [1440, 60]
    row.notes = (request.form.get('notes') or '').strip()
    if not row.name:
        flash('Name des Termin-Typs fehlt.', 'warning')
        return _redir('main.workspace_live_work_booking_settings', edit_type=row.id or 0)
    db.session.commit()
    audit_event(db.session, current_user, 'booking_type', row.id, 'create' if created else 'update', None, {'category': row.category, 'active': bool(row.active), 'requires_resource': bool(row.requires_resource)})
    db.session.commit()
    flash('Termin-Typ gespeichert.', 'success')
    return _redir('main.workspace_live_work_booking_settings', edit_type=row.id)




# ============================
# Workspace Live: Automationen (Punkt 4)
# ============================

@bp.get("/workspace-live/automation/rules")
@login_required
def workspace_live_automation_rules():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_automation_rules.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )


@bp.get("/workspace-live/automation/reminders")
@login_required
def workspace_live_automation_reminders():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_automation_reminders.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )


@bp.get("/workspace-live/automation/notifications")
@login_required
def workspace_live_automation_notifications():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_automation_notifications.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )


@bp.get("/workspace-live/automation/recurring-jobs")
@login_required
def workspace_live_automation_recurring_jobs():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_automation_recurring_jobs.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )


@bp.get("/workspace-live/automation/workflow-logs")
@login_required
def workspace_live_automation_workflow_logs():
    if not current_user.is_onboarded:
        return _redir("main.onboarding")
    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None
    return render_template(
        "workspace_live_automation_logs.html",
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
    )

@bp.get('/ops')
@login_required
def ops_center():
    """Ops Center: Production checklist + Jobs/Worker status + Logs."""
    if not current_user.is_onboarded:
        return _redir('main.onboarding')

    csrf_token = ensure_csrf_token()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import Company
    active_company = Company.query.filter_by(id=active_company_id).first() if active_company_id else None

    from .utils import is_ops_admin
    ops_admin = bool(is_ops_admin(current_user))

    return render_template(
        'ops_center.html',
        user=current_user,
        csrf_token=csrf_token,
        active_company=active_company,
        active_company_id=active_company_id,
        ops_admin=ops_admin,
    )


# ===== Documents Step 2 (Templates / Upload Inbox / Contracts / Email Templates) =====

def _doc_clean_tags(value: str) -> str:
    parts = []
    seen = set()
    for raw in (value or '').replace(';', ',').split(','):
        item = raw.strip()
        key = item.lower()
        if not item or key in seen:
            continue
        seen.add(key)
        parts.append(item[:40])
    return ', '.join(parts[:20])


def _store_upload_bytes_main(raw: bytes, original_name: str):
    filename = secure_filename(original_name or 'file') or 'file'
    ext = ''
    if '.' in filename:
        ext = '.' + filename.rsplit('.', 1)[1].lower()
    sha = hashlib.sha256(raw).hexdigest()
    stored = f"{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}_{sha[:18]}{ext}"
    path = os.path.join(current_app.config['UPLOAD_FOLDER'], stored)
    with open(path, 'wb') as fh:
        fh.write(raw)
    return stored, len(raw), sha


def _documents_scope_expr(model, active_company_id: int):
    return [
        model.user_id == current_user.id,
        (model.company_id == active_company_id) | (model.company_id.is_(None)),
    ]


def _document_current_version_map(doc_ids):
    from .models import DocumentVersion
    ids = [int(x) for x in (doc_ids or []) if x]
    if not ids:
        return {}
    rows = DocumentVersion.query.filter(DocumentVersion.document_id.in_(ids), DocumentVersion.is_current == True).all()
    return {int(v.document_id): v for v in rows}


def _documents_entity_options(active_company_id: int):
    from .models import Project, Supplier
    customers = Customer.query.filter(*_workspace_scope_filter(Customer, active_company_id)).order_by(Customer.name.asc()).limit(400).all()
    projects = Project.query.filter(Project.company_id == active_company_id).order_by(Project.name.asc()).limit(400).all()
    suppliers = Supplier.query.filter(*_workspace_scope_filter(Supplier, active_company_id)).order_by(Supplier.name.asc()).limit(400).all()
    return customers, projects, suppliers


_DOC_TEMPLATE_SEEDS = [
    {
        'name': 'Standard-Angebot Anschreiben', 'template_kind': 'quote', 'language': 'de', 'industry_scope': 'all',
        'subject': 'Angebot {{ document_no }} für {{ customer_name }}',
        'filename_pattern': '{{ document_no }}_angebot_{{ customer_name }}.pdf',
        'tags': 'angebot, standard', 'is_default': True,
        'body': 'Guten Tag {{ customer_name }},\n\nanbei erhalten Sie unser Angebot {{ document_no }}. Der vorgeschlagene Leistungsumfang kann branchenneutral für Produkte, Services oder Projekte genutzt werden.\n\nLeistungsumfang: {{ scope_summary }}\nGesamtbetrag: {{ total_gross }} {{ currency }}\nGültig bis: {{ valid_until }}\n\nBei Fragen melden Sie sich gerne direkt bei {{ sender_name }}.\n\nFreundliche Grüße\n{{ company_name }}',
    },
    {
        'name': 'Standard-Rechnung Deckblatt', 'template_kind': 'invoice', 'language': 'de', 'industry_scope': 'all',
        'subject': 'Rechnung {{ document_no }}',
        'filename_pattern': '{{ document_no }}_rechnung_{{ customer_name }}.pdf',
        'tags': 'rechnung, standard', 'is_default': True,
        'body': 'Leistungsempfänger: {{ customer_name }}\nLeistungszeitraum: {{ service_period }}\nZahlbar bis: {{ due_date }}\n\nDiese Vorlage eignet sich für Dienstleistung, Handel, Handwerk, Agentur, Beratung und Projektgeschäft.\n\nAnsprechpartner: {{ sender_name }} · {{ sender_email }}',
    },
    {
        'name': 'Gutschrift Standard', 'template_kind': 'credit', 'language': 'de', 'industry_scope': 'all',
        'subject': 'Gutschrift {{ document_no }}',
        'filename_pattern': '{{ document_no }}_gutschrift_{{ customer_name }}.pdf',
        'tags': 'gutschrift, korrektur', 'is_default': True,
        'body': 'Gutschrift zu {{ reference_no }}\nGrund: {{ reason }}\nBetrag: {{ total_gross }} {{ currency }}\n\nDiese Vorlage unterstützt Voll- und Teilgutschriften branchenübergreifend.',
    },
    {
        'name': 'Rahmenvertrag / Vertrag', 'template_kind': 'contract', 'language': 'de', 'industry_scope': 'all',
        'subject': 'Vertrag {{ contract_title }}',
        'filename_pattern': '{{ contract_title }}_{{ entity_name }}.pdf',
        'tags': 'vertrag, legal', 'is_default': True,
        'body': 'Vertragspartner: {{ entity_name }}\nBeginn: {{ start_date }}\nEnde: {{ end_date }}\nKündigungsfrist: {{ notice_period }} Tage\n\nLeistungsbeschreibung:\n{{ scope_summary }}\n\nBesondere Regelungen:\n{{ special_terms }}',
    },
    {
        'name': 'Projekt-Dokument / Briefing', 'template_kind': 'project', 'language': 'de', 'industry_scope': 'all',
        'subject': 'Projekt {{ project_name }} – Briefing',
        'filename_pattern': '{{ project_name }}_briefing.pdf',
        'tags': 'projekt, briefing', 'is_default': True,
        'body': 'Projekt: {{ project_name }}\nKunde: {{ customer_name }}\nZiel: {{ project_goal }}\nBudget: {{ project_budget }}\nAnsprechpartner: {{ sender_name }}',
    },
]

_EMAIL_TEMPLATE_SEEDS = [
    {
        'name': 'Angebot versenden', 'template_key': 'quote_send', 'purpose': 'quote_followup', 'language': 'de', 'industry_scope': 'all', 'is_default': True,
        'subject': 'Ihr Angebot {{ document_no }} von {{ company_name }}',
        'body': 'Guten Tag {{ customer_name }},\n\nanbei erhalten Sie wie besprochen unser Angebot {{ document_no }}.\nWenn Rückfragen offen sind oder Sie Anpassungen wünschen, antworte ich gerne direkt auf diese Nachricht.\n\nBeste Grüße\n{{ sender_name }}',
        'signature': '{{ sender_name }}\n{{ company_name }}\n{{ sender_email }}',
        'trigger_hint': 'Beim Versand von Angeboten oder Nachfassaktionen.',
        'tags': 'angebot, follow-up',
    },
    {
        'name': 'Rechnung versenden', 'template_key': 'invoice_send', 'purpose': 'invoice_send', 'language': 'de', 'industry_scope': 'all', 'is_default': True,
        'subject': 'Rechnung {{ document_no }}',
        'body': 'Guten Tag {{ customer_name }},\n\nanbei sende ich Ihnen die Rechnung {{ document_no }} über {{ total_gross }} {{ currency }}.\nDas Zahlungsziel ist {{ due_date }}.\n\nVielen Dank für die Zusammenarbeit.\n{{ sender_name }}',
        'signature': '{{ sender_name }}\n{{ company_name }}\n{{ sender_phone }}',
        'trigger_hint': 'Standardversand für Rechnungen.',
        'tags': 'rechnung, versand',
    },
    {
        'name': 'Mahnung freundlich', 'template_key': 'friendly_dunning', 'purpose': 'dunning', 'language': 'de', 'industry_scope': 'all', 'is_default': True,
        'subject': 'Zahlungserinnerung zu {{ document_no }}',
        'body': 'Guten Tag {{ customer_name }},\n\nuns ist aufgefallen, dass die Rechnung {{ document_no }} noch offen ist.\nFalls die Zahlung bereits erfolgt ist, betrachten Sie diese Nachricht bitte als gegenstandslos.\nAndernfalls freuen wir uns auf den Ausgleich bis {{ due_date }}.\n\nVielen Dank\n{{ company_name }}',
        'signature': '{{ company_name }}\n{{ sender_email }}',
        'trigger_hint': 'Erste freundliche Erinnerung.',
        'tags': 'mahnung, offen',
    },
    {
        'name': 'Willkommen / Onboarding', 'template_key': 'welcome', 'purpose': 'welcome', 'language': 'de', 'industry_scope': 'all', 'is_default': True,
        'subject': 'Willkommen bei {{ company_name }}',
        'body': 'Hallo {{ customer_name }},\n\nvielen Dank für den Start mit uns. Nachfolgend finden Sie die wichtigsten nächsten Schritte, Ansprechpartner und Unterlagen.\n\nProjekt / Leistung: {{ scope_summary }}\nNächster Termin: {{ next_step_date }}',
        'signature': '{{ sender_name }}\n{{ company_name }}',
        'trigger_hint': 'Neukunden-Onboarding oder Projektstart.',
        'tags': 'welcome, onboarding',
    },
    {
        'name': 'Vertragsverlängerung / Frist', 'template_key': 'contract_notice', 'purpose': 'contract_notice', 'language': 'de', 'industry_scope': 'all', 'is_default': True,
        'subject': 'Frist / Verlängerung für {{ contract_title }}',
        'body': 'Guten Tag {{ entity_name }},\n\nder Vertrag {{ contract_title }} erreicht bald einen wichtigen Fristzeitpunkt.\nEnddatum: {{ end_date }}\nKündigungsfrist: {{ notice_period }} Tage\n\nBitte geben Sie uns Bescheid, falls Anpassungen oder eine Verlängerung gewünscht sind.\n\nFreundliche Grüße\n{{ sender_name }}',
        'signature': '{{ sender_name }}\n{{ company_name }}',
        'trigger_hint': 'Vertragsfristen / Verlängerungen.',
        'tags': 'vertrag, frist',
    },
]


def _ensure_document_templates_seed(active_company_id: int):
    from .models import DocumentTemplate
    existing = DocumentTemplate.query.filter(*_documents_scope_expr(DocumentTemplate, active_company_id)).count()
    if existing > 0:
        return
    for row in _DOC_TEMPLATE_SEEDS:
        db.session.add(DocumentTemplate(user_id=current_user.id, company_id=active_company_id, is_builtin=True, is_active=True, fields_json={'merge_fields': DOCUMENT_MERGE_FIELDS}, **row))
    db.session.commit()



def _ensure_email_templates_seed(active_company_id: int):
    from .models import EmailTemplate
    existing = EmailTemplate.query.filter(*_documents_scope_expr(EmailTemplate, active_company_id)).count()
    if existing > 0:
        return
    for row in _EMAIL_TEMPLATE_SEEDS:
        db.session.add(EmailTemplate(user_id=current_user.id, company_id=active_company_id, is_builtin=True, is_active=True, **row))
    db.session.commit()


DOCUMENT_MERGE_FIELDS = [
    '{{ company_name }}', '{{ sender_name }}', '{{ sender_email }}', '{{ sender_phone }}', '{{ customer_name }}',
    '{{ supplier_name }}', '{{ project_name }}', '{{ entity_name }}', '{{ document_no }}', '{{ reference_no }}',
    '{{ contract_title }}', '{{ start_date }}', '{{ end_date }}', '{{ due_date }}', '{{ valid_until }}',
    '{{ total_gross }}', '{{ currency }}', '{{ scope_summary }}', '{{ service_period }}', '{{ reason }}',
    '{{ project_budget }}', '{{ special_terms }}', '{{ notice_period }}', '{{ next_step_date }}', '{{ project_goal }}',
]


def _link_document_to_entities(active_company_id: int, document_id: int, customer_id=None, project_id=None, supplier_id=None, label: str = '', tags: str = '', note: str = ''):
    from .models import Project, Supplier, CustomerDocumentLink, ProjectDocumentLink, SupplierDocumentLink
    if customer_id:
        c = Customer.query.filter(*_workspace_scope_filter(Customer, active_company_id), Customer.id == int(customer_id)).first()
        if c and CustomerDocumentLink.query.filter_by(customer_id=c.id, document_id=int(document_id)).first() is None:
            db.session.add(CustomerDocumentLink(customer_id=c.id, document_id=int(document_id), label=(label or '')[:120]))
    if project_id:
        p = Project.query.filter(Project.company_id == active_company_id, Project.id == int(project_id)).first()
        if p and ProjectDocumentLink.query.filter_by(company_id=active_company_id, project_id=p.id, document_id=int(document_id)).first() is None:
            db.session.add(ProjectDocumentLink(company_id=active_company_id, project_id=p.id, document_id=int(document_id), label=(label or '')[:120], tags=_doc_clean_tags(tags), note=(note or '')[:255]))
    if supplier_id:
        s = Supplier.query.filter(*_workspace_scope_filter(Supplier, active_company_id), Supplier.id == int(supplier_id)).first()
        if s and SupplierDocumentLink.query.filter_by(company_id=active_company_id, supplier_id=s.id, document_id=int(document_id)).first() is None:
            db.session.add(SupplierDocumentLink(company_id=active_company_id, supplier_id=s.id, document_id=int(document_id), label=(label or '')[:120], tags=_doc_clean_tags(tags), note=(note or '')[:255]))


@bp.get('/workspace-live/documents/templates')
@login_required
def workspace_live_documents_templates():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import DocumentTemplate

    _ensure_document_templates_seed(active_company_id)
    q = (request.args.get('q') or '').strip().lower()
    kind = (request.args.get('kind') or 'all').strip().lower()
    edit_id = int(request.args.get('edit') or 0) if (request.args.get('edit') or '').isdigit() else 0

    rows = DocumentTemplate.query.filter(*_documents_scope_expr(DocumentTemplate, active_company_id)).order_by(DocumentTemplate.is_default.desc(), DocumentTemplate.template_kind.asc(), DocumentTemplate.name.asc()).all()
    if q:
        rows = [r for r in rows if q in f"{r.name} {r.subject} {r.tags} {r.template_kind}".lower()]
    if kind != 'all':
        rows = [r for r in rows if (r.template_kind or '').lower() == kind]

    edit_row = None
    if edit_id:
        edit_row = DocumentTemplate.query.filter(*_documents_scope_expr(DocumentTemplate, active_company_id), DocumentTemplate.id == edit_id).first()

    counts = {
        'total': len(rows),
        'active': sum(1 for r in rows if r.is_active),
        'defaults': sum(1 for r in rows if r.is_default),
        'builtin': sum(1 for r in rows if r.is_builtin),
    }
    kinds = [('all', 'Alle'), ('quote', 'Angebot'), ('order', 'Auftrag'), ('invoice', 'Rechnung'), ('credit', 'Gutschrift'), ('contract', 'Vertrag'), ('project', 'Projekt'), ('general', 'Allgemein')]
    return render_template('workspace_live_documents_templates.html', user=current_user, active_company_id=active_company_id, csrf_token=ensure_csrf_token(), rows=rows, counts=counts, filters={'q': q, 'kind': kind}, edit_row=edit_row, kinds=kinds, merge_fields=DOCUMENT_MERGE_FIELDS)


@bp.post('/workspace-live/documents/templates/save')
@login_required
def workspace_live_documents_templates_save():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import DocumentTemplate

    template_id = int(request.form.get('template_id') or 0)
    row = DocumentTemplate.query.filter(*_documents_scope_expr(DocumentTemplate, active_company_id), DocumentTemplate.id == template_id).first() if template_id else None
    created = row is None
    if row is None:
        row = DocumentTemplate(user_id=current_user.id, company_id=active_company_id)
        db.session.add(row)

    row.name = (request.form.get('name') or '').strip()[:160]
    row.template_kind = (request.form.get('template_kind') or 'general').strip()[:40]
    row.language = (request.form.get('language') or 'de').strip()[:10]
    row.industry_scope = (request.form.get('industry_scope') or 'all').strip()[:60]
    row.subject = (request.form.get('subject') or '').strip()[:255]
    row.body = (request.form.get('body') or '').strip()
    row.filename_pattern = (request.form.get('filename_pattern') or '').strip()[:255]
    row.tags = _doc_clean_tags(request.form.get('tags') or '')
    row.is_active = bool(request.form.get('is_active'))
    row.is_default = bool(request.form.get('is_default'))
    row.fields_json = {'merge_fields': DOCUMENT_MERGE_FIELDS, 'notes': (request.form.get('notes') or '').strip()[:255]}

    if not row.name:
        flash('Bitte einen Vorlagennamen angeben.', 'warning')
        return _redir('main.workspace_live_documents_templates')

    if row.is_default:
        others = DocumentTemplate.query.filter(*_documents_scope_expr(DocumentTemplate, active_company_id), DocumentTemplate.template_kind == row.template_kind, DocumentTemplate.id != row.id).all()
        for other in others:
            other.is_default = False
    db.session.commit()
    audit_event(db.session, current_user, 'document_template', row.id, 'create' if created else 'update', None, {'kind': row.template_kind, 'default': bool(row.is_default)})
    db.session.commit()
    flash('Vorlage gespeichert.', 'success')
    return _redir('main.workspace_live_documents_templates', edit=row.id)


@bp.get('/workspace-live/documents/upload-inbox')
@login_required
def workspace_live_documents_upload_inbox():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import UploadInboxItem, Project, Supplier

    q = (request.args.get('q') or '').strip().lower()
    status = (request.args.get('status') or 'all').strip().lower()
    edit_id = int(request.args.get('edit') or 0) if (request.args.get('edit') or '').isdigit() else 0

    rows = UploadInboxItem.query.filter(*_documents_scope_expr(UploadInboxItem, active_company_id)).order_by(UploadInboxItem.created_at.desc()).limit(300).all()
    if status != 'all':
        rows = [r for r in rows if (r.status or '').lower() == status]
    doc_map = {int(d.id): d for d in Document.query.filter(Document.user_id == current_user.id, Document.id.in_([int(r.document_id) for r in rows if r.document_id])).all()} if rows else {}
    ver_map = _document_current_version_map([int(r.document_id) for r in rows if r.document_id])
    custs, projects, suppliers = _documents_entity_options(active_company_id)
    customer_by = {int(c.id): c for c in custs}
    project_by = {int(p.id): p for p in projects}
    supplier_by = {int(s.id): s for s in suppliers}

    def _matches(item):
        if not q:
            return True
        d = doc_map.get(int(item.document_id)) if item.document_id else None
        hay = f"{getattr(d, 'title', '')} {getattr(d, 'doc_type', '')} {getattr(d, 'partner_name', '')} {item.tags or ''} {item.note or ''} {item.folder_key or ''}"
        return q in hay.lower()

    rows = [r for r in rows if _matches(r)]
    edit_row = None
    if edit_id:
        edit_row = UploadInboxItem.query.filter(*_documents_scope_expr(UploadInboxItem, active_company_id), UploadInboxItem.id == edit_id).first()

    counts = {
        'total': len(rows),
        'new': sum(1 for r in rows if r.status == 'new'),
        'classified': sum(1 for r in rows if r.status == 'classified'),
        'linked': sum(1 for r in rows if r.status == 'linked'),
        'archived': sum(1 for r in rows if r.status == 'archived'),
    }
    folder_options = [('general', 'Allgemein'), ('sales', 'Vertrieb'), ('projects', 'Projekte'), ('legal', 'Recht / Verträge'), ('finance', 'Finanzen'), ('supplier', 'Lieferanten'), ('hr', 'Personal'), ('operations', 'Betrieb')]
    status_options = [('all', 'Alle'), ('new', 'Neu'), ('classified', 'Klassifiziert'), ('linked', 'Verknüpft'), ('archived', 'Archiviert')]
    return render_template('workspace_live_documents_upload_inbox.html', user=current_user, active_company_id=active_company_id, csrf_token=ensure_csrf_token(), rows=rows, counts=counts, filters={'q': q, 'status': status}, edit_row=edit_row, doc_map=doc_map, ver_map=ver_map, customers=custs, projects=projects, suppliers=suppliers, customer_by=customer_by, project_by=project_by, supplier_by=supplier_by, folder_options=folder_options, status_options=status_options)


@bp.post('/workspace-live/documents/upload-inbox/upload')
@login_required
def workspace_live_documents_upload_inbox_upload():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import UploadInboxItem, ContractRecord

    f = request.files.get('file')
    if not f or not f.filename:
        flash('Bitte eine Datei auswählen.', 'warning')
        return _redir('main.workspace_live_documents_upload_inbox')
    raw = f.read()
    if not raw:
        flash('Datei ist leer.', 'warning')
        return _redir('main.workspace_live_documents_upload_inbox')

    stored, size_bytes, sha = _store_upload_bytes_main(raw, f.filename)
    title = (request.form.get('title') or '').strip()[:200] or (secure_filename(f.filename) or 'Dokument')
    doc = Document(user_id=current_user.id, company_id=active_company_id, title=title, doc_type=(request.form.get('doc_type') or 'Dokument').strip()[:40], partner_name=(request.form.get('partner_name') or '').strip()[:160], doc_date=_parse_date_input(request.form.get('doc_date')), total_gross=safe_float(request.form.get('total_gross'), 0.0), currency=(request.form.get('currency') or 'EUR').strip().upper()[:10], locked=False)
    db.session.add(doc)
    db.session.flush()
    db.session.add(__import__('saas.models', fromlist=['DocumentVersion']).DocumentVersion(document_id=doc.id, version_no=1, original_filename=f.filename, stored_filename=stored, mime_type=(f.mimetype or '')[:120], size_bytes=size_bytes, sha256=sha, is_current=True, note='Upload Inbox'))

    customer_id = int(request.form.get('customer_id') or 0) or None
    project_id = int(request.form.get('project_id') or 0) or None
    supplier_id = int(request.form.get('supplier_id') or 0) or None
    entity_type = (request.form.get('entity_type') or '').strip()[:40]
    entity_id = int(request.form.get('entity_id') or 0) or None
    if not entity_type:
        if customer_id:
            entity_type, entity_id = 'customer', customer_id
        elif project_id:
            entity_type, entity_id = 'project', project_id
        elif supplier_id:
            entity_type, entity_id = 'supplier', supplier_id
    item = UploadInboxItem(user_id=current_user.id, company_id=active_company_id, document_id=doc.id, source='upload', status='linked' if (customer_id or project_id or supplier_id or entity_id) else 'new', folder_key=(request.form.get('folder_key') or 'general').strip()[:80], entity_type=entity_type, entity_id=entity_id, customer_id=customer_id, project_id=project_id, supplier_id=supplier_id, ocr_status='pending', tags=_doc_clean_tags(request.form.get('tags') or ''), note=(request.form.get('note') or '').strip()[:255], meta_json={'industry_scope': (request.form.get('industry_scope') or 'all').strip()[:60]})
    db.session.add(item)
    _link_document_to_entities(active_company_id, doc.id, customer_id=customer_id, project_id=project_id, supplier_id=supplier_id, label=title, tags=item.tags, note=item.note)
    db.session.flush()

    if bool(request.form.get('create_contract')):
        db.session.add(ContractRecord(user_id=current_user.id, company_id=active_company_id, document_id=doc.id, customer_id=customer_id, project_id=project_id, supplier_id=supplier_id, entity_type=entity_type or 'other', entity_id=entity_id, title=title[:200], contract_type=(request.form.get('contract_type') or 'vertrag').strip()[:60], status='draft', starts_on=_parse_date_input(request.form.get('contract_starts_on')), ends_on=_parse_date_input(request.form.get('contract_ends_on')), reminder_days=int(request.form.get('contract_reminder_days') or 14), notice_days=int(request.form.get('contract_notice_days') or 30), auto_renew=bool(request.form.get('contract_auto_renew')), tags=item.tags, currency=doc.currency or 'EUR'))
    db.session.commit()
    audit_event(db.session, current_user, 'upload_inbox', item.id, 'upload', None, {'document_id': int(doc.id), 'sha256': sha, 'folder': item.folder_key})
    db.session.commit()
    flash('Datei in die Upload Inbox übernommen.', 'success')
    return _redir('main.workspace_live_documents_upload_inbox', edit=item.id)


@bp.post('/workspace-live/documents/upload-inbox/save')
@login_required
def workspace_live_documents_upload_inbox_save():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import UploadInboxItem, ContractRecord

    item_id = int(request.form.get('item_id') or 0)
    item = UploadInboxItem.query.filter(*_documents_scope_expr(UploadInboxItem, active_company_id), UploadInboxItem.id == item_id).first()
    if not item:
        flash('Inbox-Eintrag nicht gefunden.', 'warning')
        return _redir('main.workspace_live_documents_upload_inbox')
    doc = Document.query.filter(Document.user_id == current_user.id, Document.id == int(item.document_id)).first()
    if not doc:
        flash('Dokument nicht gefunden.', 'warning')
        return _redir('main.workspace_live_documents_upload_inbox')

    doc.title = (request.form.get('title') or doc.title or '').strip()[:200]
    doc.doc_type = (request.form.get('doc_type') or doc.doc_type or 'Dokument').strip()[:40]
    doc.partner_name = (request.form.get('partner_name') or doc.partner_name or '').strip()[:160]
    doc.doc_date = _parse_date_input(request.form.get('doc_date')) or doc.doc_date
    doc.total_gross = safe_float(request.form.get('total_gross'), doc.total_gross or 0.0)
    doc.currency = (request.form.get('currency') or doc.currency or 'EUR').strip().upper()[:10]

    customer_id = int(request.form.get('customer_id') or 0) or None
    project_id = int(request.form.get('project_id') or 0) or None
    supplier_id = int(request.form.get('supplier_id') or 0) or None
    entity_type = (request.form.get('entity_type') or '').strip()[:40]
    entity_id = int(request.form.get('entity_id') or 0) or None
    if not entity_type:
        if customer_id:
            entity_type, entity_id = 'customer', customer_id
        elif project_id:
            entity_type, entity_id = 'project', project_id
        elif supplier_id:
            entity_type, entity_id = 'supplier', supplier_id

    item.folder_key = (request.form.get('folder_key') or 'general').strip()[:80]
    item.customer_id = customer_id
    item.project_id = project_id
    item.supplier_id = supplier_id
    item.entity_type = entity_type
    item.entity_id = entity_id
    item.tags = _doc_clean_tags(request.form.get('tags') or '')
    item.note = (request.form.get('note') or '').strip()[:255]
    item.status = (request.form.get('status') or item.status or 'classified').strip()[:30]
    item.ocr_status = (request.form.get('ocr_status') or item.ocr_status or 'pending').strip()[:30]
    meta = item.meta_json if isinstance(item.meta_json, dict) else {}
    meta.update({'industry_scope': (request.form.get('industry_scope') or meta.get('industry_scope') or 'all')[:60]})
    item.meta_json = meta

    _link_document_to_entities(active_company_id, doc.id, customer_id=customer_id, project_id=project_id, supplier_id=supplier_id, label=doc.title, tags=item.tags, note=item.note)

    if bool(request.form.get('create_contract')):
        existing = ContractRecord.query.filter(*_documents_scope_expr(ContractRecord, active_company_id), ContractRecord.document_id == doc.id, ContractRecord.entity_type == (entity_type or 'other'), ContractRecord.entity_id == entity_id).first()
        if existing is None:
            db.session.add(ContractRecord(user_id=current_user.id, company_id=active_company_id, document_id=doc.id, customer_id=customer_id, project_id=project_id, supplier_id=supplier_id, entity_type=entity_type or 'other', entity_id=entity_id, title=(doc.title or 'Vertrag')[:200], contract_type=(request.form.get('contract_type') or 'vertrag').strip()[:60], status='draft', starts_on=_parse_date_input(request.form.get('contract_starts_on')), ends_on=_parse_date_input(request.form.get('contract_ends_on')), reminder_days=int(request.form.get('contract_reminder_days') or 14), notice_days=int(request.form.get('contract_notice_days') or 30), auto_renew=bool(request.form.get('contract_auto_renew')), tags=item.tags, currency=doc.currency or 'EUR'))

    db.session.commit()
    audit_event(db.session, current_user, 'upload_inbox', item.id, 'update', None, {'document_id': int(doc.id), 'status': item.status, 'folder': item.folder_key})
    db.session.commit()
    flash('Inbox-Eintrag gespeichert.', 'success')
    return _redir('main.workspace_live_documents_upload_inbox', edit=item.id)


@bp.post('/workspace-live/documents/upload-inbox/archive')
@login_required
def workspace_live_documents_upload_inbox_archive():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import UploadInboxItem
    item_id = int(request.form.get('item_id') or 0)
    item = UploadInboxItem.query.filter(*_documents_scope_expr(UploadInboxItem, active_company_id), UploadInboxItem.id == item_id).first()
    if item:
        item.status = 'archived'
        db.session.commit()
        audit_event(db.session, current_user, 'upload_inbox', item.id, 'archive', None, {'document_id': int(item.document_id or 0)})
        db.session.commit()
        flash('Eintrag archiviert.', 'success')
    return _redir('main.workspace_live_documents_upload_inbox')


@bp.get('/workspace-live/documents/contracts')
@login_required
def workspace_live_documents_contracts():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import ContractRecord, Project, Supplier, ProjectDocumentLink, CustomerDocumentLink, SupplierDocumentLink

    q = (request.args.get('q') or '').strip().lower()
    status = (request.args.get('status') or 'all').strip().lower()
    edit_id = int(request.args.get('edit') or 0) if (request.args.get('edit') or '').isdigit() else 0

    rows = ContractRecord.query.filter(*_documents_scope_expr(ContractRecord, active_company_id)).order_by(ContractRecord.ends_on.asc().nullslast(), ContractRecord.updated_at.desc()).limit(400).all()
    if status != 'all':
        rows = [r for r in rows if (r.status or '').lower() == status]
    if q:
        rows = [r for r in rows if q in f"{r.title} {r.contract_type} {r.tags} {r.owner_email}".lower()]

    doc_map = {int(d.id): d for d in Document.query.filter(Document.user_id == current_user.id, Document.id.in_([int(r.document_id) for r in rows if r.document_id])).all()} if rows else {}
    ver_map = _document_current_version_map([int(r.document_id) for r in rows if r.document_id])
    customers, projects, suppliers = _documents_entity_options(active_company_id)
    customer_by = {int(c.id): c for c in customers}
    project_by = {int(p.id): p for p in projects}
    supplier_by = {int(s.id): s for s in suppliers}
    all_docs = Document.query.filter(Document.user_id == current_user.id, (Document.company_id == active_company_id) | (Document.company_id.is_(None))).order_by(Document.created_at.desc()).limit(250).all()

    today = datetime.utcnow().date()
    counts = {
        'total': len(rows),
        'active': sum(1 for r in rows if r.status == 'active'),
        'expiring_30': sum(1 for r in rows if r.ends_on and 0 <= (r.ends_on - today).days <= 30),
        'renewal_60': sum(1 for r in rows if r.renews_on and 0 <= (r.renews_on - today).days <= 60),
        'expired': sum(1 for r in rows if r.ends_on and (r.ends_on - today).days < 0 and r.status not in {'terminated', 'archived'}),
    }

    edit_row = None
    if edit_id:
        edit_row = ContractRecord.query.filter(*_documents_scope_expr(ContractRecord, active_company_id), ContractRecord.id == edit_id).first()

    entity_files = []
    for link in CustomerDocumentLink.query.filter_by().order_by(CustomerDocumentLink.created_at.desc()).limit(8).all():
        if link.document_id in doc_map:
            pass
    customer_links = CustomerDocumentLink.query.order_by(CustomerDocumentLink.created_at.desc()).limit(12).all()
    project_links = ProjectDocumentLink.query.filter_by(company_id=active_company_id).order_by(ProjectDocumentLink.created_at.desc()).limit(12).all()
    supplier_links = SupplierDocumentLink.query.filter_by(company_id=active_company_id).order_by(SupplierDocumentLink.created_at.desc()).limit(12).all()
    recent_link_doc_ids = [int(x.document_id) for x in customer_links + project_links + supplier_links if getattr(x, 'document_id', None)]
    recent_doc_map = {int(d.id): d for d in Document.query.filter(Document.user_id == current_user.id, Document.id.in_(recent_link_doc_ids)).all()} if recent_link_doc_ids else {}
    recent_ver_map = _document_current_version_map(recent_link_doc_ids)

    return render_template('workspace_live_documents_contracts.html', user=current_user, active_company_id=active_company_id, csrf_token=ensure_csrf_token(), rows=rows, counts=counts, filters={'q': q, 'status': status}, edit_row=edit_row, customers=customers, projects=projects, suppliers=suppliers, customer_by=customer_by, project_by=project_by, supplier_by=supplier_by, doc_map=doc_map, ver_map=ver_map, all_docs=all_docs, customer_links=customer_links, project_links=project_links, supplier_links=supplier_links, recent_doc_map=recent_doc_map, recent_ver_map=recent_ver_map)


@bp.post('/workspace-live/documents/contracts/save')
@login_required
def workspace_live_documents_contracts_save():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import ContractRecord

    contract_id = int(request.form.get('contract_id') or 0)
    row = ContractRecord.query.filter(*_documents_scope_expr(ContractRecord, active_company_id), ContractRecord.id == contract_id).first() if contract_id else None
    created = row is None
    if row is None:
        row = ContractRecord(user_id=current_user.id, company_id=active_company_id)
        db.session.add(row)

    document_id = int(request.form.get('document_id') or 0) or None
    upload = request.files.get('file')
    if upload and upload.filename:
        raw = upload.read()
        if raw:
            stored, size_bytes, sha = _store_upload_bytes_main(raw, upload.filename)
            doc = Document(user_id=current_user.id, company_id=active_company_id, title=(request.form.get('title') or secure_filename(upload.filename) or 'Vertrag').strip()[:200], doc_type='Vertrag', partner_name='', doc_date=_parse_date_input(request.form.get('starts_on')), total_gross=0.0, currency=(request.form.get('currency') or 'EUR').strip().upper()[:10], locked=False)
            db.session.add(doc)
            db.session.flush()
            db.session.add(__import__('saas.models', fromlist=['DocumentVersion']).DocumentVersion(document_id=doc.id, version_no=1, original_filename=upload.filename, stored_filename=stored, mime_type=(upload.mimetype or '')[:120], size_bytes=size_bytes, sha256=sha, is_current=True, note='Contract upload'))
            document_id = int(doc.id)

    row.document_id = document_id
    row.title = (request.form.get('title') or row.title or '').strip()[:200]
    row.contract_type = (request.form.get('contract_type') or 'vertrag').strip()[:60]
    row.status = (request.form.get('status') or 'draft').strip()[:30]
    row.starts_on = _parse_date_input(request.form.get('starts_on'))
    row.ends_on = _parse_date_input(request.form.get('ends_on'))
    row.renews_on = _parse_date_input(request.form.get('renews_on'))
    row.notice_days = max(0, int(request.form.get('notice_days') or 30))
    row.reminder_days = max(0, int(request.form.get('reminder_days') or 14))
    row.owner_email = (request.form.get('owner_email') or '').strip()[:255]
    row.value_net = safe_float(request.form.get('value_net'), 0.0)
    row.currency = (request.form.get('currency') or 'EUR').strip().upper()[:10]
    row.auto_renew = bool(request.form.get('auto_renew'))
    row.tags = _doc_clean_tags(request.form.get('tags') or '')
    row.notes = (request.form.get('notes') or '').strip()

    customer_id = int(request.form.get('customer_id') or 0) or None
    project_id = int(request.form.get('project_id') or 0) or None
    supplier_id = int(request.form.get('supplier_id') or 0) or None
    entity_type = (request.form.get('entity_type') or '').strip()[:40]
    entity_id = int(request.form.get('entity_id') or 0) or None
    if not entity_type:
        if customer_id:
            entity_type, entity_id = 'customer', customer_id
        elif project_id:
            entity_type, entity_id = 'project', project_id
        elif supplier_id:
            entity_type, entity_id = 'supplier', supplier_id
        else:
            entity_type = 'company'
    row.customer_id = customer_id
    row.project_id = project_id
    row.supplier_id = supplier_id
    row.entity_type = entity_type
    row.entity_id = entity_id

    if not row.title:
        flash('Bitte einen Vertrags-/Dateinamen angeben.', 'warning')
        return _redir('main.workspace_live_documents_contracts')

    if row.document_id:
        _link_document_to_entities(active_company_id, row.document_id, customer_id=customer_id, project_id=project_id, supplier_id=supplier_id, label=row.title, tags=row.tags, note=(row.notes or '')[:255])
    db.session.commit()
    audit_event(db.session, current_user, 'contract_record', row.id, 'create' if created else 'update', None, {'status': row.status, 'entity_type': row.entity_type, 'document_id': int(row.document_id or 0)})
    db.session.commit()
    flash('Vertrag / Datei gespeichert.', 'success')
    return _redir('main.workspace_live_documents_contracts', edit=row.id)


@bp.get('/workspace-live/documents/email-templates')
@login_required
def workspace_live_documents_email_templates():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import EmailTemplate

    _ensure_email_templates_seed(active_company_id)
    q = (request.args.get('q') or '').strip().lower()
    purpose = (request.args.get('purpose') or 'all').strip().lower()
    edit_id = int(request.args.get('edit') or 0) if (request.args.get('edit') or '').isdigit() else 0

    rows = EmailTemplate.query.filter(*_documents_scope_expr(EmailTemplate, active_company_id)).order_by(EmailTemplate.is_default.desc(), EmailTemplate.purpose.asc(), EmailTemplate.name.asc()).all()
    if q:
        rows = [r for r in rows if q in f"{r.name} {r.subject} {r.tags} {r.purpose} {r.trigger_hint}".lower()]
    if purpose != 'all':
        rows = [r for r in rows if (r.purpose or '').lower() == purpose]
    edit_row = None
    if edit_id:
        edit_row = EmailTemplate.query.filter(*_documents_scope_expr(EmailTemplate, active_company_id), EmailTemplate.id == edit_id).first()

    counts = {'total': len(rows), 'active': sum(1 for r in rows if r.is_active), 'defaults': sum(1 for r in rows if r.is_default), 'builtin': sum(1 for r in rows if r.is_builtin)}
    purpose_options = [('all', 'Alle'), ('invoice_send', 'Rechnung'), ('dunning', 'Mahnung'), ('quote_followup', 'Angebot / Follow-up'), ('welcome', 'Willkommen'), ('contract_notice', 'Vertrag / Frist'), ('general', 'Allgemein')]
    return render_template('workspace_live_documents_email_templates.html', user=current_user, active_company_id=active_company_id, csrf_token=ensure_csrf_token(), rows=rows, counts=counts, filters={'q': q, 'purpose': purpose}, edit_row=edit_row, purpose_options=purpose_options, merge_fields=DOCUMENT_MERGE_FIELDS)


@bp.post('/workspace-live/documents/email-templates/save')
@login_required
def workspace_live_documents_email_templates_save():
    if not current_user.is_onboarded:
        return _redir('main.onboarding')
    validate_csrf()
    ensure_default_company(db.session, current_user)
    active_company_id = get_active_company_id(db.session, current_user)
    from .models import EmailTemplate

    template_id = int(request.form.get('template_id') or 0)
    row = EmailTemplate.query.filter(*_documents_scope_expr(EmailTemplate, active_company_id), EmailTemplate.id == template_id).first() if template_id else None
    created = row is None
    if row is None:
        row = EmailTemplate(user_id=current_user.id, company_id=active_company_id)
        db.session.add(row)

    row.name = (request.form.get('name') or '').strip()[:160]
    row.template_key = (request.form.get('template_key') or '').strip()[:60]
    row.purpose = (request.form.get('purpose') or 'general').strip()[:60]
    row.language = (request.form.get('language') or 'de').strip()[:10]
    row.industry_scope = (request.form.get('industry_scope') or 'all').strip()[:60]
    row.subject = (request.form.get('subject') or '').strip()[:255]
    row.body = (request.form.get('body') or '').strip()
    row.signature = (request.form.get('signature') or '').strip()
    row.trigger_hint = (request.form.get('trigger_hint') or '').strip()[:160]
    row.tags = _doc_clean_tags(request.form.get('tags') or '')
    row.is_active = bool(request.form.get('is_active'))
    row.is_default = bool(request.form.get('is_default'))

    if not row.name:
        flash('Bitte einen Namen für die E-Mail-Vorlage angeben.', 'warning')
        return _redir('main.workspace_live_documents_email_templates')

    if row.is_default:
        others = EmailTemplate.query.filter(*_documents_scope_expr(EmailTemplate, active_company_id), EmailTemplate.purpose == row.purpose, EmailTemplate.id != row.id).all()
        for other in others:
            other.is_default = False
    db.session.commit()
    audit_event(db.session, current_user, 'email_template', row.id, 'create' if created else 'update', None, {'purpose': row.purpose, 'default': bool(row.is_default)})
    db.session.commit()
    flash('E-Mail-Vorlage gespeichert.', 'success')
    return _redir('main.workspace_live_documents_email_templates', edit=row.id)
