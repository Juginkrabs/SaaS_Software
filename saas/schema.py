"""Tiny schema migration helper for SQLite.

This project uses db.create_all() (no Alembic). To keep upgrades painless,
we add missing columns via ALTER TABLE when running on SQLite.

Safe for fresh installs (columns already exist).
"""

from __future__ import annotations

from typing import Iterable
from sqlalchemy import text


def _get_columns(conn, table: str) -> set[str]:
    try:
        rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
        return {r[1] for r in rows}
    except Exception:
        return set()


def _add_column(conn, table: str, coldef: str):
    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {coldef}"))


def ensure_schema(db):
    """Ensure required columns exist for multi-tenant finance."""
    engine = db.engine
    if engine.dialect.name != "sqlite":
        return

    required: dict[str, Iterable[str]] = {
        "company": [
            "brand_logo_url TEXT",
            "brand_accent TEXT",
            "brand_accent2 TEXT",
            "brand_font TEXT",
            "brand_theme TEXT",
            "brand_preset TEXT",
        ],



        "user": [
            "stripe_customer_id TEXT",
            "stripe_subscription_id TEXT",
            "stripe_price_id TEXT",
            "stripe_current_period_end DATETIME",
            "email_verified INTEGER",
            "email_verify_token_hash TEXT",
            "email_verify_expires_at DATETIME",
            "reset_token_hash TEXT",
            "reset_token_expires_at DATETIME",
            "is_deleted INTEGER",
            "deleted_at DATETIME",
        ],

        "customer": [
            "company_id INTEGER",
            # CRM / Stammdaten
            "customer_no TEXT",
            "customer_type TEXT",
            "status TEXT",
            "industry TEXT",
            "source TEXT",
            "legal_form TEXT",
            "website TEXT",
            "vat_id TEXT",
            "country TEXT",
            "language TEXT",
            "currency TEXT",
            "company_size TEXT",
            "contact_pref TEXT",
            "updated_at DATETIME",
        ],
        "expense": [
            "company_id INTEGER",
            "supplier_id INTEGER",
            "status TEXT",
            "due_date DATE",
            "payment_terms_days INTEGER",
            "discount_percent REAL",
            "discount_days INTEGER",
            "currency TEXT",
            "fx_rate REAL",
            "project TEXT",
            "cost_center TEXT",
            "tags TEXT",
            "account_konto TEXT",
            "counter_account TEXT",
            "tax_key TEXT",
            "document_id INTEGER",
            "open_item_id INTEGER",
            "booked_ledger_entry_id INTEGER",
            "amount_paid REAL",
            "reviewed_at DATETIME",
            "approved_at DATETIME",
            "approved_by_user_id INTEGER",
            "approval_status TEXT",
            "cancelled_at DATETIME"
        ],
        "supplier": [
            "company_id INTEGER",
            "supplier_no TEXT",
            "iban TEXT",
            "bic TEXT",
            "bank_name TEXT",
            "account_holder TEXT",
            "sepa_remittance_hint TEXT"
        ],
        "company_member": [
            "title TEXT",
            "department TEXT",
            "team_label TEXT",
            "is_active INTEGER"
        ],
        "expense_payment": [
            "bank_movement_id INTEGER"
        ],
        "bank_account": ["company_id INTEGER"],
        "transaction": ["company_id INTEGER"],
        "income_entry": [
            "company_id INTEGER",
            "income_type TEXT"
        ],
        "bank_import_batch": ["company_id INTEGER"],
        "bank_movement": ["company_id INTEGER"],
        "document": ["company_id INTEGER"],
        "ledger_entry": ["company_id INTEGER"],
        "audit_event": ["company_id INTEGER"],
        "open_item": ["company_id INTEGER", "customer_id INTEGER", "reminder_stage INTEGER", "last_reminder_at DATETIME", "assignee_role TEXT", "approved_at DATETIME", "approved_by_user_id INTEGER", "approval_status TEXT"],
        "cash_book_entry": ["company_id INTEGER"],
        "vat_period": ["company_id INTEGER"],
        "forecast_scenario": ["company_id INTEGER"],

        # E-Rechnung issuer settings
        "company_invoice_profile": [
            "issuer_endpoint_scheme TEXT",
            "issuer_endpoint_id TEXT",
        ],

        # Umsatz / Invoices (analytics dimensions)
        "invoice": [
            "project TEXT",
            "cost_center TEXT",
            "channel TEXT",
            "country TEXT",
            "salesperson TEXT",
            "customer_address TEXT",
            "customer_email TEXT",
            "customer_phone TEXT",
            "buyer_endpoint_scheme TEXT",
            "buyer_endpoint_id TEXT",
            "buyer_reference TEXT",
            "is_final INTEGER",
            "finalized_at DATETIME",
            "tax_mode TEXT",
            "is_small_amount INTEGER",
            "doc_type TEXT",
            "original_invoice_id INTEGER",
            "approved_at DATETIME",
            "approved_by_user_id INTEGER",
            "approval_status TEXT",
        ],
        "invoice_item": [
            "category TEXT",
            "item_type TEXT",
        ],
    }

    with engine.begin() as conn:
        for table, cols in required.items():
            existing = _get_columns(conn, table)
            if not existing:
                continue
            for coldef in cols:
                colname = coldef.split()[0]
                if colname not in existing:
                    _add_column(conn, table, coldef)


