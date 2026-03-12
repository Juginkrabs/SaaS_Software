from flask import Flask, send_from_directory, g, request, session
from datetime import timedelta
from dotenv import load_dotenv
import os
import secrets
import logging

from .logging_config import setup_logging, _Timer

from .extensions import db, login_manager, limiter, migrate
from .runtime_flags import normalized_database_url, should_auto_bootstrap_schema


def create_app():
    load_dotenv()

    app = Flask(__name__, instance_relative_config=True)
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-only-change-me")

    # Logging (structured JSON by default)
    setup_logging(app)

    # If behind a reverse proxy (nginx, render, fly.io), enable proxy header support.
    if (os.getenv('TRUST_PROXY_HEADERS', '0') or '0').strip().lower() in ('1','true','yes','on'):
        try:
            from werkzeug.middleware.proxy_fix import ProxyFix
            app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
        except Exception:
            pass

    # Cookies / sessions (safer defaults; still works in local dev)
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = os.getenv("SESSION_COOKIE_SAMESITE", "Lax")
    app.config["SESSION_COOKIE_SECURE"] = (os.getenv("SESSION_COOKIE_SECURE", "0") or "0").strip().lower() in ("1","true","yes","on")
    app.config["REMEMBER_COOKIE_HTTPONLY"] = True
    app.config["REMEMBER_COOKIE_SAMESITE"] = app.config["SESSION_COOKIE_SAMESITE"]
    app.config["REMEMBER_COOKIE_SECURE"] = app.config["SESSION_COOKIE_SECURE"]

    # Keep "Angemeldet bleiben" reasonable (aligns with server-side session ledger ~30 Tage)
    app.config["REMEMBER_COOKIE_DURATION"] = timedelta(days=int(os.getenv("REMEMBER_DAYS", "30") or "30"))

    # Keep the default SQLite DB inside Flask's instance folder.
    # This avoids noisy dev-reloader restarts on Windows when app.db changes in the project root.
    os.makedirs(app.instance_path, exist_ok=True)
    default_sqlite_path = os.path.join(app.instance_path, "app.db")
    default_sqlite_uri = "sqlite:///" + default_sqlite_path.replace(chr(92), "/")

    # Database
    # - Default: SQLite in instance/app.db
    # - Production: set DATABASE_URL to Postgres (e.g. postgresql://...)
    database_url = (os.getenv("DATABASE_URL") or '').strip()
    if database_url.startswith('postgres://'):
        # Heroku style -> SQLAlchemy expects postgresql://
        database_url = 'postgresql://' + database_url[len('postgres://'):]
    app.config["SQLALCHEMY_DATABASE_URI"] = database_url or default_sqlite_uri
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    # Engine tuning (safe defaults)
    db_uri = app.config.get('SQLALCHEMY_DATABASE_URI') or ''
    if db_uri.startswith('postgresql://'):
        app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
            'pool_pre_ping': True,
            'pool_size': int(os.getenv('DB_POOL_SIZE', '10') or '10'),
            'max_overflow': int(os.getenv('DB_MAX_OVERFLOW', '20') or '20'),
        }

    app.config["UPLOAD_FOLDER"] = os.path.join(app.root_path, "uploads")
    max_mb = int(os.getenv("MAX_CONTENT_LENGTH_MB", "10") or "10")
    app.config["MAX_CONTENT_LENGTH"] = max_mb * 1024 * 1024  # MB
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    try:
        if migrate:
            migrate.init_app(app, db)
    except Exception:
        pass
    try:
        if limiter:
            limiter.init_app(app)
    except Exception:
        pass

    # Feature toggles
    app.config['ASYNC_PROCESSING'] = (os.getenv('ASYNC_PROCESSING', '0') or '0').strip().lower() in ('1','true','yes','on')
    app.config['ENABLE_CSP'] = (os.getenv('ENABLE_CSP', '0') or '0').strip().lower() in ('1','true','yes','on')
    app.config['CSP_MODE'] = (os.getenv('CSP_MODE', 'relaxed') or 'relaxed').strip().lower()

    with app.app_context():
        from . import models  # noqa: F401
        from . import models_auth  # noqa: F401

        auto_bootstrap_schema = bool(app.config.get("AUTO_BOOTSTRAP_SCHEMA"))

        if auto_bootstrap_schema:
            try:
                db.create_all()
            except Exception:
                pass

        if auto_bootstrap_schema:
            try:
                if (db.engine.dialect.name or "").lower().startswith("sqlite"):
                    from .schema import ensure_schema  # noqa: E402
                    ensure_schema(db)
                    try:
                        from .schema import ensure_sqlite_pragmas, ensure_sqlite_indexes  # noqa: E402
                        ensure_sqlite_pragmas(db)
                        ensure_sqlite_indexes(db)
                    except Exception:
                        pass
            except Exception:
                pass

        if auto_bootstrap_schema:
            try:
                if (db.engine.dialect.name or "").lower().startswith("postgres"):
                    from .schema import ensure_postgres_indexes  # noqa: E402
                    ensure_postgres_indexes(db)
            except Exception:
                pass
        # Observability: slow query capture (best-effort)
        try:
            from .db_observability import setup_slow_query_capture  # noqa: E402
            setup_slow_query_capture(app, db)
        except Exception:
            pass



        # Seed minimal Kontenrahmen defaults (für Vorschläge/DATEV) – nur einmal.
        from .models import ChartAccount  # noqa: E402

        if ChartAccount.query.filter_by(user_id=None).count() == 0:
            defaults = [
                # SKR03 (minimal, häufige Konten)
                ("SKR03", "1000", "Kasse", "asset"),
                ("SKR03", "1200", "Bank", "asset"),
                ("SKR03", "1400", "Forderungen aLuL", "asset"),
                ("SKR03", "1600", "Verbindlichkeiten aLuL", "liability"),
                ("SKR03", "1576", "Vorsteuer 19%", "tax"),
                ("SKR03", "1571", "Vorsteuer 7%", "tax"),
                ("SKR03", "1776", "Umsatzsteuer 19%", "tax"),
                ("SKR03", "1771", "Umsatzsteuer 7%", "tax"),
                ("SKR03", "8400", "Erlöse 19% USt", "revenue"),
                ("SKR03", "8300", "Erlöse 7% USt", "revenue"),
                ("SKR03", "8120", "Innergemeinschaftliche Erlöse", "revenue"),
                ("SKR03", "3425", "Wareneingang 19% VSt", "expense"),
                ("SKR03", "3400", "Wareneingang", "expense"),
                ("SKR03", "4980", "Sonstiger Aufwand", "expense"),
                ("SKR03", "4920", "Telefon/Internet", "expense"),
                ("SKR03", "4930", "Bürobedarf", "expense"),
                # SKR04 (minimal)
                ("SKR04", "1600", "Kasse", "asset"),
                ("SKR04", "1800", "Bank", "asset"),
                ("SKR04", "1200", "Forderungen aLuL", "asset"),
                ("SKR04", "3300", "Verbindlichkeiten aLuL", "liability"),
                ("SKR04", "1406", "Vorsteuer 19%", "tax"),
                ("SKR04", "1401", "Vorsteuer 7%", "tax"),
                ("SKR04", "3806", "Umsatzsteuer 19%", "tax"),
                ("SKR04", "3801", "Umsatzsteuer 7%", "tax"),
                ("SKR04", "4400", "Erlöse 19% USt", "revenue"),
                ("SKR04", "4300", "Erlöse 7% USt", "revenue"),
                ("SKR04", "5400", "Wareneingang", "expense"),
                ("SKR04", "6300", "Sonstiger Aufwand", "expense"),
            ]
            for skr, code, name, kind in defaults:
                db.session.add(ChartAccount(user_id=None, skr=skr, code=code, name=name, kind=kind))
            db.session.commit()

    # Request context helpers
    @app.before_request
    def _request_context_bootstrap():
        # Correlation / trace id
        try:
            rid = (request.headers.get('X-Request-Id') or '').strip()
            g.request_id = rid or secrets.token_urlsafe(12)
        except Exception:
            g.request_id = secrets.token_urlsafe(12)

        # Simple request timer
        try:
            g._timer = _Timer()
        except Exception:
            g._timer = None

        # CSP nonce (only used in strict mode; relaxed allows inline)
        try:
            g.csp_nonce = secrets.token_urlsafe(18)
        except Exception:
            g.csp_nonce = ''


        # Persistent device id cookie (used for trusted devices + session ledger)
        try:
            did = (request.cookies.get('kmu_device') or '').strip()
            if not did:
                did = secrets.token_urlsafe(16)
                g._set_device_cookie = did
            g.device_id = did
        except Exception:
            g.device_id = ''

        # Server-side session ledger (enables session list + revoke)
        try:
            from flask_login import current_user, logout_user
            if current_user.is_authenticated:
                from .models_auth import AuthSession
                from .utils import new_token, hash_token
                from datetime import datetime, timedelta

                raw = (session.get('auth_session_token') or '').strip()
                if not raw:
                    raw = new_token(24)
                    session['auth_session_token'] = raw

                th = hash_token(raw)
                srec = AuthSession.query.filter_by(user_id=int(current_user.id), session_token_hash=th).first()
                now = datetime.utcnow()
                if srec is None:
                    srec = AuthSession(
                        user_id=int(current_user.id),
                        session_token_hash=th,
                        device_id_hash=hash_token(getattr(g, 'device_id', '') or ''),
                        ip=(request.headers.get('X-Forwarded-For') or request.remote_addr or '')[:80],
                        user_agent=(request.headers.get('User-Agent') or '')[:255],
                        created_at=now,
                        last_seen_at=now,
                        expires_at=now + timedelta(days=30),
                    )
                    db.session.add(srec)
                    db.session.commit()
                else:
                    # If revoked/expired -> logout defensively
                    if srec.revoked_at is not None or (srec.expires_at is not None and srec.expires_at < now):
                        try:
                            logout_user()
                        except Exception:
                            pass
                        try:
                            session.pop('auth_session_token', None)
                        except Exception:
                            pass
                    else:
                        # Touch last_seen_at (cheap)
                        try:
                            if not srec.last_seen_at or (now - srec.last_seen_at).total_seconds() > 45:
                                srec.last_seen_at = now
                                srec.ip = (request.headers.get('X-Forwarded-For') or request.remote_addr or '')[:80]
                                ua = (request.headers.get('User-Agent') or '')[:255]
                                if ua and ua != (srec.user_agent or ''):
                                    srec.user_agent = ua
                                db.session.commit()
                        except Exception:
                            db.session.rollback()
        except Exception:
            # Must never break requests
            try:
                db.session.rollback()
            except Exception:
                pass

    @app.context_processor
    def _inject_csp_nonce():
        return {'csp_nonce': getattr(g, 'csp_nonce', '')}

    from .routes_auth import bp as auth_bp
    from .routes_main import bp as main_bp
    from .routes_api import bp as api_bp
    from .routes_ai import bp as ai_bp
    from .routes_security_api import bp as sec_api_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(ai_bp)
    app.register_blueprint(sec_api_bp)

    @app.teardown_request
    def _log_exceptions(exc):
        if exc is None:
            return
        try:
            logging.getLogger('app.exception').error('unhandled_exception', exc_info=(type(exc), exc, getattr(exc, '__traceback__', None)))
        except Exception:
            pass

    # --- Static + security helpers (must be inside factory) ---
    @app.get("/favicon.ico")
    def favicon():
        """Serve a favicon without breaking app import/init."""
        try:
            return send_from_directory(
                os.path.join(app.root_path, "static"),
                "favicon.ico",
                mimetype="image/vnd.microsoft.icon",
            )
        except Exception:
            # fallback: serve the 192px png if ico missing
            return send_from_directory(
                os.path.join(app.root_path, "static", "img"),
                "icon-192.png",
            )

    @app.after_request
    def set_headers(resp):
        # Request ID for client support/debugging
        try:
            rid = getattr(g, 'request_id', '') or ''
            if rid:
                resp.headers['X-Request-Id'] = rid
        except Exception:
            pass

        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "SAMEORIGIN"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"

        # HSTS (only if cookies are marked secure -> assume HTTPS)
        try:
            if app.config.get('SESSION_COOKIE_SECURE'):
                resp.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
        except Exception:
            pass

        # Content Security Policy (optional)
        try:
            if app.config.get('ENABLE_CSP'):
                mode = (app.config.get('CSP_MODE') or 'relaxed').lower()
                nonce = getattr(g, 'csp_nonce', '')
                # NOTE: This app uses many inline handlers (onclick=...). Strict CSP would require refactoring.
                if mode == 'strict' and nonce:
                    script_src = "'self' https://cdn.jsdelivr.net 'nonce-%s'" % nonce
                else:
                    # relaxed: keeps UI working (inline scripts + onclick handlers)
                    script_src = "'self' 'unsafe-inline' https://cdn.jsdelivr.net"

                csp = (
                    "default-src 'self'; "
                    f"script-src {script_src}; "
                    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
                    "img-src 'self' data: https:; "
                    "font-src 'self' data: https://fonts.gstatic.com https://cdn.jsdelivr.net; "
                    "connect-src 'self'; "
                    "frame-ancestors 'self'; "
                    "base-uri 'self'; "
                    "object-src 'none'"
                )
                resp.headers['Content-Security-Policy'] = csp
        except Exception:
            pass
        # Request access log (JSON)
        try:
            timer = getattr(g, '_timer', None)
            dur_ms = timer.ms() if timer else None
            lg = logging.getLogger('app.request')
            level = logging.INFO
            if int(getattr(resp, 'status_code', 200) or 200) >= 500:
                level = logging.ERROR
            lg.log(
                level,
                'request',
                extra={
                    'status': int(getattr(resp, 'status_code', 0) or 0),
                    'duration_ms': int(dur_ms or 0),
                    'content_length': int(resp.calculate_content_length() or 0) if hasattr(resp, 'calculate_content_length') else 0,
                },
            )
        except Exception:
            pass

        # Set device cookie if missing
        try:
            did_new = getattr(g, '_set_device_cookie', '') or ''
            if did_new:
                resp.set_cookie(
                    'kmu_device',
                    did_new,
                    max_age=60*60*24*365*2,
                    httponly=True,
                    samesite=app.config.get('SESSION_COOKIE_SAMESITE', 'Lax'),
                    secure=bool(app.config.get('SESSION_COOKIE_SECURE'))
                )
        except Exception:
            pass

        return resp

    return app
