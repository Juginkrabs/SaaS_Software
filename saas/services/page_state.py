from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from typing import Any, Iterable, Sequence


DEFAULT_PER_PAGE_OPTIONS = (25, 50, 100, 200)


def parse_int_arg(value: Any, default: int) -> int:
    try:
        return int(value)
    except Exception:
        return int(default)


def clamp_allowed(value: Any, allowed: Sequence[Any], default: Any):
    return value if value in allowed else default


def normalize_choice(value: Any, allowed: Iterable[str], default: str = "") -> str:
    normalized = (str(value or "").strip().lower())
    allowed_set = {str(v).strip().lower() for v in allowed}
    return normalized if normalized in allowed_set else default


def parse_flexible_date(value: Any):
    text = (str(value or "").strip())
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except Exception:
            pass
    return None


def normalize_page(page: int, per_page: int, total_count: int) -> int:
    page = max(1, int(page or 1))
    per_page = max(1, int(per_page or 1))
    total_count = max(0, int(total_count or 0))
    if total_count and ((page - 1) * per_page) >= total_count:
        return max(1, ((total_count - 1) // per_page) + 1)
    return page


def compute_income_stats(rows: Iterable[Any], customers: Iterable[Any]):
    total_gross = 0.0
    total_net = 0.0
    total_vat = 0.0

    by_cat = defaultdict(float)
    by_method = defaultdict(float)
    by_day = defaultdict(float)
    by_customer = defaultdict(float)

    for row in rows:
        if (getattr(row, 'status', '') or '') == 'void':
            continue
        gross_amount = float(getattr(row, 'gross_amount', 0.0) or 0.0)
        total_gross += gross_amount
        total_net += float(getattr(row, 'net_amount', 0.0) or 0.0)
        total_vat += float(getattr(row, 'vat_amount', 0.0) or 0.0)

        category = (getattr(row, 'category', '') or 'Ohne Kategorie').strip() or 'Ohne Kategorie'
        method = (getattr(row, 'payment_method', '') or '—').strip() or '—'
        by_cat[category] += gross_amount
        by_method[method] += gross_amount

        row_date = getattr(row, 'date', None)
        if row_date:
            by_day[row_date.isoformat()] += gross_amount

        customer_id = getattr(row, 'customer_id', None)
        if customer_id:
            by_customer[int(customer_id)] += gross_amount

    customer_names = {int(getattr(c, 'id', 0)): (getattr(c, 'name', '') or '').strip() for c in customers if getattr(c, 'id', None)}
    top_customers = [
        {
            'id': cid,
            'name': customer_names.get(cid) or f'Kunde #{cid}',
            'amount': float(amount),
        }
        for cid, amount in sorted(by_customer.items(), key=lambda item: item[1], reverse=True)[:8]
    ]

    return {
        'total_gross': float(total_gross),
        'total_net': float(total_net),
        'total_vat': float(total_vat),
        'top_categories': sorted(by_cat.items(), key=lambda item: item[1], reverse=True)[:8],
        'top_methods': sorted(by_method.items(), key=lambda item: item[1], reverse=True)[:6],
        'top_customers': top_customers,
        'series': [{'d': day, 'v': float(value)} for day, value in sorted(by_day.items(), key=lambda item: item[0])],
    }


def month_keys(end_date: date, months: int = 12):
    if months <= 0:
        return []
    start_month = date(end_date.year, end_date.month, 1)
    out = []
    year = start_month.year
    month = start_month.month - (months - 1)
    while month <= 0:
        month += 12
        year -= 1
    for _ in range(months):
        out.append(f"{year:04d}-{month:02d}")
        month += 1
        if month > 12:
            month = 1
            year += 1
    return out
