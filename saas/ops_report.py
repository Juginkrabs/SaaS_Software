"""Enterprise+++: Ops PDF report builder.

Generates a production-friendly PDF report with:
- clean tables
- sensible limits
- header + page numbers

Used by /api/ops/report.pdf
"""

from __future__ import annotations

import io
from datetime import datetime

from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
from reportlab.pdfgen import canvas


class NumberedCanvas(canvas.Canvas):
    """Canvas that adds page numbers."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_footer(num_pages)
            canvas.Canvas.showPage(self)
        canvas.Canvas.save(self)

    def _draw_footer(self, page_count: int):
        self.saveState()
        self.setFont('Helvetica', 9)
        self.setFillColor(colors.grey)
        w, h = A4
        self.drawRightString(w - 14*mm, 10*mm, f"Seite {self._pageNumber} / {page_count}")
        self.restoreState()


def _badge(ok: bool | None) -> str:
    if ok is True:
        return 'OK'
    if ok is False:
        return 'FAIL'
    return '—'


def _table(data, col_widths=None):
    t = Table(data, colWidths=col_widths)
    t.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 9),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#111827')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#334155')),
        ('FONTSIZE', (0, 1), (-1, -1), 8.5),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.HexColor('#0b1220'), colors.HexColor('#0f172a')]),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    return t


def build_ops_pdf(*,
                  company_name: str,
                  company_id: int,
                  user_email: str,
                  meta: dict,
                  checklist: dict,
                  health: dict,
                  pg_stat_statements: dict,
                  slowlog: list,
                  alerts: dict,
                  jobs: list,
                  workers: list,
                  logs_tail: str) -> io.BytesIO:
    """Build and return a PDF buffer."""

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=14*mm,
        rightMargin=14*mm,
        topMargin=14*mm,
        bottomMargin=14*mm,
        title='Ops Report',
        author='KMU SaaS',
    )

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name='H1', parent=styles['Heading1'], fontName='Helvetica-Bold', fontSize=16, spaceAfter=6))
    styles.add(ParagraphStyle(name='H2', parent=styles['Heading2'], fontName='Helvetica-Bold', fontSize=12, spaceBefore=10, spaceAfter=6))
    styles.add(ParagraphStyle(name='Small', parent=styles['BodyText'], fontSize=9, leading=11))
    styles.add(ParagraphStyle(name='Mono', parent=styles['BodyText'], fontName='Courier', fontSize=8, leading=9))

    story = []

    ts = (meta.get('generated_at') or datetime.utcnow().isoformat() + 'Z')
    story.append(Paragraph('Ops Report', styles['H1']))
    story.append(Paragraph(f"<b>Company:</b> {company_name} · <b>ID:</b> {company_id} · <b>User:</b> {user_email}", styles['Small']))
    story.append(Paragraph(f"<b>Generated:</b> {ts}", styles['Small']))
    story.append(Spacer(1, 8))

    # Summary (Checklist badges)
    story.append(Paragraph('Summary', styles['H2']))
    c = checklist or {}
    summary_rows = [
        ['Category', 'Status', 'Details'],
        ['Database', _badge(bool(c.get('db', {}).get('ok'))), f"dialect={c.get('db', {}).get('dialect','')}"],
        ['Migrations', _badge(bool(c.get('migrations', {}).get('ok'))), f"alembic={c.get('migrations', {}).get('version','—')}"],
        ['Security', _badge(bool((c.get('security', {}) or {}).get('secret_key_set') and (c.get('security', {}) or {}).get('session_cookie_secure'))),
         f"csp={bool((c.get('security', {}) or {}).get('csp_enabled'))} proxy={bool((c.get('security', {}) or {}).get('trust_proxy_headers'))}"],
        ['Async/Worker', _badge(True), f"enabled={bool((c.get('async', {}) or {}).get('enabled'))} online={(c.get('async', {}) or {}).get('worker_online',0)}"],
        ['Jobs', _badge((c.get('jobs', {}) or {}).get('failed',0)==0), f"queued={(c.get('jobs', {}) or {}).get('queued',0)} failed={(c.get('jobs', {}) or {}).get('failed',0)}"],
        ['Integrations', _badge(bool((c.get('integrations', {}) or {}).get('stripe_configured'))), f"stripe={bool((c.get('integrations', {}) or {}).get('stripe_configured'))} smtp={bool((c.get('integrations', {}) or {}).get('smtp_configured'))}"],
        ['Observability', _badge(True), f"slow_thr_ms={(c.get('observability', {}) or {}).get('slow_query_threshold_ms',800)} pgss={bool((c.get('observability', {}) or {}).get('pg_stat_statements_enabled'))}"],
    ]
    story.append(_table(summary_rows, col_widths=[34*mm, 18*mm, 120*mm]))

    # Checklist hints
    hints = (c.get('vacuum') or {}).get('hints') if isinstance(c.get('vacuum'), dict) else None
    if isinstance(hints, list) and hints:
        story.append(Spacer(1, 6))
        story.append(Paragraph('Actionable hints', styles['H2']))
        for h in hints[:12]:
            story.append(Paragraph(f"• {str(h)}", styles['Small']))

    # Health snapshot
    story.append(PageBreak())
    story.append(Paragraph('Database Health', styles['H1']))
    h = health or {}
    story.append(Paragraph(f"<b>Dialect:</b> {h.get('dialect','')} · <b>Supported:</b> {bool(h.get('supported'))}", styles['Small']))
    story.append(Spacer(1, 6))

    # Cards-ish metrics
    cards = h.get('cards') if isinstance(h.get('cards'), list) else []
    if cards:
        rows = [['Metric', 'Value', 'Note']]
        for it in cards[:12]:
            rows.append([it.get('title',''), str(it.get('value','')), it.get('hint','')])
        story.append(_table(rows, col_widths=[55*mm, 30*mm, 87*mm]))
        story.append(Spacer(1, 8))

    # Vacuum table
    vac = h.get('vacuum') if isinstance(h.get('vacuum'), dict) else {}
    vrows = vac.get('rows') if isinstance(vac.get('rows'), list) else []
    if vrows:
        story.append(Paragraph('Vacuum signals (dead tuples)', styles['H2']))
        rows = [['Table', 'Dead', 'Ratio', 'Recommendation']]
        for r in vrows[:15]:
            rows.append([r.get('table',''), str(r.get('dead',0)), str(r.get('ratio','')), r.get('recommendation','')])
        story.append(_table(rows, col_widths=[55*mm, 22*mm, 20*mm, 75*mm]))

    # Long running queries
    lrq = h.get('long_running') if isinstance(h.get('long_running'), list) else []
    if lrq:
        story.append(Spacer(1, 8))
        story.append(Paragraph('Long running queries', styles['H2']))
        rows = [['PID', 'User', 'State', 'Age', 'Query']]
        for r in lrq[:12]:
            rows.append([str(r.get('pid','')), r.get('user',''), r.get('state',''), r.get('age',''), (r.get('query','') or '')[:140]])
        story.append(_table(rows, col_widths=[12*mm, 26*mm, 26*mm, 16*mm, 92*mm]))

    # Observability
    story.append(PageBreak())
    story.append(Paragraph('Observability', styles['H1']))

    pgst = pg_stat_statements or {}
    story.append(Paragraph('pg_stat_statements', styles['H2']))
    if not pgst.get('supported'):
        story.append(Paragraph('Not supported (requires Postgres).', styles['Small']))
    elif not pgst.get('enabled'):
        story.append(Paragraph(f"Disabled: {pgst.get('message','')}", styles['Small']))
    else:
        rows = [['Calls', 'Total ms', 'Mean ms', 'Rows', 'Query']]
        for r in (pgst.get('rows') or [])[:20]:
            rows.append([
                str(r.get('calls',0)),
                f"{float(r.get('total_time_ms',0.0)):.1f}",
                f"{float(r.get('mean_time_ms',0.0)):.1f}",
                str(r.get('rows',0)),
                (r.get('query','') or '')[:160],
            ])
        story.append(_table(rows, col_widths=[16*mm, 22*mm, 22*mm, 16*mm, 96*mm]))

    story.append(Spacer(1, 8))
    story.append(Paragraph('Slow Query Log', styles['H2']))
    if not slowlog:
        story.append(Paragraph('No slow queries recorded.', styles['Small']))
    else:
        rows = [['Time', 'ms', 'Path', 'Statement']]
        for e in slowlog[:35]:
            rows.append([
                (e.get('created_at') or '')[:19],
                str(e.get('duration_ms',0)),
                (e.get('path','') or '')[:32],
                (e.get('statement','') or '').replace('\n',' ').replace('\r',' ')[:180],
            ])
        story.append(_table(rows, col_widths=[28*mm, 14*mm, 40*mm, 90*mm]))

    # Alerts
    story.append(PageBreak())
    story.append(Paragraph('Alerts', styles['H1']))
    al = alerts or {}
    active = al.get('active') if isinstance(al.get('active'), list) else []
    rules = al.get('rules') if isinstance(al.get('rules'), list) else []
    events = al.get('events') if isinstance(al.get('events'), list) else []

    story.append(Paragraph('Active alerts', styles['H2']))
    if not active:
        story.append(Paragraph('No active alerts.', styles['Small']))
    else:
        rows = [['Severity', 'Name', 'Metric', 'Threshold', 'Detail']]
        for a in active[:15]:
            rows.append([
                a.get('severity',''), a.get('name',''),
                str(a.get('metric',0)), str(a.get('threshold',0)),
                str(a.get('detail',{}))[:120],
            ])
        story.append(_table(rows, col_widths=[22*mm, 55*mm, 18*mm, 18*mm, 59*mm]))

    story.append(Spacer(1, 8))
    story.append(Paragraph('Rules', styles['H2']))
    rows = [['On', 'Type', 'Threshold', 'Window', 'Cooldown', 'Severity', 'Notify']]
    for r in rules[:25]:
        rows.append([
            'on' if r.get('enabled') else 'off',
            r.get('rule_type',''),
            str(r.get('threshold',0)),
            str(r.get('window_minutes',0)),
            str(r.get('cooldown_minutes',0)),
            r.get('severity',''),
            'email' if r.get('notify_email') else '-',
        ])
    story.append(_table(rows, col_widths=[12*mm, 40*mm, 22*mm, 18*mm, 20*mm, 22*mm, 38*mm]))

    story.append(Spacer(1, 8))
    story.append(Paragraph('Recent events', styles['H2']))
    if not events:
        story.append(Paragraph('No events.', styles['Small']))
    else:
        rows = [['Time', 'Severity', 'Title', 'Message', 'Ack']]
        for e in events[:30]:
            rows.append([
                (e.get('created_at') or '')[:19],
                e.get('severity',''),
                (e.get('title','') or '')[:70],
                (e.get('message','') or '')[:140],
                'yes' if e.get('acknowledged_at') else 'no',
            ])
        story.append(_table(rows, col_widths=[28*mm, 18*mm, 48*mm, 70*mm, 16*mm]))

    # Jobs/Workers (short)
    story.append(PageBreak())
    story.append(Paragraph('Jobs & Worker', styles['H1']))
    story.append(Paragraph('Jobs (latest)', styles['H2']))
    if not jobs:
        story.append(Paragraph('No jobs.', styles['Small']))
    else:
        rows = [['ID', 'Kind', 'Status', 'Progress', 'Message']]
        for j in jobs[:40]:
            rows.append([
                str(j.get('id','')),
                (j.get('kind','') or '')[:24],
                j.get('status',''),
                str(j.get('progress',0)),
                (j.get('message','') or '')[:120],
            ])
        story.append(_table(rows, col_widths=[14*mm, 30*mm, 20*mm, 18*mm, 90*mm]))

    story.append(Spacer(1, 8))
    story.append(Paragraph('Worker heartbeats', styles['H2']))
    if not workers:
        story.append(Paragraph('No workers seen.', styles['Small']))
    else:
        rows = [['Worker', 'Host', 'PID', 'Last seen']]
        for w in workers[:25]:
            rows.append([
                (w.get('worker_id','') or '')[:30],
                (w.get('hostname','') or '')[:20],
                str(w.get('pid',0)),
                (w.get('last_seen_at') or '')[:19],
            ])
        story.append(_table(rows, col_widths=[60*mm, 40*mm, 16*mm, 56*mm]))

    # Logs tail (optional, short)
    if logs_tail:
        story.append(PageBreak())
        story.append(Paragraph('Logs Tail', styles['H1']))
        story.append(Paragraph('Letzte Log-Zeilen (wenn LOG_FILE gesetzt ist).', styles['Small']))
        story.append(Spacer(1, 6))
        # Keep it short to avoid huge PDFs
        snippet = '\n'.join((logs_tail or '').splitlines()[-220:])
        snippet = snippet.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        snippet_html = snippet.replace('\n', '<br/>')
        story.append(Paragraph("<font name='Courier'>" + snippet_html + "</font>", styles['Mono']))

    doc.build(story, canvasmaker=NumberedCanvas)
    buf.seek(0)
    return buf
