from rest_framework import serializers

from billing.models import CreditTransaction, PricingPlan, Subscription, SubscriptionPlan


class CheckoutRequestSerializer(serializers.Serializer):
    plan = serializers.ChoiceField(choices=[SubscriptionPlan.PRO, SubscriptionPlan.AGENCY])


class SubscriptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Subscription
        fields = ("id", "plan", "status", "current_period_end", "created_at", "updated_at")
        read_only_fields = fields


class CreditTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = CreditTransaction
        fields = ("id", "delta", "balance_after", "reason", "reference_id", "metadata", "created_at")
        read_only_fields = fields


class AdminCreditGrantSerializer(serializers.Serializer):
    amount = serializers.IntegerField(min_value=1, max_value=10000)
    reason = serializers.CharField(max_length=120, required=False, default="Admin grant")


class PricingPlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = PricingPlan
        fields = (
            "id",
            "name",
            "slug",
            "price_display",
            "monthly_price_usd",
            "billing_period",
            "description",
            "features",
            "cta_label",
            "cta_href",
            "credits_included",
            "stripe_price_id",
            "is_popular",
            "is_active",
            "display_order",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")
