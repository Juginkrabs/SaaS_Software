"""Enterprise++: Ops alerting rules + evaluation.

Design goals:
- Tenant scoped rules (company_id)
- Best-effort evaluation (never breaks app flows)
- Optional email notification (SMTP).
- Works for SQLite/Postgres; some rule types require Postgres.

Rule types (supported):
- failed_jobs: Count failed BackgroundJob in last window_minutes.
- queued_jobs: Count queued BackgroundJob.
- worker_offline: Trigger if worker_online < threshold.
- slow_queries: Count SlowQueryEvent >= slow_ms in last window.
- locks_waiting: Postgres only; count waiting locks.

Env:
  OPS_ALERT_SCAN_SECONDS=60   Worker periodic scan interval.
  OPS_ALERT_DEFAULT_EMAILS=   Comma list, used if rule.notify_emails empty.
"""

from __future__ import annotations

import os
import logging
from datetime import datetime, timedelta

from sqlalchemy import text

from .extensions import db
from .models import BackgroundJob, WorkerHeartbeat, SlowQueryEvent, OpsAlertRule, OpsAlertEvent, Company, User

_LOG = logging.getLogger('ops.alerts')


def _is_postgres() -> bool:
    try:
        return (db.engine.dialect.name or '').lower().startswith('postgres')
    except Exception:
        return False


def _now() -> datetime:
    return datetime.utcnow()


def _get_worker_online(stale_seconds: int) -> int:
    now = _now()
    try:
        rows = WorkerHeartbeat.query.order_by(WorkerHeartbeat.last_seen_at.desc()).limit(50).all()
    except Exception:
        return 0
    online = 0
    for w in rows:
        try:
            if w.last_seen_at and (now - w.last_seen_at).total_seconds() <= stale_seconds:
                online += 1
        except Exception:
            pass
    return int(online)


def ensure_default_rules(company_id: int) -> None:
    """Create a sane default ruleset if none exists."""
    try:
        if OpsAlertRule.query.filter_by(company_id=int(company_id)).count() > 0:
            return

        # default notify emails: company owner
        owner_email = ''
        try:
            c = Company.query.filter_by(id=int(company_id)).first()
            if c and c.owner_user_id:
                u = User.query.filter_by(id=int(c.owner_user_id)).first()
                owner_email = (u.email or '').strip()
        except Exception:
            owner_email = ''

        def_emails = (os.getenv('OPS_ALERT_DEFAULT_EMAILS') or '').strip()
        emails = owner_email or def_emails

        rules = [
            OpsAlertRule(
                company_id=int(company_id),
                name='Failed Jobs (last 60m)',
                rule_type='failed_jobs',
                severity='danger',
                threshold=1,
                window_minutes=60,
                cooldown_minutes=30,
                notify_email=False,
                notify_emails=emails,
            ),
            OpsAlertRule(
                company_id=int(company_id),
                name='Queue Backlog (queued)',
                rule_type='queued_jobs',
                severity='warning',
                threshold=25,
                window_minutes=60,
                cooldown_minutes=30,
                notify_email=False,
                notify_emails=emails,
            ),
            OpsAlertRule(
                company_id=int(company_id),
                name='Worker Offline',
                rule_type='worker_offline',
                severity='danger',
                threshold=1,  # minimum workers online
                window_minutes=10,
                cooldown_minutes=10,
                notify_email=False,
                notify_emails=emails,
            ),
            OpsAlertRule(
                company_id=int(company_id),
                name='Slow Queries Spike',
                rule_type='slow_queries',
                severity='warning',
                threshold=10,  # count in window
                window_minutes=60,
                cooldown_minutes=30,
                notify_email=False,
                notify_emails=emails,
                settings_json={'slow_ms': 800},
            ),
        ]
        if _is_postgres():
            rules.append(
                OpsAlertRule(
                    company_id=int(company_id),
                    name='Waiting Locks',
                    rule_type='locks_waiting',
                    severity='warning',
                    threshold=1,
                    window_minutes=10,
                    cooldown_minutes=10,
                    notify_email=False,
                    notify_emails=emails,
                )
            )

        for r in rules:
            db.session.add(r)
        db.session.commit()
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass


