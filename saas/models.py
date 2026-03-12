from datetime import datetime
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

from .extensions import db, login_manager

class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    plan = db.Column(db.String(20), default="basic")  # basic | pro | premium
    plan_active = db.Column(db.Boolean, default=False)

    # Billing (optional Stripe integration)
    stripe_customer_id = db.Column(db.String(120), default="")
    stripe_subscription_id = db.Column(db.String(120), default="")
    stripe_price_id = db.Column(db.String(120), default="")
    stripe_current_period_end = db.Column(db.DateTime, nullable=True)

    # Account security
    email_verified = db.Column(db.Boolean, default=False)
    email_verify_token_hash = db.Column(db.String(120), default="")
    email_verify_expires_at = db.Column(db.DateTime, nullable=True)
    reset_token_hash = db.Column(db.String(120), default="")
    reset_token_expires_at = db.Column(db.DateTime, nullable=True)

    # GDPR / account lifecycle
    is_deleted = db.Column(db.Boolean, default=False)
    deleted_at = db.Column(db.DateTime, nullable=True)

    company_name = db.Column(db.String(120), default="")
    business_type = db.Column(db.String(120), default="")

    customers = db.relationship("Customer", backref="user", lazy=True, cascade="all, delete-orphan")
    expenses = db.relationship("Expense", backref="user", lazy=True, cascade="all, delete-orphan")
    bank_accounts = db.relationship("BankAccount", backref="user", lazy=True, cascade="all, delete-orphan")
    transactions = db.relationship("Transaction", backref="user", lazy=True, cascade="all, delete-orphan")

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def is_onboarded(self) -> bool:
        return bool(self.company_name and self.business_type)

@login_manager.user_loader
def load_user(user_id):
    try:
        return db.session.get(User, int(user_id))
    except Exception:
        return None

class Customer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    # Core
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), default="")
    phone = db.Column(db.String(80), default="")


    # Banking (Batch 7: Supplier Payments / SEPA)
    iban = db.Column(db.String(50), default="")
    bic = db.Column(db.String(30), default="")
    bank_name = db.Column(db.String(160), default="")
    account_holder = db.Column(db.String(160), default="")
    sepa_remittance_hint = db.Column(db.String(140), default="")

    address = db.Column(db.String(255), default="")  # legacy/default address
    tags = db.Column(db.String(255), default="")
    notes = db.Column(db.Text, default="")

    # Premium CRM / Stammdaten (SQLite columns ensured in schema.ensure_schema)
    customer_no = db.Column(db.String(80), default="")
    customer_type = db.Column(db.String(20), default="b2b")  # b2b | b2c
    status = db.Column(db.String(20), default="active")      # active | at_risk | inactive
    industry = db.Column(db.String(120), default="")
    source = db.Column(db.String(120), default="")
    legal_form = db.Column(db.String(80), default="")
    website = db.Column(db.String(255), default="")
    vat_id = db.Column(db.String(80), default="")
    country = db.Column(db.String(20), default="DE")
    language = db.Column(db.String(20), default="de")
    currency = db.Column(db.String(10), default="EUR")
    company_size = db.Column(db.String(80), default="")
    contact_pref = db.Column(db.String(120), default="")

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    contacts = db.relationship("CustomerContact", backref="customer", lazy=True, cascade="all, delete-orphan")
    addresses = db.relationship("CustomerAddress", backref="customer", lazy=True, cascade="all, delete-orphan")
    billing_profile = db.relationship("CustomerBillingProfile", backref="customer", uselist=False, cascade="all, delete-orphan")
    tax_profile = db.relationship("CustomerTaxProfile", backref="customer", uselist=False, cascade="all, delete-orphan")
    reminder_events = db.relationship("CustomerReminderEvent", backref="customer", lazy=True, cascade="all, delete-orphan")


class CustomerContact(db.Model):
    """Multiple contacts per customer (Buchhaltung / Einkauf / Entscheider)."""
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)

    name = db.Column(db.String(160), nullable=False)
    role = db.Column(db.String(120), default="")
    email = db.Column(db.String(255), default="")
    phone = db.Column(db.String(80), default="")
    is_primary = db.Column(db.Boolean, default=False)
    notes = db.Column(db.String(255), default="")

    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class CustomerAddress(db.Model):
    """Multiple addresses per customer (billing / shipping / other)."""
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)

    label = db.Column(db.String(120), default="")  # e.g. HQ, Lager, Projekt X
    addr_type = db.Column(db.String(30), default="billing")  # billing | shipping | other

    recipient = db.Column(db.String(160), default="")  # z.Hd. / Ansprechpartner
    line1 = db.Column(db.String(160), default="")
    line2 = db.Column(db.String(160), default="")
    postal_code = db.Column(db.String(20), default="")
    city = db.Column(db.String(80), default="")
    state = db.Column(db.String(80), default="")
    country = db.Column(db.String(20), default="DE")

    is_default_billing = db.Column(db.Boolean, default=False)
    is_default_shipping = db.Column(db.Boolean, default=False)

    notes = db.Column(db.String(255), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class CustomerBillingProfile(db.Model):
    """Payment terms, preferred payment method, credit limit, reminder settings."""
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, unique=True, index=True)

    payment_terms_days = db.Column(db.Integer, default=14)
    discount_percent = db.Column(db.Numeric(14, 4, asdecimal=False), default=0.0)
    discount_days = db.Column(db.Integer, default=0)

    payment_method = db.Column(db.String(60), default="")  # Überweisung, PayPal, SEPA, Stripe ...
    iban = db.Column(db.String(50), default="")
    bic = db.Column(db.String(30), default="")
    sepa_mandate_ref = db.Column(db.String(80), default="")
    sepa_valid_from = db.Column(db.Date, nullable=True)

    credit_limit = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    on_hold = db.Column(db.Boolean, default=False)

    reminder_level = db.Column(db.Integer, default=0)  # 0..3
    reminder_email = db.Column(db.String(255), default="")
    notes = db.Column(db.String(255), default="")

    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class CustomerTaxProfile(db.Model):
    """Tax mode + E‑Rechnung routing defaults for invoices."""
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, unique=True, index=True)

    tax_mode = db.Column(db.String(20), default="standard")  # standard | small_business | reverse_charge | eu_b2b | export
    vat_id = db.Column(db.String(80), default="")  # optional override (else Customer.vat_id)

    # Simple syntax check (no VIES call; still useful)
    vat_id_valid = db.Column(db.Boolean, default=False)
    vat_checked_at = db.Column(db.DateTime, nullable=True)

    # E‑Rechnung buyer endpoint (BT‑34) + reference (BT‑10)
    buyer_endpoint_scheme = db.Column(db.String(10), default="EM")
    buyer_endpoint_id = db.Column(db.String(255), default="")
    buyer_reference = db.Column(db.String(80), default="")

    # Optional flags / notes
    is_public_sector = db.Column(db.Boolean, default=False)
    tax_exemption_reason = db.Column(db.String(255), default="")

    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class CustomerReminderEvent(db.Model):
    """Internal reminder log (Mahnstufe) on customer level."""
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)
    open_item_id = db.Column(db.Integer, nullable=True)
    stage = db.Column(db.Integer, default=1)  # 1..3
    channel = db.Column(db.String(30), default="internal")  # internal | email | letter
    note = db.Column(db.String(255), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class CustomerAutomationRule(db.Model):
    """Simple per-customer automation rules (Punkt 11)."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)

    name = db.Column(db.String(160), default="")
    enabled = db.Column(db.Boolean, default=True)

    trigger_type = db.Column(db.String(40), default="overdue_days")  # overdue_days | open_amount_gt | no_activity_days
    trigger_params = db.Column(db.JSON, nullable=True)  # e.g. {"days": 10}

    action_type = db.Column(db.String(40), default="create_task")  # create_task | bump_reminder | add_tag | set_status
    action_params = db.Column(db.JSON, nullable=True)

    cooldown_hours = db.Column(db.Integer, default=24)
    last_fired_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class CustomerAutomationRunLog(db.Model):
    """Append-only run log so automations are explainable/auditable."""
    id = db.Column(db.Integer, primary_key=True)
    rule_id = db.Column(db.Integer, db.ForeignKey("customer_automation_rule.id"), nullable=False, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)
    ran_at = db.Column(db.DateTime, default=datetime.utcnow)
    matched = db.Column(db.Boolean, default=False)
    result = db.Column(db.JSON, nullable=True)


class CustomerPortalToken(db.Model):
    """Customer portal access token (Punkt 12). Token is stored as sha256 hash."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)

    token_hash = db.Column(db.String(64), nullable=False, unique=True, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=True)
    revoked_at = db.Column(db.DateTime, nullable=True)
    note = db.Column(db.String(255), default="")


class CustomerDocumentLink(db.Model):
    """Links GoBD Document records to a customer (stable even if customer name changes)."""
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)
    document_id = db.Column(db.Integer, db.ForeignKey("document.id"), nullable=False, index=True)
    label = db.Column(db.String(120), default="")  # optional, e.g. Vertrag, NDA
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint("customer_id", "document_id", name="uq_customer_document"),)


class CustomerActivityEvent(db.Model):
    """CRM Timeline events + tasks."""
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)

    kind = db.Column(db.String(30), default="note")  # note | call | email | meeting | task | system
    title = db.Column(db.String(160), default="")
    body = db.Column(db.Text, default="")

    due_date = db.Column(db.Date, nullable=True)
    done = db.Column(db.Boolean, default=False)

    actor = db.Column(db.String(255), default="")  # email or name
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Quote(db.Model):
    """Customer quote / offer (Angebot)."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)

    quote_no = db.Column(db.String(80), nullable=False, index=True)
    quote_date = db.Column(db.Date, nullable=True)
    valid_until = db.Column(db.Date, nullable=True)

    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=True, index=True)
    customer_name = db.Column(db.String(160), default="")
    customer_address = db.Column(db.String(255), default="")
    customer_email = db.Column(db.String(255), default="")
    customer_phone = db.Column(db.String(80), default="")

    currency = db.Column(db.String(10), default="EUR")
    net_total = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat_total = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    gross_total = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)

    status = db.Column(db.String(20), default="draft")  # draft | sent | accepted | declined | converted
    notes = db.Column(db.Text, default="")
    tax_mode = db.Column(db.String(20), default="standard")

    converted_invoice_id = db.Column(db.Integer, db.ForeignKey("invoice.id"), nullable=True, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    items = db.relationship("QuoteItem", backref="quote", lazy=True, cascade="all, delete-orphan")


class QuoteItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    quote_id = db.Column(db.Integer, db.ForeignKey("quote.id"), nullable=False, index=True)

    description = db.Column(db.String(255), default="")
    category = db.Column(db.String(120), default="")
    qty = db.Column(db.Numeric(14, 4, asdecimal=False), default=1.0)
    unit_price_net = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=19.0)

    net = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    gross = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)


class QuoteEvent(db.Model):
    """Timeline / Historie für Angebote."""
    id = db.Column(db.Integer, primary_key=True)
    quote_id = db.Column(db.Integer, db.ForeignKey("quote.id"), nullable=False, index=True)
    event_type = db.Column(db.String(40), default="update")
    title = db.Column(db.String(160), default="")
    body = db.Column(db.Text, default="")
    actor = db.Column(db.String(255), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class SalesOrder(db.Model):
    """Auftrag / Order zwischen Angebot und Rechnung."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)

    order_no = db.Column(db.String(80), nullable=False, index=True)
    order_date = db.Column(db.Date, nullable=True)

    source_quote_id = db.Column(db.Integer, db.ForeignKey("quote.id"), nullable=True, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=True, index=True)
    customer_name = db.Column(db.String(160), default="")
    customer_address = db.Column(db.String(255), default="")
    customer_email = db.Column(db.String(255), default="")
    customer_phone = db.Column(db.String(80), default="")

    currency = db.Column(db.String(10), default="EUR")
    status = db.Column(db.String(30), default="open")  # draft | open | partial_invoiced | invoiced | completed | cancelled
    tax_mode = db.Column(db.String(20), default="standard")

    project = db.Column(db.String(160), default="")
    reference = db.Column(db.String(120), default="")
    notes = db.Column(db.Text, default="")

    net_total = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat_total = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    gross_total = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    invoiced_net_total = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    invoiced_vat_total = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    invoiced_gross_total = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class SalesOrderItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("sales_order.id"), nullable=False, index=True)
    source_quote_item_id = db.Column(db.Integer, db.ForeignKey("quote_item.id"), nullable=True, index=True)

    description = db.Column(db.String(255), default="")
    category = db.Column(db.String(120), default="")
    item_type = db.Column(db.String(40), default="service")
    qty_ordered = db.Column(db.Numeric(14, 4, asdecimal=False), default=1.0)
    qty_invoiced = db.Column(db.Numeric(14, 4, asdecimal=False), default=0.0)
    unit_price_net = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=19.0)

    net = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    gross = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)


class SalesOrderEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("sales_order.id"), nullable=False, index=True)
    event_type = db.Column(db.String(40), default="update")
    title = db.Column(db.String(160), default="")
    body = db.Column(db.Text, default="")
    actor = db.Column(db.String(255), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class SalesOrderInvoiceLink(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("sales_order.id"), nullable=False, index=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("invoice.id"), nullable=False, index=True)
    billed_percent = db.Column(db.Numeric(14, 4, asdecimal=False), default=0.0)
    invoice_amount_net = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    invoice_amount_vat = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    invoice_amount_gross = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    note = db.Column(db.String(255), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Expense(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    supplier_id = db.Column(db.Integer, db.ForeignKey('supplier.id'), nullable=True, index=True)

    supplier_name = db.Column(db.String(120), nullable=False)
    supplier_address = db.Column(db.String(255), default="")
    supplier_vat_id = db.Column(db.String(80), default="")

    invoice_number = db.Column(db.String(80), default="")
    invoice_date = db.Column(db.Date, nullable=True)
    service_date = db.Column(db.Date, nullable=True)
    invoice_type = db.Column(db.String(30), default="Rechnung")

    net_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    gross_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=19.0)
    input_vat_deductible = db.Column(db.Boolean, default=True)

    reverse_charge = db.Column(db.Boolean, default=False)
    intra_community = db.Column(db.Boolean, default=False)
    third_country_customs = db.Column(db.Boolean, default=False)

    payment_method = db.Column(db.String(60), default="")
    payment_date = db.Column(db.Date, nullable=True)
    paid = db.Column(db.Boolean, default=False)

    category = db.Column(db.String(80), default="")
    description = db.Column(db.String(255), default="")
    notes = db.Column(db.Text, default="")
    attachment_name = db.Column(db.String(255), default="")

    # v2 / Premium fields
    status = db.Column(db.String(20), default="open")  # draft | open | partial | paid | canceled
    due_date = db.Column(db.Date, nullable=True)
    payment_terms_days = db.Column(db.Integer, default=0)
    discount_percent = db.Column(db.Numeric(14, 4, asdecimal=False), default=0.0)
    discount_days = db.Column(db.Integer, default=0)

    currency = db.Column(db.String(10), default="EUR")
    fx_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=1.0)

    project = db.Column(db.String(80), default="")
    cost_center = db.Column(db.String(80), default="")
    tags = db.Column(db.String(255), default="")

    account_konto = db.Column(db.String(20), default="")
    counter_account = db.Column(db.String(20), default="")
    tax_key = db.Column(db.String(10), default="")

    document_id = db.Column(db.Integer, db.ForeignKey("document.id"), nullable=True, index=True)
    open_item_id = db.Column(db.Integer, db.ForeignKey("open_item.id"), nullable=True, index=True)
    booked_ledger_entry_id = db.Column(db.Integer, db.ForeignKey("ledger_entry.id"), nullable=True, index=True)

    amount_paid = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)

    reviewed_at = db.Column(db.DateTime, nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    cancelled_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    lines = db.relationship("ExpenseLine", backref="expense", lazy=True, cascade="all, delete-orphan")
    payments = db.relationship("ExpensePayment", backref="expense", lazy=True, cascade="all, delete-orphan")
    workflow_events = db.relationship("ExpenseWorkflowEvent", backref="expense", lazy=True, cascade="all, delete-orphan")

class Supplier(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    name = db.Column(db.String(160), nullable=False, index=True)
    supplier_no = db.Column(db.String(80), default="", index=True)
    address = db.Column(db.String(255), default="")
    vat_id = db.Column(db.String(80), default="")

    email = db.Column(db.String(255), default="")
    phone = db.Column(db.String(80), default="")

    default_category = db.Column(db.String(80), default="")
    default_account_konto = db.Column(db.String(20), default="")
    default_tax_key = db.Column(db.String(10), default="")
    default_payment_terms_days = db.Column(db.Integer, default=14)
    default_payment_method = db.Column(db.String(60), default="")

    # Banking (used by supplier payments / SEPA export)
    iban = db.Column(db.String(50), default="")
    bic = db.Column(db.String(30), default="")
    bank_name = db.Column(db.String(160), default="")
    account_holder = db.Column(db.String(160), default="")
    sepa_remittance_hint = db.Column(db.String(140), default="")

    tags = db.Column(db.String(255), default="")
    notes = db.Column(db.Text, default="")

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    contacts = db.relationship("SupplierContact", backref="supplier", lazy=True, cascade="all, delete-orphan")

    __table_args__ = (db.UniqueConstraint("user_id", "company_id", "name", name="uq_supplier_user_company_name"),)


class SupplierContact(db.Model):
    """Multiple contacts per supplier (procurement, accounting, sales rep, dispatch, etc.)."""
    id = db.Column(db.Integer, primary_key=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey("supplier.id"), nullable=False, index=True)

    name = db.Column(db.String(160), nullable=False)
    role = db.Column(db.String(120), default="")
    department = db.Column(db.String(120), default="")
    email = db.Column(db.String(255), default="")
    phone = db.Column(db.String(80), default="")
    mobile = db.Column(db.String(80), default="")

    is_primary = db.Column(db.Boolean, default=False)
    is_billing = db.Column(db.Boolean, default=False)
    is_procurement = db.Column(db.Boolean, default=False)
    is_active = db.Column(db.Boolean, default=True)

    notes = db.Column(db.String(255), default="")

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)



# ============================
# Purchases Workspace (Batch 7): Supplier Payment Runs (Zahlungslauf) + Matching + SEPA Export
# ============================

class SupplierPaymentRun(db.Model):
    """Zahlungslauf für Lieferanten-Zahlungen.

    Status:
      - planned: Auswahl erstellt (SEPA-Export möglich)
      - executed: Zahlungen im System gebucht (ExpensePayment erstellt)
      - cancelled: abgebrochen (ohne Buchung oder rückgängig markiert)

    Branchen-neutral: referenziert offene Posten (OpenItem) + Ausgaben (Expense),
    funktioniert unabhängig von Branche/Modul.
    """
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    run_no = db.Column(db.String(40), default="", index=True)
    title = db.Column(db.String(160), default="Zahlungslauf")
    status = db.Column(db.String(20), default="planned")  # planned | executed | cancelled

    payment_date = db.Column(db.Date, nullable=True)
    method = db.Column(db.String(60), default="Bank")
    source_bank_account_id = db.Column(db.Integer, db.ForeignKey("bank_account.id"), nullable=True, index=True)

    currency = db.Column(db.String(10), default="EUR")
    total_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)

    sepa_document_id = db.Column(db.Integer, db.ForeignKey("document.id"), nullable=True, index=True)
    sepa_exported_at = db.Column(db.DateTime, nullable=True)

    executed_at = db.Column(db.DateTime, nullable=True)
    notes = db.Column(db.Text, default="")

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    items = db.relationship("SupplierPaymentRunItem", backref="run", lazy=True, cascade="all, delete-orphan")


class SupplierPaymentRunItem(db.Model):
    """Einzelposition im Zahlungslauf (kann Teilzahlung sein)."""
    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.Integer, db.ForeignKey("supplier_payment_run.id"), nullable=False, index=True)

    open_item_id = db.Column(db.Integer, db.ForeignKey("open_item.id"), nullable=True, index=True)
    expense_id = db.Column(db.Integer, db.ForeignKey("expense.id"), nullable=True, index=True)

    supplier_id = db.Column(db.Integer, db.ForeignKey("supplier.id"), nullable=True, index=True)
    supplier_name = db.Column(db.String(160), default="")
    supplier_iban = db.Column(db.String(50), default="")
    supplier_bic = db.Column(db.String(30), default="")

    invoice_number = db.Column(db.String(80), default="")
    due_date = db.Column(db.Date, nullable=True)

    amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    currency = db.Column(db.String(10), default="EUR")
    purpose = db.Column(db.String(140), default="")
    end_to_end_id = db.Column(db.String(80), default="")

    status = db.Column(db.String(20), default="planned")  # planned | executed | matched | cancelled
    expense_payment_id = db.Column(db.Integer, db.ForeignKey("expense_payment.id"), nullable=True, index=True)
    bank_movement_id = db.Column(db.Integer, db.ForeignKey("bank_movement.id"), nullable=True, index=True)

    executed_at = db.Column(db.DateTime, nullable=True)
    matched_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)



