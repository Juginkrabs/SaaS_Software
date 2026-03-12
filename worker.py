"""Background worker (DB-backed queue).

Run alongside the web process when ASYNC_PROCESSING=1.

Example:
  # Windows (PowerShell)
  $env:ASYNC_PROCESSING="1"; python worker.py

  # Linux/Mac
  ASYNC_PROCESSING=1 python worker.py

This worker processes lightweight jobs stored in the database.
"""

from __future__ import annotations

import os
import time
import socket
import logging
from datetime import datetime, timedelta

from saas import create_app
from saas.extensions import db
from saas.models import BackgroundJob, User, WorkerHeartbeat


WORKER_ID = (os.getenv('WORKER_ID') or '').strip() or f"{socket.gethostname()}:{os.getpid()}"
POLL_SECONDS = float(os.getenv('WORKER_POLL_SECONDS', '1.0') or '1.0')
CLAIM_SECONDS = int(os.getenv('WORKER_CLAIM_SECONDS', '60') or '60')
HEARTBEAT_SECONDS = float(os.getenv('WORKER_HEARTBEAT_SECONDS', '15') or '15')
OPS_ALERT_SCAN_SECONDS = float(os.getenv('OPS_ALERT_SCAN_SECONDS', '60') or '60')
DIGEST_SCAN_SECONDS = float(os.getenv('DIGEST_SCAN_SECONDS', '300') or '300')


def _now() -> datetime:
    return datetime.utcnow()


def _claim_next_job() -> BackgroundJob | None:
    """Claim a queued job (best-effort)."""
    # NOTE: This is intentionally simple. For higher throughput use SELECT ... FOR UPDATE on Postgres.
    now = _now()
    try:
        dialect = (db.session.bind.dialect.name or '').lower()
    except Exception:
        dialect = ''

    q = BackgroundJob.query.filter(BackgroundJob.status == 'queued')
    q = q.filter((BackgroundJob.next_run_at.is_(None)) | (BackgroundJob.next_run_at <= now))
    q = q.order_by(BackgroundJob.created_at.asc())

    # Postgres: avoid races with SKIP LOCKED
    try:
        if dialect.startswith('postgres'):
            q = q.with_for_update(skip_locked=True)
    except Exception:
        pass

    job = q.first()
    if not job:
        return None

    # Claim
    try:
        job.status = 'running'
        job.locked_by = WORKER_ID
        job.locked_at = now
        job.started_at = now
        job.attempts = int(job.attempts or 0) + 1
        job.message = 'running'
        db.session.commit()
        return job
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass
        return None


def _heartbeat():
    """Update worker heartbeat (UPSERT)."""
    now = _now()
    try:
        hb = WorkerHeartbeat.query.filter_by(worker_id=WORKER_ID).first()
        if not hb:
            hb = WorkerHeartbeat(worker_id=WORKER_ID)
            db.session.add(hb)
        hb.worker_id = WORKER_ID
        hb.hostname = socket.gethostname()
        hb.pid = os.getpid()
        if not hb.started_at:
            hb.started_at = now
        hb.last_seen_at = now
        hb.meta_json = {
            'db': str(os.getenv('DATABASE_URL') or ''),
            'poll_seconds': POLL_SECONDS,
            'claim_seconds': CLAIM_SECONDS,
            'async_processing': str(os.getenv('ASYNC_PROCESSING') or ''),
        }
        db.session.commit()
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass


def _finish(job: BackgroundJob, ok: bool, message: str, result: dict | None = None):
    job.finished_at = _now()
    job.progress = 100 if ok else int(job.progress or 0)
    job.message = (message or '')[:255]
    job.result_json = result or None
    job.status = 'succeeded' if ok else 'failed'
    try:
        db.session.commit()
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass


def _retry(job: BackgroundJob, message: str):
    # exponential-ish backoff
    delay = min(300, 3 * (2 ** max(0, int(job.attempts or 1) - 1)))
    job.status = 'queued'
    job.message = (message or '')[:255]
    job.next_run_at = _now() + timedelta(seconds=delay)
    job.locked_by = ''
    job.locked_at = None
    try:
        db.session.commit()
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass


def _process_receipt_analyze(job: BackgroundJob):
    payload = job.payload_json or {}
    item_id = int(payload.get('item_id') or 0)
    overwrite = bool(payload.get('overwrite') or False)
    user_id = int(job.user_id or 0)
    company_id = int(job.company_id or 0)
    u = User.query.filter_by(id=user_id).first()
    if not u:
        _finish(job, False, 'user_missing')
        return

    try:
        job.progress = 15
        job.message = 'loading'
        db.session.commit()
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass

    # Use the same analyze logic as the API, but without the client waiting.
    # We run within a request context so GoBD audit can capture company/user agent best-effort.
    from flask import session
    from saas.routes_api import _receipt_inbox_do_analyze  # noqa: WPS433 (import inside)

    with job_app.test_request_context('/'):
        try:
            session['active_company_id'] = company_id
        except Exception:
            pass
        res = _receipt_inbox_do_analyze(u, company_id, item_id, overwrite=overwrite)

    try:
        job.progress = 95
        job.message = 'finalizing'
        db.session.commit()
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass
    _finish(job, True, 'done', result=res or {})


