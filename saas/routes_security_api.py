from __future__ import annotations

from datetime import datetime

from flask import Blueprint, jsonify, request, session
from flask_login import login_required, current_user

from .extensions import db
from .utils import validate_csrf, hash_token, new_token
from .models_auth import AuthSession, TrustedDevice, UserSecuritySetting, PasskeyCredential

bp = Blueprint('security_api', __name__, url_prefix='/api/security')


def _now() -> datetime:
    return datetime.utcnow()


def _current_session_hash() -> str:
    raw = (session.get('auth_session_token') or '').strip()
    return hash_token(raw) if raw else ''


def _device_hash() -> str:
    # device cookie is set in app.before_request and stored in session-scoped g, but we can also read cookie directly
    did = (request.cookies.get('kmu_device') or '').strip()
    return hash_token(did) if did else ''


def _ua() -> str:
    return (request.headers.get('User-Agent') or '')[:255]


def _ip() -> str:
    return ((request.headers.get('X-Forwarded-For') or '').split(',')[0].strip() or (request.remote_addr or ''))[:80]


@bp.get('/settings')
@login_required
def settings_get():
    s = UserSecuritySetting.get_or_create(int(current_user.id))
    return jsonify(ok=True, settings={
        'require_trusted_device': bool(s.require_trusted_device),
        'allow_magic_link': bool(s.allow_magic_link),
        'allow_passkeys': bool(s.allow_passkeys),
    })


@bp.post('/settings')
@login_required
def settings_set():
    validate_csrf()
    s = UserSecuritySetting.get_or_create(int(current_user.id))

    def _b(name: str, default: bool) -> bool:
        v = (request.form.get(name) or '').strip().lower()
        if v in ('1','true','yes','on'):
            return True
        if v in ('0','false','no','off'):
            return False
        return default

    s.require_trusted_device = _b('require_trusted_device', bool(s.require_trusted_device))
    s.allow_magic_link = _b('allow_magic_link', bool(s.allow_magic_link))
    s.allow_passkeys = _b('allow_passkeys', bool(s.allow_passkeys))

    try:
        db.session.commit()
        return jsonify(ok=True)
    except Exception:
        db.session.rollback()
        return jsonify(ok=False, error='Konnte Einstellungen nicht speichern.'), 500


@bp.get('/sessions')
@login_required
def sessions_list():
    cur_hash = _current_session_hash()
    rows = AuthSession.query.filter_by(user_id=int(current_user.id)).order_by(AuthSession.last_seen_at.desc()).limit(50).all()

    out = []
    for r in rows:
        out.append({
            'id': int(r.id),
            'label': (r.label or ''),
            'ip': (r.ip or ''),
            'user_agent': (r.user_agent or ''),
            'created_at': r.created_at.isoformat() if r.created_at else None,
            'last_seen_at': r.last_seen_at.isoformat() if r.last_seen_at else None,
            'expires_at': r.expires_at.isoformat() if r.expires_at else None,
            'revoked_at': r.revoked_at.isoformat() if r.revoked_at else None,
            'is_current': bool(cur_hash and (r.session_token_hash == cur_hash) and r.revoked_at is None),
            'is_active': bool(r.is_active()),
        })

    return jsonify(ok=True, sessions=out)


@bp.post('/sessions/revoke')
@login_required
def sessions_revoke():
    validate_csrf()
    sid = int(request.form.get('session_id') or 0)
    if sid <= 0:
        return jsonify(ok=False, error='session_id fehlt.'), 400

    r = AuthSession.query.filter_by(id=sid, user_id=int(current_user.id)).first()
    if not r:
        return jsonify(ok=False, error='Nicht gefunden.'), 404

    # revoke
    try:
        r.revoked_at = _now()
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify(ok=False, error='Konnte Session nicht widerrufen.'), 500

    # If current -> also clear local token so next request logs out cleanly
    try:
        if r.session_token_hash == _current_session_hash():
            session.pop('auth_session_token', None)
    except Exception:
        pass

    return jsonify(ok=True)


@bp.post('/sessions/revoke_others')
@login_required
def sessions_revoke_others():
    validate_csrf()
    cur_hash = _current_session_hash()
    now = _now()

    try:
        q = AuthSession.query.filter(
            AuthSession.user_id == int(current_user.id),
            AuthSession.revoked_at.is_(None),
        )
        if cur_hash:
            q = q.filter(AuthSession.session_token_hash != cur_hash)
        rows = q.all()
        for r in rows:
            r.revoked_at = now
        db.session.commit()
        return jsonify(ok=True, revoked=len(rows))
    except Exception:
        db.session.rollback()
        return jsonify(ok=False, error='Konnte Sessions nicht widerrufen.'), 500