class ExpenseLine(db.Model):
    # Positions / Splits pro Ausgabe
    id = db.Column(db.Integer, primary_key=True)
    expense_id = db.Column(db.Integer, db.ForeignKey("expense.id"), nullable=False, index=True)

    position_no = db.Column(db.Integer, default=1)
    description = db.Column(db.String(255), default="")

    quantity = db.Column(db.Numeric(14, 4, asdecimal=False), default=1.0)
    unit_price_net = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)

    net_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=19.0)
    vat_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    gross_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)

    category = db.Column(db.String(80), default="")
    account_konto = db.Column(db.String(20), default="")
    tax_key = db.Column(db.String(10), default="")
    cost_center = db.Column(db.String(80), default="")
    project = db.Column(db.String(80), default="")
    tags = db.Column(db.String(255), default="")

    nondeductible_percent = db.Column(db.Numeric(14, 4, asdecimal=False), default=0.0)  # 0..100 (teilweise abzugsfähig)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class ExpensePayment(db.Model):
    # Teilzahlungen / Zahlungshistorie pro Ausgabe
    id = db.Column(db.Integer, primary_key=True)
    expense_id = db.Column(db.Integer, db.ForeignKey("expense.id"), nullable=False, index=True)


    legacy_transaction_id = db.Column(db.Integer, db.ForeignKey("transaction.id"), nullable=True, index=True)

    bank_movement_id = db.Column(db.Integer, db.ForeignKey("bank_movement.id"), nullable=True, index=True)

    date = db.Column(db.Date, nullable=True)
    amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    method = db.Column(db.String(60), default="")
    reference = db.Column(db.String(120), default="")
    note = db.Column(db.String(255), default="")

    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class ExpenseWorkflowEvent(db.Model):
    # Freigabe-/Workflow-Log
    id = db.Column(db.Integer, primary_key=True)
    expense_id = db.Column(db.Integer, db.ForeignKey("expense.id"), nullable=False, index=True)

    actor = db.Column(db.String(255), default="")
    action = db.Column(db.String(40), default="note")  # create | update | review | approve | reject | cancel | book | note
    note = db.Column(db.String(255), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class ExpenseAutoRule(db.Model):
    # Regeln: Auto-Kategorisierung / Kontierung / Tags.
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    name = db.Column(db.String(160), default="")
    enabled = db.Column(db.Boolean, default=True)

    supplier_contains = db.Column(db.String(120), default="")
    text_contains = db.Column(db.String(120), default="")

    set_category = db.Column(db.String(80), default="")
    set_account_konto = db.Column(db.String(20), default="")
    set_tax_key = db.Column(db.String(10), default="")
    add_tags = db.Column(db.String(255), default="")

    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Budget(db.Model):
    # Budgets pro Zeitraum + Dimensionen (Kategorie/Projekt/Kostenstelle)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    name = db.Column(db.String(160), default="")
    category = db.Column(db.String(80), default="")
    cost_center = db.Column(db.String(80), default="")
    project = db.Column(db.String(80), default="")

    period_type = db.Column(db.String(10), default="month")  # month | quarter | year
    year = db.Column(db.Integer, default=0)
    period = db.Column(db.Integer, default=1)  # month 1..12 | quarter 1..4 | year 1

    amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    currency = db.Column(db.String(10), default="EUR")

    rollover = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class RecurringExpenseRule(db.Model):
    # Wiederkehrende Ausgaben / Abos -> erzeugt Drafts
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    name = db.Column(db.String(160), default="")
    supplier_name = db.Column(db.String(160), default="")
    category = db.Column(db.String(80), default="")

    amount_gross = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=19.0)
    payment_method = db.Column(db.String(60), default="")

    rrule = db.Column(db.String(200), default="FREQ=MONTHLY;INTERVAL=1")
    next_run_date = db.Column(db.Date, nullable=True)
    active = db.Column(db.Boolean, default=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
class RecurringIncomeRule(db.Model):
    """Wiederkehrende Einnahmen / Abos (Punkt 5).

    Kann entweder:
    - einen Cash‑In Eintrag (IncomeEntry) erzeugen oder
    - eine Rechnung (Invoice) als Entwurf erzeugen (finalisierbar via Umsatz‑Workflow)

    rrule: minimaler RFC5545‑Subset (FREQ=DAILY|WEEKLY|MONTHLY|YEARLY;INTERVAL=n)
    """
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    name = db.Column(db.String(160), default="")
    mode = db.Column(db.String(20), default="invoice")  # invoice | income
    create_as_draft = db.Column(db.Boolean, default=True)

    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=True, index=True)
    customer_name = db.Column(db.String(160), default="")
    customer_email = db.Column(db.String(255), default="")
    customer_vat_id = db.Column(db.String(80), default="")
    customer_address = db.Column(db.String(255), default="")

    description = db.Column(db.String(255), default="")
    category = db.Column(db.String(80), default="")
    income_type = db.Column(db.String(40), default="service")

    tax_mode = db.Column(db.String(20), default="standard")  # standard | small_business | reverse_charge | eu_b2b | export | taxfree
    vat_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=19.0)
    amount_gross = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    currency = db.Column(db.String(10), default="EUR")
    payment_method = db.Column(db.String(60), default="")

    # invoice line defaults
    item_desc = db.Column(db.String(255), default="")
    item_qty = db.Column(db.Numeric(14, 4, asdecimal=False), default=1.0)
    item_unit_net = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)

    rrule = db.Column(db.String(200), default="FREQ=MONTHLY;INTERVAL=1")
    next_run_date = db.Column(db.Date, nullable=True)
    last_run_at = db.Column(db.DateTime, nullable=True)
    active = db.Column(db.Boolean, default=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class BankAccount(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    name = db.Column(db.String(120), nullable=False)
    iban = db.Column(db.String(50), default="")
    bank_name = db.Column(db.String(120), default="")
    currency = db.Column(db.String(10), default="EUR")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Transaction(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    date = db.Column(db.Date, nullable=True)
    description = db.Column(db.String(255), default="")
    amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    category = db.Column(db.String(80), default="")
    source = db.Column(db.String(40), default="manual")  # manual | bank_csv
    matched_expense_id = db.Column(db.Integer, db.ForeignKey("expense.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class IncomeEntry(db.Model):
    """Einnahme (Cash-In) – universell für alle Branchen.

    Ziel: schnelle Erfassung von Zahlungseingängen inkl. Steuer/Dimensionen,
    ohne Rechnungsworkflow (der bleibt in /umsatz / invoices).

    Optional wird ein Legacy-Transaction erzeugt (für Dashboard/Cashflow).
    """

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=True, index=True)

    date = db.Column(db.Date, nullable=True)
    description = db.Column(db.String(255), default="")
    category = db.Column(db.String(80), default="")
    income_type = db.Column(db.String(40), default="service")  # service | product_physical | product_digital | license | commission | rent | project | participation | oneoff | installment

    # Tax (DE-ready light)
    tax_mode = db.Column(db.String(20), default="standard")  # standard | small_business | reverse_charge | taxfree
    vat_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=19.0)
    net_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    gross_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)

    currency = db.Column(db.String(10), default="EUR")
    country = db.Column(db.String(20), default="DE")

    # Payment
    status = db.Column(db.String(20), default="received")  # received | open | partial | void
    payment_method = db.Column(db.String(60), default="")
    reference = db.Column(db.String(120), default="")
    received_gross = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)  # for partial receipts

    # Dimensions (branchen-neutral)
    project = db.Column(db.String(80), default="")
    cost_center = db.Column(db.String(80), default="")
    channel = db.Column(db.String(80), default="")
    salesperson = db.Column(db.String(120), default="")

    notes = db.Column(db.Text, default="")

    # Attachment / GoBD
    attachment_name = db.Column(db.String(255), default="")
    document_id = db.Column(db.Integer, db.ForeignKey("document.id"), nullable=True, index=True)

    # Link to legacy transaction (cashflow)
    legacy_transaction_id = db.Column(db.Integer, db.ForeignKey("transaction.id"), nullable=True, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

# ============================
# Finance (Enterprise / GoBD)
# ============================
import hashlib
import json

class BankAccountDetails(db.Model):
    """Zusatzdaten zum bestehenden BankAccount (ohne Schema-Änderung am Legacy-Modell)."""
    id = db.Column(db.Integer, primary_key=True)
    bank_account_id = db.Column(db.Integer, db.ForeignKey("bank_account.id"), nullable=False, unique=True, index=True)

    bic = db.Column(db.String(30), default="")
    account_type = db.Column(db.String(40), default="Geschäftskonto")  # Geschäftskonto | Privat | Kreditkarte | PayPal | Kasse
    opening_balance = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    last_known_balance = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    active = db.Column(db.Boolean, default=True)
    notes = db.Column(db.Text, default="")

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class BankImportBatch(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)
    bank_account_id = db.Column(db.Integer, db.ForeignKey("bank_account.id"), nullable=False, index=True)

    source_format = db.Column(db.String(30), default="csv")  # csv | mt940 | camt053
    original_filename = db.Column(db.String(255), default="")
    sha256 = db.Column(db.String(64), default="")
    row_count = db.Column(db.Integer, default=0)
    imported_at = db.Column(db.DateTime, default=datetime.utcnow)

class BankMovement(db.Model):
    """Bankumsatz-Zeile (Kontoauszug)."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    bank_account_id = db.Column(db.Integer, db.ForeignKey("bank_account.id"), nullable=False, index=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("bank_import_batch.id"), nullable=True, index=True)

    booking_date = db.Column(db.Date, nullable=True)
    value_date = db.Column(db.Date, nullable=True)
    description = db.Column(db.String(255), default="")
    amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    currency = db.Column(db.String(10), default="EUR")

    counterparty_name = db.Column(db.String(160), default="")
    counterparty_iban = db.Column(db.String(50), default="")
    end_to_end_id = db.Column(db.String(80), default="")
    reference = db.Column(db.String(255), default="")

    # Matching
    matched_type = db.Column(db.String(30), default="")  # expense | open_item | ledger
    matched_id = db.Column(db.Integer, nullable=True)
    matched_at = db.Column(db.DateTime, nullable=True)

    # Link to legacy Transaction (für bestehende Dashboards)
    legacy_transaction_id = db.Column(db.Integer, db.ForeignKey("transaction.id"), nullable=True, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Document(db.Model):
    """GoBD: Beleg-Container (Versionierung über DocumentVersion)."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    title = db.Column(db.String(200), default="")
    doc_type = db.Column(db.String(40), default="Beleg")  # Rechnung | Quittung | Vertrag | Sonstiges
    partner_name = db.Column(db.String(160), default="")
    doc_date = db.Column(db.Date, nullable=True)

    total_gross = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    currency = db.Column(db.String(10), default="EUR")

    locked = db.Column(db.Boolean, default=False)  # wenn True: Inhalt nur via neue Version, nicht überschreibbar
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class DocumentVersion(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    document_id = db.Column(db.Integer, db.ForeignKey("document.id"), nullable=False, index=True)

    version_no = db.Column(db.Integer, default=1)
    original_filename = db.Column(db.String(255), default="")
    stored_filename = db.Column(db.String(255), default="")
    mime_type = db.Column(db.String(120), default="")
    size_bytes = db.Column(db.Integer, default=0)

    sha256 = db.Column(db.String(64), default="")
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_current = db.Column(db.Boolean, default=True)
    note = db.Column(db.String(255), default="")


class ReceiptInboxItem(db.Model):
    """Beleg-Inbox Item (Batch 5).

    Ziel: Upload-Queue für Belege (PDF/JPG/PNG), optionale Analyse (PDF-Text-Extraktion
    + heuristische Vorschläge), Matching zu Bankumsätzen und Konvertierung in Ausgaben.

    Branchen-neutral: Zusätzlich können beliebige Zusatzdaten in meta_json gespeichert
    werden (z. B. Custom Fields / Projekt-/Kostenstellenlogik je Branche).
    """

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    status = db.Column(db.String(30), default="new", index=True)  # new | analyzed | converted | archived
    source = db.Column(db.String(30), default="upload")  # upload | email | api (future)

    document_id = db.Column(db.Integer, db.ForeignKey("document.id"), nullable=True, index=True)
    expense_id = db.Column(db.Integer, db.ForeignKey("expense.id"), nullable=True, index=True)
    matched_bank_movement_id = db.Column(db.Integer, db.ForeignKey("bank_movement.id"), nullable=True, index=True)

    extracted_text = db.Column(db.Text, default="")  # best-effort, only for PDF currently
    parse_json = db.Column(db.JSON, nullable=True)    # extracted fields (date/amount/vendor)
    meta_json = db.Column(db.JSON, nullable=True)     # suggestions + UI state + custom fields payload

    note = db.Column(db.String(255), default="")

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class LedgerEntry(db.Model):
    """Vereinfachtes Journal (DATEV-Exportfähig) + GoBD Hash-Chain."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    entry_no = db.Column(db.Integer, default=0, index=True)

    booking_date = db.Column(db.Date, nullable=True)  # Buchungsdatum
    doc_date = db.Column(db.Date, nullable=True)      # Belegdatum
    doc_no = db.Column(db.String(80), default="")
    text = db.Column(db.String(255), default="")

    amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)         # Bruttobetrag (Vorzeichen erlaubt)
    currency = db.Column(db.String(10), default="EUR")

    konto = db.Column(db.String(20), default="")      # Konto (SKR03/04)
    gegenkonto = db.Column(db.String(20), default="") # Gegenkonto

    tax_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=0.0)
    tax_key = db.Column(db.String(10), default="")    # DATEV-Steuerschlüssel

    cost_center = db.Column(db.String(30), default="")
    cost_unit = db.Column(db.String(30), default="")

    document_id = db.Column(db.Integer, db.ForeignKey("document.id"), nullable=True, index=True)

    status = db.Column(db.String(20), default="draft")  # draft | posted | reversed
    reversed_entry_id = db.Column(db.Integer, db.ForeignKey("ledger_entry.id"), nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    posted_at = db.Column(db.DateTime, nullable=True)

    prev_hash = db.Column(db.String(64), default="")
    entry_hash = db.Column(db.String(64), default="")

    def canonical_payload(self) -> str:
        obj = {
            "entry_no": int(self.entry_no or 0),
            "booking_date": self.booking_date.isoformat() if self.booking_date else "",
            "doc_date": self.doc_date.isoformat() if self.doc_date else "",
            "doc_no": (self.doc_no or "").strip(),
            "text": (self.text or "").strip(),
            "amount": float(self.amount or 0.0),
            "currency": (self.currency or "EUR").strip().upper(),
            "konto": (self.konto or "").strip(),
            "gegenkonto": (self.gegenkonto or "").strip(),
            "tax_rate": float(self.tax_rate or 0.0),
            "tax_key": (self.tax_key or "").strip(),
            "cost_center": (self.cost_center or "").strip(),
            "cost_unit": (self.cost_unit or "").strip(),
            "document_id": int(self.document_id or 0),
            "status": (self.status or "").strip(),
        }
        return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

    def compute_hash(self, prev_hash: str) -> str:
        base = (prev_hash or "") + "|" + self.canonical_payload()
        return hashlib.sha256(base.encode("utf-8")).hexdigest()

class AuditEvent(db.Model):
    """GoBD: Änderungsprotokoll + Hash-Chain."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    actor = db.Column(db.String(255), default="")
    ip = db.Column(db.String(80), default="")
    user_agent = db.Column(db.String(255), default="")

    entity_type = db.Column(db.String(60), default="")
    entity_id = db.Column(db.Integer, nullable=True)
    action = db.Column(db.String(30), default="")  # create | update | delete | post | reverse | lock

    before_json = db.Column(db.JSON, nullable=True)
    after_json = db.Column(db.JSON, nullable=True)

    prev_hash = db.Column(db.String(64), default="")
    event_hash = db.Column(db.String(64), default="")

    def canonical_payload(self) -> str:
        obj = {
            "ts": self.created_at.isoformat() if self.created_at else "",
            "actor": (self.actor or "").strip(),
            "entity_type": (self.entity_type or "").strip(),
            "entity_id": int(self.entity_id or 0),
            "action": (self.action or "").strip(),
            "before": self.before_json or {},
            "after": self.after_json or {},
            "ip": (self.ip or "").strip(),
        }
        return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

    def compute_hash(self, prev_hash: str) -> str:
        base = (prev_hash or "") + "|" + self.canonical_payload()
        return hashlib.sha256(base.encode("utf-8")).hexdigest()

class OpenItem(db.Model):
    """OPOS (Offene Posten) — Forderungen/Verbindlichkeiten."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    item_type = db.Column(db.String(20), default="receivable")  # receivable | payable
    partner_name = db.Column(db.String(160), default="")
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=True, index=True)


    doc_no = db.Column(db.String(80), default="")
    doc_date = db.Column(db.Date, nullable=True)
    due_date = db.Column(db.Date, nullable=True)

    amount_total = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    amount_open = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    currency = db.Column(db.String(10), default="EUR")

    status = db.Column(db.String(20), default="open")  # open | paid | cancelled
    approved_at = db.Column(db.DateTime, nullable=True)
    approved_by_user_id = db.Column(db.Integer, nullable=True, index=True)
    approval_status = db.Column(db.String(20), default='pending')

    # Mahnwesen / Workflow light (Dashboard/Workspace)
    reminder_stage = db.Column(db.Integer, default=0)  # 0..3
    last_reminder_at = db.Column(db.DateTime, nullable=True)
    assignee_role = db.Column(db.String(120), default="")

    linked_document_id = db.Column(db.Integer, db.ForeignKey("document.id"), nullable=True, index=True)
    linked_ledger_entry_id = db.Column(db.Integer, db.ForeignKey("ledger_entry.id"), nullable=True, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    closed_at = db.Column(db.DateTime, nullable=True)

class WorkspaceTask(db.Model):
    """Branchenübergreifende Aufgaben/Erinnerungen/Mahnungen für Dashboard + Workspace."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    title = db.Column(db.String(200), nullable=False, default="")
    task_type = db.Column(db.String(30), default="todo")  # todo | reminder | dunning | due | followup
    source_module = db.Column(db.String(40), default="workspace")
    entity_label = db.Column(db.String(180), default="")

    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=True, index=True)
    open_item_id = db.Column(db.Integer, db.ForeignKey("open_item.id"), nullable=True, index=True)

    status = db.Column(db.String(20), default="open")  # open | planned | in_progress | waiting | done | archived
    priority = db.Column(db.String(20), default="normal")  # niedrig | normal | mittel | hoch | kritisch
    owner_role = db.Column(db.String(120), default="")
    channel = db.Column(db.String(40), default="In-App")

    due_date = db.Column(db.Date, nullable=True)
    reminder_at = db.Column(db.DateTime, nullable=True)
    recurrence_rule = db.Column(db.String(200), default="")

    notes = db.Column(db.Text, default="")
    checklist_json = db.Column(db.JSON, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    completed_at = db.Column(db.DateTime, nullable=True)


class TimeEntry(db.Model):
    """Zeiterfassung (Timer + manuell) – Branchenneutral.

    - start_at/end_at: wenn end_at None => laufender Timer
    - duration_min: wird aus start/end berechnet (oder manuell gesetzt)
    - optional Links: project/task/customer + invoice_id (bei Abrechnung)
    """

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=True, index=True)

    entry_date = db.Column(db.Date, nullable=True, index=True)
    start_at = db.Column(db.DateTime, nullable=True, index=True)
    end_at = db.Column(db.DateTime, nullable=True, index=True)
    duration_min = db.Column(db.Integer, default=0)

    description = db.Column(db.String(255), default="")

    project_id = db.Column(db.Integer, db.ForeignKey("project.id"), nullable=True, index=True)
    task_id = db.Column(db.Integer, db.ForeignKey("workspace_task.id"), nullable=True, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=True, index=True)

    billable = db.Column(db.Boolean, default=True)
    hourly_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=0.0)
    amount_net = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=19.0)
    currency = db.Column(db.String(10), default="EUR")

    status = db.Column(db.String(20), default="draft")  # draft | billed | void
    invoice_id = db.Column(db.Integer, db.ForeignKey("invoice.id"), nullable=True, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)