def _process_automation_scan(job: BackgroundJob):
    """Run reminder rules and create tasks (best-effort, capped).

    This mirrors the /api/automation/reminders/run_now endpoint, but runs offline.
    """
    from flask import session
    from saas.models import (
        AutomationReminderRule, AutomationRunLog,
        WorkspaceTask, OpenItem, ReceiptInboxItem, User,
    )

    payload = job.payload_json or {}
    user_id = int(job.user_id or 0)
    company_id = int(job.company_id or 0)
    u = User.query.filter_by(id=user_id).first()
    if not u:
        _finish(job, False, 'user_missing')
        return

    now = _now()
    today = datetime.utcnow().date()

    with job_app.test_request_context('/'):
        try:
            session['active_company_id'] = company_id
        except Exception:
            pass

        rules = AutomationReminderRule.query.filter_by(user_id=user_id, company_id=company_id, enabled=True).all()
        if not rules:
            db.session.add(AutomationRunLog(user_id=user_id, company_id=company_id, kind='reminder_scan', ok=True, message='no_rules', result_json={'created': 0}))
            db.session.commit()
            _finish(job, True, 'no_rules', result={'created': 0})
            return

        existing_oi_task_ids = {
            x[0] for x in db.session.query(WorkspaceTask.open_item_id)
            .filter(WorkspaceTask.user_id == user_id)
            .filter((WorkspaceTask.company_id == company_id) | (WorkspaceTask.company_id.is_(None)))
            .filter(WorkspaceTask.open_item_id.isnot(None), WorkspaceTask.status.in_(['open','planned','in_progress','waiting']))
            .all()
            if x and x[0]
        }

        created = 0
        details = []

        for r in rules:
            # cooldown
            try:
                cd = int(r.cooldown_hours or 0)
                if r.last_fired_at and cd > 0 and (now - r.last_fired_at) < timedelta(hours=cd):
                    continue
            except Exception:
                pass

            trig = (r.trigger_type or '').strip()
            days = 0
            try:
                days = int((r.trigger_params or {}).get('days') or 0)
            except Exception:
                days = 0

            act = r.action_params or {}
            t_title = (act.get('title') or 'Reminder')[:160]
            t_owner = (act.get('owner_role') or '')[:120]

            local_created = 0

            if trig in ('open_items_due_in_days', 'open_items_overdue_days'):
                if trig == 'open_items_due_in_days':
                    start = today
                    end = today + timedelta(days=max(0, days))
                else:
                    start = None
                    end = today - timedelta(days=max(0, days))

                q = OpenItem.query.filter_by(user_id=user_id, company_id=company_id, status='open').filter(OpenItem.due_date.isnot(None))
                if start:
                    q = q.filter(OpenItem.due_date >= start)
                if end:
                    q = q.filter(OpenItem.due_date <= end)

                rows = q.order_by(OpenItem.due_date.asc()).limit(200).all()
                for oi in rows:
                    if int(oi.id) in existing_oi_task_ids:
                        continue
                    title = t_title
                    if 'OPOS' not in title and (oi.doc_no or ''):
                        title = f"{t_title} · {oi.doc_no}"
                    db.session.add(WorkspaceTask(
                        user_id=user_id,
                        company_id=company_id,
                        title=title[:200],
                        task_type='reminder' if trig == 'open_items_due_in_days' else 'dunning',
                        source_module='automation',
                        entity_label=((oi.partner_name or '').strip() or (oi.doc_no or f"OP-{oi.id}"))[:180],
                        customer_id=oi.customer_id,
                        open_item_id=oi.id,
                        status='open',
                        priority=('hoch' if trig == 'open_items_overdue_days' else 'mittel'),
                        owner_role=t_owner or 'Backoffice',
                        channel='In-App',
                        due_date=oi.due_date,
                        notes=f"Worker Auto-Reminder Rule #{r.id} ({trig}, days={days})",
                    ))
                    existing_oi_task_ids.add(int(oi.id))
                    local_created += 1
                    created += 1
                    if created >= 80:
                        break

            elif trig == 'receipts_inbox_older_than_days':
                cut = now - timedelta(days=max(0, days))
                rows = ReceiptInboxItem.query.filter_by(user_id=user_id, company_id=company_id).filter(
                    ReceiptInboxItem.status.in_(['new','analyzed']),
                    ReceiptInboxItem.created_at <= cut,
                ).limit(500).all()
                if rows:
                    db.session.add(WorkspaceTask(
                        user_id=user_id,
                        company_id=company_id,
                        title=(f"{t_title} · {len(rows)} Belege")[:200],
                        task_type='todo',
                        source_module='automation',
                        entity_label='Beleg-Inbox'[:180],
                        status='open',
                        priority='mittel',
                        owner_role=t_owner or 'Backoffice',
                        channel='In-App',
                        due_date=today,
                        notes=f"Worker Auto-Reminder Rule #{r.id} (receipts older than {days}d)",
                    ))
                    local_created += 1
                    created += 1

            if local_created > 0:
                try:
                    r.last_fired_at = now
                except Exception:
                    pass
                details.append({'rule_id': int(r.id), 'trigger': trig, 'created': int(local_created)})

            if created >= 80:
                break

        db.session.commit()

        try:
            db.session.add(AutomationRunLog(user_id=user_id, company_id=company_id, kind='reminder_scan', ok=True, message='done', result_json={'created': created, 'details': details}))
            db.session.commit()
        except Exception:
            try:
                db.session.rollback()
            except Exception:
                pass



    # Also scan project budget thresholds and create alert tasks (best-effort, capped)
    try:
        from saas.routes_api import _scan_project_budget_alerts  # noqa: WPS433
        res = _scan_project_budget_alerts(user_id, company_id, cap=40)
        try:
            details.append({'rule_id': 0, 'trigger': 'project_budget_alerts', 'created': int((res or {}).get('created') or 0)})
        except Exception:
            pass
    except Exception:
        pass

    _finish(job, True, 'done', result={'created': created, 'details': details})