def _smtp_configured() -> bool:
    return bool((os.getenv('SMTP_HOST') or '').strip())


def _send_alert_email(to_emails: str, subject: str, body: str) -> bool:
    if not to_emails:
        return False
    if not _smtp_configured():
        _LOG.info('alert_email_skipped_no_smtp', extra={'to': to_emails, 'subject': subject})
        return False
    try:
        from .mailer import send_email
        ok, _ = send_email(to_emails, subject, body)
        return bool(ok)
    except Exception:
        return False


def _count_failed_jobs(company_id: int, window_minutes: int) -> int:
    cutoff = _now() - timedelta(minutes=int(window_minutes or 60))
    try:
        return int(
            BackgroundJob.query.filter(
                BackgroundJob.company_id == int(company_id),
                BackgroundJob.status == 'failed',
                BackgroundJob.finished_at.isnot(None),
                BackgroundJob.finished_at >= cutoff,
            ).count()
        )
    except Exception:
        return 0


def _count_queued_jobs(company_id: int) -> int:
    try:
        return int(BackgroundJob.query.filter_by(company_id=int(company_id), status='queued').count())
    except Exception:
        return 0


def _count_slow_queries(company_id: int, window_minutes: int, slow_ms: int) -> int:
    cutoff = _now() - timedelta(minutes=int(window_minutes or 60))
    try:
        q = SlowQueryEvent.query.filter(
            SlowQueryEvent.company_id == int(company_id),
            SlowQueryEvent.created_at >= cutoff,
        )
        if int(slow_ms or 0) > 0:
            q = q.filter(SlowQueryEvent.duration_ms >= int(slow_ms))
        return int(q.count())
    except Exception:
        return 0


def _count_waiting_locks() -> int:
    if not _is_postgres():
        return 0
    try:
        r = db.session.execute(text('SELECT COUNT(*) FROM pg_locks WHERE NOT granted')).fetchone()
        return int(r[0] or 0) if r else 0
    except Exception:
        return 0


