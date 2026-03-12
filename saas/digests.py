"""Portfolio digests (Daily/Weekly) + PDF generation.

Designed to work in two modes:
- Synchronous (API): generate PDF and (optionally) send email immediately.
- Asynchronous (Worker): background job kind 'report_digest'.

We intentionally store PDFs as Document + DocumentVersion so they can be downloaded
through the existing GoBD-safe document download route.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, date, timedelta
import hashlib
import io
import os

from flask import current_app, url_for
from werkzeug.utils import secure_filename

from .extensions import db
from .mailer import send_email


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _store_bytes_for_user(user_id: int, raw: bytes, original_name: str) -> tuple[str, int]:
    """Store bytes under UPLOAD_FOLDER and return (stored_filename, size_bytes)."""
    original_name = secure_filename(original_name or "file") or "file"
    stamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    stored = f"{user_id}_digest_{stamp}_{original_name}"
    folder = current_app.config.get("UPLOAD_FOLDER") or "uploads"
    try:
        os.makedirs(folder, exist_ok=True)
    except Exception:
        pass
    path = os.path.join(folder, stored)
    with open(path, "wb") as f:
        f.write(raw)
    return stored, len(raw)


def _portfolio_overview(user_id: int, company_id: int, *, status: str = 'active') -> list[dict]:
    """Compute portfolio overview similar to /api/work/projects/report_overview."""
    from .models import Project, ProjectMeta, TimeEntry, WorkspaceTask, ProjectMilestone

    projects = Project.query.filter_by(company_id=company_id)
    if status == 'active':
        projects = projects.filter(Project.active.is_(True))
    elif status == 'archived':
        projects = projects.filter(Project.active.is_(False))
    projects = projects.order_by(Project.active.desc(), Project.created_at.desc()).limit(800).all()

    trows = TimeEntry.query.filter(
        TimeEntry.user_id == user_id,
        (TimeEntry.company_id == company_id) | (TimeEntry.company_id.is_(None)),
        TimeEntry.project_id.isnot(None),
    ).order_by(TimeEntry.created_at.desc()).limit(20000).all()

    agg = {}
    for e in trows:
        pid = int(e.project_id or 0)
        if pid <= 0:
            continue
        if e.start_at and not e.end_at:
            continue
        dm = int(e.duration_min or 0)
        if dm <= 0:
            continue
        if pid not in agg:
            agg[pid] = {'min': 0, 'net': 0.0, 'unbilled_net': 0.0}
        agg[pid]['min'] += dm
        agg[pid]['net'] += float(e.amount_net or 0.0)
        if (int(e.invoice_id or 0) <= 0) and ((e.status or 'draft') != 'billed'):
            agg[pid]['unbilled_net'] += float(e.amount_net or 0.0)

    ms = ProjectMilestone.query.filter_by(company_id=company_id).order_by(ProjectMilestone.due_date.asc().nulls_last()).limit(8000).all()
    ms_count = {}
    today = datetime.utcnow().date()
    for m in ms:
        pid = int(m.project_id or 0)
        if pid <= 0:
            continue
        if pid not in ms_count:
            ms_count[pid] = {'open': 0, 'done': 0, 'overdue': 0}
        st = (m.status or 'planned')
        if st in ('planned','in_progress'):
            ms_count[pid]['open'] += 1
            if m.due_date and m.due_date < today:
                ms_count[pid]['overdue'] += 1
        elif st == 'done':
            ms_count[pid]['done'] += 1

    tasks = WorkspaceTask.query.filter(
        WorkspaceTask.user_id == user_id,
        (WorkspaceTask.company_id == company_id) | (WorkspaceTask.company_id.is_(None)),
        WorkspaceTask.status.in_(['open','planned','in_progress','waiting'])
    ).order_by(WorkspaceTask.updated_at.desc().nulls_last()).limit(3500).all()

    # tasks are scoped by meta json in notes (best-effort)
    from .routes_api import _task_json_meta, _safe_int  # reuse existing helper

    task_open = {}
    for t in tasks:
        try:
            m = _task_json_meta(t)
            pid = _safe_int(m.get('project_id'), 0)
            if pid:
                task_open[pid] = int(task_open.get(pid, 0)) + 1
        except Exception:
            continue

    out: list[dict] = []
    for p in projects:
        lbl = (f"{(p.code or '').strip()} · " if (p.code or '').strip() else '') + (p.name or '').strip()
        pm = ProjectMeta.query.filter_by(company_id=company_id, project_id=p.id).first()
        meta = pm.data_json if (pm and isinstance(pm.data_json, dict)) else {}
        cur = ((meta or {}).get('currency') or 'EUR').strip().upper()[:10] or 'EUR'

        used_h = round(float((agg.get(int(p.id), {}) or {}).get('min', 0)) / 60.0, 2)
        earned_net = round(float((agg.get(int(p.id), {}) or {}).get('net', 0.0)), 2)
        unbilled_net = round(float((agg.get(int(p.id), {}) or {}).get('unbilled_net', 0.0)), 2)

        try:
            budget_h = float((meta or {}).get('budget_hours') or 0.0)
        except Exception:
            budget_h = 0.0
        try:
            budget_n = float((meta or {}).get('budget_net') or 0.0)
        except Exception:
            budget_n = 0.0
        try:
            fixed_fee = float((meta or {}).get('fixed_fee_net') or 0.0)
        except Exception:
            fixed_fee = 0.0
        billing_mode = ((meta or {}).get('billing_mode') or 'tm').strip().lower()
        if billing_mode == 'fixed' and fixed_fee > 0:
            budget_n = fixed_fee

        pct_h = round((used_h / budget_h) * 100.0, 1) if budget_h > 0 else 0.0
        pct_n = round((earned_net / budget_n) * 100.0, 1) if budget_n > 0 else 0.0

        alerts = 0
        try:
            alert_pct = float((meta or {}).get('budget_alert_pct') or 80.0)
        except Exception:
            alert_pct = 80.0
        mode = ((meta or {}).get('budget_alert_mode') or 'both').strip().lower()
        if budget_h > 0 and mode in ('hours','both') and pct_h >= alert_pct:
            alerts += 1
        if budget_n > 0 and mode in ('net','both') and pct_n >= alert_pct:
            alerts += 1
        if (ms_count.get(int(p.id), {}) or {}).get('overdue', 0) > 0:
            alerts += 1

        out.append({
            'project_id': int(p.id),
            'label': lbl,
            'active': bool(p.active),
            'currency': cur,
            'used_hours': used_h,
            'earned_net': earned_net,
            'unbilled_net': unbilled_net,
            'budget_hours': round(budget_h, 2),
            'budget_net': round(budget_n, 2),
            'pct_hours': pct_h,
            'pct_net': pct_n,
            'open_tasks': int(task_open.get(int(p.id), 0) or 0),
            'milestones_open': int((ms_count.get(int(p.id), {}) or {}).get('open', 0) or 0),
            'milestones_overdue': int((ms_count.get(int(p.id), {}) or {}).get('overdue', 0) or 0),
            'alerts': int(alerts),
        })

    return out


@dataclass
class DigestResult:
    ok: bool
    digest_id: int = 0
    document_id: int = 0
    version_id: int = 0
    download_url: str = ''
    email_status: str = ''
    error: str = ''
    summary: dict | None = None


def _money(v: float, cur: str) -> str:
    try:
        s = f"{float(v or 0.0):,.2f} {cur}".replace(',', 'X').replace('.', ',').replace('X','.')
        return s
    except Exception:
        return f"0,00 {cur}"


def build_portfolio_digest_pdf(*, user_email: str, company_label: str, kind: str, rows: list[dict], generated_at: datetime) -> bytes:
    """Create a simple PDF digest."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import simpleSplit

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4

    def draw(x, y, s, size=10, bold=False):
        c.setFont('Helvetica-Bold' if bold else 'Helvetica', size)
        c.drawString(x, y, s)

    y = h - 20*mm
    draw(20*mm, y, 'Portfolio Digest', 16, bold=True)
    y -= 6*mm
    draw(20*mm, y, f"{company_label}"[:90], 11, bold=True)
    y -= 4*mm
    draw(20*mm, y, f"Typ: {kind.upper()} · Erstellt: {generated_at.strftime('%d.%m.%Y %H:%M UTC')} · Empfänger: {user_email}", 8)

    y -= 10*mm
    draw(20*mm, y, 'Top Alerts', 12, bold=True)
    y -= 5*mm

    alert_rows = sorted([r for r in rows if int(r.get('alerts') or 0) > 0], key=lambda r: int(r.get('alerts') or 0), reverse=True)[:12]
    if not alert_rows:
        draw(20*mm, y, 'Keine Alerts in der aktuellen Übersicht.', 9)
        y -= 5*mm
    else:
        for r in alert_rows:
            line = f"({int(r.get('alerts') or 0)}) {r.get('label') or ''} · Budget% h {float(r.get('pct_hours') or 0.0):.0f}% · Budget% Netto {float(r.get('pct_net') or 0.0):.0f}% · MS overdue {int(r.get('milestones_overdue') or 0)}"
            for part in simpleSplit(line, 'Helvetica', 9, 170*mm):
                draw(20*mm, y, part, 9)
                y -= 4.2*mm
                if y < 25*mm:
                    c.showPage(); y = h - 20*mm

    y -= 4*mm
    draw(20*mm, y, 'Top Unbilled', 12, bold=True)
    y -= 5*mm

    unb = sorted(rows, key=lambda r: float(r.get('unbilled_net') or 0.0), reverse=True)[:12]
    for r in unb:
        cur = r.get('currency') or 'EUR'
        line = f"{_money(float(r.get('unbilled_net') or 0.0), cur)} · {r.get('label') or ''}"
        for part in simpleSplit(line, 'Helvetica', 9, 170*mm):
            draw(20*mm, y, part, 9)
            y -= 4.2*mm
            if y < 25*mm:
                c.showPage(); y = h - 20*mm

    y -= 4*mm
    draw(20*mm, y, 'Overdue Meilensteine', 12, bold=True)
    y -= 5*mm

    od = [r for r in rows if int(r.get('milestones_overdue') or 0) > 0]
    od = sorted(od, key=lambda r: int(r.get('milestones_overdue') or 0), reverse=True)[:12]
    if not od:
        draw(20*mm, y, 'Keine überfälligen Meilensteine.', 9)
        y -= 5*mm
    else:
        for r in od:
            line = f"{int(r.get('milestones_overdue') or 0)} overdue · {r.get('label') or ''}"
            draw(20*mm, y, line[:120], 9)
            y -= 4.2*mm
            if y < 25*mm:
                c.showPage(); y = h - 20*mm

    c.showPage()
    c.save()
    buf.seek(0)
    return buf.read()


