from __future__ import annotations

from datetime import datetime
import secrets

from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, session
from flask_login import login_user, logout_user, login_required, current_user

from sqlalchemy.exc import IntegrityError

from .extensions import db, limiter
from .models import User
from .models_auth import AuthSession, TrustedDevice, UserSecuritySetting, LoginChallenge, MagicLinkToken
from .utils import ensure_csrf_token, validate_csrf, new_token, hash_token, token_expiry
from .mailer import send_email

bp = Blueprint("auth", __name__, url_prefix="/auth")

# ===== helpers (embed / 3D portal compatible redirects) =====

def _embed_flags():
    try:
        is_embed = (request.args.get("embed") or "") in ("1", "true", "yes")
        is_kmu3d = (request.args.get("kmu3d") or "") in ("1", "true", "yes")
    except Exception:
        is_embed = False
        is_kmu3d = False
    return is_embed, is_kmu3d


def _embed_query():
    is_embed, is_kmu3d = _embed_flags()
    if not is_embed:
        return ""
    q = "?embed=1"
    if is_kmu3d:
        q += "&kmu3d=1"
    return q


def _redir(endpoint: str, **values):
    is_embed, is_kmu3d = _embed_flags()
    if is_embed:
        values.setdefault("embed", 1)
        if is_kmu3d:
            values.setdefault("kmu3d", 1)
    return redirect(url_for(endpoint, **values))


def _redir_top(endpoint: str, **values):
    """Redirect the *top* window when running inside a 3D portal iframe."""
    is_embed, is_kmu3d = _embed_flags()
    target = url_for(endpoint, **values)
    if is_embed and is_kmu3d:
        return render_template("embed_top_redirect.html", target=target)
    return redirect(target)


def _absolute_url(path: str) -> str:
    """Build absolute URL without requiring SERVER_NAME."""
    try:
        root = request.url_root.rstrip("/")
        return f"{root}{path}"
    except Exception:
        return path


def _send_verify_email(u: User):
    token = new_token(24)
    u.email_verify_token_hash = hash_token(token)
    u.email_verify_expires_at = token_expiry(72)
    u.email_verified = False
    db.session.commit()

    link = _absolute_url(url_for('auth.verify_email', token=token))
    body = (
        "Willkommen!\n\n"
        "Bitte bestätige deine E-Mail-Adresse, um die Premium-Funktionen freizuschalten.\n\n"
        f"Bestätigungslink: {link}\n\n"
        "Wenn du das nicht warst, ignoriere diese E-Mail."
    )

    ok, reason = send_email(u.email, "E-Mail bestätigen", body)
    if not ok:
        # Dev-friendly fallback: show link in UI
        flash(f"(Dev) E-Mail-Versand nicht konfiguriert. Bestätigungslink: {link}", "warning")
    else:
        flash("Wir haben dir einen Bestätigungslink per E-Mail geschickt.", "info")



# ===== Enterprise Auth helpers (sessions / trusted devices / magic link) =====


def _device_id() -> str:
    try:
        # device cookie is created in app.before_request
        from flask import g
        did = (getattr(g, 'device_id', '') or '').strip()
        if did:
            return did
    except Exception:
        pass
    try:
        return (request.cookies.get('kmu_device') or '').strip()
    except Exception:
        return ''


def _device_hash() -> str:
    try:
        return hash_token(_device_id())
    except Exception:
        return ''


def _ip() -> str:
    try:
        xf = (request.headers.get('X-Forwarded-For') or '').split(',')[0].strip()
        return (xf or (request.remote_addr or ''))[:80]
    except Exception:
        return ''


def _ua() -> str:
    try:
        return (request.headers.get('User-Agent') or '')[:255]
    except Exception:
        return ''


