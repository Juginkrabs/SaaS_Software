import secrets
import os
from functools import wraps
from flask import session, request, abort
from flask_login import current_user
from typing import Optional

PLAN_ORDER = {"basic": 1, "pro": 2, "premium": 3}

def ensure_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]

def validate_csrf():
    token = session.get("csrf_token", "")
    sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
    if not token or not sent or token != sent:
        abort(400, description="CSRF token invalid")

def plan_required(min_plan: str):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user_plan = getattr(current_user, "plan", "basic") or "basic"
            if PLAN_ORDER.get(user_plan, 1) < PLAN_ORDER.get(min_plan, 1):
                abort(403, description=f"Diese Funktion erfordert mindestens den Plan: {min_plan}.")
            return fn(*args, **kwargs)
        return wrapper
    return decorator

def safe_float(x, default=0.0):
    try:
        return float(str(x).replace(",", "."))
    except Exception:
        return default


def is_ops_admin(user) -> bool:
    """Return True if a user may access Ops Center.

    Enterprise behavior:
    - **Tenant admin UI (recommended):** Company roles control Ops access.
      Users with role **owner/admin** in the active company may access Ops.
      These roles are manageable in the UI: *Einstellungen → Rollen & Rechte*.
    - **Platform override (optional):** OPS_ADMIN_EMAILS env allowlist
      (comma separated) can still grant Ops access across tenants.
    """

    # 1) Platform allowlist (optional)
    try:
        emails = (os.getenv('OPS_ADMIN_EMAILS') or '').strip()
    except Exception:
        emails = ''
    if emails:
        allowed = {e.strip().lower() for e in emails.split(',') if e.strip()}
        try:
            if (getattr(user, 'email', '') or '').strip().lower() in allowed:
                return True
        except Exception:
            pass

    # 2) Tenant role (preferred) – owner/admin of active company
    try:
        from .models import Company, CompanyMember
        cid = session.get('active_company_id')
        if cid:
            cid_i = int(cid)
            c = Company.query.filter_by(id=cid_i).first()
            if c and int(c.owner_user_id or 0) == int(getattr(user, 'id', 0) or 0):
                return True
            m = CompanyMember.query.filter_by(company_id=cid_i, user_id=int(getattr(user, 'id', 0) or 0)).first()
            role = (getattr(m, 'role', '') or '').strip().lower() if m else ''
            if role in ('owner', 'admin'):
                return True
    except Exception:
        pass

    return False

# ===== GoBD helpers =====

def get_client_ip() -> str:
    try:
        # If behind proxy, you would validate X-Forwarded-For properly.
        xf = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        return xf or (request.remote_addr or "")
    except Exception:
        return ""


def audit_event(db_session, user, entity_type: str, entity_id: Optional[int], action: str, before: Optional[dict], after: Optional[dict]):
    """Append-only audit log with hash chain (tamper-evident)."""
    from .models import AuditEvent  # local import to avoid circular

    try:
        last = AuditEvent.query.filter_by(user_id=user.id).order_by(AuditEvent.id.desc()).first()
        prev_hash = last.event_hash if last else ""

        # Best-effort company context (multi-mandant). Must never break user flow.
        company_id = None
        try:
            from .models import CompanyMember, Company
            cid = session.get('active_company_id')
            if cid:
                try:
                    cid_int = int(cid)
                    if CompanyMember.query.filter_by(company_id=cid_int, user_id=user.id).first():
                        company_id = cid_int
                except Exception:
                    company_id = None
            if not company_id:
                c = Company.query.filter_by(owner_user_id=user.id).order_by(Company.id.asc()).first()
                company_id = int(c.id) if c else None
        except Exception:
            company_id = None

        ev = AuditEvent(
            user_id=user.id,
            company_id=company_id,
            actor=(getattr(user, "email", "") or ""),
            ip=get_client_ip(),
            user_agent=(request.headers.get("User-Agent") or "")[:255],
            entity_type=(entity_type or "")[:60],
            entity_id=int(entity_id) if entity_id else None,
            action=(action or "")[:30],
            before_json=before or None,
            after_json=after or None,
            prev_hash=prev_hash,
        )
        # created_at is default, but we want it set before hashing
        try:
            from datetime import datetime
            ev.created_at = datetime.utcnow()
        except Exception:
            pass
        ev.event_hash = ev.compute_hash(prev_hash)
        db_session.add(ev)
    except Exception:
        # Audit must never break user flow.
        pass



# ===== Multi-tenant helpers =====