class BookingSettingsProfile(db.Model):
    """Company-wide booking defaults for appointments/resources."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    timezone = db.Column(db.String(60), default='Europe/Berlin')
    slot_interval_min = db.Column(db.Integer, default=30)
    default_duration_min = db.Column(db.Integer, default=60)
    default_buffer_before_min = db.Column(db.Integer, default=0)
    default_buffer_after_min = db.Column(db.Integer, default=0)
    lead_time_min = db.Column(db.Integer, default=120)
    booking_window_days = db.Column(db.Integer, default=90)
    cancellation_notice_hours = db.Column(db.Integer, default=24)

    workday_start = db.Column(db.String(5), default='09:00')
    workday_end = db.Column(db.String(5), default='17:00')
    weekend_enabled = db.Column(db.Boolean, default=False)

    default_location_kind = db.Column(db.String(20), default='onsite')  # onsite | remote | phone | custom
    default_location_label = db.Column(db.String(160), default='')
    default_reminder_offsets_json = db.Column(db.JSON, nullable=True)

    auto_create_task = db.Column(db.Boolean, default=False)
    auto_create_time_entry = db.Column(db.Boolean, default=False)
    policy_notes = db.Column(db.Text, default='')

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('company_id', name='uq_booking_settings_profile_company'),
    )


class BookingType(db.Model):
    """Reusable appointment/booking type presets."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    name = db.Column(db.String(120), nullable=False, default='Termin')
    code = db.Column(db.String(40), default='')
    category = db.Column(db.String(40), default='general')  # service | delivery | support | onsite | resource_only | general
    industry_scope = db.Column(db.String(60), default='all')
    color_token = db.Column(db.String(30), default='info')

    duration_min = db.Column(db.Integer, default=60)
    buffer_before_min = db.Column(db.Integer, default=0)
    buffer_after_min = db.Column(db.Integer, default=0)
    lead_time_min = db.Column(db.Integer, default=120)
    cancellation_notice_hours = db.Column(db.Integer, default=24)

    requires_customer = db.Column(db.Boolean, default=False)
    requires_project = db.Column(db.Boolean, default=False)
    requires_resource = db.Column(db.Boolean, default=False)
    allow_online = db.Column(db.Boolean, default=False)
    active = db.Column(db.Boolean, default=True)
    sort_order = db.Column(db.Integer, default=100)

    default_location_kind = db.Column(db.String(20), default='onsite')
    default_location_label = db.Column(db.String(160), default='')
    reminder_offsets_json = db.Column(db.JSON, nullable=True)
    notes = db.Column(db.Text, default='')

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class WorkResource(db.Model):
    """Bookable resource (room, device, vehicle, staff slot, etc.)."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    name = db.Column(db.String(160), nullable=False)
    code = db.Column(db.String(40), default='')
    resource_type = db.Column(db.String(30), default='generic')
    industry_scope = db.Column(db.String(60), default='all')

    location = db.Column(db.String(160), default='')
    capacity = db.Column(db.Integer, default=1)
    unit_label = db.Column(db.String(30), default='Slot')

    status = db.Column(db.String(20), default='active')  # active | maintenance | inactive
    active = db.Column(db.Boolean, default=True)
    billable = db.Column(db.Boolean, default=False)
    hourly_cost = db.Column(db.Numeric(14, 4, asdecimal=False), default=0.0)
    currency = db.Column(db.String(10), default='EUR')

    owner_name = db.Column(db.String(120), default='')
    skills_tags = db.Column(db.String(255), default='')
    tags = db.Column(db.String(255), default='')
    color_token = db.Column(db.String(30), default='secondary')
    notes = db.Column(db.Text, default='')
    meta_json = db.Column(db.JSON, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class WorkAppointment(db.Model):
    """Scheduled appointment/booking linked to existing business modules."""

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    booking_type_id = db.Column(db.Integer, db.ForeignKey('booking_type.id'), nullable=True, index=True)

    title = db.Column(db.String(200), nullable=False, default='Termin')
    status = db.Column(db.String(20), default='scheduled', index=True)  # draft | scheduled | confirmed | in_progress | completed | cancelled | no_show
    priority = db.Column(db.String(20), default='normal')

    start_at = db.Column(db.DateTime, nullable=True, index=True)
    end_at = db.Column(db.DateTime, nullable=True, index=True)
    duration_min = db.Column(db.Integer, default=0)
    reminder_min = db.Column(db.Integer, default=60)
    prep_buffer_min = db.Column(db.Integer, default=0)
    followup_buffer_min = db.Column(db.Integer, default=0)

    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=True, index=True)
    project_id = db.Column(db.Integer, db.ForeignKey('project.id'), nullable=True, index=True)
    task_id = db.Column(db.Integer, db.ForeignKey('workspace_task.id'), nullable=True, index=True)
    sales_order_id = db.Column(db.Integer, db.ForeignKey('sales_order.id'), nullable=True, index=True)

    location_kind = db.Column(db.String(20), default='onsite')
    location_label = db.Column(db.String(160), default='')
    meeting_url = db.Column(db.String(255), default='')

    attendee_name = db.Column(db.String(160), default='')
    attendee_email = db.Column(db.String(160), default='')
    attendee_phone = db.Column(db.String(80), default='')

    notes = db.Column(db.Text, default='')
    result_note = db.Column(db.Text, default='')
    tags = db.Column(db.String(255), default='')
    conflict_state = db.Column(db.String(20), default='clear')  # clear | warning | blocked
    meta_json = db.Column(db.JSON, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    completed_at = db.Column(db.DateTime, nullable=True)
    cancelled_at = db.Column(db.DateTime, nullable=True)


class WorkAppointmentResource(db.Model):
    """Resource allocations per appointment."""

    id = db.Column(db.Integer, primary_key=True)
    appointment_id = db.Column(db.Integer, db.ForeignKey('work_appointment.id'), nullable=False, index=True)
    resource_id = db.Column(db.Integer, db.ForeignKey('work_resource.id'), nullable=False, index=True)

    role_label = db.Column(db.String(80), default='')
    allocation_units = db.Column(db.Numeric(14, 4, asdecimal=False), default=1.0)
    status = db.Column(db.String(20), default='reserved')  # reserved | tentative | released

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('appointment_id', 'resource_id', name='uq_work_appointment_resource_pair'),
    )


class AutomationReminderRule(db.Model):
    """Automation Rules (Punkt 4): branchenübergreifende Reminder/Checks.

    trigger_type:
      - open_items_due_in_days
      - open_items_overdue_days
      - receipts_inbox_older_than_days

    action_type:
      - create_task
    """

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=True, index=True)

    name = db.Column(db.String(160), default="")
    enabled = db.Column(db.Boolean, default=True)

    trigger_type = db.Column(db.String(60), default="open_items_due_in_days")
    trigger_params = db.Column(db.JSON, nullable=True)

    action_type = db.Column(db.String(60), default="create_task")
    action_params = db.Column(db.JSON, nullable=True)

    cooldown_hours = db.Column(db.Integer, default=24)
    last_fired_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class AutomationRunLog(db.Model):
    """Append-only automation log (explainable + auditable)."""

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=True, index=True)

    kind = db.Column(db.String(60), default="automation")  # reminder_scan | recurring_due | customer_rule | expense_rule
    rule_id = db.Column(db.Integer, nullable=True, index=True)

    ok = db.Column(db.Boolean, default=True)
    message = db.Column(db.String(255), default="")
    result_json = db.Column(db.JSON, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class NotificationSetting(db.Model):
    """Lightweight notification preferences (Punkt 4)."""

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=True, index=True)

    email_enabled = db.Column(db.Boolean, default=False)
    daily_digest = db.Column(db.Boolean, default=False)
    weekly_digest = db.Column(db.Boolean, default=False)

    notify_open_items_overdue = db.Column(db.Boolean, default=True)
    notify_receipts_inbox = db.Column(db.Boolean, default=True)
    notify_task_due = db.Column(db.Boolean, default=True)

    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class CashBookEntry(db.Model):
    """Kassenbuch (Bar-Kasse)."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    date = db.Column(db.Date, nullable=True)
    entry_type = db.Column(db.String(10), default="in")  # in | out
    amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    currency = db.Column(db.String(10), default="EUR")

    purpose = db.Column(db.String(255), default="")
    receipt_no = db.Column(db.String(80), default="")
    document_id = db.Column(db.Integer, db.ForeignKey("document.id"), nullable=True, index=True)

    balance_after = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class VATPeriod(db.Model):
    """UStVA Snapshot."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    year = db.Column(db.Integer, default=0)
    period_type = db.Column(db.String(10), default="month")  # month | quarter
    period = db.Column(db.Integer, default=1)  # 1..12 or 1..4

    start_date = db.Column(db.Date, nullable=True)
    end_date = db.Column(db.Date, nullable=True)

    output_vat = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    input_vat = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    payable = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class PeriodClosing(db.Model):
    """Periodenabschluss (Monat/Quartal) – Snapshot + Lock-Logik.

    lock_mode:
      - soft: informativ (Warnungen), Änderungen weiterhin möglich.
      - hard: sperrt Buchungen innerhalb der Periode in kritischen Aktionen.

    Der Abschluss speichert Kennzahlen & Checks, damit Exporte reproduzierbar bleiben.
    """

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    year = db.Column(db.Integer, default=0, index=True)
    period_type = db.Column(db.String(10), default='month', index=True)  # month | quarter
    period = db.Column(db.Integer, default=1, index=True)

    start_date = db.Column(db.Date, nullable=True)
    end_date = db.Column(db.Date, nullable=True)

    basis = db.Column(db.String(10), default='cash')  # cash | invoice (für Steuer-Auswertung)

    status = db.Column(db.String(20), default='closed', index=True)  # closed
    lock_mode = db.Column(db.String(10), default='soft')  # soft | hard

    metrics_json = db.Column(db.JSON, nullable=True)  # KPI + Checks + Hinweise

    closed_at = db.Column(db.DateTime, default=datetime.utcnow)

    note = db.Column(db.String(255), default='')

    __table_args__ = (
        db.UniqueConstraint('user_id', 'company_id', 'year', 'period_type', 'period', name='uq_period_closing'),
    )

class ForecastScenario(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)
    name = db.Column(db.String(120), default="Baseline")
    assumptions = db.Column(db.JSON, nullable=True)
    is_default = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class ForecastPoint(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    scenario_id = db.Column(db.Integer, db.ForeignKey("forecast_scenario.id"), nullable=False, index=True)
    date = db.Column(db.Date, nullable=True)
    income = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    expense = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    note = db.Column(db.String(255), default="")

class DatevExportJob(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)

    start_date = db.Column(db.Date, nullable=True)
    end_date = db.Column(db.Date, nullable=True)
    skr = db.Column(db.String(10), default="SKR03")

    file_name = db.Column(db.String(255), default="")
    row_count = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class ChartAccount(db.Model):
    """Minimaler Kontenrahmen (SKR03/SKR04) — für Vorschläge & DATEV."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True, index=True)  # NULL = global default
    skr = db.Column(db.String(10), default="SKR03")
    code = db.Column(db.String(20), nullable=False, index=True)
    name = db.Column(db.String(160), default="")
    kind = db.Column(db.String(30), default="")  # asset | liability | revenue | expense | tax


