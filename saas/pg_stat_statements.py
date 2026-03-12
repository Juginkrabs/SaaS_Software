"""Enterprise++: pg_stat_statements support.

Provides best-effort access to pg_stat_statements if:
- Postgres
- shared_preload_libraries includes pg_stat_statements
- CREATE EXTENSION pg_stat_statements executed

Docker compose in this repo enables it by default for fresh volumes.
"""

from __future__ import annotations

from sqlalchemy import text

from .extensions import db


def _is_postgres() -> bool:
    try:
        return (db.engine.dialect.name or '').lower().startswith('postgres')
    except Exception:
        return False


def _ext_installed() -> bool:
    try:
        r = db.session.execute(text("SELECT 1 FROM pg_extension WHERE extname='pg_stat_statements' LIMIT 1")).fetchone()
        return bool(r)
    except Exception:
        return False


def _preload_enabled() -> bool:
    try:
        r = db.session.execute(text("SHOW shared_preload_libraries")).fetchone()
        v = (r[0] if r else '') or ''
        return 'pg_stat_statements' in str(v)
    except Exception:
        return False


def fetch(limit: int = 25) -> dict:
    out = {
        'supported': bool(_is_postgres()),
        'enabled': False,
        'preload': False,
        'extension': False,
        'rows': [],
        'message': '',
    }
    if not _is_postgres():
        out['message'] = 'pg_stat_statements ist nur für Postgres verfügbar.'
        return out

    out['preload'] = bool(_preload_enabled())
    out['extension'] = bool(_ext_installed())
    out['enabled'] = bool(out['preload'] and out['extension'])

    if not out['enabled']:
        if not out['preload']:
            out['message'] = 'shared_preload_libraries enthält pg_stat_statements nicht.'
        elif not out['extension']:
            out['message'] = 'Extension pg_stat_statements ist nicht installiert (CREATE EXTENSION ...).' 
        return out

    try:
        lim = int(max(5, min(200, int(limit or 25))))
    except Exception:
        lim = 25

    try:
        rows = db.session.execute(text(
            """
            SELECT calls,
                   total_time::float,
                   mean_time::float,
                   rows,
                   shared_blks_hit,
                   shared_blks_read,
                   temp_blks_written,
                   LEFT(regexp_replace(query, '\\s+', ' ', 'g'), 320) AS query
            FROM pg_stat_statements
            WHERE dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
            ORDER BY total_time DESC
            LIMIT :lim
            """
        ), {'lim': lim}).fetchall()

        out['rows'] = [
            {
                'calls': int(r[0] or 0),
                'total_time_ms': float(r[1] or 0.0),
                'mean_time_ms': float(r[2] or 0.0),
                'rows': int(r[3] or 0),
                'shared_blks_hit': int(r[4] or 0),
                'shared_blks_read': int(r[5] or 0),
                'temp_blks_written': int(r[6] or 0),
                'query': r[7] or '',
            }
            for r in rows
        ]
    except Exception as e:
        out['rows'] = []
        out['message'] = str(e)

    return out


def reset() -> dict:
    """Best-effort reset of pg_stat_statements.

    Requires Postgres + pg_stat_statements extension.
    Caller should enforce admin permissions.
    """

    out = {
        'supported': bool(_is_postgres()),
        'enabled': False,
        'ok': False,
        'message': '',
    }
    if not _is_postgres():
        out['message'] = 'pg_stat_statements ist nur für Postgres verfügbar.'
        return out

    out['enabled'] = bool(_preload_enabled() and _ext_installed())
    if not out['enabled']:
        out['message'] = 'pg_stat_statements ist nicht aktiv (preload/extension).'
        return out

    try:
        db.session.execute(text('SELECT pg_stat_statements_reset()'))
        db.session.commit()
        out['ok'] = True
        out['message'] = 'pg_stat_statements wurde zurückgesetzt.'
        return out
    except Exception as e:
        try:
            db.session.rollback()
        except Exception:
            pass
        out['ok'] = False
        out['message'] = str(e)
        return out