def _create_auth_session(u: User, label: str = ''):
    """Create/rotate server-side session token for this login."""
    raw = new_token(24)
    session['auth_session_token'] = raw
    th = hash_token(raw)
    now = datetime.utcnow()
    srec = AuthSession(
        user_id=int(u.id),
        session_token_hash=th,
        device_id_hash=_device_hash(),
        ip=_ip(),
        user_agent=_ua(),
        label=(label or '')[:120],
        created_at=now,
        last_seen_at=now,
        expires_at=token_expiry(24 * 30),
    )
    db.session.add(srec)
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
    return raw


def _revoke_current_session():
    try:
        raw = (session.get('auth_session_token') or '').strip()
        if not raw:
            return
        th = hash_token(raw)
        uid = int(getattr(current_user, 'id', 0) or 0)
        if not uid:
            return
        r = AuthSession.query.filter_by(user_id=uid, session_token_hash=th, revoked_at=None).first()
        if not r:
            return
        r.revoked_at = datetime.utcnow()
        db.session.commit()
    except Exception:
        db.session.rollback()


def _send_device_otp(u: User) -> str:
    """Create a device OTP challenge and send code via email.

    Returns: token (raw)
    """
    token = new_token(24)
    code = f"{secrets.randbelow(1_000_000):06d}"

    ch = LoginChallenge(
        user_id=int(u.id),
        kind='device_otp',
        token_hash=hash_token(token),
        code_hash=hash_token(code),
        device_id_hash=_device_hash(),
        ip=_ip(),
        user_agent=_ua(),
        created_at=datetime.utcnow(),
        expires_at=token_expiry(1),
    )
    db.session.add(ch)
    db.session.commit()

    body = (
        "Sicherheitscode für Login\n\n"
        f"Dein Code: {code}\n\n"
        "Der Code ist 60 Minuten gültig.\n"
        "Wenn du das nicht warst, ignoriere diese E-Mail."
    )
    ok, _ = send_email(u.email, 'Login-Code', body)
    if not ok:
        flash(f"(Dev) SMTP nicht konfiguriert. Code: {code}", 'warning')
    else:
        flash('Wir haben dir einen Sicherheitscode per E-Mail geschickt.', 'info')

    return token


def _send_magic_link(u: User) -> str:
    token = new_token(24)
    row = MagicLinkToken(
        user_id=int(u.id),
        token_hash=hash_token(token),
        device_id_hash=_device_hash(),
        ip=_ip(),
        user_agent=_ua(),
        created_at=datetime.utcnow(),
        expires_at=token_expiry(2),
    )
    db.session.add(row)
    db.session.commit()

    link = _absolute_url(url_for('auth.magic_login', token=token))
    body = (
        "Login-Link (Magic Link)\n\n"
        "Klicke den Link, um dich einzuloggen:\n"
        f"{link}\n\n"
        "Der Link ist 2 Stunden gültig.\n"
        "Wenn du das nicht warst, ignoriere diese E-Mail."
    )
    ok, _ = send_email(u.email, 'Dein Login-Link', body)
    if not ok:
        flash(f"(Dev) SMTP nicht konfiguriert. Magic-Link: {link}", 'warning')

    return token

# ===== Auth routes =====

@bp.get("/register")
def register():
    csrf_token = ensure_csrf_token()
    return render_template("auth_portal.html", csrf_token=csrf_token, embed_query=_embed_query(), mode="register")


@bp.post("/register")
def register_post():
    validate_csrf()
    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""
    remember = (request.form.get("remember") or "").strip().lower() in ("1","true","yes","on")
    password2 = request.form.get("password2") or ""

    if not email or not password:
        flash("Bitte E-Mail und Passwort angeben.", "danger")
        return _redir("auth.register")
    if password != password2:
        flash("Passwörter stimmen nicht überein.", "danger")
        return _redir("auth.register")
    if User.query.filter_by(email=email).first():
        flash("Diese E-Mail ist bereits registriert.", "warning")
        return _redir("auth.login")

    u = User(email=email)
    u.set_password(password)
    u.email_verified = False
    db.session.add(u)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("Diese E-Mail ist bereits registriert. Bitte logge dich ein.", "warning")
        return _redir("auth.login")
    login_user(u)
    try:
        _create_auth_session(u, label='Signup')
    except Exception:
        pass
    flash("Account erstellt. Bitte Onboarding ausfüllen.", "success")

    # Send verification in background-like best effort (sync, but never blocks)
    try:
        _send_verify_email(u)
    except Exception:
        pass

    is_embed, is_kmu3d = _embed_flags()
    if is_embed and is_kmu3d:
        return _redir_top("main.mode_3d")
    return _redir("main.onboarding")


