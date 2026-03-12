"""E‑Rechnung helpers (XRechnung / ZUGFeRD).

Goal: dependency-light, practical exports that are useful for German freelancers/SMEs.
This is NOT a full EN16931/XRechnung validator; it performs a strong "important fields" check
and produces well-structured XML for common cases.

Formats:
- XRechnung: UBL 2.1 Invoice XML (CustomizationID for XRechnung 3.0 profile)
- ZUGFeRD/Factur‑X: UN/CEFACT CrossIndustryInvoice (CII) XML + optional embedding into PDF

Notes:
- Strict PDF/A-3 conformance for ZUGFeRD is not enforced here (would require PDF/A tooling).
- For public sector submission, run the XML through an official validator (KoSIT / PEPPOL / etc.).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from typing import Any, Dict, Iterable, List, Tuple

import xml.etree.ElementTree as ET


# ---------------------------
# Small helpers
# ---------------------------

def _d(v: Any) -> Decimal:
    try:
        return Decimal(str(v or "0"))
    except Exception:
        return Decimal("0")


def _q2(v: Any) -> Decimal:
    return _d(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _iso(d: Any) -> str:
    if isinstance(d, date):
        return d.isoformat()
    if isinstance(d, str) and d:
        return d[:10]
    return ""


def _ymd102(d: Any) -> str:
    # UN/CEFACT format 102: YYYYMMDD
    s = _iso(d)
    return s.replace("-", "") if s else ""


def _txt(x: Any, maxlen: int = 255) -> str:
    return (str(x or "").strip())[:maxlen]


def _split_address_lines(addr: str) -> List[str]:
    addr = (addr or "").strip()
    if not addr:
        return []
    # split by newlines first, then commas
    lines = [a.strip() for a in addr.replace("\r", "\n").split("\n") if a.strip()]
    if len(lines) <= 1:
        lines = [a.strip() for a in addr.split(",") if a.strip()]
    return [l[:120] for l in lines if l]


def _tax_category_for_mode(tax_mode: str, vat_rate: Decimal) -> Tuple[str, Decimal, str]:
    """Return (UNCL5305 category code, percent, exemption_reason)."""
    tm = (tax_mode or "standard").strip().lower()
    if tm == "standard":
        return ("S", vat_rate, "")
    if tm == "reverse_charge":
        return ("AE", Decimal("0.00"), "Reverse Charge – Steuerschuldnerschaft des Leistungsempfängers")
    if tm == "eu_b2b":
        return ("AE", Decimal("0.00"), "Innergemeinschaftliche Leistung/Lieferung (B2B) – Reverse Charge")
    if tm == "export":
        return ("Z", Decimal("0.00"), "Steuerfreie Ausfuhr / Drittland")
    if tm == "small_business":
        return ("E", Decimal("0.00"), "Kleinunternehmerregelung (§19 UStG)")
    return ("S", vat_rate, "")


# ---------------------------
# Validation (pragmatic)
# ---------------------------

@dataclass
class ValidationResult:
    errors: List[str]
    warnings: List[str]

    @property
    def ok(self) -> bool:
        return len(self.errors) == 0


def validate_minimal(inv: Any, items: Iterable[Any], company: Any, prof: Any) -> Dict[str, ValidationResult]:
    """Validate key EN16931-ish fields for both XRechnung and ZUGFeRD exports.

    Returns dict with keys 'xrechnung' and 'zugferd'.
    """
    errs_x: List[str] = []
    warns_x: List[str] = []
    errs_z: List[str] = []
    warns_z: List[str] = []

    # Common basics
    inv_no = _txt(getattr(inv, "invoice_no", ""), 80)
    if not inv_no:
        errs_x.append("Rechnungsnummer fehlt (BT-1).")
        errs_z.append("Rechnungsnummer fehlt (BT-1).")

    if not getattr(inv, "invoice_date", None):
        errs_x.append("Rechnungsdatum fehlt (BT-2).")
        errs_z.append("Rechnungsdatum fehlt (BT-2).")

    seller_name = _txt(getattr(company, "name", ""), 160) if company else ""
    seller_addr = _txt(getattr(company, "address", ""), 255) if company else ""
    seller_tax = _txt(getattr(company, "vat_id", "") or getattr(company, "tax_number", ""), 80) if company else ""
    if not seller_name:
        errs_x.append("Absender: Firmenname fehlt (BT-27).")
        errs_z.append("Absender: Firmenname fehlt (BT-27).")
    if not seller_addr:
        errs_x.append("Absender: Adresse fehlt (BT-35..BT-38).")
        errs_z.append("Absender: Adresse fehlt (BT-35..BT-38).")
    if not seller_tax:
        warns_x.append("Absender: USt-IdNr./Steuernr. fehlt (für viele Fälle erforderlich).")
        warns_z.append("Absender: USt-IdNr./Steuernr. fehlt (für viele Fälle erforderlich).")

    buyer_name = _txt(getattr(inv, "customer_name", ""), 160)
    if not buyer_name and not bool(getattr(inv, "is_small_amount", False)):
        errs_x.append("Empfänger: Name fehlt (BT-44).")
        errs_z.append("Empfänger: Name fehlt (BT-44).")

    # Electronic addresses (XRechnung needs these!)
    seller_eas_scheme = _txt(getattr(prof, "issuer_endpoint_scheme", "") or "EM", 10) if prof else "EM"
    seller_eas_id = _txt(getattr(prof, "issuer_endpoint_id", "") or getattr(prof, "issuer_email", "") if prof else "", 255)
    if not seller_eas_id:
        warns_x.append("Absender: EndpointID fehlt (BT-34). Hinterlege im Rechnungsprofil z.B. eine E‑Mail.")
        warns_z.append("Absender: EndpointID fehlt (BT-34).")

    buyer_eas_scheme = _txt(getattr(inv, "buyer_endpoint_scheme", "") or "EM", 10)
    buyer_eas_id = _txt(getattr(inv, "buyer_endpoint_id", "") or getattr(inv, "customer_email", ""), 255)
    if not buyer_eas_id:
        warns_x.append("Empfänger: EndpointID fehlt (BT-49). Für B2G meist Leitweg‑ID, sonst E‑Mail.")
        warns_z.append("Empfänger: EndpointID fehlt (BT-49).")

    # Totals check
    sum_net = Decimal("0.00")
    sum_vat = Decimal("0.00")
    sum_gross = Decimal("0.00")
    for it in items or []:
        sum_net += _q2(getattr(it, "net", getattr(it, "net_amount", 0)))
        sum_vat += _q2(getattr(it, "vat", getattr(it, "vat_amount", 0)))
        sum_gross += _q2(getattr(it, "gross", 0))

    inv_net = _q2(getattr(inv, "net_total", 0))
    inv_vat = _q2(getattr(inv, "vat_total", 0))
    inv_gross = _q2(getattr(inv, "gross_total", 0))
    def _near(a: Decimal, b: Decimal) -> bool:
        return (a - b).copy_abs() <= Decimal("0.02")

    if not _near(sum_net, inv_net):
        warns_x.append(f"Summe Positionen Netto ({sum_net}) weicht von Kopf Netto ({inv_net}) ab.")
        warns_z.append(f"Summe Positionen Netto ({sum_net}) weicht von Kopf Netto ({inv_net}) ab.")
    if not _near(sum_vat, inv_vat):
        warns_x.append(f"Summe Positionen USt ({sum_vat}) weicht von Kopf USt ({inv_vat}) ab.")
        warns_z.append(f"Summe Positionen USt ({sum_vat}) weicht von Kopf USt ({inv_vat}) ab.")
    if not _near(sum_gross, inv_gross):
        warns_x.append(f"Summe Positionen Brutto ({sum_gross}) weicht von Kopf Brutto ({inv_gross}) ab.")
        warns_z.append(f"Summe Positionen Brutto ({sum_gross}) weicht von Kopf Brutto ({inv_gross}) ab.")

    # Tax mode sanity
    tm = _txt(getattr(inv, "tax_mode", "standard"), 20).lower()
    if tm in ("small_business", "reverse_charge", "eu_b2b", "export") and inv_vat != Decimal("0.00"):
        errs_x.append("Steuerfall verlangt 0% USt, aber USt > 0 im Kopf.")
        errs_z.append("Steuerfall verlangt 0% USt, aber USt > 0 im Kopf.")

    # Buyer reference (often required in B2G XRechnung)
    buyer_ref = _txt(getattr(inv, "buyer_reference", ""), 80)
    if not buyer_ref:
        warns_x.append("BuyerReference/Leitweg‑Referenz (BT-10) ist leer. Für Behörden oft Pflicht.")
        warns_z.append("BuyerReference (BT-10) ist leer (für B2G oft nötig).")

    return {
        "xrechnung": ValidationResult(errors=errs_x, warnings=warns_x),
        "zugferd": ValidationResult(errors=errs_z, warnings=warns_z),
    }


# ---------------------------
# XRechnung (UBL 2.1)
# ---------------------------

XRECHNUNG_CUSTOMIZATION_ID = "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"
PEPPOL_PROFILE_ID = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"


def build_xrechnung_ubl(inv: Any, items: Iterable[Any], company: Any, prof: Any) -> bytes:
    # Namespaces
    NS_UBL = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
    NS_CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
    NS_CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"

    ET.register_namespace("", NS_UBL)
    ET.register_namespace("cbc", NS_CBC)
    ET.register_namespace("cac", NS_CAC)

    def cbc(tag: str) -> str: return f"{{{NS_CBC}}}{tag}"
    def cac(tag: str) -> str: return f"{{{NS_CAC}}}{tag}"

    root = ET.Element(f"{{{NS_UBL}}}Invoice")

    # Header IDs
    ET.SubElement(root, cbc("CustomizationID")).text = XRECHNUNG_CUSTOMIZATION_ID
    ET.SubElement(root, cbc("ProfileID")).text = PEPPOL_PROFILE_ID
    ET.SubElement(root, cbc("ID")).text = _txt(getattr(inv, "invoice_no", ""), 80)
    ET.SubElement(root, cbc("IssueDate")).text = _iso(getattr(inv, "invoice_date", None))
    if getattr(inv, "due_date", None):
        ET.SubElement(root, cbc("DueDate")).text = _iso(getattr(inv, "due_date", None))
    ET.SubElement(root, cbc("InvoiceTypeCode")).text = "380"
    ET.SubElement(root, cbc("DocumentCurrencyCode")).text = _txt(getattr(inv, "currency", "EUR"), 3) or "EUR"

    buyer_ref = _txt(getattr(inv, "buyer_reference", ""), 80)
    if buyer_ref:
        ET.SubElement(root, cbc("BuyerReference")).text = buyer_ref

    # Parties
    seller_eas_scheme = _txt(getattr(prof, "issuer_endpoint_scheme", "") or "EM", 10) if prof else "EM"
    seller_eas_id = _txt(getattr(prof, "issuer_endpoint_id", "") or getattr(prof, "issuer_email", "") if prof else "", 255)

    supplier = ET.SubElement(root, cac("AccountingSupplierParty"))
    sp = ET.SubElement(supplier, cac("Party"))
    if seller_eas_id:
        ep = ET.SubElement(sp, cbc("EndpointID"))
        ep.set("schemeID", seller_eas_scheme or "EM")
        ep.text = seller_eas_id
    pn = ET.SubElement(sp, cac("PartyName"))
    ET.SubElement(pn, cbc("Name")).text = _txt(getattr(company, "name", "") if company else "", 160)

    addr_lines = _split_address_lines(_txt(getattr(company, "address", "") if company else "", 255))
    pa = ET.SubElement(sp, cac("PostalAddress"))
    if addr_lines:
        for ln in addr_lines[:3]:
            al = ET.SubElement(pa, cac("AddressLine"))
            ET.SubElement(al, cbc("Line")).text = ln
    else:
        al = ET.SubElement(pa, cac("AddressLine"))
        ET.SubElement(al, cbc("Line")).text = ""
    country = ET.SubElement(pa, cac("Country"))
    ET.SubElement(country, cbc("IdentificationCode")).text = "DE"

    # Tax registration
    vat_id = _txt(getattr(company, "vat_id", "") if company else "", 80)
    tax_no = _txt(getattr(company, "tax_number", "") if company else "", 80)
    reg = vat_id or tax_no
    if reg:
        pts = ET.SubElement(sp, cac("PartyTaxScheme"))
        ET.SubElement(pts, cbc("CompanyID")).text = reg
        ts = ET.SubElement(pts, cac("TaxScheme"))
        ET.SubElement(ts, cbc("ID")).text = "VAT"

    ple = ET.SubElement(sp, cac("PartyLegalEntity"))
    ET.SubElement(ple, cbc("RegistrationName")).text = _txt(getattr(company, "name", "") if company else "", 160)

    # Customer
    buyer_eas_scheme = _txt(getattr(inv, "buyer_endpoint_scheme", "") or "EM", 10)
    buyer_eas_id = _txt(getattr(inv, "buyer_endpoint_id", "") or getattr(inv, "customer_email", ""), 255)

    customer = ET.SubElement(root, cac("AccountingCustomerParty"))
    bp = ET.SubElement(customer, cac("Party"))
    if buyer_eas_id:
        ep = ET.SubElement(bp, cbc("EndpointID"))
        ep.set("schemeID", buyer_eas_scheme or "EM")
        ep.text = buyer_eas_id
    bpn = ET.SubElement(bp, cac("PartyName"))
    ET.SubElement(bpn, cbc("Name")).text = _txt(getattr(inv, "customer_name", ""), 160)

    baddr_lines = _split_address_lines(_txt(getattr(inv, "customer_address", ""), 255))
    bpa = ET.SubElement(bp, cac("PostalAddress"))
    if baddr_lines:
        for ln in baddr_lines[:3]:
            al = ET.SubElement(bpa, cac("AddressLine"))
            ET.SubElement(al, cbc("Line")).text = ln
    country = ET.SubElement(bpa, cac("Country"))
    # if invoice has country dimension and is ISO2, use it; else DE
    cc = _txt(getattr(inv, "country", ""), 2).upper()
    ET.SubElement(country, cbc("IdentificationCode")).text = cc if len(cc) == 2 else "DE"

    # Payment means
    pm = ET.SubElement(root, cac("PaymentMeans"))
    ET.SubElement(pm, cbc("PaymentMeansCode")).text = "58"  # SEPA Credit Transfer
    if getattr(prof, "iban", ""):
        pfa = ET.SubElement(pm, cac("PayeeFinancialAccount"))
        ET.SubElement(pfa, cbc("ID")).text = _txt(getattr(prof, "iban", ""), 50)
        if getattr(prof, "bank_name", ""):
            ET.SubElement(pfa, cbc("Name")).text = _txt(getattr(prof, "bank_name", ""), 160)
        if getattr(prof, "bic", ""):
            fib = ET.SubElement(pfa, cac("FinancialInstitutionBranch"))
            ET.SubElement(fib, cbc("ID")).text = _txt(getattr(prof, "bic", ""), 30)

    # Tax totals
    currency = _txt(getattr(inv, "currency", "EUR"), 3) or "EUR"
    tax_mode = _txt(getattr(inv, "tax_mode", "standard"), 20).lower()

    # Group items by vat rate
    by_rate: Dict[str, Dict[str, Decimal]] = {}
    for it in items or []:
        rate = _q2(getattr(it, "vat_rate", 0))
        key = f"{rate}"
        by_rate.setdefault(key, {"net": Decimal("0.00"), "vat": Decimal("0.00")})
        by_rate[key]["net"] += _q2(getattr(it, "net", 0))
        by_rate[key]["vat"] += _q2(getattr(it, "vat", 0))

    tax_total = ET.SubElement(root, cac("TaxTotal"))
    ta = ET.SubElement(tax_total, cbc("TaxAmount"))
    ta.set("currencyID", currency)
    ta.text = str(_q2(getattr(inv, "vat_total", 0)))

    for key, sums in sorted(by_rate.items(), key=lambda x: Decimal(x[0])):
        rate = Decimal(key)
        cat, percent, reason = _tax_category_for_mode(tax_mode, rate)
        sub = ET.SubElement(tax_total, cac("TaxSubtotal"))

        taxable = ET.SubElement(sub, cbc("TaxableAmount"))
        taxable.set("currencyID", currency)
        taxable.text = str(_q2(sums["net"]))

        tax_amt = ET.SubElement(sub, cbc("TaxAmount"))
        tax_amt.set("currencyID", currency)
        tax_amt.text = str(_q2(sums["vat"]))

        tc = ET.SubElement(sub, cac("TaxCategory"))
        ET.SubElement(tc, cbc("ID")).text = cat
        ET.SubElement(tc, cbc("Percent")).text = str(_q2(percent))
        if reason and cat in ("E", "AE", "Z"):
            ET.SubElement(tc, cbc("TaxExemptionReason")).text = reason[:100]
        ts = ET.SubElement(tc, cac("TaxScheme"))
        ET.SubElement(ts, cbc("ID")).text = "VAT"

    # Monetary totals
    mtotal = ET.SubElement(root, cac("LegalMonetaryTotal"))
    def _amt(tag: str, value: Any):
        el = ET.SubElement(mtotal, cbc(tag))
        el.set("currencyID", currency)
        el.text = str(_q2(value))

    _amt("LineExtensionAmount", getattr(inv, "net_total", 0))
    _amt("TaxExclusiveAmount", getattr(inv, "net_total", 0))
    _amt("TaxInclusiveAmount", getattr(inv, "gross_total", 0))
    _amt("PayableAmount", getattr(inv, "gross_total", 0))

    # Invoice lines
    for idx, it in enumerate(list(items or []), start=1):
        line = ET.SubElement(root, cac("InvoiceLine"))
        ET.SubElement(line, cbc("ID")).text = str(idx)

        qty = ET.SubElement(line, cbc("InvoicedQuantity"))
        qty.set("unitCode", "C62")
        qty.text = str(Decimal(str(getattr(it, "qty", 1) or 1)).quantize(Decimal("0.01")))

        lea = ET.SubElement(line, cbc("LineExtensionAmount"))
        lea.set("currencyID", currency)
        lea.text = str(_q2(getattr(it, "net", 0)))

        item = ET.SubElement(line, cac("Item"))
        ET.SubElement(item, cbc("Name")).text = _txt(getattr(it, "description", "Leistung"), 255)

        # Tax category per line
        rate = _q2(getattr(it, "vat_rate", 0))
        cat, percent, reason = _tax_category_for_mode(tax_mode, rate)
        ctc = ET.SubElement(item, cac("ClassifiedTaxCategory"))
        ET.SubElement(ctc, cbc("ID")).text = cat
        ET.SubElement(ctc, cbc("Percent")).text = str(_q2(percent))
        if reason and cat in ("E", "AE", "Z"):
            ET.SubElement(ctc, cbc("TaxExemptionReason")).text = reason[:100]
        ts = ET.SubElement(ctc, cac("TaxScheme"))
        ET.SubElement(ts, cbc("ID")).text = "VAT"

        price = ET.SubElement(line, cac("Price"))
        pa = ET.SubElement(price, cbc("PriceAmount"))
        pa.set("currencyID", currency)
        pa.text = str(_q2(getattr(it, "unit_price_net", 0)))

    xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return xml


# ---------------------------
# ZUGFeRD / Factur-X (CII)
# ---------------------------

ZUGFERD_GUIDELINE_EN16931 = "urn:zugferd:2p1:en16931"  # practical default for Germany


def build_zugferd_cii(inv: Any, items: Iterable[Any], company: Any, prof: Any, guideline_id: str = ZUGFERD_GUIDELINE_EN16931) -> bytes:
    NS_RSM = "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
    NS_RAM = "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"
    NS_QDT = "urn:un:unece:uncefact:data:standard:QualifiedDataType:100"
    NS_UDT = "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100"

    ET.register_namespace("rsm", NS_RSM)
    ET.register_namespace("ram", NS_RAM)
    ET.register_namespace("qdt", NS_QDT)
    ET.register_namespace("udt", NS_UDT)

    def rsm(tag: str) -> str: return f"{{{NS_RSM}}}{tag}"
    def ram(tag: str) -> str: return f"{{{NS_RAM}}}{tag}"
    def udt(tag: str) -> str: return f"{{{NS_UDT}}}{tag}"

    root = ET.Element(rsm("CrossIndustryInvoice"))

    # Context (profile)
    ctx = ET.SubElement(root, rsm("ExchangedDocumentContext"))
    g = ET.SubElement(ctx, ram("GuidelineSpecifiedDocumentContextParameter"))
    ET.SubElement(g, ram("ID")).text = guideline_id

    # Document header
    doc = ET.SubElement(root, rsm("ExchangedDocument"))
    ET.SubElement(doc, ram("ID")).text = _txt(getattr(inv, "invoice_no", ""), 80)
    ET.SubElement(doc, ram("TypeCode")).text = "380"
    idt = ET.SubElement(doc, ram("IssueDateTime"))
    dts = ET.SubElement(idt, udt("DateTimeString"))
    dts.set("format", "102")
    dts.text = _ymd102(getattr(inv, "invoice_date", None))

    # Notes (tax mode)
    tax_mode = _txt(getattr(inv, "tax_mode", "standard"), 20).lower()
    note_texts = []
    if _txt(getattr(inv, "notes", ""), 500):
        note_texts.append(_txt(getattr(inv, "notes", ""), 500))
    if tax_mode == "small_business":
        note_texts.append("Kleinunternehmerregelung (§19 UStG) – keine Umsatzsteuer ausgewiesen.")
    if tax_mode in ("reverse_charge", "eu_b2b"):
        note_texts.append("Steuerschuldnerschaft des Leistungsempfängers (Reverse Charge).")
    if tax_mode == "export":
        note_texts.append("Steuerfreie Ausfuhr / Drittland.")
    for nt in note_texts[:3]:
        n = ET.SubElement(doc, ram("IncludedNote"))
        ET.SubElement(n, ram("Content")).text = nt

    # Trade transaction
    sctt = ET.SubElement(root, rsm("SupplyChainTradeTransaction"))

    # Lines
    currency = _txt(getattr(inv, "currency", "EUR"), 3) or "EUR"
    for idx, it in enumerate(list(items or []), start=1):
        li = ET.SubElement(sctt, ram("IncludedSupplyChainTradeLineItem"))
        ald = ET.SubElement(li, ram("AssociatedDocumentLineDocument"))
        ET.SubElement(ald, ram("LineID")).text = str(idx)

        prod = ET.SubElement(li, ram("SpecifiedTradeProduct"))
        ET.SubElement(prod, ram("Name")).text = _txt(getattr(it, "description", "Leistung"), 255)

        agr = ET.SubElement(li, ram("SpecifiedLineTradeAgreement"))
        np = ET.SubElement(agr, ram("NetPriceProductTradePrice"))
        ET.SubElement(np, ram("ChargeAmount")).text = str(_q2(getattr(it, "unit_price_net", 0)))

        delv = ET.SubElement(li, ram("SpecifiedLineTradeDelivery"))
        bq = ET.SubElement(delv, ram("BilledQuantity"))
        bq.set("unitCode", "C62")
        bq.text = str(Decimal(str(getattr(it, "qty", 1) or 1)).quantize(Decimal("0.01")))

        sett = ET.SubElement(li, ram("SpecifiedLineTradeSettlement"))
        tt = ET.SubElement(sett, ram("ApplicableTradeTax"))
        ET.SubElement(tt, ram("TypeCode")).text = "VAT"
        rate = _q2(getattr(it, "vat_rate", 0))
        cat, percent, reason = _tax_category_for_mode(tax_mode, rate)
        ET.SubElement(tt, ram("CategoryCode")).text = cat
        ET.SubElement(tt, ram("RateApplicablePercent")).text = str(_q2(percent))

        ms = ET.SubElement(sett, ram("SpecifiedTradeSettlementLineMonetarySummation"))
        ET.SubElement(ms, ram("LineTotalAmount")).text = str(_q2(getattr(it, "net", 0)))

    # Header parties
    agr = ET.SubElement(sctt, ram("ApplicableHeaderTradeAgreement"))

    seller = ET.SubElement(agr, ram("SellerTradeParty"))
    ET.SubElement(seller, ram("Name")).text = _txt(getattr(company, "name", "") if company else "", 160)

    # Seller electronic address (BT-34)
    seller_eas_scheme = _txt(getattr(prof, "issuer_endpoint_scheme", "") or "EM", 10) if prof else "EM"
    seller_eas_id = _txt(getattr(prof, "issuer_endpoint_id", "") or getattr(prof, "issuer_email", "") if prof else "", 255)
    if seller_eas_id:
        uc = ET.SubElement(seller, ram("URIUniversalCommunication"))
        uri = ET.SubElement(uc, ram("URIID"))
        uri.set("schemeID", seller_eas_scheme or "EM")
        uri.text = seller_eas_id

    sadd = ET.SubElement(seller, ram("PostalTradeAddress"))
    for ln in _split_address_lines(_txt(getattr(company, "address", "") if company else "", 255))[:3]:
        ET.SubElement(sadd, ram("LineOne")).text = ln
    ET.SubElement(sadd, ram("CountryID")).text = "DE"

    vat_id = _txt(getattr(company, "vat_id", "") if company else "", 80)
    tax_no = _txt(getattr(company, "tax_number", "") if company else "", 80)
    reg = vat_id or tax_no
    if reg:
        tr = ET.SubElement(seller, ram("SpecifiedTaxRegistration"))
        tid = ET.SubElement(tr, ram("ID"))
        tid.set("schemeID", "VA" if vat_id else "FC")
        tid.text = reg

    buyer = ET.SubElement(agr, ram("BuyerTradeParty"))
    ET.SubElement(buyer, ram("Name")).text = _txt(getattr(inv, "customer_name", ""), 160)

    buyer_eas_scheme = _txt(getattr(inv, "buyer_endpoint_scheme", "") or "EM", 10)
    buyer_eas_id = _txt(getattr(inv, "buyer_endpoint_id", "") or getattr(inv, "customer_email", ""), 255)
    if buyer_eas_id:
        uc = ET.SubElement(buyer, ram("URIUniversalCommunication"))
        uri = ET.SubElement(uc, ram("URIID"))
        uri.set("schemeID", buyer_eas_scheme or "EM")
        uri.text = buyer_eas_id

    badd = ET.SubElement(buyer, ram("PostalTradeAddress"))
    for ln in _split_address_lines(_txt(getattr(inv, "customer_address", ""), 255))[:3]:
        ET.SubElement(badd, ram("LineOne")).text = ln
    cc = _txt(getattr(inv, "country", ""), 2).upper()
    ET.SubElement(badd, ram("CountryID")).text = cc if len(cc) == 2 else "DE"

    # Delivery (service date)
    deliv = ET.SubElement(sctt, ram("ApplicableHeaderTradeDelivery"))
    if getattr(inv, "service_date", None):
        ev = ET.SubElement(deliv, ram("ActualDeliverySupplyChainEvent"))
        odt = ET.SubElement(ev, ram("OccurrenceDateTime"))
        ds = ET.SubElement(odt, udt("DateTimeString"))
        ds.set("format", "102")
        ds.text = _ymd102(getattr(inv, "service_date", None))

    # Settlement
    sett = ET.SubElement(sctt, ram("ApplicableHeaderTradeSettlement"))
    ET.SubElement(sett, ram("InvoiceCurrencyCode")).text = currency

    buyer_ref = _txt(getattr(inv, "buyer_reference", ""), 80)
    if buyer_ref:
        ET.SubElement(sett, ram("BuyerReference")).text = buyer_ref

    # Payment terms
    if getattr(inv, "due_date", None):
        pt = ET.SubElement(sett, ram("SpecifiedTradePaymentTerms"))
        dd = ET.SubElement(pt, ram("DueDateDateTime"))
        ds = ET.SubElement(dd, udt("DateTimeString"))
        ds.set("format", "102")
        ds.text = _ymd102(getattr(inv, "due_date", None))

    # Payment means (SEPA)
    pm = ET.SubElement(sett, ram("SpecifiedTradeSettlementPaymentMeans"))
    ET.SubElement(pm, ram("TypeCode")).text = "58"
    if getattr(prof, "iban", ""):
        acc = ET.SubElement(pm, ram("PayeePartyCreditorFinancialAccount"))
        ET.SubElement(acc, ram("IBANID")).text = _txt(getattr(prof, "iban", ""), 50)
    if getattr(prof, "bic", ""):
        inst = ET.SubElement(pm, ram("PayeeSpecifiedCreditorFinancialInstitution"))
        ET.SubElement(inst, ram("BICID")).text = _txt(getattr(prof, "bic", ""), 30)

    # Taxes (group)
    by_rate: Dict[str, Dict[str, Decimal]] = {}
    for it in items or []:
        rate = _q2(getattr(it, "vat_rate", 0))
        key = f"{rate}"
        by_rate.setdefault(key, {"net": Decimal("0.00"), "vat": Decimal("0.00")})
        by_rate[key]["net"] += _q2(getattr(it, "net", 0))
        by_rate[key]["vat"] += _q2(getattr(it, "vat", 0))

    for key, sums in sorted(by_rate.items(), key=lambda x: Decimal(x[0])):
        rate = Decimal(key)
        cat, percent, reason = _tax_category_for_mode(tax_mode, rate)

        tax = ET.SubElement(sett, ram("ApplicableTradeTax"))
        ET.SubElement(tax, ram("TypeCode")).text = "VAT"
        ET.SubElement(tax, ram("CategoryCode")).text = cat
        ET.SubElement(tax, ram("RateApplicablePercent")).text = str(_q2(percent))
        ET.SubElement(tax, ram("BasisAmount")).text = str(_q2(sums["net"]))
        ET.SubElement(tax, ram("CalculatedAmount")).text = str(_q2(sums["vat"]))
        if reason and cat in ("E", "AE", "Z"):
            ET.SubElement(tax, ram("ExemptionReason")).text = reason[:100]

    # Monetary summation
    ms = ET.SubElement(sett, ram("SpecifiedTradeSettlementHeaderMonetarySummation"))
    ET.SubElement(ms, ram("LineTotalAmount")).text = str(_q2(getattr(inv, "net_total", 0)))
    ET.SubElement(ms, ram("TaxBasisTotalAmount")).text = str(_q2(getattr(inv, "net_total", 0)))
    tta = ET.SubElement(ms, ram("TaxTotalAmount"))
    tta.set("currencyID", currency)
    tta.text = str(_q2(getattr(inv, "vat_total", 0)))
    ET.SubElement(ms, ram("GrandTotalAmount")).text = str(_q2(getattr(inv, "gross_total", 0)))
    ET.SubElement(ms, ram("DuePayableAmount")).text = str(_q2(getattr(inv, "gross_total", 0)))

    xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return xml


# ---------------------------
# ZUGFeRD PDF embedding (pragmatic)
# ---------------------------

def embed_xml_into_pdf(pdf_bytes: bytes, xml_bytes: bytes, xml_filename: str = "factur-x.xml") -> bytes:
    """Embed XML as file attachment into an existing PDF using PyPDF2.

    This creates a hybrid PDF with an embedded XML file (useful in practice).
    It does not guarantee PDF/A-3 compliance.
    """
    try:
        from PyPDF2 import PdfReader, PdfWriter
    except Exception as e:
        raise RuntimeError("PyPDF2 fehlt. Bitte requirements.txt installieren.") from e

    r = PdfReader(BytesIO(pdf_bytes))
    w = PdfWriter()
    for p in r.pages:
        w.add_page(p)

    # Keep original metadata (if any)
    try:
        if r.metadata:
            w.add_metadata({k: v for k, v in (r.metadata or {}).items() if isinstance(k, str)})
    except Exception:
        pass

    # Attach XML
    w.add_attachment(xml_filename, xml_bytes)

    out = BytesIO()
    w.write(out)
    return out.getvalue()


# ===========================
# Incoming / Import helpers
# ===========================

def _localname(tag: str) -> str:
    try:
        return tag.split('}', 1)[1] if '}' in tag else tag
    except Exception:
        return tag


def _first_text_by_localname(root: ET.Element, *names: str) -> str:
    want = {n.lower() for n in names if n}
    for el in root.iter():
        if _localname(el.tag).lower() in want:
            if el.text and str(el.text).strip():
                return str(el.text).strip()
    return ""


def _all_texts_by_localname(root: ET.Element, name: str) -> List[str]:
    want = (name or '').lower()
    out: List[str] = []
    for el in root.iter():
        if _localname(el.tag).lower() == want:
            if el.text and str(el.text).strip():
                out.append(str(el.text).strip())
    return out


def extract_xml_attachments_from_pdf(pdf_bytes: bytes) -> List[Tuple[str, bytes]]:
    """Extract embedded XML attachments from a ZUGFeRD/Factur-X PDF.

    Returns a list of (filename, xml_bytes). Best-effort.
    """
    try:
        from PyPDF2 import PdfReader
    except Exception:
        return []

    try:
        r = PdfReader(BytesIO(pdf_bytes))
    except Exception:
        return []

    found: List[Tuple[str, bytes]] = []

    # PyPDF2 3.x: reader.attachments may exist
    try:
        atts = getattr(r, 'attachments', None)
        if isinstance(atts, dict):
            for fn, data in atts.items():
                if not fn:
                    continue
                try:
                    raw = data
                    if isinstance(raw, str):
                        raw = raw.encode('utf-8', errors='ignore')
                    if isinstance(raw, bytes) and (fn.lower().endswith('.xml') or b'<Invoice' in raw[:5000] or b'CrossIndustryInvoice' in raw[:10000]):
                        found.append((fn, raw))
                except Exception:
                    continue
    except Exception:
        pass

    # Fallback: walk EmbeddedFiles name tree
    if not found:
        try:
            root = r.trailer.get('/Root')
            names = root.get('/Names') if root else None
            emb = names.get('/EmbeddedFiles') if names else None
            name_arr = emb.get('/Names') if emb else None
            if isinstance(name_arr, list):
                # pairs: name, fileSpec
                for i in range(0, len(name_arr), 2):
                    fn = name_arr[i]
                    fs = name_arr[i+1] if i+1 < len(name_arr) else None
                    try:
                        if hasattr(fn, 'get_object'):
                            fn = fn.get_object()
                        fn_s = str(fn)
                        ef = fs.get('/EF') if fs else None
                        fobj = ef.get('/F') if ef else None
                        if fobj and hasattr(fobj, 'get_data'):
                            raw = fobj.get_data()
                            if isinstance(raw, bytes) and (fn_s.lower().endswith('.xml') or b'CrossIndustryInvoice' in raw[:10000] or b'<Invoice' in raw[:5000]):
                                found.append((fn_s, raw))
                    except Exception:
                        continue
        except Exception:
            pass

    # As last resort: scan bytes for XML markers (not reliable)
    if not found:
        try:
            head = pdf_bytes[:2000000]  # 2MB best-effort
            idx = head.find(b'CrossIndustryInvoice')
            if idx != -1:
                start = head.rfind(b'<', 0, idx)
                close = head.find(b'</rsm:CrossIndustryInvoice>', idx)
                if start != -1 and close != -1:
                    xml = head[start:close+len(b'</rsm:CrossIndustryInvoice>')]
                    if b'<?xml' in xml[:200] or b'<rsm:CrossIndustryInvoice' in xml[:200]:
                        found.append(('factur-x.xml', xml))
        except Exception:
            pass

    return found


def parse_incoming_einvoice_xml(xml_bytes: bytes) -> Dict[str, Any]:
    """Parse incoming XRechnung (UBL) or ZUGFeRD/Factur-X (CII) XML.

    Returns a normalized dict usable for UI suggestions.
    """
    out: Dict[str, Any] = {
        'format': '',
        'invoice_no': '',
        'invoice_date': '',
        'due_date': '',
        'seller_name': '',
        'buyer_name': '',
        'currency': 'EUR',
        'net_total': 0.0,
        'vat_total': 0.0,
        'gross_total': 0.0,
        'buyer_reference': '',
        'tax_subtotals': [],
        'hints': {},
    }

    try:
        root = ET.fromstring(xml_bytes)
    except Exception as e:
        out['hints'] = {'error': f'XML parse failed: {e}'}
        return out

    lname = _localname(root.tag).lower()
    fmt = ''
    if lname == 'invoice':
        fmt = 'xrechnung_ubl'
    if 'crossindustryinvoice' in lname:
        fmt = 'zugferd_cii'
    if not fmt:
        try:
            txt = (ET.tostring(root, encoding='utf-8') or b'')[:6000]
            if b'CrossIndustryInvoice' in txt:
                fmt = 'zugferd_cii'
            elif b'Invoice-2' in txt or b'ubl' in txt.lower():
                fmt = 'xrechnung_ubl'
            else:
                fmt = 'unknown'
        except Exception:
            fmt = 'unknown'
    out['format'] = fmt

    if fmt == 'xrechnung_ubl':
        out['invoice_no'] = _first_text_by_localname(root, 'ID')
        out['invoice_date'] = _first_text_by_localname(root, 'IssueDate')
        out['due_date'] = _first_text_by_localname(root, 'DueDate')
        out['currency'] = _first_text_by_localname(root, 'DocumentCurrencyCode') or 'EUR'
        out['buyer_reference'] = _first_text_by_localname(root, 'BuyerReference')

        def _party_name(which: str) -> str:
            for el in root.iter():
                if _localname(el.tag) == which:
                    for sub in el.iter():
                        if _localname(sub.tag).lower() == 'name' and sub.text and sub.text.strip():
                            return sub.text.strip()
            return ''

        out['seller_name'] = _party_name('AccountingSupplierParty')
        out['buyer_name'] = _party_name('AccountingCustomerParty')

        def _money(local: str) -> Decimal:
            for el in root.iter():
                if _localname(el.tag).lower() == local.lower():
                    try:
                        if el.text and el.text.strip():
                            return _q2(el.text)
                    except Exception:
                        continue
            return Decimal('0.00')

        gross = _money('PayableAmount')
        net = _money('TaxExclusiveAmount')
        if net == Decimal('0.00'):
            net = _money('LineExtensionAmount')
        vat = _money('TaxAmount')
        if gross == Decimal('0.00'):
            gross = _money('TaxInclusiveAmount')
        out['net_total'] = float(net)
        out['vat_total'] = float(vat)
        out['gross_total'] = float(gross if gross != Decimal('0.00') else (net + vat))

        subs: List[Dict[str, Any]] = []
        for el in root.iter():
            if _localname(el.tag).lower() == 'taxsubtotal':
                rate = ''
                taxable = ''
                tax = ''
                cat = ''
                reason = ''
                for sub in el.iter():
                    ln = _localname(sub.tag).lower()
                    if ln == 'percent' and sub.text and sub.text.strip():
                        rate = sub.text.strip()
                    elif ln == 'taxableamount' and sub.text and sub.text.strip():
                        taxable = sub.text.strip()
                    elif ln == 'taxamount' and sub.text and sub.text.strip():
                        tax = sub.text.strip()
                    elif ln == 'categorycode' and sub.text and sub.text.strip():
                        cat = sub.text.strip()
                    elif ln == 'taxexemptionreason' and sub.text and sub.text.strip():
                        reason = sub.text.strip()
                if rate or taxable or tax:
                    subs.append({
                        'rate': float(_q2(rate)) if rate else None,
                        'net': float(_q2(taxable)) if taxable else None,
                        'vat': float(_q2(tax)) if tax else None,
                        'category': cat,
                        'reason': reason,
                    })
        out['tax_subtotals'] = subs

    elif fmt == 'zugferd_cii':
        out['invoice_no'] = _first_text_by_localname(root, 'ID')
        dt_strs = _all_texts_by_localname(root, 'DateTimeString')
        issue = ''
        for s in dt_strs:
            if len(s) == 8 and s.isdigit():
                issue = f"{s[0:4]}-{s[4:6]}-{s[6:8]}"
                break
        out['invoice_date'] = issue
        if len(dt_strs) >= 2:
            s = dt_strs[1]
            if len(s) == 8 and s.isdigit():
                out['due_date'] = f"{s[0:4]}-{s[4:6]}-{s[6:8]}"

        out['currency'] = _first_text_by_localname(root, 'InvoiceCurrencyCode') or 'EUR'

        def _party(which: str) -> str:
            for el in root.iter():
                if _localname(el.tag).lower() == which.lower():
                    for sub in el.iter():
                        if _localname(sub.tag).lower() == 'name' and sub.text and sub.text.strip():
                            return sub.text.strip()
            return ''

        out['seller_name'] = _party('SellerTradeParty')
        out['buyer_name'] = _party('BuyerTradeParty')

        def _sum_amount(local: str) -> Decimal:
            for el in root.iter():
                if _localname(el.tag).lower() == local.lower() and el.text and el.text.strip():
                    try:
                        return _q2(el.text)
                    except Exception:
                        continue
            return Decimal('0.00')

        net = _sum_amount('LineTotalAmount')
        gross = _sum_amount('GrandTotalAmount')
        vat = _sum_amount('TaxTotalAmount')
        if gross == Decimal('0.00'):
            gross = net + vat
        out['net_total'] = float(net)
        out['vat_total'] = float(vat)
        out['gross_total'] = float(gross)

        subs: List[Dict[str, Any]] = []
        for el in root.iter():
            if _localname(el.tag).lower() == 'applicabletradetax':
                cur_tax: Dict[str, Any] = {'rate': None, 'net': None, 'vat': None, 'category': '', 'reason': ''}
                for sub in el.iter():
                    ln = _localname(sub.tag).lower()
                    if ln == 'rateapplicablepercent' and sub.text and sub.text.strip():
                        try:
                            cur_tax['rate'] = float(_q2(sub.text))
                        except Exception:
                            pass
                    elif ln == 'basisamount' and sub.text and sub.text.strip():
                        try:
                            cur_tax['net'] = float(_q2(sub.text))
                        except Exception:
                            pass
                    elif ln == 'calculatedamount' and sub.text and sub.text.strip():
                        try:
                            cur_tax['vat'] = float(_q2(sub.text))
                        except Exception:
                            pass
                    elif ln == 'categorycode' and sub.text and sub.text.strip():
                        cur_tax['category'] = sub.text.strip()
                    elif ln == 'exemptionreason' and sub.text and sub.text.strip():
                        cur_tax['reason'] = sub.text.strip()
                subs.append(cur_tax)
        out['tax_subtotals'] = subs

    # Derive hints
    try:
        rates = [s.get('rate') for s in (out.get('tax_subtotals') or []) if isinstance(s, dict) and s.get('rate') is not None]
        uniq = sorted({round(float(r), 2) for r in rates if r is not None})
        out['hints']['vat_rates'] = uniq
        if len(uniq) == 1:
            out['hints']['vat_rate_single'] = uniq[0]
        elif len(uniq) > 1:
            out['hints']['multi_rate'] = True
    except Exception:
        pass

    return out
