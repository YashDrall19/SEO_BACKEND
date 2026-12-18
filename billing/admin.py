from django.contrib import admin
from billing.models import CreditTransaction, StripeEvent, Subscription


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("user", "plan", "status", "current_period_end")
    list_filter = ("plan", "status")


@admin.register(CreditTransaction)
class CreditTransactionAdmin(admin.ModelAdmin):
    list_display = ("user", "delta", "balance_after", "reason", "created_at")
    list_filter = ("reason",)


@admin.register(StripeEvent)
class StripeEventAdmin(admin.ModelAdmin):
    list_display = ("stripe_event_id", "event_type", "processed_at")
    readonly_fields = ("stripe_event_id", "event_type", "payload_hash", "processed_at")