def generate_and_store_digest(*, user, company_id: int, kind: str, force: bool = True, send_email_enabled: bool = False) -> DigestResult:
    """Generate digest PDF, store as Document+Version, create ReportDigest row, optionally send email."""
    from .models import Company, Document, DocumentVersion, ReportDigest, ReportDigestState, OutboxEmail

    now = datetime.utcnow()
    kind = (kind or 'daily').strip().lower()
    if kind not in ('daily','weekly','manual'):
        kind = 'manual'

    # Determine period
    if kind == 'weekly':
        period_end = now.date()
        period_start = period_end - timedelta(days=7)
    else:
        period_end = now.date()
        period_start = period_end - timedelta(days=1)

    comp = Company.query.filter_by(id=company_id).first() if company_id else None
    company_label = (getattr(comp, 'name', '') or '').strip() or f"Company #{company_id}"

    rows = _portfolio_overview(int(user.id), int(company_id), status='active')

    pdf_bytes = build_portfolio_digest_pdf(
        user_email=(getattr(user, 'email', '') or ''),
        company_label=company_label,
        kind=kind,
        rows=rows,
        generated_at=now,
    )

    title = f"{kind.capitalize()} Digest · {company_label} · {period_end.isoformat()}"[:200]
    doc = Document(
        user_id=int(user.id),
        company_id=int(company_id) if company_id else None,
        title=title,
        doc_type='Report',
        partner_name='',
        doc_date=period_end,
        total_gross=0.0,
        currency='EUR',
        locked=True,
    )
    db.session.add(doc)
    db.session.commit()

    stored, size_b = _store_bytes_for_user(int(user.id), pdf_bytes, f"digest_{kind}_{period_end.isoformat()}.pdf")
    sha = _sha256_bytes(pdf_bytes)

    ver = DocumentVersion(
        document_id=int(doc.id),
        version_no=1,
        original_filename=f"digest_{kind}_{period_end.isoformat()}.pdf",
        stored_filename=stored,
        mime_type='application/pdf',
        size_bytes=int(size_b or 0),
        sha256=sha,
        is_current=True,
        note=f"generated:{kind}",
    )
    db.session.add(ver)
    db.session.commit()

    # Download URL (only works for logged-in users)
    try:
        dl = url_for('main.document_version_download', version_id=int(ver.id))
    except Exception:
        dl = ''

    digest = ReportDigest(
        user_id=int(user.id),
        company_id=int(company_id) if company_id else None,
        kind=kind,
        period_start=period_start,
        period_end=period_end,
        document_id=int(doc.id),
        document_version_id=int(ver.id),
        email_to=(getattr(user, 'email', '') or '')[:255],
        email_status='skipped',
        error='',
    )
    db.session.add(digest)

    # Update state to avoid duplicates (for scheduled sends)
    try:
        if kind in ('daily','weekly'):
            st = ReportDigestState.query.filter_by(user_id=int(user.id), company_id=int(company_id) if company_id else None, kind=kind).first()
            if not st:
                st = ReportDigestState(user_id=int(user.id), company_id=int(company_id) if company_id else None, kind=kind)
                db.session.add(st)
            st.last_sent_at = now
    except Exception:
        pass

    db.session.commit()

    # Email (best-effort)
    email_status = 'skipped'
    err = ''
    if send_email_enabled and (getattr(user, 'email', '') or '').strip():
        subject = f"{kind.capitalize()} Digest · {company_label}"
        # Short text summary + link hint
        top_alerts = sorted([r for r in rows if int(r.get('alerts') or 0) > 0], key=lambda r: int(r.get('alerts') or 0), reverse=True)[:5]
        top_unb = sorted(rows, key=lambda r: float(r.get('unbilled_net') or 0.0), reverse=True)[:5]

        body_lines = [
            f"{kind.capitalize()} Digest für {company_label}",
            f"Zeitraum: {period_start.isoformat()} – {period_end.isoformat()} (UTC)",
            "",
            "Top Alerts:",
        ]
        if top_alerts:
            for r in top_alerts:
                body_lines.append(f"- ({int(r.get('alerts') or 0)}) {r.get('label')}")
        else:
            body_lines.append("- Keine")

        body_lines.append("")
        body_lines.append("Top Unbilled:")
        for r in top_unb:
            cur = r.get('currency') or 'EUR'
            body_lines.append(f"- {_money(float(r.get('unbilled_net') or 0.0), cur)} · {r.get('label')}")

        body_lines.append("")
        body_lines.append("PDF wurde im System gespeichert (Dokumente).")
        if dl:
            body_lines.append(f"Download (Login nötig): {dl}")

        body = "\n".join(body_lines)
        ok, reason = send_email((getattr(user, 'email', '') or '').strip(), subject, body)
        email_status = 'sent' if ok else 'failed'
        err = '' if ok else (reason or 'send_failed')

        try:
            db.session.add(OutboxEmail(
                user_id=int(user.id),
                company_id=int(company_id) if company_id else None,
                to_email=(getattr(user, 'email', '') or '').strip()[:255],
                subject=subject[:255],
                body=body,
                status=email_status,
                last_error=err[:255],
                meta_json={'digest_id': int(digest.id), 'document_id': int(doc.id), 'document_version_id': int(ver.id)},
                sent_at=(now if ok else None),
            ))
            db.session.commit()
        except Exception:
            try:
                db.session.rollback()
            except Exception:
                pass

    try:
        digest.email_status = email_status
        digest.error = (err or '')[:255]
        db.session.commit()
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass

    summary = {
        'projects': len(rows),
        'alerts_projects': len([r for r in rows if int(r.get('alerts') or 0) > 0]),
        'overdue_milestones_projects': len([r for r in rows if int(r.get('milestones_overdue') or 0) > 0]),
        'top_unbilled': [
            {'project_id': int(r.get('project_id') or 0), 'label': r.get('label') or '', 'unbilled_net': float(r.get('unbilled_net') or 0.0), 'currency': r.get('currency') or 'EUR'}
            for r in sorted(rows, key=lambda x: float(x.get('unbilled_net') or 0.0), reverse=True)[:5]
        ]
    }

    return DigestResult(
        ok=True,
        digest_id=int(digest.id),
        document_id=int(doc.id),
        version_id=int(ver.id),
        download_url=dl,
        email_status=email_status,
        error=err,
        summary=summary,
    )


