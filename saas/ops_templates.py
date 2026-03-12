"""Enterprise+++: Ops templates.

Provides:
- Industry-oriented alert rule templates (tenant-scoped).
- Simple apply logic that updates/creates rules without deleting custom rules.

Templates are intentionally conservative and meant as a starting point.
"""

from __future__ import annotations

from datetime import datetime

from .extensions import db
from .models import OpsAlertRule, Company, User
from .ops_alerts import ensure_default_rules, _is_postgres
from .ops_observability import apply_preset


ALERT_TEMPLATES = {
    'freelancer': {
        'label': 'Freelancer / Solo‑Selbständig',
        'description': 'Wenig Volumen → niedrigere Backlog‑Schwellen, schnelleres Erkennen von Problemen.',
        'observability_preset': 'balanced',
        'rules': {
            'failed_jobs': {'threshold': 1, 'window_minutes': 60, 'cooldown_minutes': 30, 'severity': 'danger'},
            'queued_jobs': {'threshold': 10, 'window_minutes': 60, 'cooldown_minutes': 30, 'severity': 'warning'},
            'worker_offline': {'threshold': 1, 'window_minutes': 10, 'cooldown_minutes': 10, 'severity': 'danger'},
            'slow_queries': {'threshold': 5, 'window_minutes': 60, 'cooldown_minutes': 30, 'severity': 'warning', 'settings': {'slow_ms': 800}},
            'locks_waiting': {'threshold': 1, 'window_minutes': 10, 'cooldown_minutes': 10, 'severity': 'warning'},
        },
    },
    'agency': {
        'label': 'Agentur / Dienstleister',
        'description': 'Balanced Defaults – stabil für mehrere Kundenprojekte.',
        'observability_preset': 'balanced',
        'rules': {
            'failed_jobs': {'threshold': 1, 'window_minutes': 60, 'cooldown_minutes': 30, 'severity': 'danger'},
            'queued_jobs': {'threshold': 25, 'window_minutes': 60, 'cooldown_minutes': 30, 'severity': 'warning'},
            'worker_offline': {'threshold': 1, 'window_minutes': 10, 'cooldown_minutes': 10, 'severity': 'danger'},
            'slow_queries': {'threshold': 10, 'window_minutes': 60, 'cooldown_minutes': 30, 'severity': 'warning', 'settings': {'slow_ms': 800}},
            'locks_waiting': {'threshold': 1, 'window_minutes': 10, 'cooldown_minutes': 10, 'severity': 'warning'},
        },
    },
    'ecommerce': {
        'label': 'E‑Commerce / Hohe Belegmenge',
        'description': 'Höheres Volumen → höhere Backlog‑Schwellen, dafür strengere Slow‑Query Grenzen.',
        'observability_preset': 'strict',
        'rules': {
            'failed_jobs': {'threshold': 2, 'window_minutes': 60, 'cooldown_minutes': 20, 'severity': 'danger'},
            'queued_jobs': {'threshold': 80, 'window_minutes': 60, 'cooldown_minutes': 20, 'severity': 'warning'},
            'worker_offline': {'threshold': 1, 'window_minutes': 10, 'cooldown_minutes': 10, 'severity': 'danger'},
            'slow_queries': {'threshold': 20, 'window_minutes': 60, 'cooldown_minutes': 20, 'severity': 'warning', 'settings': {'slow_ms': 500}},
            'locks_waiting': {'threshold': 2, 'window_minutes': 10, 'cooldown_minutes': 10, 'severity': 'warning'},
        },
    },
    'gastro': {
        'label': 'Gastro / Lokalbetrieb',
        'description': 'Schnelle UX wichtig → striktere Slow‑Query Grenze, moderate Backlog‑Schwelle.',
        'observability_preset': 'strict',
        'rules': {
            'failed_jobs': {'threshold': 1, 'window_minutes': 60, 'cooldown_minutes': 30, 'severity': 'danger'},
            'queued_jobs': {'threshold': 15, 'window_minutes': 60, 'cooldown_minutes': 30, 'severity': 'warning'},
            'worker_offline': {'threshold': 1, 'window_minutes': 10, 'cooldown_minutes': 10, 'severity': 'danger'},
            'slow_queries': {'threshold': 8, 'window_minutes': 60, 'cooldown_minutes': 30, 'severity': 'warning', 'settings': {'slow_ms': 400}},
            'locks_waiting': {'threshold': 1, 'window_minutes': 10, 'cooldown_minutes': 10, 'severity': 'warning'},
        },
    },
}


