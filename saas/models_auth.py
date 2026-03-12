from __future__ import annotations

from datetime import datetime, timedelta

from .extensions import db


class UserSecuritySetting(db.Model):
    """Per-user security flags.

    Stored in a separate table so existing installs (SQLite/Postgres) do not
    require ALTER TABLE.
    """

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), unique=True, nullable=False, index=True)

    require_trusted_device = db.Column(db.Boolean, default=False)
    allow_magic_link = db.Column(db.Boolean, default=True)
    allow_passkeys = db.Column(db.Boolean, default=False)  # UI/flag only for now

    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    @staticmethod
    def get_or_create(user_id: int) -> 'UserSecuritySetting':
        row = UserSecuritySetting.query.filter_by(user_id=int(user_id)).first()
        if row:
            return row
        row = UserSecuritySetting(user_id=int(user_id))
        db.session.add(row)
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
        return row


class AuthSession(db.Model):
    """Server-side session ledger (works with Flask cookie sessions).

    We still use Flask-Login for authentication, but we attach a random token
    (stored in Flask session) and mirror it here, so we can:
    - list active sessions
    - revoke sessions
    - show device/IP/user-agent
    """

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)

    session_token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    device_id_hash = db.Column(db.String(64), default='', index=True)

    ip = db.Column(db.String(80), default='')
    user_agent = db.Column(db.String(255), default='')

    label = db.Column(db.String(120), default='')

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_seen_at = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=True)
    revoked_at = db.Column(db.DateTime, nullable=True)

    def is_active(self) -> bool:
        if self.revoked_at is not None:
            return False
        if self.expires_at is not None and self.expires_at < datetime.utcnow():
            return False
        return True


class TrustedDevice(db.Model):
    """Trusted device registry tied to a persistent device cookie."""

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    device_id_hash = db.Column(db.String(64), nullable=False, index=True)

    nickname = db.Column(db.String(140), default='')

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_seen_at = db.Column(db.DateTime, default=datetime.utcnow)
    trusted_at = db.Column(db.DateTime, default=datetime.utcnow)
    revoked_at = db.Column(db.DateTime, nullable=True)

    __table_args__ = (
        db.UniqueConstraint('user_id', 'device_id_hash', name='uq_user_device'),
    )

    def is_active(self) -> bool:
        return self.revoked_at is None


class LoginChallenge(db.Model):
    """OTP challenge used when user requires trusted devices."""

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)

    kind = db.Column(db.String(30), default='device_otp')

    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    code_hash = db.Column(db.String(64), default='')

    device_id_hash = db.Column(db.String(64), default='', index=True)
    ip = db.Column(db.String(80), default='')
    user_agent = db.Column(db.String(255), default='')

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=True)
    consumed_at = db.Column(db.DateTime, nullable=True)

    def is_valid(self) -> bool:
        if self.consumed_at is not None:
            return False
        if self.expires_at is not None and self.expires_at < datetime.utcnow():
            return False
        return True


class MagicLinkToken(db.Model):
    """Passwordless login token sent via email."""

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)

    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)

    device_id_hash = db.Column(db.String(64), default='', index=True)
    ip = db.Column(db.String(80), default='')
    user_agent = db.Column(db.String(255), default='')

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=True)
    used_at = db.Column(db.DateTime, nullable=True)

    def is_valid(self) -> bool:
        if self.used_at is not None:
            return False
        if self.expires_at is not None and self.expires_at < datetime.utcnow():
            return False
        return True


class PasskeyCredential(db.Model):
    """Passkey storage (Beta).

    We intentionally keep this minimal + optional. Full WebAuthn verification
    requires additional crypto/libs. UI will only expose it when enabled.
    """

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)

    nickname = db.Column(db.String(120), default='')

    credential_id = db.Column(db.String(512), default='', index=True)  # base64url
    public_key = db.Column(db.Text, default='')
    sign_count = db.Column(db.Integer, default=0)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_used_at = db.Column(db.DateTime, nullable=True)
    revoked_at = db.Column(db.DateTime, nullable=True)

    def is_active(self) -> bool:
        return self.revoked_at is None