class AccountMapping(db.Model):
    """Konten-Mapping Regeln (SKR03/SKR04) – steuerberaterfreundliche Defaults.

    scope_type:
      - expense_category: Expense.category
      - income_type: IncomeEntry.income_type
      - default_expense: fallback für Ausgaben
      - default_income: fallback für Einnahmen

    scope_value:
      - bei Kategorien / Typen: exakter String
      - bei default_*: "*"
    """

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    scope_type = db.Column(db.String(40), default='expense_category', index=True)
    scope_value = db.Column(db.String(140), default='', index=True)

    skr = db.Column(db.String(10), default='SKR03', index=True)

    konto = db.Column(db.String(20), default='')
    gegenkonto = db.Column(db.String(20), default='')
    tax_key = db.Column(db.String(10), default='')

    note = db.Column(db.String(255), default='')

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('user_id', 'company_id', 'scope_type', 'scope_value', 'skr', name='uq_account_mapping'),
    )



# ============================
# Multi-Mandant (Company) + Finance v2
# ============================

class Company(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    owner_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    name = db.Column(db.String(160), nullable=False)
    business_type = db.Column(db.String(120), default='')
    vat_id = db.Column(db.String(80), default='')
    tax_number = db.Column(db.String(80), default='')
    address = db.Column(db.String(255), default='')
    # Branding / Presets (per company) — used as defaults across devices
    brand_logo_url = db.Column(db.String(255), default='')
    brand_accent = db.Column(db.String(20), default='')   # hex
    brand_accent2 = db.Column(db.String(20), default='')  # hex
    brand_font = db.Column(db.String(120), default='')    # CSS font-family
    brand_theme = db.Column(db.String(40), default='')    # tesla | cyber (optional)
    brand_preset = db.Column(db.String(40), default='')   # glass | solid | neon (optional)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class CompanyModuleConfig(db.Model):
    """Per-company module toggles + settings (Punkt 10).

    Stored as JSON so we can evolve modules without schema churn.
    """
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, unique=True, index=True)
    enabled_json = db.Column(db.JSON, nullable=True)  # e.g. ["handwerk","ecom"]
    config_json = db.Column(db.JSON, nullable=True)   # module configs
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class CompanySettings(db.Model):
    """Company-wide settings used as defaults across the whole app.

    Goal: provide a single source of truth for "how the company operates" so
    invoices, taxes, payments and future modules can rely on consistent defaults.

    We keep this table explicit (not only JSON) so the UI can evolve safely and
    queries remain simple.
    """

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, unique=True, index=True)

    # Locale / defaults
    country = db.Column(db.String(20), default='DE')
    language = db.Column(db.String(20), default='de')
    currency = db.Column(db.String(10), default='EUR')
    timezone = db.Column(db.String(64), default='Europe/Berlin')

    # Company identity additions (kept here to avoid schema churn on Company)
    legal_form = db.Column(db.String(80), default='')
    website = db.Column(db.String(255), default='')

    # Structured address (we still keep Company.address as legacy formatted string)
    street = db.Column(db.String(160), default='')
    street2 = db.Column(db.String(160), default='')
    postal_code = db.Column(db.String(20), default='')
    city = db.Column(db.String(80), default='')
    state = db.Column(db.String(80), default='')

    # Tax defaults
    fiscal_year_start_month = db.Column(db.Integer, default=1)  # 1..12
    default_tax_mode = db.Column(db.String(20), default='standard')  # standard | small_business | reverse_charge | eu_b2b | export
    vat_rates_json = db.Column(db.JSON, nullable=True)  # e.g. [19, 7]

    # Payment defaults
    payment_methods_json = db.Column(db.JSON, nullable=True)  # e.g. ["bank_transfer","cash","paypal"]
    default_payment_method = db.Column(db.String(60), default='bank_transfer')

    # Setup lifecycle
    setup_completed_at = db.Column(db.DateTime, nullable=True)
    setup_skipped_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class CompanyKpiGoals(db.Model):
    """Simple per-company KPI targets.

    Used by the "Company Health" improvements engine later, but already valuable
    for dashboards and reminders.
    """

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, unique=True, index=True)

    monthly_revenue_target = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    target_profit_margin_pct = db.Column(db.Numeric(14, 4, asdecimal=False), default=0.0)
    monthly_expense_cap = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    liquidity_buffer = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    runway_min_days = db.Column(db.Integer, default=0)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)




class ReceiptInboxEmailToken(db.Model):
    """Token for inbound E-Mail -> Beleg-Inbox.

    A company has exactly one active token at a time.
    We keep tokens in a separate table so the mailhook endpoint can resolve the company quickly.
    """

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    token = db.Column(db.String(120), nullable=False, unique=True, index=True)
    label = db.Column(db.String(120), default='')  # optional description
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    revoked_at = db.Column(db.DateTime, nullable=True)

    __table_args__ = (
        db.Index('ix_receipt_email_token_company_active', 'company_id', 'revoked_at'),
    )
class IncomeMeta(db.Model):
    """Extension payload for IncomeEntry (module-specific fields)."""
    id = db.Column(db.Integer, primary_key=True)
    income_entry_id = db.Column(db.Integer, db.ForeignKey('income_entry.id'), nullable=False, unique=True, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)
    data_json = db.Column(db.JSON, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class InvoiceMeta(db.Model):
    """Extension payload for Invoice (module-specific fields)."""
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoice.id'), nullable=False, unique=True, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    data_json = db.Column(db.JSON, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ExpenseMeta(db.Model):
    """Extension payload for Expense (e.g. dynamic custom fields)."""
    id = db.Column(db.Integer, primary_key=True)
    expense_id = db.Column(db.Integer, db.ForeignKey('expense.id'), nullable=False, unique=True, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    data_json = db.Column(db.JSON, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class CustomFieldDefinition(db.Model):
    """Per-company dynamic field definitions for invoice/expense entities."""
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    entity_type = db.Column(db.String(30), nullable=False, index=True)  # invoice | expense
    field_key = db.Column(db.String(80), nullable=False)
    label = db.Column(db.String(120), nullable=False)
    field_type = db.Column(db.String(30), nullable=False, default='text')  # text|textarea|number|date|select|checkbox
    placeholder = db.Column(db.String(255), default='')
    help_text = db.Column(db.String(255), default='')
    options_json = db.Column(db.JSON, nullable=True)  # for select
    default_value = db.Column(db.String(255), default='')
    is_required = db.Column(db.Boolean, default=False)
    is_active = db.Column(db.Boolean, default=True)
    sort_order = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('company_id', 'entity_type', 'field_key', name='uq_custom_field_company_entity_key'),
    )


class WorkflowStatusDefinition(db.Model):
    """Per-company workflow status definitions for entities.

    Batch 2 MVP: Keep status_key stable (matches existing core statuses), but allow
    customizing label/color/order/active/default per company.

    entity_type: quote | invoice
    color: bootstrap tone (primary|secondary|success|danger|warning|info|dark|light)
    """

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    entity_type = db.Column(db.String(30), nullable=False, index=True)
    status_key = db.Column(db.String(40), nullable=False)

    label = db.Column(db.String(120), nullable=False)
    color = db.Column(db.String(20), default='secondary')
    description = db.Column(db.String(255), default='')

    is_active = db.Column(db.Boolean, default=True)
    is_default = db.Column(db.Boolean, default=False)
    is_locked = db.Column(db.Boolean, default=True)  # prevent deletion of core statuses
    sort_order = db.Column(db.Integer, default=0)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('company_id', 'entity_type', 'status_key', name='uq_workflow_company_entity_key'),
    )


class RentalContract(db.Model):
    """Immobilien Modul (Punkt 10): Mietverträge + Kaution + Nebenkosten.

    Optional: can generate RecurringIncomeRule for rent.
    """
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    tenant_name = db.Column(db.String(160), default='')
    property_label = db.Column(db.String(160), default='')
    address = db.Column(db.String(255), default='')

    start_date = db.Column(db.Date, nullable=True)
    end_date = db.Column(db.Date, nullable=True)

    rent_gross = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    ancillary_gross = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)  # Nebenkosten (optional)
    deposit = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)          # Kaution

    due_day = db.Column(db.Integer, default=1)          # 1..28
    currency = db.Column(db.String(10), default='EUR')
    tax_mode = db.Column(db.String(20), default='taxfree')  # Miete häufig steuerfrei
    vat_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=0.0)

    linked_recurring_rule_id = db.Column(db.Integer, nullable=True)
    notes = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class CompanyInvoiceProfile(db.Model):
    """Invoice issuer profile (bank details, payment terms, footer, etc.) per company."""
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, unique=True, index=True)

    bank_name = db.Column(db.String(160), default='')
    iban = db.Column(db.String(50), default='')
    bic = db.Column(db.String(30), default='')

    payment_terms_days = db.Column(db.Integer, default=14)
    footer_text = db.Column(db.Text, default='')

    small_business = db.Column(db.Boolean, default=False)
    small_business_note = db.Column(db.String(255), default='')

    issuer_email = db.Column(db.String(255), default='')
    issuer_phone = db.Column(db.String(80), default='')

    # E-Rechnung: Absender EndpointID (EAS) – Standard: E-Mail (EM)
    issuer_endpoint_scheme = db.Column(db.String(10), default='EM')
    issuer_endpoint_id = db.Column(db.String(255), default='')

    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class CompanyMember(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    role = db.Column(db.String(30), default='owner')  # owner | admin | staff | advisor
    title = db.Column(db.String(120), default='')
    department = db.Column(db.String(120), default='')
    team_label = db.Column(db.String(120), default='')
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class TeamPermissionRule(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    scope_type = db.Column(db.String(20), default='role', index=True)  # role | user
    scope_key = db.Column(db.String(80), default='', index=True)
    module_code = db.Column(db.String(120), default='', index=True)

    can_view = db.Column(db.Boolean, default=False)
    can_create = db.Column(db.Boolean, default=False)
    can_edit = db.Column(db.Boolean, default=False)
    can_delete = db.Column(db.Boolean, default=False)
    can_export = db.Column(db.Boolean, default=False)
    can_approve = db.Column(db.Boolean, default=False)
    can_manage = db.Column(db.Boolean, default=False)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint('company_id', 'scope_type', 'scope_key', 'module_code', name='uq_team_perm_scope_module'),)


class TeamInvitation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    email = db.Column(db.String(255), default='', index=True)
    role = db.Column(db.String(30), default='staff')
    invite_token_hash = db.Column(db.String(64), default='', unique=True, index=True)
    invited_by_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True, index=True)
    status = db.Column(db.String(20), default='pending', index=True)  # pending | accepted | cancelled | expired
    note = db.Column(db.String(255), default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=True)
    accepted_at = db.Column(db.DateTime, nullable=True)
    reminder_count = db.Column(db.Integer, default=0)
    last_reminder_at = db.Column(db.DateTime, nullable=True)