@bp.get("/login")
def login():
    csrf_token = ensure_csrf_token()
    return render_template("auth_portal.html", csrf_token=csrf_token, embed_query=_embed_query(), mode="login")


@bp.post("/login")
@((limiter.limit("20/hour") if limiter else (lambda f: f)))
def login_post():
    validate_csrf()
    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""
    remember = (request.form.get("remember") or "").strip().lower() in ("1","true","yes","on")

    u = User.query.filter_by(email=email).first()
    if not u or not u.check_password(password):
        flash("Login fehlgeschlagen. Prüfe E-Mail/Passwort.", "danger")
        return _redir("auth.login")
    if getattr(u, 'is_deleted', False):
        flash("Dieser Account ist deaktiviert.", "danger")
        return _redir("auth.login")

    # Enterprise: optionally require trusted devices (email OTP on new device)
    try:
        sec = UserSecuritySetting.get_or_create(int(u.id))
        if bool(sec.require_trusted_device):
            dh = _device_hash()
            td = None
            if dh:
                td = TrustedDevice.query.filter_by(user_id=int(u.id), device_id_hash=dh, revoked_at=None).first()
            if not td:
                tok = _send_device_otp(u)
                try:
                    session['pending_login_user_id'] = int(u.id)
                except Exception:
                    pass
                return redirect(url_for('auth.verify_device', token=tok) + (_embed_query() or ''))
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass

    login_user(u)
    try:
        _create_auth_session(u, label='Login')
    except Exception:
        pass
    flash("Willkommen zurück!", "success")

    # Soft prompt for email verification
    try:
        if not getattr(u, 'email_verified', False):
            flash("Hinweis: Bitte bestätige deine E-Mail-Adresse (Account → Sicherheit).", "info")
    except Exception:
        pass

    is_embed, is_kmu3d = _embed_flags()
    if is_embed and is_kmu3d:
        return _redir_top("main.mode_3d")
    if not u.is_onboarded:
        return _redir("main.onboarding")
    return _redir("main.dashboard")


@bp.get("/logout")
@login_required
def logout():
    try:
        _revoke_current_session()
    except Exception:
        pass
    logout_user()
    try:
        session.pop('auth_session_token', None)
    except Exception:
        pass
    flash("Du bist ausgeloggt.", "info")
    is_embed, is_kmu3d = _embed_flags()
    if is_embed and is_kmu3d:
        return _redir_top("main.mode_3d")
    return _redir("main.home")


# ===== E-Mail verification =====

@bp.get('/verify/<token>')
def verify_email(token: str):
    token = (token or '').strip()
    if not token:
        flash('Link ungültig.', 'danger')
        return _redir('auth.login')

    th = hash_token(token)
    u = User.query.filter_by(email_verify_token_hash=th).first()
    if not u:
        flash('Link ungültig oder abgelaufen.', 'danger')
        return _redir('auth.login')

    exp = getattr(u, 'email_verify_expires_at', None)
    if exp and isinstance(exp, datetime) and exp < datetime.utcnow():
        flash('Link abgelaufen. Bitte neuen Link anfordern.', 'warning')
        return _redir('auth.login')

    try:
        u.email_verified = True
        u.email_verify_token_hash = ''
        u.email_verify_expires_at = None
        db.session.commit()
    except Exception:
        db.session.rollback()

    try:
        login_user(u)
    except Exception:
        pass

    flash('E-Mail bestätigt.', 'success')
    if not u.is_onboarded:
        return _redir('main.onboarding')
    return _redir('main.dashboard')


