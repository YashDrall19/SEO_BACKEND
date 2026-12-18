"""Stripe SDK adapter."""

from __future__ import annotations

from typing import Any

import stripe
from django.conf import settings
from rest_framework import exceptions

from core.exceptions import ProviderUnavailableError


class StripeClient:
    def __init__(self) -> None:
        self.api_key = getattr(settings, "STRIPE_SECRET_KEY", "")
        self.webhook_secret = getattr(settings, "STRIPE_WEBHOOK_SECRET", "")

    def create_checkout_session(
        self,
        *,
        user_id: str,
        user_email: str,
        plan: str,
        price_id: str,
        success_url: str,
        cancel_url: str,
    ) -> dict[str, str]:
        if not self.api_key or not price_id:
            raise ProviderUnavailableError("Stripe billing is not configured.")
        stripe.api_key = self.api_key
        session = stripe.checkout.Session.create(
            mode="subscription",
            customer_email=user_email,
            line_items=[{"price": price_id, "quantity": 1}],
            success_url=success_url,
            cancel_url=cancel_url,
            metadata={"user_id": user_id, "plan": plan},
        )
        return {"session_id": session.id, "checkout_url": session.url}

    def verify_and_parse_webhook(self, *, raw_body: bytes, signature: str) -> dict[str, Any]:
        if not self.webhook_secret:
            raise ProviderUnavailableError("Stripe webhook secret is not configured.")
        if not signature:
            raise exceptions.AuthenticationFailed("Missing Stripe-Signature header.")
        try:
            event = stripe.Webhook.construct_event(
                payload=raw_body,
                sig_header=signature,
                secret=self.webhook_secret,
            )
            return dict(event)
        except stripe.error.SignatureVerificationError as exc:
            raise exceptions.AuthenticationFailed("Invalid Stripe webhook signature.") from exc
        except ValueError as exc:
            raise exceptions.ValidationError("Malformed Stripe webhook payload.") from exc