class ApprovalPolicy(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    entity_type = db.Column(db.String(30), default='expense', index=True)  # invoice | expense | payable
    name = db.Column(db.String(160), nullable=False, default='Freigabe')
    min_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    max_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    currency = db.Column(db.String(10), default='EUR')
    required_role = db.Column(db.String(30), default='admin')
    approver_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True, index=True)
    fallback_role = db.Column(db.String(30), default='owner')
    auto_approve_below = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    requires_two_step = db.Column(db.Boolean, default=False)
    is_active = db.Column(db.Boolean, default=True)
    sort_order = db.Column(db.Integer, default=100)
    note = db.Column(db.String(255), default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ApprovalRequest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    policy_id = db.Column(db.Integer, db.ForeignKey('approval_policy.id'), nullable=True, index=True)
    entity_type = db.Column(db.String(30), default='expense', index=True)
    entity_id = db.Column(db.Integer, nullable=False, index=True)
    entity_label = db.Column(db.String(200), default='')
    requester_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True, index=True)
    approver_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True, index=True)
    status = db.Column(db.String(20), default='pending', index=True)  # pending | approved | rejected | cancelled
    amount_total = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    currency = db.Column(db.String(10), default='EUR')
    requested_at = db.Column(db.DateTime, default=datetime.utcnow)
    decided_at = db.Column(db.DateTime, nullable=True)
    decision_note = db.Column(db.String(255), default='')

    __table_args__ = (db.UniqueConstraint('company_id', 'entity_type', 'entity_id', name='uq_approval_request_entity'),)


class TeamActivityEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    actor_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True, index=True)
    member_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True, index=True)
    action = db.Column(db.String(60), default='', index=True)
    entity_type = db.Column(db.String(60), default='', index=True)
    entity_id = db.Column(db.Integer, nullable=True, index=True)
    summary = db.Column(db.String(255), default='')
    meta_json = db.Column(db.JSON, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class TeamResponsibility(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    label = db.Column(db.String(160), nullable=False, default='')
    scope_type = db.Column(db.String(40), default='module')  # module | customer | project | cost_center | general
    scope_key = db.Column(db.String(120), default='')
    target_value = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    target_unit = db.Column(db.String(20), default='')
    is_primary = db.Column(db.Boolean, default=False)
    is_active = db.Column(db.Boolean, default=True)
    note = db.Column(db.String(255), default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class NumberSequence(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    key = db.Column(db.String(50), nullable=False)  # e.g. invoice
    year = db.Column(db.Integer, nullable=False)
    current_no = db.Column(db.Integer, default=0)

    __table_args__ = (db.UniqueConstraint('company_id','key','year', name='uq_seq_company_key_year'),)

class Invoice(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    invoice_no = db.Column(db.String(80), nullable=False, index=True)
    invoice_date = db.Column(db.Date, nullable=True)
    service_date = db.Column(db.Date, nullable=True)
    due_date = db.Column(db.Date, nullable=True)

    customer_name = db.Column(db.String(160), default='')
    customer_vat_id = db.Column(db.String(80), default='')

    # Customer snapshot (for GoBD / history-safe invoices)
    customer_address = db.Column(db.String(255), default='')
    customer_email = db.Column(db.String(255), default='')
    customer_phone = db.Column(db.String(80), default='')

    # E-Rechnung (XRechnung/ZUGFeRD): elektronische Adressen / Routing
    buyer_endpoint_scheme = db.Column(db.String(10), default='EM')  # EAS code, z.B. EM (E-Mail), 0204 (Leitweg-ID)
    buyer_endpoint_id = db.Column(db.String(255), default='')
    buyer_reference = db.Column(db.String(80), default='')  # BT-10 (z.B. Leitweg-ID / Referenz)

    # Finalize / lock (draft -> final)
    is_final = db.Column(db.Boolean, default=False)
    finalized_at = db.Column(db.DateTime, nullable=True)

    currency = db.Column(db.String(10), default='EUR')
    net_total = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat_total = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    gross_total = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)

    status = db.Column(db.String(20), default='open')  # draft | open | partial | paid | cancelled
    approved_at = db.Column(db.DateTime, nullable=True)
    approved_by_user_id = db.Column(db.Integer, nullable=True, index=True)
    approval_status = db.Column(db.String(20), default='pending')
    notes = db.Column(db.Text, default='')

    # Deutschland: Steuerfall / Rechnungsart (für Hinweise, Auswertungen und Validierung)
    # standard: normale USt (z.B. 19%/7%)
    # small_business: Kleinunternehmer (§19 UStG) – keine USt
    # reverse_charge: Steuerschuldnerschaft des Leistungsempfängers
    # eu_b2b: innergemeinschaftliche Leistung/Lieferung (B2B) – i.d.R. ohne USt
    # export: steuerfreie Ausfuhr / Drittland
    tax_mode = db.Column(db.String(20), default='standard')
    # Dokumenttyp: invoice | credit (Gutschrift)
    doc_type = db.Column(db.String(20), default='invoice')
    # Referenz auf Original-Rechnung (für Gutschriften/Stornos)
    original_invoice_id = db.Column(db.Integer, db.ForeignKey('invoice.id'), nullable=True, index=True)


    # Kleinbetragsrechnung (< 250 EUR) – reduzierte Pflichtangaben / Hinweis im PDF
    is_small_amount = db.Column(db.Boolean, default=False)

    # Optional revenue dimensions (Umsatz analytics / breakdowns)
    project = db.Column(db.String(160), default='')
    cost_center = db.Column(db.String(80), default='')
    channel = db.Column(db.String(80), default='')
    country = db.Column(db.String(80), default='')
    salesperson = db.Column(db.String(120), default='')

    document_id = db.Column(db.Integer, db.ForeignKey('document.id'), nullable=True, index=True)
    open_item_id = db.Column(db.Integer, db.ForeignKey('open_item.id'), nullable=True, index=True)
    journal_entry_id = db.Column(db.Integer, db.ForeignKey('journal_entry.id'), nullable=True, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class InvoiceItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoice.id'), nullable=False, index=True)

    description = db.Column(db.String(255), default='')
    category = db.Column(db.String(120), default='')
    item_type = db.Column(db.String(40), default='')  # service | product_physical | product_digital | license ...
    qty = db.Column(db.Numeric(14, 4, asdecimal=False), default=1.0)
    unit_price_net = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=19.0)

    net = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    gross = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)

class InvoicePayment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoice.id'), nullable=False, index=True)
    date = db.Column(db.Date, nullable=True)
    amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    method = db.Column(db.String(60), default='')
    note = db.Column(db.String(255), default='')
    bank_movement_id = db.Column(db.Integer, db.ForeignKey('bank_movement.id'), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class InvoiceReminder(db.Model):
    """Mahnstufen / Erinnerungen (Punkt 5)."""
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoice.id'), nullable=False, index=True)
    stage = db.Column(db.Integer, default=1)  # 1..3
    channel = db.Column(db.String(30), default='internal')  # internal | email | letter
    note = db.Column(db.String(255), default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class InvoiceInstallment(db.Model):
    """Ratenplan für offene Rechnungen (Punkt 5)."""
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoice.id'), nullable=False, index=True)
    due_date = db.Column(db.Date, nullable=True)
    amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    status = db.Column(db.String(20), default='open')  # open | paid | cancelled
    paid_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class CashRevenueEntry(db.Model):
    """Schnell-Umsatz/Kassen-Eintrag (Einnahme ohne Rechnungspflicht pro Vorgang).

    Typischer Use-Case: Selbstständige erfassen Tages-/Monatsumsätze oder einzelne
    Einnahmen schnell, ohne dafür eine vollwertige Rechnung anzulegen.
    Diese Einträge fließen in KPIs/Charts der Umsatz-Seite ein.
    """

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    date = db.Column(db.Date, nullable=True, index=True)
    description = db.Column(db.String(255), default='')
    category = db.Column(db.String(120), default='')
    payment_method = db.Column(db.String(60), default='Kasse')
    currency = db.Column(db.String(10), default='EUR')

    vat_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=19.0)
    net_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    gross_amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)

    # Optional dimensions (für Breakdowns/Analytics ähnlich wie bei Invoice)
    project = db.Column(db.String(160), default='')
    cost_center = db.Column(db.String(80), default='')
    channel = db.Column(db.String(80), default='')
    country = db.Column(db.String(80), default='')
    salesperson = db.Column(db.String(120), default='')

    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class RevenueGoal(db.Model):
    """Umsatz-Ziele (Punkt 6). month=NULL => Jahresziel."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    year = db.Column(db.Integer, nullable=False, index=True)
    month = db.Column(db.Integer, nullable=True, index=True)  # 1..12 oder NULL

    target_gross = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    target_net = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint('user_id','company_id','year','month', name='uq_revgoal_user_company_year_month'),)


class JournalEntry(db.Model):
    """Double-entry Journal (v2) with hash chain (GoBD tamper-evident)."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    entry_no = db.Column(db.Integer, default=0, index=True)
    booking_date = db.Column(db.Date, nullable=True)
    doc_date = db.Column(db.Date, nullable=True)
    doc_no = db.Column(db.String(80), default='')
    text = db.Column(db.String(255), default='')
    currency = db.Column(db.String(10), default='EUR')

    status = db.Column(db.String(20), default='posted')  # posted | reversed
    reversed_entry_id = db.Column(db.Integer, db.ForeignKey('journal_entry.id'), nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    posted_at = db.Column(db.DateTime, nullable=True)

    prev_hash = db.Column(db.String(64), default='')
    entry_hash = db.Column(db.String(64), default='')

    def canonical_payload(self) -> str:
        obj = {
            'entry_no': int(self.entry_no or 0),
            'booking_date': self.booking_date.isoformat() if self.booking_date else '',
            'doc_date': self.doc_date.isoformat() if self.doc_date else '',
            'doc_no': (self.doc_no or '').strip(),
            'text': (self.text or '').strip(),
            'currency': (self.currency or 'EUR').strip().upper(),
            'status': (self.status or '').strip(),
        }
        return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(',',':'))

    def compute_hash(self, prev_hash: str, lines_payload: str) -> str:
        base = (prev_hash or '') + '|' + self.canonical_payload() + '|' + (lines_payload or '')
        return hashlib.sha256(base.encode('utf-8')).hexdigest()

class JournalLine(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    entry_id = db.Column(db.Integer, db.ForeignKey('journal_entry.id'), nullable=False, index=True)

    account = db.Column(db.String(20), default='')
    text = db.Column(db.String(255), default='')

    debit = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    credit = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)

    tax_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=0.0)
    tax_key = db.Column(db.String(10), default='')

    cost_center_id = db.Column(db.Integer, db.ForeignKey('cost_center.id'), nullable=True, index=True)
    project_id = db.Column(db.Integer, db.ForeignKey('project.id'), nullable=True, index=True)
    document_id = db.Column(db.Integer, db.ForeignKey('document.id'), nullable=True, index=True)

class Project(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    code = db.Column(db.String(40), default='')
    name = db.Column(db.String(160), nullable=False)
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class ProjectMeta(db.Model):
    """Extension payload for Project (premium fields without schema changes).

    data_json keys (suggested):
      - budget_hours: float
      - budget_net: float
      - billing_mode: tm | fixed
      - default_hourly_rate: float
      - fixed_fee_net: float
      - currency: str
      - start_date/end_date: ISO date strings
      - default_customer_id: int
      - notes/tags: str
    """

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey('project.id'), nullable=False, unique=True, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    data_json = db.Column(db.JSON, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ProjectDocumentLink(db.Model):
    """Links GoBD Document records to a project (stable even if project label changes)."""
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    project_id = db.Column(db.Integer, db.ForeignKey('project.id'), nullable=False, index=True)
    document_id = db.Column(db.Integer, db.ForeignKey('document.id'), nullable=False, index=True)
    label = db.Column(db.String(120), default="")  # optional: Vertrag, Abnahme, Briefing...
    tags = db.Column(db.String(255), default="")   # optional free-text tags
    note = db.Column(db.String(255), default="")   # optional short note
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint("project_id", "document_id", name="uq_project_document"),)



class ProjectMilestone(db.Model):
    'Project Milestones / Approvals (timeline, gates, acceptances).'

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    project_id = db.Column(db.Integer, db.ForeignKey('project.id'), nullable=False, index=True)

    title = db.Column(db.String(200), nullable=False, default='')
    description = db.Column(db.Text, default='')

    due_date = db.Column(db.Date, nullable=True, index=True)
    status = db.Column(db.String(20), default='planned')  # planned | in_progress | done | archived
    sort_index = db.Column(db.Integer, default=0)

    completed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)



class ProjectMilestonePlan(db.Model):
    """Optional billing plan for a milestone.

    We keep this as a separate table so existing databases do not need ALTER TABLE.
    The plan is used by the acceptance workflow (Abnahme) to optionally create a draft invoice.
    """

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    project_id = db.Column(db.Integer, db.ForeignKey('project.id'), nullable=False, index=True)
    milestone_id = db.Column(db.Integer, db.ForeignKey('project_milestone.id'), nullable=False, index=True)

    billing_customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=True, index=True)
    billing_amount_net = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    billing_vat_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=19.0)
    currency = db.Column(db.String(10), default='EUR')

    item_title = db.Column(db.String(255), default='')
    create_invoice_on_accept = db.Column(db.Boolean, default=False)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('milestone_id', name='uq_milestone_plan_milestone'),
    )