@bp.post('/resend-verification')
@login_required
def resend_verification():
    validate_csrf()
    u = User.query.filter_by(id=int(current_user.id)).first()
    if not u:
        flash('Nicht eingeloggt.', 'danger')
        return _redir('auth.login')
    if getattr(u, 'email_verified', False):
        flash('E-Mail ist bereits bestätigt.', 'info')
        return _redir('main.account_security')
    try:
        _send_verify_email(u)
    except Exception:
        flash('Konnte E-Mail nicht senden.', 'danger')
    return _redir('main.account_security')


# ===== Device verification (OTP) =====


@bp.get('/verify-device/<token>')
def verify_device(token: str):
    csrf_token = ensure_csrf_token()
    return render_template('auth_verify_device.html', csrf_token=csrf_token, token=token, embed_query=_embed_query())


@bp.post('/verify-device/<token>')
def verify_device_post(token: str):
    validate_csrf()
    token = (token or '').strip()
    code = (request.form.get('code') or '').strip()
    remember = (request.form.get('remember') or '').strip().lower() in ('1','true','yes','on')

    if not token or not code:
        flash('Bitte Code eingeben.', 'danger')
        return _redir('auth.verify_device', token=token)

    th = hash_token(token)
    ch = LoginChallenge.query.filter_by(token_hash=th, kind='device_otp').order_by(LoginChallenge.id.desc()).first()
    if not ch or not ch.is_valid():
        flash('Code ungültig oder abgelaufen.', 'danger')
        return _redir('auth.login')

    if hash_token(code) != (ch.code_hash or ''):
        flash('Code stimmt nicht.', 'danger')
        return _redir('auth.verify_device', token=token)

    u = User.query.filter_by(id=int(ch.user_id)).first()
    if not u or getattr(u, 'is_deleted', False):
        flash('Account nicht verfügbar.', 'danger')
        return _redir('auth.login')

    # consume challenge
    try:
        ch.consumed_at = datetime.utcnow()
        db.session.commit()
    except Exception:
        db.session.rollback()

    login_user(u)
    try:
        _create_auth_session(u, label='OTP Verified')
    except Exception:
        pass

    if remember:
        try:
            dh = _device_hash()
            if dh:
                td = TrustedDevice.query.filter_by(user_id=int(u.id), device_id_hash=dh).first()
                now = datetime.utcnow()
                if not td:
                    td = TrustedDevice(user_id=int(u.id), device_id_hash=dh, nickname='Dieses Gerät', created_at=now, last_seen_at=now, trusted_at=now)
                    db.session.add(td)
                else:
                    td.revoked_at = None
                    td.trusted_at = now
                    td.last_seen_at = now
                db.session.commit()
        except Exception:
            db.session.rollback()

    flash('Gerät verifiziert. Willkommen!', 'success')
    is_embed, is_kmu3d = _embed_flags()
    if is_embed and is_kmu3d:
        return _redir_top('main.mode_3d')
    if not u.is_onboarded:
        return _redir('main.onboarding')
    return _redir('main.dashboard')


# ===== Magic Link (passwordless) =====


@bp.post('/magic-request')
@((limiter.limit('10/hour') if limiter else (lambda f: f)))
def magic_request():
    validate_csrf()
    email = (request.form.get('email') or '').strip().lower()

    # Always respond ok (avoid account enumeration)
    if email:
        try:
            u = User.query.filter_by(email=email).first()
            if u and not getattr(u, 'is_deleted', False):
                sec = UserSecuritySetting.get_or_create(int(u.id))
                if bool(sec.allow_magic_link):
                    _send_magic_link(u)
        except Exception:
            try:
                db.session.rollback()
            except Exception:
                pass

    return jsonify(ok=True)