def ensure_postgres_indexes(db):
    """Create performance indexes for Postgres.

    Safe / idempotent: uses CREATE INDEX IF NOT EXISTS.
    This keeps existing installs fast even without running Alembic migrations.
    """
    engine = db.engine
    if (engine.dialect.name or '').lower() not in ('postgresql', 'postgres'):
        return

    stmts = [
        # Background jobs: efficient queue polling
        "CREATE INDEX IF NOT EXISTS ix_background_job_queue ON background_job (status, next_run_at, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_background_job_company_status_created ON background_job (company_id, status, created_at DESC)",

        # Inbox: list by status + recent first
        "CREATE INDEX IF NOT EXISTS ix_receipt_inbox_company_status_created ON receipt_inbox_item (company_id, status, created_at DESC)",

        # Ledger: filter by period/status
        "CREATE INDEX IF NOT EXISTS ix_ledger_entry_company_status_booking ON ledger_entry (company_id, status, booking_date DESC)",

        # Bank movements: matching by date/recent
        "CREATE INDEX IF NOT EXISTS ix_bank_movement_company_booking ON bank_movement (company_id, booking_date DESC)",
        "CREATE INDEX IF NOT EXISTS ix_bank_movement_company_matched ON bank_movement (company_id, matched_at DESC)",

        # Expenses: period/status
        "CREATE INDEX IF NOT EXISTS ix_expense_company_status_invoice ON expense (company_id, status, invoice_date DESC)",
        "CREATE INDEX IF NOT EXISTS ix_expense_company_due ON expense (company_id, due_date)",

        # Customers
        "CREATE INDEX IF NOT EXISTS ix_customer_company_created ON customer (company_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_customer_company_status ON customer (company_id, status)",
        "CREATE INDEX IF NOT EXISTS ix_customer_company_type ON customer (company_id, customer_type)",
        "CREATE INDEX IF NOT EXISTS ix_customer_company_name ON customer (company_id, name)",

        # Invoices
        "CREATE INDEX IF NOT EXISTS ix_invoice_company_created ON invoice (company_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_invoice_company_due ON invoice (company_id, due_date)",
        "CREATE INDEX IF NOT EXISTS ix_invoice_company_taxmode ON invoice (company_id, tax_mode)",
        "CREATE INDEX IF NOT EXISTS ix_invoice_company_status_date ON invoice (company_id, status, invoice_date DESC)",

        # Audit events: fast GoBD exports / timeline
        "CREATE INDEX IF NOT EXISTS ix_audit_event_company_created ON audit_event (company_id, created_at DESC)",

        # Document versions: serve current quickly
        "CREATE INDEX IF NOT EXISTS ix_document_version_document_current ON document_version (document_id, is_current)",



        # Enterprise++ Observability
        "CREATE INDEX IF NOT EXISTS ix_slow_query_event_company_created ON slow_query_event (company_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_slow_query_event_company_duration ON slow_query_event (company_id, duration_ms DESC)",

        # Enterprise++ Alerting
        "CREATE INDEX IF NOT EXISTS ix_ops_alert_rule_company_type ON ops_alert_rule (company_id, rule_type)",
        "CREATE INDEX IF NOT EXISTS ix_ops_alert_event_company_created ON ops_alert_event (company_id, created_at DESC)",
        # Workers
        "CREATE INDEX IF NOT EXISTS ix_worker_heartbeat_last_seen ON worker_heartbeat (last_seen_at DESC)",
    ]

    with engine.begin() as conn:
        for s in stmts:
            try:
                conn.execute(text(s))
            except Exception:
                # Index creation must never block app start.
                continue


def ensure_sqlite_pragmas(db):
    """Apply safe SQLite pragmas for smoother UX.

    Notes:
    - WAL reduces write locks and improves concurrency in dev.
    - NORMAL sync is a common perf/safety tradeoff.
    - foreign_keys ensures relational integrity.

    All statements are best-effort and must never block app start.
    """
    engine = db.engine
    if (engine.dialect.name or '').lower() != 'sqlite':
        return

    stmts = [
        "PRAGMA foreign_keys=ON",
        "PRAGMA journal_mode=WAL",
        "PRAGMA synchronous=NORMAL",
        "PRAGMA temp_store=MEMORY",
    ]

    with engine.begin() as conn:
        for s in stmts:
            try:
                conn.execute(text(s))
            except Exception:
                continue