class ProjectMilestoneAcceptance(db.Model):
    """Single acceptance record per milestone (idempotent)."""

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    project_id = db.Column(db.Integer, db.ForeignKey('project.id'), nullable=False, index=True)
    milestone_id = db.Column(db.Integer, db.ForeignKey('project_milestone.id'), nullable=False, index=True)

    accepted_at = db.Column(db.DateTime, nullable=True, index=True)
    accepted_by_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True, index=True)
    note = db.Column(db.Text, default='')

    document_id = db.Column(db.Integer, db.ForeignKey('document.id'), nullable=True, index=True)
    document_version_id = db.Column(db.Integer, db.ForeignKey('document_version.id'), nullable=True, index=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoice.id'), nullable=True, index=True)

    sha256 = db.Column(db.String(64), default='')

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('milestone_id', name='uq_milestone_accept_milestone'),
    )


class ReportDigestState(db.Model):
    """Tracks last sent digest per user/company/kind to avoid duplicates."""

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    kind = db.Column(db.String(20), default='daily')  # daily | weekly
    last_sent_at = db.Column(db.DateTime, nullable=True, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('user_id', 'company_id', 'kind', name='uq_digest_state'),
    )


class ReportDigest(db.Model):
    """Generated digest artifacts (PDF stored as Document+Version)."""

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    kind = db.Column(db.String(20), default='daily')  # daily | weekly | manual
    period_start = db.Column(db.Date, nullable=True)
    period_end = db.Column(db.Date, nullable=True)

    document_id = db.Column(db.Integer, db.ForeignKey('document.id'), nullable=True, index=True)
    document_version_id = db.Column(db.Integer, db.ForeignKey('document_version.id'), nullable=True, index=True)

    email_to = db.Column(db.String(255), default='')
    email_status = db.Column(db.String(60), default='')  # sent | queued | skipped | error
    error = db.Column(db.String(255), default='')

    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class OutboxEmail(db.Model):
    """Dev-friendly outbox record (used when SMTP is missing or as audit trail)."""

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    to_email = db.Column(db.String(255), default='')
    subject = db.Column(db.String(255), default='')
    body = db.Column(db.Text, default='')

    status = db.Column(db.String(40), default='queued')  # queued | sent | failed | skipped
    last_error = db.Column(db.String(255), default='')
    meta_json = db.Column(db.JSON, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    sent_at = db.Column(db.DateTime, nullable=True)

class CostCenter(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    code = db.Column(db.String(40), default='')
    name = db.Column(db.String(160), nullable=False)
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class FixedAsset(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    name = db.Column(db.String(200), nullable=False)
    acquisition_date = db.Column(db.Date, nullable=True)
    net_cost = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=19.0)
    gross_cost = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)

    depreciation_years = db.Column(db.Integer, default=3)
    method = db.Column(db.String(20), default='linear')
    start_depr_date = db.Column(db.Date, nullable=True)

    active = db.Column(db.Boolean, default=True)
    notes = db.Column(db.Text, default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class AssetDepreciation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    asset_id = db.Column(db.Integer, db.ForeignKey('fixed_asset.id'), nullable=False, index=True)
    year = db.Column(db.Integer, default=0)
    month = db.Column(db.Integer, default=0)
    amount = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    journal_entry_id = db.Column(db.Integer, db.ForeignKey('journal_entry.id'), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class ControlFinding(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    severity = db.Column(db.String(20), default='info')  # info | warning | danger
    code = db.Column(db.String(60), default='')
    message = db.Column(db.String(255), default='')
    entity_type = db.Column(db.String(60), default='')
    entity_id = db.Column(db.Integer, nullable=True)
    resolved_at = db.Column(db.DateTime, nullable=True)

class ExportProfile(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    name = db.Column(db.String(120), default='Default')
    kind = db.Column(db.String(30), default='datev')  # datev | gobd | custom
    settings = db.Column(db.JSON, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class BankConnection(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    provider = db.Column(db.String(60), default='PSD2')
    status = db.Column(db.String(20), default='disconnected')  # disconnected | connected
    last_sync_at = db.Column(db.DateTime, nullable=True)
    meta = db.Column(db.JSON, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


# ===== Point 6 (Production): DB-backed background jobs =====

class BackgroundJob(db.Model):
    """Lightweight DB-backed job queue.

    Designed to work without Redis/Celery. A separate worker process (worker.py)
    polls queued jobs and executes them.
    """
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    kind = db.Column(db.String(60), default='')   # receipt_analyze | ...
    status = db.Column(db.String(20), default='queued')  # queued | running | succeeded | failed
    progress = db.Column(db.Integer, default=0)
    message = db.Column(db.String(255), default='')

    payload_json = db.Column(db.JSON, nullable=True)
    result_json = db.Column(db.JSON, nullable=True)

    attempts = db.Column(db.Integer, default=0)
    max_attempts = db.Column(db.Integer, default=3)
    next_run_at = db.Column(db.DateTime, nullable=True)

    locked_by = db.Column(db.String(80), default='')
    locked_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    started_at = db.Column(db.DateTime, nullable=True)
    finished_at = db.Column(db.DateTime, nullable=True)


class WorkerHeartbeat(db.Model):
    """Worker liveness for Ops Center.

    worker.py updates this record periodically (UPSERT).
    """
    id = db.Column(db.Integer, primary_key=True)
    worker_id = db.Column(db.String(120), nullable=False, unique=True, index=True)
    hostname = db.Column(db.String(120), default='')
    pid = db.Column(db.Integer, default=0)

    started_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_seen_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    meta_json = db.Column(db.JSON, nullable=True)



# ===== Enterprise++ (Observability): Slow Query Log + Alerting =====

class SlowQueryEvent(db.Model):
    """Captured slow SQL queries (best-effort).

    Inserted by SQLAlchemy engine event hooks if enabled.
    """
    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True, index=True)

    duration_ms = db.Column(db.Integer, default=0, index=True)
    statement = db.Column(db.Text, default='')
    parameters_json = db.Column(db.JSON, nullable=True)

    request_id = db.Column(db.String(64), default='', index=True)
    path = db.Column(db.String(255), default='')
    method = db.Column(db.String(12), default='')

    dialect = db.Column(db.String(30), default='')
    db_host = db.Column(db.String(120), default='')


class OpsAlertRule(db.Model):
    """Tenant-scoped alerting rules for Ops Center."""
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    name = db.Column(db.String(120), default='')
    rule_type = db.Column(db.String(40), default='failed_jobs', index=True)

    severity = db.Column(db.String(12), default='warning')  # info|warning|danger
    is_enabled = db.Column(db.Boolean, default=True)

    threshold = db.Column(db.Integer, default=1)
    window_minutes = db.Column(db.Integer, default=60)
    cooldown_minutes = db.Column(db.Integer, default=30)

    notify_email = db.Column(db.Boolean, default=False)
    notify_emails = db.Column(db.String(500), default='')  # optional comma list

    settings_json = db.Column(db.JSON, nullable=True)  # flexible, e.g. {"slow_ms": 800}

    last_triggered_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class OpsAlertEvent(db.Model):
    """Alert occurrences (append-only)."""
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    rule_id = db.Column(db.Integer, db.ForeignKey('ops_alert_rule.id'), nullable=True, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    severity = db.Column(db.String(12), default='warning')
    title = db.Column(db.String(160), default='')
    message = db.Column(db.String(500), default='')
    payload_json = db.Column(db.JSON, nullable=True)

    acknowledged_at = db.Column(db.DateTime, nullable=True)
    acknowledged_by_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True, index=True)



# ============================
# Catalog / Products / Services (Punkt 1)
# ============================

class CatalogCategory(db.Model):
    """Reusable category for services/products within a company."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)

    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.String(255), default="")
    color = db.Column(db.String(20), default="")  # optional hex

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint("user_id", "company_id", "name", name="uq_catalog_category_name"),
    )


class CatalogItem(db.Model):
    """Catalog item (service or product)."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)

    kind = db.Column(db.String(20), default="service", index=True)  # service | product
    name = db.Column(db.String(160), nullable=False, index=True)
    sku = db.Column(db.String(80), default="", index=True)

    unit = db.Column(db.String(40), default="")  # h, pcs, kg, etc.
    price_net = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    vat_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=19.0)

    category_id = db.Column(db.Integer, db.ForeignKey("catalog_category.id"), nullable=True, index=True)
    description = db.Column(db.Text, default="")
    tags = db.Column(db.String(255), default="")  # comma-separated
    active = db.Column(db.Boolean, default=True, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.Index("ix_catalog_item_company_kind_name", "company_id", "kind", "name"),
    )


class PriceList(db.Model):
    """Price list (e.g., B2B/B2C/Project)."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)

    name = db.Column(db.String(160), nullable=False)
    currency = db.Column(db.String(10), default="EUR")
    note = db.Column(db.String(255), default="")
    active = db.Column(db.Boolean, default=True, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint("user_id", "company_id", "name", name="uq_price_list_name"),
    )


class PriceListItem(db.Model):
    """Override price/VAT per catalog item within a price list."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)

    price_list_id = db.Column(db.Integer, db.ForeignKey("price_list.id"), nullable=False, index=True)
    catalog_item_id = db.Column(db.Integer, db.ForeignKey("catalog_item.id"), nullable=False, index=True)

    override_price_net = db.Column(db.Numeric(14, 2, asdecimal=False), nullable=True)
    override_vat_rate = db.Column(db.Numeric(14, 4, asdecimal=False), nullable=True)
    min_qty = db.Column(db.Numeric(14, 4, asdecimal=False), default=1.0)
    note = db.Column(db.String(255), default="")

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint("price_list_id", "catalog_item_id", name="uq_price_list_item"),
    )


class CustomerPriceList(db.Model):
    """Optional mapping: a customer uses a given price list by default."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)

    customer_id = db.Column(db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True)
    price_list_id = db.Column(db.Integer, db.ForeignKey("price_list.id"), nullable=False, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint("customer_id", name="uq_customer_price_list_customer"),
    )


class InventoryMovement(db.Model):
    """Append-only stock movement. (Optional module)"""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)

    catalog_item_id = db.Column(db.Integer, db.ForeignKey("catalog_item.id"), nullable=False, index=True)
    qty_delta = db.Column(db.Numeric(14, 4, asdecimal=False), default=0.0)
    reason = db.Column(db.String(255), default="")

    ref_type = db.Column(db.String(40), default="")  # e.g. invoice, purchase, manual
    ref_id = db.Column(db.String(80), default="")

    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

class CatalogImportRunLog(db.Model):
    """Generic import log for catalog CSV imports (items/categories/price list items).

    Stores operations (create/update) including before/after snapshots so the user can undo an import.
    """
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False, index=True)

    entity = db.Column(db.String(40), nullable=False, index=True)  # catalog_items | catalog_categories | price_list_items
    file_name = db.Column(db.String(180), default="")

    created = db.Column(db.Integer, default=0)
    updated = db.Column(db.Integer, default=0)
    skipped = db.Column(db.Integer, default=0)

    meta_json = db.Column(db.Text, default="{}")  # e.g. {kind, price_list_id, delimiter}
    ops_json = db.Column(db.Text, default="[]")   # list of operations [{model,action,id,before,after}, ...]

    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    undone_at = db.Column(db.DateTime, nullable=True, index=True)
    undo_note = db.Column(db.String(255), default="")



class SupplierDocumentLink(db.Model):
    """Links GoBD Document records to a supplier (stable even if supplier label changes)."""
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey('supplier.id'), nullable=False, index=True)
    document_id = db.Column(db.Integer, db.ForeignKey('document.id'), nullable=False, index=True)
    label = db.Column(db.String(120), default='')
    tags = db.Column(db.String(255), default='')
    note = db.Column(db.String(255), default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint('supplier_id', 'document_id', name='uq_supplier_document'),)


class DocumentTemplate(db.Model):
    """Reusable PDF/document templates (branchenübergreifend)."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    name = db.Column(db.String(160), nullable=False, default='')
    template_kind = db.Column(db.String(40), default='general', index=True)  # quote|invoice|credit|contract|order|project|supplier|general
    language = db.Column(db.String(10), default='de')
    industry_scope = db.Column(db.String(60), default='all')

    subject = db.Column(db.String(255), default='')
    body = db.Column(db.Text, default='')
    filename_pattern = db.Column(db.String(255), default='')
    tags = db.Column(db.String(255), default='')
    fields_json = db.Column(db.JSON, nullable=True)

    is_default = db.Column(db.Boolean, default=False)
    is_builtin = db.Column(db.Boolean, default=False)
    is_active = db.Column(db.Boolean, default=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class UploadInboxItem(db.Model):
    """Central upload inbox for documents beyond receipts (drag&drop, classification, entity routing)."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    document_id = db.Column(db.Integer, db.ForeignKey('document.id'), nullable=False, index=True)
    source = db.Column(db.String(30), default='upload')  # upload|email|api|generated
    status = db.Column(db.String(30), default='new', index=True)  # new|classified|linked|archived
    folder_key = db.Column(db.String(80), default='general')

    entity_type = db.Column(db.String(40), default='')  # customer|project|supplier|company|other
    entity_id = db.Column(db.Integer, nullable=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=True, index=True)
    project_id = db.Column(db.Integer, db.ForeignKey('project.id'), nullable=True, index=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey('supplier.id'), nullable=True, index=True)

    template_id = db.Column(db.Integer, db.ForeignKey('document_template.id'), nullable=True, index=True)
    ocr_status = db.Column(db.String(30), default='pending')
    extracted_text = db.Column(db.Text, default='')
    tags = db.Column(db.String(255), default='')
    note = db.Column(db.String(255), default='')
    meta_json = db.Column(db.JSON, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ContractRecord(db.Model):
    """Contract / file register per customer/project/supplier/company with renewal reminders."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    document_id = db.Column(db.Integer, db.ForeignKey('document.id'), nullable=True, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=True, index=True)
    project_id = db.Column(db.Integer, db.ForeignKey('project.id'), nullable=True, index=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey('supplier.id'), nullable=True, index=True)

    entity_type = db.Column(db.String(40), default='customer', index=True)
    entity_id = db.Column(db.Integer, nullable=True)

    title = db.Column(db.String(200), nullable=False, default='')
    contract_type = db.Column(db.String(60), default='vertrag')
    status = db.Column(db.String(30), default='draft', index=True)  # draft|active|terminated|expired|archived

    starts_on = db.Column(db.Date, nullable=True, index=True)
    ends_on = db.Column(db.Date, nullable=True, index=True)
    renews_on = db.Column(db.Date, nullable=True, index=True)
    notice_days = db.Column(db.Integer, default=30)
    reminder_days = db.Column(db.Integer, default=14)

    owner_email = db.Column(db.String(255), default='')
    value_net = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    currency = db.Column(db.String(10), default='EUR')
    auto_renew = db.Column(db.Boolean, default=False)

    tags = db.Column(db.String(255), default='')
    notes = db.Column(db.Text, default='')

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class EmailTemplate(db.Model):
    """Reusable email templates for sales, dunning, onboarding and contract communication."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=True, index=True)

    name = db.Column(db.String(160), nullable=False, default='')
    template_key = db.Column(db.String(60), default='', index=True)
    purpose = db.Column(db.String(60), default='general', index=True)  # invoice_send|dunning|quote_followup|welcome|contract_notice|general
    language = db.Column(db.String(10), default='de')
    industry_scope = db.Column(db.String(60), default='all')

    subject = db.Column(db.String(255), default='')
    body = db.Column(db.Text, default='')
    signature = db.Column(db.Text, default='')
    trigger_hint = db.Column(db.String(160), default='')
    tags = db.Column(db.String(255), default='')

    is_default = db.Column(db.Boolean, default=False)
    is_builtin = db.Column(db.Boolean, default=False)
    is_active = db.Column(db.Boolean, default=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)



class NumberingConfig(db.Model):
    """Configurable numbering rules per company and document/entity type."""
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    key = db.Column(db.String(50), nullable=False, index=True)  # quote|sales_order|invoice|credit_note|customer|supplier
    label = db.Column(db.String(120), default='')
    prefix = db.Column(db.String(40), default='')
    suffix = db.Column(db.String(40), default='')
    separator = db.Column(db.String(8), default='-')
    pad_length = db.Column(db.Integer, default=4)
    start_no = db.Column(db.Integer, default=1)
    reset_policy = db.Column(db.String(20), default='yearly')  # yearly|never
    include_year = db.Column(db.Boolean, default=True)
    year_digits = db.Column(db.Integer, default=4)  # 0|2|4
    active = db.Column(db.Boolean, default=True)
    notes = db.Column(db.String(255), default='')

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('company_id', 'key', name='uq_numbering_config_company_key'),
    )


class CompanyTaxRule(db.Model):
    """Tax presets / jurisdiction rules for company-wide defaults."""
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    code = db.Column(db.String(40), default='', index=True)
    name = db.Column(db.String(160), default='')
    tax_rate = db.Column(db.Numeric(14, 4, asdecimal=False), default=0.0)
    tax_mode = db.Column(db.String(20), default='standard')  # standard|small_business|reverse_charge|eu_b2b|export|taxfree
    region_scope = db.Column(db.String(30), default='domestic')  # domestic|eu|international|custom
    country_code = db.Column(db.String(10), default='')
    account_hint = db.Column(db.String(40), default='')
    tax_key = db.Column(db.String(10), default='')
    note = db.Column(db.String(255), default='')

    is_default = db.Column(db.Boolean, default=False)
    is_active = db.Column(db.Boolean, default=True)
    sort_order = db.Column(db.Integer, default=0)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class CompanyCurrencyProfile(db.Model):
    """Enabled currencies and prep settings for multi-currency workflows."""
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    code = db.Column(db.String(10), default='EUR', index=True)
    label = db.Column(db.String(80), default='')
    symbol = db.Column(db.String(10), default='')
    rate_to_base = db.Column(db.Numeric(14, 4, asdecimal=False), default=1.0)
    rounding_decimals = db.Column(db.Integer, default=2)
    is_base = db.Column(db.Boolean, default=False)
    is_active = db.Column(db.Boolean, default=True)
    sort_order = db.Column(db.Integer, default=0)
    note = db.Column(db.String(255), default='')

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('company_id', 'code', name='uq_currency_profile_company_code'),
    )


class PaymentMethodConfig(db.Model):
    """Reusable payment methods with company defaults / instructions."""
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    method_key = db.Column(db.String(60), default='', index=True)
    label = db.Column(db.String(120), default='')
    category = db.Column(db.String(40), default='manual')  # bank|cash|card|wallet|sepa|other
    instructions = db.Column(db.Text, default='')
    account_holder = db.Column(db.String(160), default='')
    iban = db.Column(db.String(50), default='')
    bic = db.Column(db.String(30), default='')
    provider_name = db.Column(db.String(120), default='')
    due_days = db.Column(db.Integer, default=0)
    fee_fixed = db.Column(db.Numeric(14, 2, asdecimal=False), default=0.0)
    fee_percent = db.Column(db.Numeric(14, 4, asdecimal=False), default=0.0)
    checkout_hint = db.Column(db.String(160), default='')

    is_default = db.Column(db.Boolean, default=False)
    is_active = db.Column(db.Boolean, default=True)
    sort_order = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class IntegrationProfile(db.Model):
    """Company-level external integration registry (bank, payment, e-mail, API, accounting, shop)."""
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    slug = db.Column(db.String(60), default='', index=True)
    category = db.Column(db.String(40), default='other', index=True)  # payment|bank|email|api|accounting|shop|other
    provider_name = db.Column(db.String(120), default='')
    status = db.Column(db.String(20), default='planned')  # planned|configured|connected|error|disabled
    mode = db.Column(db.String(20), default='sandbox')   # sandbox|live|manual
    enabled = db.Column(db.Boolean, default=False)
    sort_order = db.Column(db.Integer, default=0)

    external_id = db.Column(db.String(160), default='')
    endpoint_url = db.Column(db.String(255), default='')
    inbound_address = db.Column(db.String(255), default='')
    webhook_url = db.Column(db.String(255), default='')
    webhook_secret_hint = db.Column(db.String(80), default='')
    api_key_hint = db.Column(db.String(80), default='')
    scopes_json = db.Column(db.JSON, nullable=True)
    settings_json = db.Column(db.JSON, nullable=True)
    notes = db.Column(db.Text, default='')
    last_sync_at = db.Column(db.DateTime, nullable=True)
    last_error = db.Column(db.String(255), default='')

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('company_id', 'slug', name='uq_integration_profile_company_slug'),
    )


class WorkspaceUiPreference(db.Model):
    """Per-user workspace experience settings (density, motion, split, defaults)."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    density = db.Column(db.String(20), default='comfortable')  # comfortable|compact
    table_density = db.Column(db.String(20), default='comfortable')
    nav_mode = db.Column(db.String(20), default='expanded')  # expanded|compact
    reduce_motion = db.Column(db.Boolean, default=False)
    sticky_filters = db.Column(db.Boolean, default=True)
    remember_split = db.Column(db.Boolean, default=True)
    split_ratio = db.Column(db.Integer, default=50)
    default_per_page = db.Column(db.Integer, default=25)
    default_start_code = db.Column(db.String(80), default='dashboard/overview')
    show_empty_tips = db.Column(db.Boolean, default=True)
    mobile_action_bar = db.Column(db.Boolean, default=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('user_id', 'company_id', name='uq_workspace_ui_pref_user_company'),
    )


class WorkspaceModuleFavorite(db.Model):
    """Pinned modules / shortcuts for the workspace hub and command palette."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    module_code = db.Column(db.String(80), default='', index=True)
    title = db.Column(db.String(160), default='')
    section_key = db.Column(db.String(40), default='')
    note = db.Column(db.String(255), default='')
    sort_order = db.Column(db.Integer, default=0)
    open_count = db.Column(db.Integer, default=0)
    last_opened_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('user_id', 'company_id', 'module_code', name='uq_workspace_favorite_user_company_module'),
    )


class WorkspaceSavedView(db.Model):
    """Reusable filter/view presets for workspace modules."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    company_id = db.Column(db.Integer, db.ForeignKey('company.id'), nullable=False, index=True)

    module_code = db.Column(db.String(80), default='', index=True)
    name = db.Column(db.String(120), default='')
    description = db.Column(db.String(255), default='')
    query_string = db.Column(db.Text, default='')
    filters_json = db.Column(db.JSON, nullable=True)
    is_default = db.Column(db.Boolean, default=False)
    is_shared = db.Column(db.Boolean, default=False)
    sort_order = db.Column(db.Integer, default=0)
    open_count = db.Column(db.Integer, default=0)
    last_used_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('user_id', 'company_id', 'module_code', 'name', name='uq_workspace_saved_view_name'),
    )
