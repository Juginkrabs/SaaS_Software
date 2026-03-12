"""Optional Stripe billing.

This app works without Stripe.
If STRIPE_SECRET_KEY + price ids are configured, we provide:
- Checkout session creation
- Customer portal session creation
- Webhook to sync plan/plan_active

Env vars:
- STRIPE_SECRET_KEY
- STRIPE_WEBHOOK_SECRET
- STRIPE_PRICE_PRO
- STRIPE_PRICE_PREMIUM
- STRIPE_SUCCESS_URL (optional)
- STRIPE_CANCEL_URL (optional)

We store Stripe IDs on the User model.
"""

from __future__ import annotations

import os
import json
from datetime import datetime


def stripe_enabled() -> bool:
    return bool((os.getenv('STRIPE_SECRET_KEY') or '').strip())


def _stripe():
    import stripe  # type: ignore
    stripe.api_key = (os.getenv('STRIPE_SECRET_KEY') or '').strip()
    return stripe


def _price_map() -> dict:
    """Return price mapping.

    Supports either:
      - STRIPE_PRICE_MAP_JSON='{"pro":{"monthly":"price_...","yearly":"price_..."},"premium":{...}}'
      - Legacy env vars: STRIPE_PRICE_PRO / STRIPE_PRICE_PREMIUM (+ optional *_YEARLY)
    """
    raw = (os.getenv('STRIPE_PRICE_MAP_JSON') or '').strip()
    if raw:
        try:
            m = json.loads(raw)
            if isinstance(m, dict):
                return m
        except Exception:
            pass
    return {
        'pro': {
            'monthly': (os.getenv('STRIPE_PRICE_PRO') or '').strip(),
            'yearly': (os.getenv('STRIPE_PRICE_PRO_YEARLY') or '').strip(),
        },
        'premium': {
            'monthly': (os.getenv('STRIPE_PRICE_PREMIUM') or '').strip(),
            'yearly': (os.getenv('STRIPE_PRICE_PREMIUM_YEARLY') or '').strip(),
        },
    }


def price_id_for_plan(plan: str, cycle: str = 'monthly') -> str:
    plan = (plan or '').lower().strip()
    cycle = (cycle or 'monthly').lower().strip()
    if cycle not in ('monthly', 'yearly'):
        cycle = 'monthly'
    m = _price_map()
    v = ''
    try:
        v = ((m.get(plan) or {}).get(cycle) or '').strip()
    except Exception:
        v = ''
    # Fallback: legacy monthly values
    if not v and cycle != 'monthly':
        try:
            v = ((m.get(plan) or {}).get('monthly') or '').strip()
        except Exception:
            v = ''
    return v


def create_checkout_session(user, plan: str, cycle: str, success_url: str, cancel_url: str) -> str:
    stripe = _stripe()
    price_id = price_id_for_plan(plan, cycle=cycle)
    if not price_id:
        raise RuntimeError('Stripe price id missing for plan')

    # Create / reuse customer
    cust_id = (getattr(user, 'stripe_customer_id', '') or '').strip()
    if not cust_id:
        cust = stripe.Customer.create(email=(user.email or ''), metadata={'user_id': str(user.id)})
        cust_id = cust['id']
        user.stripe_customer_id = cust_id

    sess = stripe.checkout.Session.create(
        mode='subscription',
        customer=cust_id,
        line_items=[{'price': price_id, 'quantity': 1}],
        success_url=success_url,
        cancel_url=cancel_url,
        allow_promotion_codes=True,
        client_reference_id=str(user.id),
        metadata={'user_id': str(user.id), 'plan': plan, 'cycle': (cycle or 'monthly')},
    )
    return sess['url']


def create_portal_session(user, return_url: str) -> str:
    stripe = _stripe()
    cust_id = (getattr(user, 'stripe_customer_id', '') or '').strip()
    if not cust_id:
        raise RuntimeError('no_stripe_customer')
    sess = stripe.billing_portal.Session.create(customer=cust_id, return_url=return_url)
    return sess['url']


def _plan_from_price(price_id: str) -> str:
    if not price_id:
        return 'basic'
    m = _price_map()
    for plan in ('pro', 'premium'):
        try:
            if price_id in (str((m.get(plan) or {}).get('monthly') or ''), str((m.get(plan) or {}).get('yearly') or '')):
                return plan
        except Exception:
            continue
    # Legacy monthly fallbacks
    if price_id == (os.getenv('STRIPE_PRICE_PRO') or '').strip():
        return 'pro'
    if price_id == (os.getenv('STRIPE_PRICE_PREMIUM') or '').strip():
        return 'premium'
    return 'basic'


def handle_webhook(raw: bytes, sig: str, db, User):
    """Handle Stripe webhook.

    Returns (ok:bool, message:str)
    """
    stripe = _stripe()
    secret = (os.getenv('STRIPE_WEBHOOK_SECRET') or '').strip()
    if not secret:
        return False, 'stripe_webhook_secret_missing'

    try:
        event = stripe.Webhook.construct_event(raw, sig, secret)
    except Exception as e:
        return False, f'webhook_invalid: {e}'

    et = (event.get('type') or '')
    obj = (event.get('data') or {}).get('object') or {}

    # We sync on subscription lifecycle events
    if et in ('checkout.session.completed',):
        # session contains subscription + customer
        user_id = None
        try:
            user_id = int((obj.get('metadata') or {}).get('user_id') or 0)
        except Exception:
            user_id = 0
        if not user_id:
            try:
                user_id = int(obj.get('client_reference_id') or 0)
            except Exception:
                user_id = 0
        if not user_id:
            return True, 'no_user_id'
        u = User.query.filter_by(id=user_id).first()
        if not u:
            return True, 'user_missing'
        try:
            u.stripe_customer_id = (obj.get('customer') or '')
            u.stripe_subscription_id = (obj.get('subscription') or '')
            u.plan_active = True
            plan = (obj.get('metadata') or {}).get('plan') or ''
            if plan in ('pro','premium'):
                u.plan = plan
            db.session.commit()
        except Exception:
            db.session.rollback()
        return True, 'session_completed'

    if et in ('customer.subscription.updated','customer.subscription.created','customer.subscription.deleted'):
        # subscription object
        cust = (obj.get('customer') or '')
        sub_id = (obj.get('id') or '')
        status = (obj.get('status') or '')
        items = ((obj.get('items') or {}).get('data') or [])
        price_id = ''
        try:
            price_id = (items[0].get('price') or {}).get('id') or ''
        except Exception:
            price_id = ''

        u = None
        if cust:
            u = User.query.filter_by(stripe_customer_id=cust).first()
        if not u and sub_id:
            u = User.query.filter_by(stripe_subscription_id=sub_id).first()
        if not u:
            return True, 'user_missing'

        try:
            u.stripe_customer_id = cust or (u.stripe_customer_id or '')
            u.stripe_subscription_id = sub_id or (u.stripe_subscription_id or '')
            u.stripe_price_id = price_id
            # active statuses: trialing, active, past_due (optional) – we keep active for past_due too
            active = status in ('trialing','active','past_due','unpaid')
            u.plan_active = bool(active)
            u.plan = _plan_from_price(price_id) if active else 'basic'

            # period end
            try:
                pe = obj.get('current_period_end')
                if pe:
                    u.stripe_current_period_end = datetime.utcfromtimestamp(int(pe))
            except Exception:
                pass

            db.session.commit()
        except Exception:
            db.session.rollback()

        return True, 'subscription_synced'

    return True, 'ignored'