@bp.get('/devices')
@login_required
def devices_list():
    dh = _device_hash()
    rows = TrustedDevice.query.filter_by(user_id=int(current_user.id)).order_by(TrustedDevice.last_seen_at.desc()).limit(50).all()
    out = []
    for r in rows:
        out.append({
            'id': int(r.id),
            'nickname': (r.nickname or ''),
            'created_at': r.created_at.isoformat() if r.created_at else None,
            'last_seen_at': r.last_seen_at.isoformat() if r.last_seen_at else None,
            'revoked_at': r.revoked_at.isoformat() if r.revoked_at else None,
            'is_current': bool(dh and r.device_id_hash == dh and r.revoked_at is None),
            'is_active': bool(r.is_active()),
        })
    return jsonify(ok=True, devices=out, current_device_trusted=bool(dh and any(d['is_current'] for d in out)))


@bp.post('/devices/trust_current')
@login_required
def devices_trust_current():
    validate_csrf()
    nickname = (request.form.get('nickname') or '').strip()[:140]
    dh = _device_hash()
    if not dh:
        return jsonify(ok=False, error='Device cookie fehlt.'), 400

    r = TrustedDevice.query.filter_by(user_id=int(current_user.id), device_id_hash=dh).first()
    now = _now()
    try:
        if not r:
            r = TrustedDevice(user_id=int(current_user.id), device_id_hash=dh, nickname=nickname or 'Dieses Gerät', created_at=now, last_seen_at=now, trusted_at=now)
            db.session.add(r)
        else:
            r.revoked_at = None
            r.trusted_at = now
            r.last_seen_at = now
            if nickname:
                r.nickname = nickname
        db.session.commit()
        return jsonify(ok=True)
    except Exception:
        db.session.rollback()
        return jsonify(ok=False, error='Konnte Gerät nicht speichern.'), 500


@bp.post('/devices/revoke')
@login_required
def devices_revoke():
    validate_csrf()
    did = int(request.form.get('device_id') or 0)
    if did <= 0:
        return jsonify(ok=False, error='device_id fehlt.'), 400

    r = TrustedDevice.query.filter_by(id=did, user_id=int(current_user.id)).first()
    if not r:
        return jsonify(ok=False, error='Nicht gefunden.'), 404

    try:
        r.revoked_at = _now()
        db.session.commit()
        return jsonify(ok=True)
    except Exception:
        db.session.rollback()
        return jsonify(ok=False, error='Konnte Gerät nicht entfernen.'), 500


# ===== Passkeys (Beta / optional) =====

@bp.get('/passkeys')
@login_required
def passkeys_list():
    s = UserSecuritySetting.get_or_create(int(current_user.id))
    if not bool(s.allow_passkeys):
        return jsonify(ok=True, enabled=False, passkeys=[])

    rows = PasskeyCredential.query.filter_by(user_id=int(current_user.id)).order_by(PasskeyCredential.created_at.desc()).all()
    out = []
    for r in rows:
        out.append({
            'id': int(r.id),
            'nickname': (r.nickname or ''),
            'created_at': r.created_at.isoformat() if r.created_at else None,
            'last_used_at': r.last_used_at.isoformat() if r.last_used_at else None,
            'revoked_at': r.revoked_at.isoformat() if r.revoked_at else None,
            'is_active': bool(r.is_active()),
        })
    return jsonify(ok=True, enabled=True, passkeys=out)


@bp.post('/passkeys/revoke')
@login_required
def passkeys_revoke():
    validate_csrf()
    pid = int(request.form.get('passkey_id') or 0)
    if pid <= 0:
        return jsonify(ok=False, error='passkey_id fehlt.'), 400

    r = PasskeyCredential.query.filter_by(id=pid, user_id=int(current_user.id)).first()
    if not r:
        return jsonify(ok=False, error='Nicht gefunden.'), 404

    try:
        r.revoked_at = _now()
        db.session.commit()
        return jsonify(ok=True)
    except Exception:
        db.session.rollback()
        return jsonify(ok=False, error='Konnte Passkey nicht widerrufen.'), 500


@bp.post('/passkeys/stub_register')
@login_required
def passkeys_stub_register():
    """Creates a placeholder passkey record (UI demo).

    Real WebAuthn registration needs crypto verification; we keep it optional.
    """
    validate_csrf()
    s = UserSecuritySetting.get_or_create(int(current_user.id))
    if not bool(s.allow_passkeys):
        return jsonify(ok=False, error='Passkeys sind nicht aktiviert.'), 400

    nickname = (request.form.get('nickname') or 'Passkey').strip()[:120]
    # Store placeholder values (so UI can demonstrate). These are not used for auth.
    try:
        r = PasskeyCredential(
            user_id=int(current_user.id),
            nickname=nickname,
            credential_id='stub_' + new_token(10),
            public_key='',
            sign_count=0,
        )
        db.session.add(r)
        db.session.commit()
        return jsonify(ok=True)
    except Exception:
        db.session.rollback()
        return jsonify(ok=False, error='Konnte Passkey nicht speichern.'), 500