def ensure_default_company(db_session, user):
    """Create a default company for the user if none exists."""
    from .models import Company, CompanyMember

    c = Company.query.filter_by(owner_user_id=user.id).order_by(Company.id.asc()).first()
    if c:
        # Ensure membership exists
        if CompanyMember.query.filter_by(company_id=c.id, user_id=user.id).first() is None:
            db_session.add(CompanyMember(company_id=c.id, user_id=user.id, role='owner'))
            db_session.commit()
        return c

    name = (getattr(user, 'company_name', '') or '').strip() or 'Meine Firma'
    bt = (getattr(user, 'business_type', '') or '').strip()
    c = Company(owner_user_id=user.id, name=name, business_type=bt)
    db_session.add(c)
    db_session.commit()
    db_session.add(CompanyMember(company_id=c.id, user_id=user.id, role='owner'))
    db_session.commit()
    return c


def get_active_company_id(db_session, user) -> int:
    """Returns active company id from session, falling back to first company."""
    from .models import CompanyMember, Company

    cid = session.get('active_company_id')
    if cid:
        try:
            cid_int = int(cid)
            if CompanyMember.query.filter_by(company_id=cid_int, user_id=user.id).first():
                return cid_int
        except Exception:
            pass

    c = Company.query.filter_by(owner_user_id=user.id).order_by(Company.id.asc()).first()
    if not c:
        c = ensure_default_company(db_session, user)
    session['active_company_id'] = int(c.id)
    return int(c.id)


# ===== Numbering / company settings helpers =====

def _numbering_defaults_for_key(key: str) -> dict:
    key = (key or '').strip().lower()
    defaults = {
        'quote': {'label': 'Angebot', 'prefix': 'ANG', 'suffix': '', 'separator': '-', 'pad_length': 4, 'start_no': 1, 'reset_policy': 'yearly', 'include_year': True, 'year_digits': 4},
        'sales_order': {'label': 'Auftrag', 'prefix': 'AUF', 'suffix': '', 'separator': '-', 'pad_length': 4, 'start_no': 1, 'reset_policy': 'yearly', 'include_year': True, 'year_digits': 4},
        'invoice': {'label': 'Rechnung', 'prefix': 'RE', 'suffix': '', 'separator': '-', 'pad_length': 4, 'start_no': 1, 'reset_policy': 'yearly', 'include_year': True, 'year_digits': 4},
        'credit_note': {'label': 'Gutschrift', 'prefix': 'GS', 'suffix': '', 'separator': '-', 'pad_length': 4, 'start_no': 1, 'reset_policy': 'yearly', 'include_year': True, 'year_digits': 4},
        'customer': {'label': 'Kunde', 'prefix': 'K', 'suffix': '', 'separator': '-', 'pad_length': 5, 'start_no': 1, 'reset_policy': 'never', 'include_year': False, 'year_digits': 0},
        'supplier': {'label': 'Lieferant', 'prefix': 'L', 'suffix': '', 'separator': '-', 'pad_length': 5, 'start_no': 1, 'reset_policy': 'never', 'include_year': False, 'year_digits': 0},
    }
    return defaults.get(key, {'label': key or 'Objekt', 'prefix': '', 'suffix': '', 'separator': '-', 'pad_length': 4, 'start_no': 1, 'reset_policy': 'yearly', 'include_year': True, 'year_digits': 4})


def get_or_create_numbering_config(db_session, company_id: int, key: str):
    from .models import NumberingConfig

    company_id = int(company_id or 0)
    key = (key or '').strip().lower()
    row = NumberingConfig.query.filter_by(company_id=company_id, key=key).first()
    if row is not None:
        return row

    defaults = _numbering_defaults_for_key(key)
    row = NumberingConfig(company_id=company_id, key=key, **defaults)
    db_session.add(row)
    db_session.flush()
    return row


def format_number_preview(config, seq_no: int, when=None) -> str:
    from datetime import datetime as _dt

    when = when or _dt.utcnow().date()
    seq_no = max(0, int(seq_no or 0))
    prefix = (getattr(config, 'prefix', '') or '').strip()
    suffix = (getattr(config, 'suffix', '') or '').strip()
    sep = (getattr(config, 'separator', '-') or '').strip()
    pad = max(1, min(12, int(getattr(config, 'pad_length', 4) or 4)))
    include_year = bool(getattr(config, 'include_year', True))
    year_digits = int(getattr(config, 'year_digits', 4) or 0)

    parts = []
    if prefix:
        parts.append(prefix)
    if include_year:
        year_str = str(int(getattr(when, 'year', 0) or 0))
        if year_digits == 2:
            year_str = year_str[-2:]
        elif year_digits == 0:
            year_str = ''
        if year_str:
            parts.append(year_str)
    parts.append(str(seq_no).zfill(pad))
    val = sep.join([p for p in parts if p]) if sep else ''.join([p for p in parts if p])
    if suffix:
        val = f"{val}{sep if sep else ''}{suffix}" if val else suffix
    return val[:80]