def list_templates() -> list[dict]:
    out = []
    for code, t in ALERT_TEMPLATES.items():
        out.append({
            'code': code,
            'label': t.get('label', code),
            'description': t.get('description', ''),
            'observability_preset': t.get('observability_preset', 'balanced'),
            'rules': t.get('rules', {}),
        })
    return out


def _default_notify_emails(company_id: int) -> str:
    try:
        c = Company.query.filter_by(id=int(company_id)).first()
        if c and c.owner_user_id:
            u = User.query.filter_by(id=int(c.owner_user_id)).first()
            return (u.email or '').strip()
    except Exception:
        pass
    return ''


def apply_alert_template(company_id: int, template_code: str, *, merge: bool = True) -> dict:
    """Apply an alert template.

    - Ensures default rules exist.
    - Upserts rule types that appear in the template.
    - Never deletes custom rules.
    """

    code = (template_code or '').strip().lower()
    tpl = ALERT_TEMPLATES.get(code)
    if not tpl:
        return {'ok': False, 'error': 'template_not_found'}

    ensure_default_rules(int(company_id))

    # Apply observability preset too (nice synergy)
    obs_code = (tpl.get('observability_preset') or '').strip().lower() or 'balanced'
    apply_preset(int(company_id), obs_code)

    desired = tpl.get('rules') or {}
    desired = desired if isinstance(desired, dict) else {}

    existing = { (r.rule_type or '').strip().lower(): r for r in OpsAlertRule.query.filter_by(company_id=int(company_id)).all() }

    emails = _default_notify_emails(int(company_id))
    changed = 0
    created = 0

    for rt, spec in desired.items():
        rt_l = (rt or '').strip().lower()
        if not rt_l:
            continue
        if rt_l == 'locks_waiting' and not _is_postgres():
            continue

        spec = spec if isinstance(spec, dict) else {}
        r = existing.get(rt_l)
        if not r:
            r = OpsAlertRule(company_id=int(company_id), rule_type=rt_l)
            db.session.add(r)
            created += 1
        else:
            changed += 1

        # Name + defaults
        base_name = spec.get('name') or r.name or rt_l
        r.name = f"{tpl.get('label','Template')}: {base_name}"[:120]
        r.severity = (spec.get('severity') or r.severity or 'warning')[:12]
        r.is_enabled = bool(spec.get('enabled', True))

        r.threshold = int(spec.get('threshold') or r.threshold or 1)
        r.window_minutes = int(spec.get('window_minutes') or r.window_minutes or 60)
        r.cooldown_minutes = int(spec.get('cooldown_minutes') or r.cooldown_minutes or 30)

        # Email (do not force-on; but populate default list)
        if spec.get('notify_email') is not None:
            r.notify_email = bool(spec.get('notify_email'))
        if (spec.get('notify_emails') or '').strip():
            r.notify_emails = (spec.get('notify_emails') or '').strip()[:500]
        elif not (r.notify_emails or '').strip():
            r.notify_emails = (emails or '')[:500]

        # Settings JSON
        if isinstance(spec.get('settings'), dict):
            r.settings_json = dict(spec.get('settings') or {})

        # Clamp
        r.threshold = int(max(0, min(1_000_000, int(r.threshold or 0))))
        r.window_minutes = int(max(1, min(7*24*60, int(r.window_minutes or 60))))
        r.cooldown_minutes = int(max(0, min(24*60, int(r.cooldown_minutes or 30))))

    db.session.commit()
    return {
        'ok': True,
        'template': {'code': code, 'label': tpl.get('label', code), 'observability_preset': obs_code},
        'updated': int(changed),
        'created': int(created),
        'applied_at': datetime.utcnow().isoformat() + 'Z',
    }
