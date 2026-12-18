from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from accounts.permissions import IsAdminRole, IsMFAAdmin, IsVerifiedActiveUser
from billing.models import CreditReason, CreditTransaction, PricingPlan, Subscription
from billing.serializers import (
    AdminCreditGrantSerializer,
    CheckoutRequestSerializer,
    CreditTransactionSerializer,
    PricingPlanSerializer,
    SubscriptionSerializer,
)
from billing.services import adjust_credits, create_checkout_session, process_stripe_webhook
from core.security.audit import record_audit_event

DEFAULT_PRICING_PLANS = (
    {
        "name": "Free",
        "slug": "free",
        "price_display": "$0",
        "monthly_price_usd": "0.00",
        "billing_period": "month",
        "description": "Start auditing and testing core SEO workflows.",
        "features": ["Basic SEO tools", "Limited credits", "Community support"],
        "cta_label": "Get Started",
        "cta_href": "/contact",
        "credits_included": 5,
        "is_popular": False,
        "is_active": True,
        "display_order": 1,
    },
    {
        "name": "Pro",
        "slug": "pro",
        "price_display": "$29",
        "monthly_price_usd": "29.00",
        "billing_period": "month",
        "description": "Full autonomous SEO pipeline with priority support.",
        "features": ["Advanced SEO features", "Unlimited credits", "Priority support"],
        "cta_label": "Start Free Trial",
        "cta_href": "/contact",
        "credits_included": 50,
        "is_popular": True,
        "is_active": True,
        "display_order": 2,
    },
    {
        "name": "Enterprise",
        "slug": "enterprise",
        "price_display": "Let's Talk",
        "monthly_price_usd": None,
        "billing_period": "custom",
        "description": "Custom multi-site agency deployments and dedicated SLA.",
        "features": ["Custom solutions", "Dedicated support", "SLA & more"],
        "cta_label": "Contact Us",
        "cta_href": "/contact",
        "credits_included": 200,
        "is_popular": False,
        "is_active": True,
        "display_order": 3,
    },
)


def _ensure_default_plans_seeded() -> None:
    if not PricingPlan.objects.exists():
        for item in DEFAULT_PRICING_PLANS:
            PricingPlan.objects.get_or_create(slug=item["slug"], defaults=item)


class BillingCheckoutView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=CheckoutRequestSerializer, responses={200: dict})
    def post(self, request):
        serializer = CheckoutRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session = create_checkout_session(
            user=request.user,
            plan=serializer.validated_data["plan"],
            request=request,
        )
        return Response(session)


class SubscriptionDetailView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: SubscriptionSerializer})
    def get(self, request):
        sub, _ = Subscription.objects.get_or_create(user=request.user)
        return Response(
            {
                "credits": request.user.credits,
                "subscription": SubscriptionSerializer(sub).data,
            }
        )


class CreditTransactionListView(generics.ListAPIView):
    permission_classes = [IsVerifiedActiveUser]
    serializer_class = CreditTransactionSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return CreditTransaction.objects.none()
        return CreditTransaction.objects.filter(user=self.request.user)


class StripeWebhookView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = []

    def get_authenticate_header(self, request):
        return "Stripe-Signature"

    @extend_schema(auth=[], request=None, responses={200: dict})
    def post(self, request):
        signature = request.META.get("HTTP_STRIPE_SIGNATURE", "")
        result = process_stripe_webhook(raw_body=request.body, signature=signature, request=request)
        return Response(result, status=status.HTTP_200_OK)


class AdminGrantCreditsView(APIView):
    permission_classes = [IsMFAAdmin]

    @extend_schema(request=AdminCreditGrantSerializer, responses={200: CreditTransactionSerializer})
    def post(self, request, user_id):
        target_user = get_object_or_404(User, id=user_id)
        serializer = AdminCreditGrantSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tx = adjust_credits(
            user=target_user,
            delta=serializer.validated_data["amount"],
            reason=CreditReason.ADMIN_GRANT,
            reference_id=f"admin:{request.user.id}",
            actor=request.user,
            metadata={"note": serializer.validated_data["reason"]},
            request=request,
        )
        return Response(CreditTransactionSerializer(tx).data)


class PublicPricingPlanListView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    pagination_class = None
    serializer_class = PricingPlanSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return PricingPlan.objects.none()
        _ensure_default_plans_seeded()
        return PricingPlan.objects.filter(is_active=True)


class AdminPricingPlanListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAdminRole]
    pagination_class = None
    serializer_class = PricingPlanSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return PricingPlan.objects.none()
        _ensure_default_plans_seeded()
        return PricingPlan.objects.all()

    def perform_create(self, serializer):
        plan = serializer.save()
        record_audit_event(
            event_type="admin.pricing_plan_created",
            actor=self.request.user,
            resource_type="pricing_plan",
            resource_id=plan.id,
            request=self.request,
            metadata={"name": plan.name, "price_display": plan.price_display},
        )


class AdminPricingPlanDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAdminRole]
    serializer_class = PricingPlanSerializer
    queryset = PricingPlan.objects.all()
    lookup_url_kwarg = "plan_id"