def _process_recurring_due(job: BackgroundJob):
    """Run due recurring rules (income + expenses) up to today (safety capped)."""
    from flask import session
    from saas.models import RecurringIncomeRule, RecurringExpenseRule, Expense, ExpenseWorkflowEvent, User
    from saas.routes_api import _rrule_next_date, _create_income_entry_from_rule, _create_invoice_from_rule  # noqa: WPS433

    user_id = int(job.user_id or 0)
    company_id = int(job.company_id or 0)
    u = User.query.filter_by(id=user_id).first()
    if not u:
        _finish(job, False, 'user_missing')
        return

    today = datetime.utcnow().date()

    created_invoices = 0
    created_incomes = 0
    created_expenses = 0
    touched = 0

    with job_app.test_request_context('/'):
        try:
            session['active_company_id'] = company_id
        except Exception:
            pass

        # Income rules
        rules = RecurringIncomeRule.query.filter_by(user_id=user_id, company_id=company_id, active=True).all()
        for r in rules:
            nd = r.next_run_date or today
            steps = 0
            while nd <= today and steps < 24:
                if (r.mode or 'invoice') == 'income':
                    _create_income_entry_from_rule(company_id, r, run_date=nd)
                    created_incomes += 1
                else:
                    _create_invoice_from_rule(company_id, r, run_date=nd)
                    created_invoices += 1
                nd = _rrule_next_date(r.rrule, nd)
                steps += 1
                touched += 1
            r.next_run_date = nd
            if steps > 0:
                r.last_run_at = datetime.utcnow()

        # Expense rules
        erules = RecurringExpenseRule.query.filter_by(user_id=user_id, company_id=company_id, active=True).all()
        for r in erules:
            nd = r.next_run_date or today
            steps = 0
            while nd <= today and steps < 24:
                gross = float(r.amount_gross or 0.0)
                net = gross / (1 + (float(r.vat_rate or 0.0) / 100.0)) if float(r.vat_rate or 0.0) > 0 else gross
                vat = gross - net
                e = Expense(
                    user_id=user_id,
                    company_id=company_id,
                    supplier_name=(r.supplier_name or r.name or 'Abo')[:120],
                    invoice_number='',
                    invoice_date=nd,
                    net_amount=round(net, 2),
                    vat_amount=round(vat, 2),
                    gross_amount=round(gross, 2),
                    vat_rate=float(r.vat_rate or 0.0),
                    input_vat_deductible=True,
                    paid=False,
                    status='draft',
                    category=r.category,
                    description=f"Wiederkehrend: {r.name}".strip()[:255],
                    payment_method=r.payment_method,
                    currency='EUR',
                )
                db.session.add(e)
                db.session.flush()
                db.session.add(ExpenseWorkflowEvent(expense_id=e.id, actor=(getattr(u, 'email', '') or '')[:255], action='create_from_recurring', note=f'rule:{r.id}'))
                created_expenses += 1

                nd = _rrule_next_date(r.rrule, nd)
                steps += 1
                touched += 1

            r.next_run_date = nd

        db.session.commit()

    _finish(job, True, 'done', result={'created_invoices': created_invoices, 'created_incomes': created_incomes, 'created_expenses': created_expenses, 'touched': touched})



