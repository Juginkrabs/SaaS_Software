"""Invoice PDF rendering (ReportLab).

Designed to be dependency-light and safe to call for both draft and finalized invoices.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from io import BytesIO
from typing import Any, Iterable

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle


@dataclass
class IssuerProfile:
    company_name: str = ""
    company_address: str = ""
    vat_id: str = ""
    tax_number: str = ""
    issuer_email: str = ""
    issuer_phone: str = ""

    bank_name: str = ""
    iban: str = ""
    bic: str = ""

    payment_terms_days: int = 14
    footer_text: str = ""

    small_business: bool = False
    small_business_note: str = ""


def _fmt_date(d: Any) -> str:
    if not d:
        return ""
    try:
        if isinstance(d, (date,)):
            return d.strftime("%d.%m.%Y")
        # SQLAlchemy Date/DateTime behave like date
        return d.strftime("%d.%m.%Y")
    except Exception:
        try:
            return str(d)
        except Exception:
            return ""


def render_invoice_pdf(*,
                       invoice: Any,
                       items: Iterable[Any],
                       issuer: IssuerProfile,
                       is_draft: bool = False,
                       document_label: str = "Rechnung") -> bytes:
    """Return a PDF bytes for an invoice."""

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"{document_label} {getattr(invoice, 'invoice_no', '')}",
        author=issuer.company_name or "",
    )

    styles = getSampleStyleSheet()
    s_title = styles["Heading1"]
    s_h2 = styles["Heading3"]
    s_norm = styles["BodyText"]
    s_small = styles["BodyText"].clone('small')
    s_small.fontSize = 9
    s_small.leading = 11

    story = []

    # Header block
    story.append(Paragraph(issuer.company_name or "", s_h2))
    if issuer.company_address:
        story.append(Paragraph(issuer.company_address.replace("\n", "<br/>") , s_small))
    meta_parts = []
    if issuer.vat_id:
        meta_parts.append(f"USt-IdNr.: {issuer.vat_id}")
    if issuer.tax_number:
        meta_parts.append(f"St-Nr.: {issuer.tax_number}")
    if issuer.issuer_email:
        meta_parts.append(f"E-Mail: {issuer.issuer_email}")
    if issuer.issuer_phone:
        meta_parts.append(f"Tel.: {issuer.issuer_phone}")
    if meta_parts:
        story.append(Paragraph(" · ".join(meta_parts), s_small))
    story.append(Spacer(1, 6 * mm))

    inv_no = getattr(invoice, 'invoice_no', '') or ''
    inv_date = _fmt_date(getattr(invoice, 'invoice_date', None))
    service_date = _fmt_date(getattr(invoice, 'service_date', None))
    due_date = _fmt_date(getattr(invoice, 'due_date', None))

    tax_mode = (getattr(invoice, 'tax_mode', '') or 'standard').strip().lower()
    is_small_amount = bool(getattr(invoice, 'is_small_amount', False))
    try:
        if float(getattr(invoice, 'gross_total', 0.0) or 0.0) < 250.0:
            is_small_amount = True
    except Exception:
        pass

    base_title = "Kleinbetragsrechnung" if is_small_amount else (document_label or "Rechnung")
    title = f"{base_title} {inv_no}" if not is_draft else f"{base_title} {inv_no} (ENTWURF)"
    story.append(Paragraph(title, s_title))

    date_line = f"Rechnungsdatum: {inv_date}"
    if service_date:
        date_line += f" · Leistungsdatum: {service_date}"
    if due_date:
        date_line += f" · Fällig: {due_date}"
    story.append(Paragraph(date_line, s_norm))

    story.append(Spacer(1, 4 * mm))

    # Recipient
    cust_name = (getattr(invoice, 'customer_name', '') or '').strip()
    cust_addr = (getattr(invoice, 'customer_address', '') or '').strip()
    cust_vat = (getattr(invoice, 'customer_vat_id', '') or '').strip()

    story.append(Paragraph("<b>Rechnungsempfänger</b>", s_norm))
    if cust_name:
        story.append(Paragraph(cust_name, s_norm))
    if cust_addr:
        story.append(Paragraph(cust_addr.replace("\n", "<br/>") , s_small))
    if cust_vat:
        story.append(Paragraph(f"USt-IdNr.: {cust_vat}", s_small))

    story.append(Spacer(1, 6 * mm))

    # Items table
    data = [["Pos", "Beschreibung", "Menge", "Einzel (Netto)", "USt", "Betrag (Brutto)"]]
    net_sum = 0.0
    vat_sum = 0.0
    gross_sum = 0.0

    for idx, it in enumerate(items, start=1):
        desc = (getattr(it, 'description', '') or '').strip()
        qty = float(getattr(it, 'qty', 0.0) or 0.0)
        unit = float(getattr(it, 'unit_price_net', 0.0) or 0.0)
        vat_rate = float(getattr(it, 'vat_rate', 0.0) or 0.0)
        net = float(getattr(it, 'net', None) or getattr(it, 'net_amount', 0.0) or 0.0)
        vat = float(getattr(it, 'vat', None) or getattr(it, 'vat_amount', 0.0) or 0.0)
        gross = float(getattr(it, 'gross', None) or (net + vat) or 0.0)

        net_sum += net
        vat_sum += vat
        gross_sum += gross

        data.append([
            str(idx),
            Paragraph(desc.replace("\n", "<br/>") , s_small),
            f"{qty:.2f}",
            f"{unit:.2f}",
            f"{vat_rate:.0f}%",
            f"{gross:.2f}",
        ])

    tbl = Table(data, colWidths=[10*mm, 78*mm, 16*mm, 24*mm, 14*mm, 28*mm])
    tbl.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.whitesmoke),
        ('TEXTCOLOR', (0,0), (-1,0), colors.black),
        ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
        ('FONTSIZE', (0,0), (-1,0), 9),
        ('ALIGN', (0,0), (0,-1), 'RIGHT'),
        ('ALIGN', (2,1), (-1,-1), 'RIGHT'),
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('GRID', (0,0), (-1,-1), 0.25, colors.lightgrey),
        ('FONTSIZE', (0,1), (-1,-1), 9),
        ('LEFTPADDING', (0,0), (-1,-1), 4),
        ('RIGHTPADDING', (0,0), (-1,-1), 4),
        ('TOPPADDING', (0,0), (-1,-1), 3),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3),
    ]))
    story.append(tbl)

    story.append(Spacer(1, 4 * mm))

    # Totals
    inv_net = float(getattr(invoice, 'net_total', 0.0) or 0.0)
    inv_vat = float(getattr(invoice, 'vat_total', 0.0) or 0.0)
    inv_gross = float(getattr(invoice, 'gross_total', 0.0) or 0.0)

    # If invoice totals exist, prefer them
    if abs(inv_gross) > 0.0001:
        net_sum, vat_sum, gross_sum = inv_net, inv_vat, inv_gross

    totals = Table([
        ["Netto", f"{net_sum:.2f}"],
        ["Umsatzsteuer", f"{vat_sum:.2f}"],
        ["Brutto", f"{gross_sum:.2f}"],
    ], colWidths=[35*mm, 35*mm], hAlign='RIGHT')
    totals.setStyle(TableStyle([
        ('FONTNAME', (0,0), (-1,-1), 'Helvetica'),
        ('FONTSIZE', (0,0), (-1,-1), 10),
        ('ALIGN', (0,0), (-1,-1), 'RIGHT'),
        ('LINEABOVE', (0,2), (-1,2), 0.5, colors.black),
        ('FONTNAME', (0,2), (-1,2), 'Helvetica-Bold'),
    ]))
    story.append(totals)

    story.append(Spacer(1, 6 * mm))

    # Payment info + DE tax notes
    pay_lines = []
    if tax_mode == 'small_business' or issuer.small_business:
        note = issuer.small_business_note or "Gemäß § 19 UStG wird keine Umsatzsteuer berechnet."
        pay_lines.append(note)
    if tax_mode == 'reverse_charge':
        pay_lines.append("Steuerschuldnerschaft des Leistungsempfängers (Reverse Charge).")
    if tax_mode == 'eu_b2b':
        pay_lines.append("Innergemeinschaftliche Leistung/Lieferung (B2B) – Umsatzsteuer wird nicht ausgewiesen.")
    if tax_mode == 'export':
        pay_lines.append("Steuerfreie Ausfuhr / Drittland (Umsatzsteuer wird nicht ausgewiesen).")
    if issuer.iban:
        bank_line = f"Zahlung per Überweisung: IBAN {issuer.iban}"
        if issuer.bic:
            bank_line += f" · BIC {issuer.bic}"
        if issuer.bank_name:
            bank_line += f" · {issuer.bank_name}"
        pay_lines.append(bank_line)
    if getattr(invoice, 'due_date', None):
        pay_lines.append(f"Bitte begleichen Sie den Rechnungsbetrag bis zum {due_date}.")
    elif issuer.payment_terms_days:
        pay_lines.append(f"Zahlbar innerhalb von {issuer.payment_terms_days} Tagen.")

    if pay_lines:
        story.append(Paragraph("<b>Zahlungshinweise</b>", s_norm))
        for ln in pay_lines:
            story.append(Paragraph(ln, s_small))
        story.append(Spacer(1, 4 * mm))

    # Notes
    notes = (getattr(invoice, 'notes', '') or '').strip()
    if notes:
        story.append(Paragraph("<b>Hinweise</b>", s_norm))
        story.append(Paragraph(notes.replace("\n", "<br/>") , s_small))
        story.append(Spacer(1, 4 * mm))

    # Footer
    if issuer.footer_text:
        story.append(Spacer(1, 6 * mm))
        story.append(Paragraph(issuer.footer_text.replace("\n", "<br/>") , s_small))

    def _on_page(canvas, _doc):
        if is_draft:
            canvas.saveState()
            canvas.setFont('Helvetica-Bold', 60)
            canvas.setFillColor(colors.lightgrey)
            canvas.translate(0, 0)
            canvas.rotate(30)
            canvas.drawCentredString(320, 350, "ENTWURF")
            canvas.restoreState()

        canvas.saveState()
        canvas.setFont('Helvetica', 9)
        canvas.setFillColor(colors.grey)
        canvas.drawRightString(200*mm, 12*mm, f"Seite {canvas.getPageNumber()}")
        canvas.restoreState()

    doc.build(story, onFirstPage=_on_page, onLaterPages=_on_page)
    return buf.getvalue()
