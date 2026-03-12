"""Pure billing guard helpers used by routes and tests."""
from __future__ import annotations

from typing import Mapping

from .runtime_flags import allow_billing_dev_fallback

PAID_PLANS = {"pro", "premium"}

def normalized_plan(plan: str | None) -> str:
    return (plan or "").strip().lower()

def plan_requires_provider(plan: str | None) -> bool:
    return normalized_plan(plan) in PAID_PLANS

def can_activate_without_provider(plan: str | None, env: Mapping[str, str] | None = None) -> bool:
    plan = normalized_plan(plan)
    if plan in ("", "basic"):
        return True
    return (not plan_requires_provider(plan)) or allow_billing_dev_fallback(env)