def next_number_value(db_session, company_id: int, key: str, when=None) -> tuple[int, object]:
    from datetime import datetime as _dt
    from .models import NumberSequence

    when = when or _dt.utcnow().date()
    cfg = get_or_create_numbering_config(db_session, company_id, key)
    reset_policy = (getattr(cfg, 'reset_policy', 'yearly') or 'yearly').strip().lower()
    seq_year = 0 if reset_policy == 'never' else int(getattr(when, 'year', 0) or 0)
    seq = NumberSequence.query.filter_by(company_id=int(company_id), key=(key or '').strip().lower(), year=seq_year).first()
    if seq is None:
        start_no = max(1, int(getattr(cfg, 'start_no', 1) or 1))
        seq = NumberSequence(company_id=int(company_id), key=(key or '').strip().lower(), year=seq_year, current_no=start_no - 1)
        db_session.add(seq)
        db_session.flush()
    seq.current_no = int(seq.current_no or 0) + 1
    db_session.flush()
    return int(seq.current_no or 0), cfg


def generate_number(db_session, company_id: int, key: str, when=None) -> str:
    seq_no, cfg = next_number_value(db_session, company_id, key, when=when)
    return format_number_preview(cfg, seq_no, when=when)


def peek_next_number(db_session, company_id: int, key: str, when=None) -> tuple[str, int, object]:
    from datetime import datetime as _dt
    from .models import NumberSequence

    when = when or _dt.utcnow().date()
    cfg = get_or_create_numbering_config(db_session, company_id, key)
    reset_policy = (getattr(cfg, 'reset_policy', 'yearly') or 'yearly').strip().lower()
    seq_year = 0 if reset_policy == 'never' else int(getattr(when, 'year', 0) or 0)
    seq = NumberSequence.query.filter_by(company_id=int(company_id), key=(key or '').strip().lower(), year=seq_year).first()
    current_no = int(getattr(seq, 'current_no', 0) or 0)
    next_no = max(current_no + 1, int(getattr(cfg, 'start_no', 1) or 1))
    return format_number_preview(cfg, next_no, when=when), current_no, cfg


# ===== Auth token helpers (email verify / password reset) =====

import hashlib
from datetime import datetime, timedelta


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    t = (token or '').encode('utf-8')
    return hashlib.sha256(t).hexdigest()


def token_expiry(hours: int = 24) -> datetime:
    return datetime.utcnow() + timedelta(hours=int(hours or 24))

# ===== Lightweight TTL cache (in-process) =====
# Used for expensive COUNT(*) and aggregate queries to keep the UI snappy.
# Safe by default: short TTLs, best-effort, and never required for correctness.

import time
import threading

_TTL_CACHE = {}
_TTL_LOCK = threading.Lock()
_TTL_MAX_ITEMS = 2048

def ttl_cache_get(key):
    """Return cached value if not expired, else None."""
    try:
        now = time.time()
        with _TTL_LOCK:
            item = _TTL_CACHE.get(key)
            if not item:
                return None
            exp, val = item
            if exp < now:
                _TTL_CACHE.pop(key, None)
                return None
            return val
    except Exception:
        return None

def ttl_cache_set(key, value, ttl_seconds: int = 30):
    """Store a value for ttl_seconds (best-effort)."""
    try:
        ttl_seconds = int(ttl_seconds or 0)
        if ttl_seconds <= 0:
            return
        now = time.time()
        with _TTL_LOCK:
            if len(_TTL_CACHE) >= _TTL_MAX_ITEMS:
                # evict oldest 10%
                items = sorted(_TTL_CACHE.items(), key=lambda kv: kv[1][0])
                for k, _ in items[: max(1, _TTL_MAX_ITEMS // 10)]:
                    _TTL_CACHE.pop(k, None)
            _TTL_CACHE[key] = (now + ttl_seconds, value)
    except Exception:
        return

def ttl_cache_invalidate(prefix: str = ""):
    """Invalidate keys that start with prefix. Useful after writes."""
    try:
        prefix = str(prefix or "")
        with _TTL_LOCK:
            if not prefix:
                _TTL_CACHE.clear()
                return
            for k in list(_TTL_CACHE.keys()):
                if str(k).startswith(prefix):
                    _TTL_CACHE.pop(k, None)
    except Exception:
        return
