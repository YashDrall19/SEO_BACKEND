from django.urls import path

from billing.views import (
    AdminGrantCreditsView,
    AdminPricingPlanDetailView,
    AdminPricingPlanListCreateView,
    BillingCheckoutView,
    CreditTransactionListView,
    PublicPricingPlanListView,
    StripeWebhookView,
    SubscriptionDetailView,
)

app_name = "billing"

urlpatterns = [
    path("plans/", PublicPricingPlanListView.as_view(), name="public-pricing-plans"),
    path("admin/plans/", AdminPricingPlanListCreateView.as_view(), name="admin-pricing-plans"),
    path("admin/plans/<uuid:plan_id>/", AdminPricingPlanDetailView.as_view(), name="admin-pricing-plan-detail"),
    path("checkout/", BillingCheckoutView.as_view(), name="billing-checkout"),
    path("subscription/", SubscriptionDetailView.as_view(), name="billing-subscription"),
    path("transactions/", CreditTransactionListView.as_view(), name="billing-transactions"),
    path("webhooks/stripe/", StripeWebhookView.as_view(), name="stripe-webhook"),
    path("admin/users/<uuid:user_id>/credits/", AdminGrantCreditsView.as_view(), name="admin-grant-credits"),
]
