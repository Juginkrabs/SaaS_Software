from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import case, func

from ..extensions import db
from ..models import BankMovement, Document, Expense, OpenItem, LedgerEntry, Transaction


def build_customers_summary(customer_scope, customer_model):
    recent_cutoff = datetime.utcnow() - timedelta(days=30)
    return {
        'total': int(customer_scope.count()),
        'active': int(customer_scope.filter(customer_model.status == 'active').count()),
        'at_risk': int(customer_scope.filter(customer_model.status == 'at_risk').count()),
        'b2b': int(customer_scope.filter(customer_model.customer_type == 'b2b').count()),
        'with_email': int(customer_scope.filter(customer_model.email.isnot(None), customer_model.email != '').count()),
        'recent_30d': int(customer_scope.filter(customer_model.created_at >= recent_cutoff).count()),
    }


def build_expense_summary(user_id: int, active_company_id: int | None, today, docs_limit: int = 25, bank_limit: int = 25):
    company_filter = (Expense.company_id == active_company_id) | (Expense.company_id.is_(None))
    scope_all = Expense.query.filter(Expense.user_id == user_id, company_filter)

    docs = []
    bank_unmatched = []
    try:
        docs = Document.query.filter(
            Document.user_id == user_id,
            (Document.company_id == active_company_id) | (Document.company_id.is_(None)),
        ).order_by(Document.created_at.desc()).limit(docs_limit).all()
    except Exception:
        docs = []
    try:
        bank_unmatched = BankMovement.query.filter(
            BankMovement.user_id == user_id,
            (BankMovement.company_id == active_company_id) | (BankMovement.company_id.is_(None)),
        ).filter((BankMovement.matched_type == "") | (BankMovement.matched_type.is_(None))).order_by(BankMovement.booking_date.desc()).limit(bank_limit).all()
    except Exception:
        bank_unmatched = []

    open_amount = float((db.session.query(func.coalesce(func.sum(Expense.gross_amount), 0.0)).filter(
        Expense.user_id == user_id,
        company_filter,
        Expense.status.in_(("open", "partial")),
    ).scalar() or 0.0))
    overdue_amount = float((db.session.query(func.coalesce(func.sum(Expense.gross_amount), 0.0)).filter(
        Expense.user_id == user_id,
        company_filter,
        Expense.status.in_(("open", "partial")),
        Expense.due_date.isnot(None),
        Expense.due_date < today,
    ).scalar() or 0.0))
    due7_count = int(scope_all.filter(
        Expense.status.in_(("open", "partial")),
        Expense.due_date.isnot(None),
        Expense.due_date >= today,
        Expense.due_date <= (today + timedelta(days=7)),
    ).count())

    return {
        'docs': docs,
        'bank_unmatched': bank_unmatched,
        'summary': {
            'overall_count': int(scope_all.count()),
            'open_amount': open_amount,
            'overdue_amount': overdue_amount,
            'due7_count': due7_count,
            'docs_count': len(docs),
            'bank_unmatched_count': len(bank_unmatched),
        },
    }


def build_money_kpis(user_id: int, active_company_id: int | None):
    company_legacy = (Transaction.company_id == active_company_id) | (Transaction.company_id.is_(None))
    company_ledger = (LedgerEntry.company_id == active_company_id) | (LedgerEntry.company_id.is_(None))
    company_open = (OpenItem.company_id == active_company_id) | (OpenItem.company_id.is_(None))

    legacy_cash = float(
        (db.session.query(func.coalesce(func.sum(Transaction.amount), 0.0))
         .filter(Transaction.user_id == user_id, company_legacy)
         .scalar() or 0.0)
    )
    ledger_sum = float(
        (db.session.query(func.coalesce(func.sum(case((LedgerEntry.status == 'posted', LedgerEntry.amount), else_=0.0)), 0.0))
         .filter(LedgerEntry.user_id == user_id, company_ledger)
         .scalar() or 0.0)
    )
    open_sum = float(
        (db.session.query(func.coalesce(func.sum(case((OpenItem.status == 'open', OpenItem.amount_open), else_=0.0)), 0.0))
         .filter(OpenItem.user_id == user_id, company_open)
         .scalar() or 0.0)
    )
    return {
        'legacy_cash': legacy_cash,
        'ledger_sum': ledger_sum,
        'open_sum': open_sum,
    }