def evaluate_company_alerts(company_id: int, *, emit_email: bool = True) -> dict:
    """Evaluate rules and create events if needed.

    Returns a status dict suitable for UI.
    """

    ensure_default_rules(int(company_id))

    now = _now()
    try:
        rules = OpsAlertRule.query.filter_by(company_id=int(company_id)).order_by(OpsAlertRule.id.asc()).all()
    except Exception:
        rules = []

    # Worker online is global (single worker pool)
    stale_s = int(os.getenv('WORKER_STALE_SECONDS', '60') or '60')
    worker_online = _get_worker_online(stale_s)

    active = []
    rule_states = []

    for r in rules:
        try:
            if not r.is_enabled:
                rule_states.append({'id': int(r.id), 'active': False, 'metric': None, 'threshold': int(r.threshold or 0)})
                continue

            rt = (r.rule_type or '').strip().lower()
            metric = 0
            detail = {}

            if rt == 'failed_jobs':
                metric = _count_failed_jobs(company_id, int(r.window_minutes or 60))
                detail = {'window_minutes': int(r.window_minutes or 60)}
            elif rt == 'queued_jobs':
                metric = _count_queued_jobs(company_id)
            elif rt == 'worker_offline':
                # threshold is minimum online workers
                metric = worker_online
                detail = {'stale_seconds': stale_s}
            elif rt == 'slow_queries':
                slow_ms = 800
                try:
                    slow_ms = int((r.settings_json or {}).get('slow_ms') or 800)
                except Exception:
                    slow_ms = 800
                metric = _count_slow_queries(company_id, int(r.window_minutes or 60), slow_ms)
                detail = {'window_minutes': int(r.window_minutes or 60), 'slow_ms': int(slow_ms)}
            elif rt == 'locks_waiting':
                metric = _count_waiting_locks()
            else:
                metric = 0

            # Determine active
            thr = int(r.threshold or 0)
            is_active = False
            if rt == 'worker_offline':
                is_active = metric < max(0, thr)
            else:
                is_active = metric >= thr if thr > 0 else False

            rule_states.append({
                'id': int(r.id),
                'name': r.name or '',
                'rule_type': rt,
                'severity': (r.severity or 'warning'),
                'enabled': bool(r.is_enabled),
                'metric': int(metric),
                'threshold': thr,
                'window_minutes': int(r.window_minutes or 0),
                'cooldown_minutes': int(r.cooldown_minutes or 0),
                'notify_email': bool(r.notify_email),
                'notify_emails': r.notify_emails or '',
                'settings': r.settings_json or {},
                'detail': detail,
                'active': bool(is_active),
                'last_triggered_at': r.last_triggered_at.isoformat() if r.last_triggered_at else None,
            })

            if not is_active:
                continue

            active.append({
                'rule_id': int(r.id),
                'name': r.name or '',
                'severity': (r.severity or 'warning'),
                'metric': int(metric),
                'threshold': thr,
                'detail': detail,
            })

            # Cooldown check
            cooldown = int(r.cooldown_minutes or 0)
            if r.last_triggered_at and cooldown > 0:
                if (now - r.last_triggered_at) < timedelta(minutes=cooldown):
                    continue

            # Create event
            title = (r.name or 'Alert')[:160]
            msg = ''
            if rt == 'worker_offline':
                msg = f"Worker offline: online={metric} (min={thr})"
            elif rt == 'failed_jobs':
                msg = f"Failed jobs: {metric} in last {int(r.window_minutes or 60)}m (>= {thr})"
            elif rt == 'queued_jobs':
                msg = f"Queue backlog: queued={metric} (>= {thr})"
            elif rt == 'slow_queries':
                slow_ms = int((r.settings_json or {}).get('slow_ms') or 800)
                msg = f"Slow queries: {metric} in last {int(r.window_minutes or 60)}m (>= {thr}), slow_ms>={slow_ms}"
            elif rt == 'locks_waiting':
                msg = f"Waiting locks: {metric} (>= {thr})"
            else:
                msg = f"Triggered ({rt})"

            ev = OpsAlertEvent(
                company_id=int(company_id),
                rule_id=int(r.id),
                severity=(r.severity or 'warning'),
                title=title,
                message=msg[:500],
                payload_json={'metric': int(metric), 'threshold': thr, 'detail': detail, 'rule_type': rt},
            )
            db.session.add(ev)
            r.last_triggered_at = now
            db.session.commit()

            # Email notification (best-effort)
            if emit_email and bool(r.notify_email):
                emails = (r.notify_emails or '').strip() or (os.getenv('OPS_ALERT_DEFAULT_EMAILS') or '').strip()
                if emails:
                    subj = f"[Ops Alert] {title}"
                    body = f"{msg}\n\nCompany ID: {company_id}\nTime: {now.isoformat()}Z\n\nOpen Ops Center: /ops"
                    _send_alert_email(emails, subj, body)

        except Exception:
            try:
                db.session.rollback()
            except Exception:
                pass
            continue

    # Recent events
    events = []
    try:
        rows = OpsAlertEvent.query.filter_by(company_id=int(company_id)).order_by(OpsAlertEvent.id.desc()).limit(100).all()
        for e in rows:
            events.append({
                'id': int(e.id),
                'rule_id': int(e.rule_id or 0) or None,
                'created_at': e.created_at.isoformat() if e.created_at else None,
                'severity': e.severity or 'warning',
                'title': e.title or '',
                'message': e.message or '',
                'acknowledged_at': e.acknowledged_at.isoformat() if e.acknowledged_at else None,
                'acknowledged_by_user_id': int(e.acknowledged_by_user_id or 0) or None,
                'payload': e.payload_json or {},
            })
    except Exception:
        events = []

    return {
        'company_id': int(company_id),
        'worker_online': int(worker_online),
        'rules': rule_states,
        'active': active,
        'events': events,
    }


def scan_all_companies(*, emit_email: bool = True) -> int:
    """Evaluate alerts for all companies that have rules."""
    try:
        cids = [int(r[0]) for r in db.session.execute(text('SELECT DISTINCT company_id FROM ops_alert_rule')).fetchall() if r and r[0]]
    except Exception:
        cids = []

    n = 0
    for cid in cids:
        try:
            evaluate_company_alerts(int(cid), emit_email=emit_email)
            n += 1
        except Exception:
            continue
    return int(n)