def ensure_sqlite_indexes(db):
    """Create performance indexes for SQLite.

    SQLite installs often grow large fast (transactions, invoices, audit logs).
    These indexes keep list pages and KPI queries snappy.

    Safe / idempotent: uses CREATE INDEX IF NOT EXISTS.
    """
    engine = db.engine
    if (engine.dialect.name or '').lower() != 'sqlite':
        return

    stmts = [
        # Transactions (Money)
        "CREATE INDEX IF NOT EXISTS ix_transaction_user_company_created ON transaction (user_id, company_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_transaction_user_company_date ON transaction (user_id, company_id, date DESC)",

        # Expenses (lists + due-date workflows)
        "CREATE INDEX IF NOT EXISTS ix_expense_user_company_invoice ON expense (user_id, company_id, invoice_date DESC)",
        "CREATE INDEX IF NOT EXISTS ix_expense_user_company_due ON expense (user_id, company_id, due_date)",
        "CREATE INDEX IF NOT EXISTS ix_expense_user_company_status ON expense (user_id, company_id, status)",
        "CREATE INDEX IF NOT EXISTS ix_expense_user_company_supplier ON expense (user_id, company_id, supplier_name)",

        # Income entries
        "CREATE INDEX IF NOT EXISTS ix_income_entry_user_company_date ON income_entry (user_id, company_id, date DESC)",

        # Bank imports / movements
        "CREATE INDEX IF NOT EXISTS ix_bank_import_batch_user_company_imported ON bank_import_batch (user_id, company_id, imported_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_bank_movement_user_company_created ON bank_movement (user_id, company_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_bank_movement_user_company_booking ON bank_movement (user_id, company_id, booking_date DESC)",

        # Ledger + Open Items
        "CREATE INDEX IF NOT EXISTS ix_ledger_entry_user_company_booking_status ON ledger_entry (user_id, company_id, booking_date DESC, status)",
        "CREATE INDEX IF NOT EXISTS ix_open_item_user_company_created_status ON open_item (user_id, company_id, created_at DESC, status)",

        # Documents / Audit (GoBD export performance)
        "CREATE INDEX IF NOT EXISTS ix_document_user_company_created ON document (user_id, company_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_audit_event_user_company_created ON audit_event (user_id, company_id, created_at DESC)",

        # Customers
        "CREATE INDEX IF NOT EXISTS ix_customer_user_company_created ON customer (user_id, company_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_customer_user_company_status ON customer (user_id, company_id, status)",
        "CREATE INDEX IF NOT EXISTS ix_customer_user_company_type ON customer (user_id, company_id, customer_type)",
        "CREATE INDEX IF NOT EXISTS ix_customer_user_company_name ON customer (user_id, company_id, name)",
        "CREATE INDEX IF NOT EXISTS ix_customer_user_company_updated ON customer (user_id, company_id, updated_at DESC)",

        # Invoices (Umsatz)
        "CREATE INDEX IF NOT EXISTS ix_invoice_user_company_date ON invoice (user_id, company_id, invoice_date DESC)",
        "CREATE INDEX IF NOT EXISTS ix_invoice_user_company_status ON invoice (user_id, company_id, status)",
        "CREATE INDEX IF NOT EXISTS ix_invoice_user_company_created ON invoice (user_id, company_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_invoice_user_company_due ON invoice (user_id, company_id, due_date)",
        "CREATE INDEX IF NOT EXISTS ix_invoice_user_company_taxmode ON invoice (user_id, company_id, tax_mode)",

        # Ops / Observability (if tables exist)
        "CREATE INDEX IF NOT EXISTS ix_slow_query_event_company_created ON slow_query_event (company_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_ops_alert_event_company_created ON ops_alert_event (company_id, created_at DESC)",

        # Work / Bookings
        "CREATE INDEX IF NOT EXISTS ix_work_appointment_user_company_start ON work_appointment (user_id, company_id, start_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_work_appointment_user_company_status ON work_appointment (user_id, company_id, status)",
        "CREATE INDEX IF NOT EXISTS ix_work_appointment_company_customer ON work_appointment (company_id, customer_id)",
        "CREATE INDEX IF NOT EXISTS ix_work_appointment_company_project ON work_appointment (company_id, project_id)",
        "CREATE INDEX IF NOT EXISTS ix_work_appointment_resource_pair ON work_appointment_resource (appointment_id, resource_id)",
        "CREATE INDEX IF NOT EXISTS ix_work_resource_company_status ON work_resource (company_id, status)",
        "CREATE INDEX IF NOT EXISTS ix_booking_type_company_active ON booking_type (company_id, active, sort_order)",
    ]

    with engine.begin() as conn:
        for s in stmts:
            try:
                conn.execute(text(s))
            except Exception:
                # Missing table or unsupported statement must not block start.
                continue
