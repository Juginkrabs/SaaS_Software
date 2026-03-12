"""Runtime safety helpers for Phase 1 hardening."""
from __future__ import annotations

import os
from typing import Mapping

TRUTHY = {"1", "true", "yes", "on"}
FALSEY = {"0", "false", "no", "off"}
PROD_NAMES = {"prod", "production", "live"}
NONPROD_NAMES = {"dev", "development", "local", "test", "testing", "ci"}

def env_truthy(value: object, default: bool = False) -> bool:
    if value is None:
        return bool(default)
    txt = str(value).strip().lower()
    if not txt:
        return bool(default)
    if txt in TRUTHY:
        return True
    if txt in FALSEY:
        return False
    return bool(default)

def normalized_app_env(env: Mapping[str, str] | None = None) -> str:
    env = env or os.environ
    raw = (
        env.get("APP_ENV")
        or env.get("ENVIRONMENT")
        or env.get("FLASK_ENV")
        or env.get("PYTHON_ENV")
        or ""
    )
    txt = str(raw).strip().lower()
    if txt in PROD_NAMES:
        return "production"
    if txt in NONPROD_NAMES:
        return "development"
    return txt or "development"

def is_production_env(env: Mapping[str, str] | None = None) -> bool:
    env = env or os.environ
    if env_truthy(env.get("FORCE_PRODUCTION_MODE"), default=False):
        return True
    return normalized_app_env(env) == "production"

def normalized_database_url(database_url: str | None) -> str:
    value = (database_url or "").strip()
    if value.startswith("postgres://"):
        return "postgresql://" + value[len("postgres://"):]
    return value

def should_auto_bootstrap_schema(database_url: str | None, env: Mapping[str, str] | None = None) -> bool:
    env = env or os.environ
    explicit = env.get("AUTO_BOOTSTRAP_SCHEMA")
    if explicit is not None and str(explicit).strip() != "":
        return env_truthy(explicit, default=False)

    db_url = normalized_database_url(database_url)
    if not db_url or db_url.startswith("sqlite:///"):
        return True

    return not is_production_env(env)

def allow_billing_dev_fallback(env: Mapping[str, str] | None = None) -> bool:
    env = env or os.environ
    explicit = env.get("ALLOW_DEV_BILLING_FALLBACK")
    if explicit is not None and str(explicit).strip() != "":
        return env_truthy(explicit, default=False)
    return not is_production_env(env)
