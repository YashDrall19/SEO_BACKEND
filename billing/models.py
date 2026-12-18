from django.conf import settings
from django.db import models

from core.models import TimeStampedUUIDModel


class SubscriptionPlan(models.TextChoices):
    FREE = "free", "Free"
    PRO = "pro", "Pro"
    AGENCY = "agency", "Agency"


class SubscriptionStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    TRIALING = "trialing", "Trialing"
    PAST_DUE = "past_due", "Past Due"
    CANCELLED = "cancelled", "Cancelled"


class Subscription(TimeStampedUUIDModel):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="subscription",
    )
    plan = models.CharField(
        max_length=24,
        choices=SubscriptionPlan.choices,
        default=SubscriptionPlan.FREE,
    )
    status = models.CharField(
        max_length=24,
        choices=SubscriptionStatus.choices,
        default=SubscriptionStatus.ACTIVE,
    )
    stripe_customer_id = models.CharField(max_length=128, blank=True, default="", db_index=True)
    stripe_subscription_id = models.CharField(max_length=128, blank=True, default="", db_index=True)
    current_period_end = models.DateTimeField(null=True, blank=True)


class CreditReason(models.TextChoices):
    TRIAL_GRANT = "trial_grant", "Trial Grant"
    STRIPE_TOPUP = "stripe_topup", "Stripe Top-up"
    SUBSCRIPTION_GRANT = "subscription_grant", "Subscription Grant"
    ARTICLE_DRAFT = "article_draft", "Article Draft"
    IMAGE_GENERATION = "image_generation", "Image Generation"
    ADMIN_GRANT = "admin_grant", "Admin Grant"
    REFUND = "refund", "Refund"


class CreditTransaction(TimeStampedUUIDModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="credit_transactions",
    )
    delta = models.IntegerField()
    balance_after = models.PositiveIntegerField()
    reason = models.CharField(max_length=40, choices=CreditReason.choices)
    reference_id = models.CharField(max_length=128, blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "created_at"]),
        ]


class StripeEvent(TimeStampedUUIDModel):
    """Deduplication table guaranteeing idempotent Stripe webhook processing."""

    stripe_event_id = models.CharField(max_length=128, unique=True)
    event_type = models.CharField(max_length=100)
    payload_hash = models.CharField(max_length=64)
    processed_at = models.DateTimeField(auto_now_add=True)


class PricingPlan(TimeStampedUUIDModel):
    """Publicly displayed & admin-managed SaaS pricing plans."""

    name = models.CharField(max_length=80)
    slug = models.SlugField(max_length=80, unique=True)
    price_display = models.CharField(max_length=40)
    monthly_price_usd = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    billing_period = models.CharField(max_length=32, default="month")
    description = models.TextField(blank=True, default="")
    features = models.JSONField(default=list, blank=True)
    cta_label = models.CharField(max_length=60, default="Get Started")
    cta_href = models.CharField(max_length=200, default="/contact")
    credits_included = models.PositiveIntegerField(default=0)
    stripe_price_id = models.CharField(max_length=128, blank=True, default="")
    is_popular = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    display_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["display_order", "created_at"]

    def __str__(self) -> str:
        return f"{self.name} ({self.price_display})"
