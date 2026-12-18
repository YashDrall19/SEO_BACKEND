"""Billing, credit ledger, and idempotent Stripe webhook services."""

from __future__ import annotations

import hashlib
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from rest_framework import exceptions

from accounts.models import User
from billing.models import (
    CreditReason,
    CreditTransaction,
    StripeEvent,
    Subscription,
    SubscriptionPlan,
    SubscriptionStatus,
)
from core.exceptions import InsufficientCreditsError
from core.security.audit import record_audit_event

PLAN_CATALOG = {
    SubscriptionPlan.PRO: {"credits": 50, "price_id_setting": "STRIPE_PRICE_ID_PRO"},
    SubscriptionPlan.AGENCY: {"credits": 200, "price_id_setting": "STRIPE_PRICE_ID_AGENCY"},
}


@transaction.atomic
def adjust_credits(
    *,
    user: User,
    delta: int,
    reason: str,
    reference_id: str = "",
    actor: User | None = None,
    metadata: dict[str, Any] | None = None,
    request: Any = None,
) -> CreditTransaction:
    """Atomically modify a user's credit balance using row-level locking."""
    locked_user = User.objects.select_for_update().get(id=user.id)
    new_balance = locked_user.credits + delta
    if new_balance < 0:
        raise InsufficientCreditsError(
            f"Insufficient credits (available: {locked_user.credits}, required: {abs(delta)})."
        )

    locked_user.credits = new_balance
    locked_user.save(update_fields=["credits", "updated_at"])

    tx = CreditTransaction.objects.create(
        user=locked_user,
        delta=delta,
        balance_after=new_balance,
        reason=reason,
        reference_id=reference_id,
        metadata=metadata or {},
    )
    record_audit_event(
        event_type="billing.credits_adjusted",
        actor=actor or locked_user,
        resource_type="credit_transaction",
        resource_id=tx.id,
        request=request,
        metadata={"delta": delta, "balance_after": new_balance, "reason": reason},
    )
    return tx


def grant_initial_trial_credits(*, user: User, amount: int = 5) -> CreditTransaction:
    Subscription.objects.get_or_create(
        user=user,
        defaults={"plan": SubscriptionPlan.FREE, "status": SubscriptionStatus.TRIALING},
    )
    return adjust_credits(
        user=user,
        delta=amount,
        reason=CreditReason.TRIAL_GRANT,
        reference_id="initial_verification",
    )


def create_checkout_session(*, user: User, plan: str, request: Any = None) -> dict[str, str]:
    if plan not in PLAN_CATALOG:
        raise exceptions.ValidationError({"plan": "Unsupported subscription plan."})

    price_id = getattr(settings, PLAN_CATALOG[plan]["price_id_setting"], "")
    from integrations.providers.stripe_client import StripeClient

    session_data = StripeClient().create_checkout_session(
        user_id=str(user.id),
        user_email=user.email,
        plan=plan,
        price_id=price_id,
        success_url=f"{settings.APP_URL}/billing/success?session_id={{CHECKOUT_SESSION_ID}}",
        cancel_url=f"{settings.APP_URL}/billing/cancel",
    )
    record_audit_event(
        event_type="billing.checkout_initiated",
        actor=user,
        resource_type="user",
        resource_id=user.id,
        request=request,
        metadata={"plan": plan},
    )
    return session_data


@transaction.atomic
def process_stripe_webhook(*, raw_body: bytes, signature: str, request: Any = None) -> dict[str, Any]:
    """
    Verify Stripe webhook signature, enforce strict event deduplication,
    and apply server-verified subscription/credit updates.
    """
    from integrations.providers.stripe_client import StripeClient

    event = StripeClient().verify_and_parse_webhook(raw_body=raw_body, signature=signature)
    event_id = event["id"]
    event_type = event["type"]
    payload_hash = hashlib.sha256(raw_body).hexdigest()

    try:
        StripeEvent.objects.create(
            stripe_event_id=event_id,
            event_type=event_type,
            payload_hash=payload_hash,
        )
    except IntegrityError:
        return {"status": "duplicate_ignored", "event_id": event_id}

    data_obj = event.get("data", {}).get("object", {})
    metadata = data_obj.get("metadata") or {}
    user_id = metadata.get("user_id")
    plan = metadata.get("plan")

    if event_type == "checkout.session.completed" and user_id and plan in PLAN_CATALOG:
        user = User.objects.filter(id=user_id).first()
        if user:
            sub, _ = Subscription.objects.get_or_create(user=user)
            sub.plan = plan
            sub.status = SubscriptionStatus.ACTIVE
            sub.stripe_customer_id = data_obj.get("customer", "") or sub.stripe_customer_id
            sub.stripe_subscription_id = data_obj.get("subscription", "") or sub.stripe_subscription_id
            sub.save()

            credits_to_grant = PLAN_CATALOG[plan]["credits"]
            adjust_credits(
                user=user,
                delta=credits_to_grant,
                reason=CreditReason.SUBSCRIPTION_GRANT,
                reference_id=event_id,
                actor=user,
                metadata={"plan": plan, "stripe_event_id": event_id},
                request=request,
            )

    elif event_type == "customer.subscription.deleted":
        stripe_sub_id = data_obj.get("id", "")
        if stripe_sub_id:
            Subscription.objects.filter(stripe_subscription_id=stripe_sub_id).update(
                status=SubscriptionStatus.CANCELLED,
                plan=SubscriptionPlan.FREE,
            )

    record_audit_event(
        event_type=f"billing.webhook.{event_type}",
        resource_type="stripe_event",
        resource_id=event_id,
        request=request,
    )
    return {"status": "processed", "event_id": event_id, "event_type": event_type}
