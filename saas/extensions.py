from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager

# Optional: migrations (Point 6 Production)
try:
    from flask_migrate import Migrate
except Exception:  # pragma: no cover
    Migrate = None

# Optional: rate limiting (Point 6 hardening)
try:
    from flask_limiter import Limiter
    from flask_limiter.util import get_remote_address
except Exception:  # pragma: no cover
    Limiter = None
    get_remote_address = None


db = SQLAlchemy()
login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message_category = "warning"

migrate = Migrate() if Migrate else None


limiter = None
if Limiter and get_remote_address:
    limiter = Limiter(
        key_func=get_remote_address,
        default_limits=["300 per day", "120 per hour"],
        storage_uri="memory://",
    )