def _process_report_digest(job: BackgroundJob):
    """Generate a portfolio digest PDF (daily/weekly) and optionally email it."""
    from flask import session
    from saas.models import User
    from saas.digests import generate_and_store_digest

    payload = job.payload_json or {}
    user_id = int(job.user_id or 0)
    company_id = int(job.company_id or 0)
    kind = (payload.get('digest_kind') or 'daily').strip().lower()
    send_email_enabled = bool(payload.get('send_email') or False)

    u = User.query.filter_by(id=user_id).first()
    if not u:
        _finish(job, False, 'user_missing')
        return

    # run within request context to allow url_for for download links
    with job_app.test_request_context('/'):
        try:
            session['active_company_id'] = company_id
        except Exception:
            pass
        res = generate_and_store_digest(user=u, company_id=int(company_id), kind=kind, force=True, send_email_enabled=send_email_enabled)

    if not res.ok:
        _finish(job, False, res.error or 'digest_failed')
        return

    _finish(job, True, 'done', result={
        'digest_id': int(res.digest_id or 0),
        'document_id': int(res.document_id or 0),
        'document_version_id': int(res.version_id or 0),
        'download_url': res.download_url or '',
        'email_status': res.email_status or '',
        'error': res.error or '',
        'summary': res.summary or {},
    })


def _process(job: BackgroundJob):
    kind = (job.kind or '').strip().lower()
    if kind == 'receipt_analyze':
        _process_receipt_analyze(job)
        return
    if kind == 'automation_scan':
        _process_automation_scan(job)
        return
    if kind == 'recurring_due':
        _process_recurring_due(job)
        return
    if kind == 'report_digest':
        _process_report_digest(job)
        return

    _finish(job, False, f'unknown_kind:{kind}')



def main():
    global job_app
    job_app = create_app()

    lg = logging.getLogger('worker')
    lg.info('worker_start', extra={'worker_id': WORKER_ID, 'db': job_app.config.get('SQLALCHEMY_DATABASE_URI'), 'async': os.getenv('ASYNC_PROCESSING','0')})

    last_hb = 0.0
    last_alert_scan = 0.0
    last_digest_scan = 0.0

    while True:
        try:
            with job_app.app_context():
                # Heartbeat
                try:
                    now_ts = time.time()
                    if (now_ts - last_hb) >= HEARTBEAT_SECONDS:
                        _heartbeat()
                        last_hb = now_ts

                    # Enterprise++: periodic Ops alert scan (best-effort)
                    try:
                        if OPS_ALERT_SCAN_SECONDS > 0 and (now_ts - last_alert_scan) >= OPS_ALERT_SCAN_SECONDS:
                            from saas.ops_alerts import scan_all_companies
                            n = scan_all_companies(emit_email=True)
                            lg.info('ops_alert_scan', extra={'companies': int(n)})
                            last_alert_scan = now_ts
                    except Exception:
                        pass

                        # Portfolio digest scheduler (daily/weekly)
                        try:
                            if DIGEST_SCAN_SECONDS > 0 and (now_ts - last_digest_scan) >= DIGEST_SCAN_SECONDS:
                                from saas.digests import queue_due_digests
                                n = queue_due_digests(cap=80)
                                lg.info('digest_scan', extra={'queued': int(n)})
                                last_digest_scan = now_ts
                        except Exception:
                            pass
                except Exception:
                    pass

                # Skip not-due jobs
                now = _now()
                BackgroundJob.query.filter(
                    BackgroundJob.status == 'queued',
                    BackgroundJob.next_run_at.isnot(None),
                    BackgroundJob.next_run_at > now,
                ).update({'status': 'queued'})
                db.session.commit()

                job = _claim_next_job()
                if not job:
                    time.sleep(POLL_SECONDS)
                    continue
                try:
                    _process(job)
                except Exception as e:
                    # Retry unless attempts exceeded
                    try:
                        if int(job.attempts or 0) >= int(job.max_attempts or 3):
                            _finish(job, False, f'failed:{e}')
                        else:
                            _retry(job, f'retry:{e}')
                    except Exception:
                        try:
                            db.session.rollback()
                        except Exception:
                            pass
        except KeyboardInterrupt:
            lg.info('worker_stop', extra={'worker_id': WORKER_ID})
            return
        except Exception:
            time.sleep(2.0)


if __name__ == '__main__':
    main()
