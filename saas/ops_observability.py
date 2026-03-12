"""Enterprise+++: tenant-scoped observability presets.

We keep observability knobs tenant-scoped (per company) while remaining
100% backward compatible with env-based defaults.

Storage:
  CompanyModuleConfig.config_json['ops_observability']

Why CompanyModuleConfig?
- already exists and is JSON-based (no schema churn)
- survives across devices and works with multi-tenant

Settings currently supported:
- slow_query_threshold_ms (int)
- slow_query_sample_rate (float 0..1)

These settings are primarily used by db_observability slow query capture and
by Ops Center UI.
"""

from __future__ import annotations

import os
import json
import time
from dataclasses import dataclass

from sqlalchemy import text

from .extensions import db


PRESETS = {
    # conservative: record fewer events
    'relaxed': {
        'label': 'Relaxed (low noise)',
        'slow_query_threshold_ms': 1500,
        'slow_query_sample_rate': 1.0,
    },
    # recommended default
    'balanced': {
        'label': 'Balanced (recommended)',
        'slow_query_threshold_ms': 800,
        'slow_query_sample_rate': 1.0,
    },
    # aggressive: catch more regressions
    'strict': {
        'label': 'Strict (debug)',
        'slow_query_threshold_ms': 300,
        'slow_query_sample_rate': 1.0,
    },
}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)) or str(default))
    except Exception:
        return int(default)


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)) or str(default))
    except Exception:
        return float(default)


def _read_company_module_config(company_id: int) -> dict:
    """Fetch CompanyModuleConfig.config_json (raw SQL, best-effort)."""
    try:
        r = db.session.execute(
            text('SELECT config_json FROM company_module_config WHERE company_id=:cid LIMIT 1'),
            {'cid': int(company_id)},
        ).fetchone()
        if not r:
            return {}
        cfg = r[0]
        if isinstance(cfg, dict):
            return cfg
        if isinstance(cfg, str) and cfg:
            try:
                obj = json.loads(cfg)
                return obj if isinstance(obj, dict) else {}
            except Exception:
                return {}
        return {}
    except Exception:
        return {}


def _write_company_module_config(company_id: int, config_json: dict) -> bool:
    """Upsert CompanyModuleConfig.config_json (raw SQL, best-effort)."""
    try:
        # Postgres supports jsonb; SQLite stores JSON as TEXT.
        # SQLAlchemy will adapt dict for most backends; raw SQL expects JSON string.
        payload = json.dumps(config_json or {}, ensure_ascii=False)
        # Update if exists
        r = db.session.execute(
            text('UPDATE company_module_config SET config_json=:cfg, updated_at=NOW() WHERE company_id=:cid'),
            {'cid': int(company_id), 'cfg': payload},
        )
        if getattr(r, 'rowcount', 0) and int(r.rowcount or 0) > 0:
            db.session.commit()
            return True
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass

    # Fallback: try ORM upsert (works for SQLite and Postgres)
    try:
        from .models import CompanyModuleConfig
        row = CompanyModuleConfig.query.filter_by(company_id=int(company_id)).first()
        if not row:
            row = CompanyModuleConfig(company_id=int(company_id), enabled_json=[], config_json={})
            db.session.add(row)
        row.config_json = config_json or {}
        db.session.commit()
        return True
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass
        return False


def get_settings(company_id: int) -> dict:
    """Return effective observability settings for a company."""
    # Defaults from env for full backwards compatibility
    eff = {
        'preset': None,
        'slow_query_threshold_ms': _env_int('SLOW_QUERY_THRESHOLD_MS', 800),
        'slow_query_sample_rate': max(0.0, min(1.0, _env_float('SLOW_QUERY_SAMPLE_RATE', 1.0))),
    }
    cfg = _read_company_module_config(int(company_id))
    ops = cfg.get('ops_observability') if isinstance(cfg.get('ops_observability'), dict) else {}
    if isinstance(ops, dict):
        try:
            if ops.get('preset'):
                eff['preset'] = str(ops.get('preset'))[:30]
            if ops.get('slow_query_threshold_ms') is not None:
                eff['slow_query_threshold_ms'] = int(ops.get('slow_query_threshold_ms'))
            if ops.get('slow_query_sample_rate') is not None:
                eff['slow_query_sample_rate'] = max(0.0, min(1.0, float(ops.get('slow_query_sample_rate'))))
        except Exception:
            pass
    return eff


def apply_preset(company_id: int, preset_code: str) -> dict:
    """Apply a named preset for a company and persist it."""
    code = (preset_code or '').strip().lower()
    p = PRESETS.get(code)
    if not p:
        return {'ok': False, 'error': 'unknown_preset'}

    cfg = _read_company_module_config(int(company_id))
    cfg = dict(cfg or {})
    ops = cfg.get('ops_observability') if isinstance(cfg.get('ops_observability'), dict) else {}
    ops = dict(ops or {})
    ops.update({
        'preset': code,
        'slow_query_threshold_ms': int(p.get('slow_query_threshold_ms') or 800),
        'slow_query_sample_rate': float(p.get('slow_query_sample_rate') or 1.0),
        'applied_at': int(time.time()),
    })
    cfg['ops_observability'] = ops
    ok = _write_company_module_config(int(company_id), cfg)
    if ok:
        invalidate_cache(int(company_id))
        return {'ok': True, 'settings': get_settings(int(company_id))}
    return {'ok': False, 'error': 'persist_failed'}


# ===== runtime cache for threshold lookup (used by db_observability) =====


@dataclass
class _CacheEntry:
    value: int
    ts: float


_THR_CACHE: dict[int, _CacheEntry] = {}
_CACHE_TTL_S = 300.0


def invalidate_cache(company_id: int) -> None:
    try:
        _THR_CACHE.pop(int(company_id), None)
    except Exception:
        pass


def get_threshold_ms(company_id: int, default: int) -> int:
    """Return threshold for company (cached)."""
    cid = int(company_id or 0)
    if cid <= 0:
        return int(default)
    now = time.time()
    ce = _THR_CACHE.get(cid)
    if ce and (now - float(ce.ts or 0.0)) < _CACHE_TTL_S:
        return int(ce.value)

    try:
        s = get_settings(cid)
        thr = int(s.get('slow_query_threshold_ms') or default)
        _THR_CACHE[cid] = _CacheEntry(value=int(thr), ts=now)
        return int(thr)
    except Exception:
        return int(default)