def queue_due_digests(*, cap: int = 60) -> int:
    """Scan notification settings and queue report_digest jobs if due."""
    from .models import NotificationSetting, ReportDigestState, BackgroundJob

    now = datetime.utcnow()
    today = now.date()
    iso_year, iso_week, _ = today.isocalendar()

    queued = 0

    settings = NotificationSetting.query.filter(NotificationSetting.daily_digest.is_(True) | NotificationSetting.weekly_digest.is_(True)).limit(1500).all()

    for s in settings:
        if queued >= cap:
            break
        user_id = int(s.user_id or 0)
        company_id = int(s.company_id or 0)
        if not user_id or not company_id:
            continue

        # Only run after 06:00 UTC to avoid early-night duplicates
        if now.hour < 6:
            continue

        def is_due(kind: str) -> bool:
            st = ReportDigestState.query.filter_by(user_id=user_id, company_id=company_id, kind=kind).first()
            if not st or not st.last_sent_at:
                return True
            last = st.last_sent_at.date()
            if kind == 'daily':
                return last != today
            # weekly
            ly, lw, _ = last.isocalendar()
            return (ly, lw) != (iso_year, iso_week)

        due_daily = bool(s.daily_digest) and is_due('daily')
        due_weekly = bool(s.weekly_digest) and (today.weekday() == 0) and is_due('weekly')  # Monday

        for kind in (('daily' if due_daily else ''), ('weekly' if due_weekly else '')):
            if not kind:
                continue
            # prevent duplicates if a job is already queued/running
            existing = BackgroundJob.query.filter(
                BackgroundJob.user_id == user_id,
                BackgroundJob.company_id == company_id,
                BackgroundJob.kind == 'report_digest',
                BackgroundJob.status.in_(['queued','running']),
            ).order_by(BackgroundJob.created_at.desc()).first()
            if existing and isinstance(existing.payload_json, dict) and (existing.payload_json.get('digest_kind') == kind):
                continue

            job = BackgroundJob(
                user_id=user_id,
                company_id=company_id,
                kind='report_digest',
                status='queued',
                progress=0,
                message='queued',
                payload_json={'digest_kind': kind, 'send_email': True},
                max_attempts=3,
            )
            db.session.add(job)
            try:
                db.session.commit()
            except Exception:
                try:
                    db.session.rollback()
                except Exception:
                    pass
                continue

            queued += 1

    return queued
