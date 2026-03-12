"""Structured logging (Production Finish).

Goal:
- JSON logs for production (stdout + optional file).
- Request correlation via X-Request-Id.
- Safe outside request context (worker/background).

No external dependencies required.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
import traceback
from datetime import datetime
from logging.handlers import RotatingFileHandler


def _utc_iso() -> str:
    return datetime.utcnow().isoformat(timespec="milliseconds") + "Z"


def _safe_get_request_context() -> dict:
    """Best-effort context from Flask.

    Works in worker/background (no flask context) without errors.
    """
    try:
        from flask import g, request  # type: ignore
        from flask_login import current_user  # type: ignore

        rid = getattr(g, "request_id", None) or request.headers.get("X-Request-Id")
        uid = None
        cid = None
        try:
            if getattr(current_user, "is_authenticated", False):
                uid = int(getattr(current_user, "id", 0) or 0) or None
        except Exception:
            uid = None
        try:
            from flask import session  # type: ignore
            if session.get("active_company_id"):
                cid = int(session.get("active_company_id"))
        except Exception:
            cid = None

        return {
            "request_id": rid,
            "path": getattr(request, "path", ""),
            "method": getattr(request, "method", ""),
            "remote_addr": getattr(request, "remote_addr", ""),
            "user_id": uid,
            "company_id": cid,
        }
    except Exception:
        return {}


class _ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        ctx = _safe_get_request_context()
        for k, v in ctx.items():
            if not hasattr(record, k):
                setattr(record, k, v)
        return True


class JsonFormatter(logging.Formatter):
    """Simple JSON formatter."""

    def format(self, record: logging.LogRecord) -> str:
        base = {
            "ts": _utc_iso(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }

        for k in ("request_id", "path", "method", "remote_addr", "user_id", "company_id"):
            v = getattr(record, k, None)
            if v not in (None, ""):
                base[k] = v

        extra = {}
        for k, v in record.__dict__.items():
            if k.startswith("_") or k in (
                "name",
                "msg",
                "args",
                "levelname",
                "levelno",
                "pathname",
                "filename",
                "module",
                "exc_info",
                "exc_text",
                "stack_info",
                "lineno",
                "funcName",
                "created",
                "msecs",
                "relativeCreated",
                "thread",
                "threadName",
                "processName",
                "process",
                "request_id",
                "path",
                "method",
                "remote_addr",
                "user_id",
                "company_id",
            ):
                continue
            try:
                json.dumps(v)
                extra[k] = v
            except Exception:
                extra[k] = str(v)
        if extra:
            base["extra"] = extra

        if record.exc_info:
            base["error"] = {
                "type": str(getattr(record.exc_info[0], "__name__", "Exception")),
                "message": str(record.exc_info[1]),
                "stack": "".join(traceback.format_exception(*record.exc_info))[-8000:],
            }
        return json.dumps(base, ensure_ascii=False)


def setup_logging(app=None):
    """Configure root logging.

    Env:
      LOG_LEVEL=INFO|DEBUG|WARNING|ERROR
      LOG_FORMAT=json|text
      LOG_FILE=/path/to/app.log (optional)
    """
    level = (os.getenv("LOG_LEVEL") or "INFO").upper().strip()
    fmt = (os.getenv("LOG_FORMAT") or "json").lower().strip()
    log_file = (os.getenv("LOG_FILE") or "").strip()
    max_bytes = int(os.getenv("LOG_FILE_MAX_BYTES", "10485760") or "10485760")
    backups = int(os.getenv("LOG_FILE_BACKUPS", "5") or "5")

    root = logging.getLogger()
    root.setLevel(getattr(logging, level, logging.INFO))

    for h in list(root.handlers):
        root.removeHandler(h)

    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(_ContextFilter())
    handler.setLevel(getattr(logging, level, logging.INFO))
    if fmt == "text":
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    else:
        handler.setFormatter(JsonFormatter())
    root.addHandler(handler)

    if log_file:
        try:
            os.makedirs(os.path.dirname(log_file) or ".", exist_ok=True)
            fh = RotatingFileHandler(log_file, maxBytes=max_bytes, backupCount=backups)
            fh.addFilter(_ContextFilter())
            fh.setLevel(getattr(logging, level, logging.INFO))
            fh.setFormatter(JsonFormatter() if fmt != "text" else logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
            root.addHandler(fh)
        except Exception:
            pass

    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

    if app is not None:
        try:
            app.logger.handlers = []
            app.logger.propagate = True
        except Exception:
            pass


class _Timer:
    def __init__(self):
        self.t0 = time.time()

    def ms(self) -> int:
        return int((time.time() - self.t0) * 1000)
