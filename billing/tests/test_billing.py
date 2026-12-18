import json
import pytest

from billing.models import CreditReason, StripeEvent
from billing.services import adjust_credits
from core.exceptions import InsufficientCreditsError


@pytest.mark.django_db
def test_stripe_webhook_signature_and_deduplication(api_client, user_factory, monkeypatch):
    user = user_factory(email="payer@example.com", credits=2)

    fake_event = {
        "id": "evt_test_12345",
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "id": "cs_test_1",
                "customer": "cus_123",
                "subscription": "sub_123",
                "metadata": {"user_id": str(user.id), "plan": "pro"},
            }
        },
    }

    def fake_verify(self, *, raw_body, signature):
        if signature != "valid_sig":
            from rest_framework.exceptions import AuthenticationFailed

            raise AuthenticationFailed("Invalid signature")
        return fake_event

    monkeypatch.setattr(
        "integrations.providers.stripe_client.StripeClient.verify_and_parse_webhook",
        fake_verify,
    )

    body = json.dumps(fake_event).encode("utf-8")

    # Invalid signature rejected
    bad = api_client.post(
        "/api/v1/billing/webhooks/stripe/",
        data=body,
        content_type="application/json",
        HTTP_STRIPE_SIGNATURE="bad_sig",
    )
    assert bad.status_code == 401

    # Valid signature processed once
    ok = api_client.post(
        "/api/v1/billing/webhooks/stripe/",
        data=body,
        content_type="application/json",
        HTTP_STRIPE_SIGNATURE="valid_sig",
    )
    assert ok.status_code == 200
    assert ok.data["status"] == "processed"
    user.refresh_from_db()
    assert user.credits == 52  # 2 + 50 pro credits

    # Replay of same event id must be deduplicated without granting credits again
    replay = api_client.post(
        "/api/v1/billing/webhooks/stripe/",
        data=body,
        content_type="application/json",
        HTTP_STRIPE_SIGNATURE="valid_sig",
    )
    assert replay.status_code == 200
    assert replay.data["status"] == "duplicate_ignored"
    user.refresh_from_db()
    assert user.credits == 52
    assert StripeEvent.objects.filter(stripe_event_id="evt_test_12345").count() == 1


@pytest.mark.django_db
def test_atomic_credit_deduction_prevents_negative_balance(user_factory):
    user = user_factory(email="lowcredits@example.com", credits=1)
    adjust_credits(user=user, delta=-1, reason=CreditReason.ARTICLE_DRAFT)
    with pytest.raises(InsufficientCreditsError):
        adjust_credits(user=user, delta=-1, reason=CreditReason.ARTICLE_DRAFT)