@bp.get('/magic/<token>')
def magic_login(token: str):
    token = (token or '').strip()
    if not token:
        flash('Link ungültig.', 'danger')
        return _redir('auth.login')

    th = hash_token(token)
    row = MagicLinkToken.query.filter_by(token_hash=th).order_by(MagicLinkToken.id.desc()).first()
    if not row or not row.is_valid():
        flash('Link ungültig oder abgelaufen.', 'danger')
        return _redir('auth.login')

    u = User.query.filter_by(id=int(row.user_id)).first()
    if not u or getattr(u, 'is_deleted', False):
        flash('Account nicht verfügbar.', 'danger')
        return _redir('auth.login')

    # consume
    try:
        row.used_at = datetime.utcnow()
        db.session.commit()
    except Exception:
        db.session.rollback()

    login_user(u)
    try:
        _create_auth_session(u, label='Magic Link')
    except Exception:
        pass

    flash('Eingeloggt via Magic Link.', 'success')

    is_embed, is_kmu3d = _embed_flags()
    if is_embed and is_kmu3d:
        return _redir_top('main.mode_3d')
    if not u.is_onboarded:
        return _redir('main.onboarding')
    return _redir('main.dashboard')



# ===== Password reset =====

@bp.get('/forgot')
def forgot_password():
    csrf_token = ensure_csrf_token()
    return render_template('auth_forgot.html', csrf_token=csrf_token, embed_query=_embed_query())


@bp.post('/forgot')
@((limiter.limit("10/hour") if limiter else (lambda f: f)))
def forgot_password_post():
    validate_csrf()
    email = (request.form.get('email') or '').strip().lower()
    if not email:
        flash('Bitte E-Mail angeben.', 'danger')
        return _redir('auth.forgot_password')

    u = User.query.filter_by(email=email).first()
    if u and not getattr(u, 'is_deleted', False):
        token = new_token(24)
        u.reset_token_hash = hash_token(token)
        u.reset_token_expires_at = token_expiry(2)
        db.session.commit()

        link = _absolute_url(url_for('auth.reset_password', token=token))
        body = (
            "Du hast ein neues Passwort angefordert.\n\n"
            f"Link zum Zurücksetzen: {link}\n\n"
            "Wenn du das nicht warst, ignoriere diese E-Mail."
        )
        ok, _ = send_email(email, 'Passwort zurücksetzen', body)
        if not ok:
            flash(f"(Dev) SMTP nicht konfiguriert. Reset-Link: {link}", 'warning')

    # Always show same response
    flash('Wenn die E-Mail existiert, haben wir dir einen Link geschickt.', 'info')
    return _redir('auth.login')


@bp.get('/reset/<token>')
def reset_password(token: str):
    csrf_token = ensure_csrf_token()
    return render_template('auth_reset.html', csrf_token=csrf_token, token=token, embed_query=_embed_query())


@bp.post('/reset/<token>')
def reset_password_post(token: str):
    validate_csrf()
    token = (token or '').strip()
    pw1 = request.form.get('password') or ''
    pw2 = request.form.get('password2') or ''

    if not pw1 or pw1 != pw2:
        flash('Passwörter stimmen nicht überein.', 'danger')
        return _redir('auth.reset_password', token=token)

    th = hash_token(token)
    u = User.query.filter_by(reset_token_hash=th).first()
    if not u:
        flash('Link ungültig oder abgelaufen.', 'danger')
        return _redir('auth.login')

    exp = getattr(u, 'reset_token_expires_at', None)
    if exp and isinstance(exp, datetime) and exp < datetime.utcnow():
        flash('Link abgelaufen. Bitte neu anfordern.', 'warning')
        return _redir('auth.forgot_password')

    try:
        u.set_password(pw1)
        u.reset_token_hash = ''
        u.reset_token_expires_at = None
        db.session.commit()
    except Exception:
        db.session.rollback()
        flash('Konnte Passwort nicht speichern.', 'danger')
        return _redir('auth.reset_password', token=token)

    try:
        login_user(u)
    except Exception:
        pass

    flash('Passwort geändert.', 'success')
    if not u.is_onboarded:
        return _redir('main.onboarding')
    return _redir('main.dashboard')
