"""Enterprise++ Observability helpers.

Features:
- Slow query capture (DB-backed) with SQLAlchemy engine events.
- Designed to be *best-effort* and never break request/worker flows.

Env:
  SLOW_QUERY_LOG=1|0                Enable slow query capture (default: 1 for Postgres, 0 for SQLite)
  SLOW_QUERY_THRESHOLD_MS=800       Minimum duration to record
  SLOW_QUERY_SAMPLE_RATE=1.0        0..1 sample rate
  SLOW_QUERY_MAX_STATEMENT_CHARS=2000

Notes:
- To avoid recursion, inserts into SlowQueryEvent are done with a guard flag.
- Parameters are truncated/summarized to reduce sensitive leakage.
"""

from __future__ import annotations

import os
import time
import random
import logging
from contextlib import contextmanager

from sqlalchemy import event


_LOG = logging.getLogger('obs.slowquery')


def _bool_env(name: str, default: str = '0') -> bool:
    try:
        v = (os.getenv(name, default) or default).strip().lower()
        return v in ('1', 'true', 'yes', 'on')
    except Exception:
        return False


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)) or str(default))
    except Exception:
        return default


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)) or str(default))
    except Exception:
        return default


class _Guard:
    enabled = True


@contextmanager
def _disable_temporarily():
    prev = _Guard.enabled
    _Guard.enabled = False
    try:
        yield
    finally:
        _Guard.enabled = prev


def _safe_params(parameters):
    if parameters is None:
        return None
    try:
        # Avoid logging huge payloads / PII: only keep a short repr.
        s = repr(parameters)
        if len(s) > 800:
            s = s[:800] + '…'
        return {'repr': s}
    except Exception:
        return None


def _ctx_best_effort() -> dict:
    """Try to read request context. Works outside request context too."""
    ctx = {}
    try:
        from flask import g, request, session
        from flask_login import current_user

        ctx['request_id'] = getattr(g, 'request_id', '') or (request.headers.get('X-Request-Id') or '')
        ctx['path'] = getattr(request, 'path', '') or ''
        ctx['method'] = getattr(request, 'method', '') or ''

        try:
            if getattr(current_user, 'is_authenticated', False):
                ctx['user_id'] = int(getattr(current_user, 'id', 0) or 0) or None
        except Exception:
            ctx['user_id'] = None

        try:
            if session.get('active_company_id'):
                ctx['company_id'] = int(session.get('active_company_id'))
        except Exception:
            ctx['company_id'] = None
    except Exception:
        pass
    return ctx


def setup_slow_query_capture(app, db):
    """Attach SQLAlchemy engine listeners for slow query capture."""

    try:
        dialect = (db.engine.dialect.name or '').lower()
    except Exception:
        dialect = ''

    default_enabled = '1' if dialect.startswith('postgres') else '0'
    if not _bool_env('SLOW_QUERY_LOG', default_enabled):
        _LOG.info('slow_query_capture_disabled', extra={'dialect': dialect})
        return

    threshold_ms = _int_env('SLOW_QUERY_THRESHOLD_MS', 800)
    sample_rate = max(0.0, min(1.0, _float_env('SLOW_QUERY_SAMPLE_RATE', 1.0)))
    max_chars = _int_env('SLOW_QUERY_MAX_STATEMENT_CHARS', 2000)


    # Avoid installing listeners twice (dev reloader)
    try:
        if getattr(db.engine, '_kmu_slow_capture', False):
            return
        setattr(db.engine, '_kmu_slow_capture', True)
    except Exception:
        pass

    _LOG.info('slow_query_capture_enabled', extra={'dialect': dialect, 'threshold_ms': threshold_ms, 'sample_rate': sample_rate})

    @event.listens_for(db.engine, 'before_cursor_execute')
    def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        try:
            if not _Guard.enabled:
                return
            conn.info.setdefault('query_start_time', []).append(time.perf_counter())
        except Exception:
            pass

    @event.listens_for(db.engine, 'after_cursor_execute')
    def _after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        try:
            if not _Guard.enabled:
                return
            starts = conn.info.get('query_start_time') or []
            if not starts:
                return
            start = starts.pop() if starts else None
            if start is None:
                return
            dur_ms = int((time.perf_counter() - start) * 1000)

            ctx = _ctx_best_effort()

            # Enterprise+++: tenant-scoped threshold presets.
            eff_thr = int(threshold_ms or 0)
            try:
                cid = ctx.get('company_id')
                if cid:
                    from .ops_observability import get_threshold_ms
                    eff_thr = int(get_threshold_ms(int(cid), int(threshold_ms or 0)))
            except Exception:
                eff_thr = int(threshold_ms or 0)

            if dur_ms < int(eff_thr or 0):
                return
            if sample_rate < 1.0 and random.random() > sample_rate:
                return

            stmt = (statement or '')
            if len(stmt) > max_chars:
                stmt = stmt[:max_chars] + '…'

            # Log to app logs
            try:
                _LOG.warning('slow_query', extra={'duration_ms': dur_ms, 'statement': stmt[:240], **{k: v for k, v in ctx.items() if v}})
            except Exception:
                pass

            # Store to DB (best-effort) using a separate transaction.
            try:
                from .models import SlowQueryEvent
                from sqlalchemy import insert

                with _disable_temporarily():
                    payload = {
                        'created_at': None,
                        'company_id': ctx.get('company_id'),
                        'user_id': ctx.get('user_id'),
                        'duration_ms': int(dur_ms),
                        'statement': stmt,
                        'parameters_json': _safe_params(parameters),
                        'request_id': (ctx.get('request_id') or '')[:64],
                        'path': (ctx.get('path') or '')[:255],
                        'method': (ctx.get('method') or '')[:12],
                        'dialect': dialect[:30],
                        'db_host': '',
                    }
                    # best-effort host extraction
                    try:
                        uri = app.config.get('SQLALCHEMY_DATABASE_URI') or ''
                        if '://' in uri and '@' in uri:
                            payload['db_host'] = uri.split('@', 1)[1].split('/', 1)[0][:120]
                    except Exception:
                        pass

                    with db.engine.begin() as cx:
                        cx.execute(insert(SlowQueryEvent).values(**payload))
            except Exception:
                # Never break app flows
                return
        except Exception:
            return

