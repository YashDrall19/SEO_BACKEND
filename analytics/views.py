from django.db.models import Prefetch
from drf_spectacular.utils import extend_schema
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.permissions import IsAdminRole, IsVerifiedActiveUser
from analytics.models import Enquiry, Testimonial
from analytics.serializers import (
    AdminEnquirySerializer,
    PublicEnquiryCreateSerializer,
    TelemetryHeartbeatSerializer,
    TelemetryVisitSerializer,
    TestimonialSerializer,
)
from analytics.services import (
    ensure_default_testimonials_seeded,
    extract_client_ip,
    get_admin_dashboard_insights,
    get_admin_platform_stats,
    get_project_analytics,
    get_user_analytics,
    record_visitor_heartbeat,
    record_visitor_visit,
    resolve_ip_location,
)
from core.security.audit import record_audit_event
from projects.selectors import get_project_for_user
from seo_audit.models import EnquiryAuditReport


class ProjectAnalyticsView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: dict})
    def get(self, request, project_id):
        project = get_project_for_user(request.user, project_id)
        return Response(get_project_analytics(project=project))


class UserAnalyticsView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: dict})
    def get(self, request):
        return Response(get_user_analytics(user=request.user))


class AdminAnalyticsView(APIView):
    permission_classes = [IsAdminRole]

    @extend_schema(responses={200: dict})
    def get(self, request):
        return Response(get_admin_platform_stats())


class AdminDashboardInsightsView(APIView):
    permission_classes = [IsAdminRole]

    @extend_schema(responses={200: dict})
    def get(self, request):
        days_raw = request.query_params.get("days", "14")
        try:
            days = max(1, min(90, int(days_raw)))
        except ValueError:
            days = 14
        return Response(get_admin_dashboard_insights(days=days))


class PublicTestimonialListView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    pagination_class = None
    serializer_class = TestimonialSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Testimonial.objects.none()
        ensure_default_testimonials_seeded()
        return Testimonial.objects.filter(is_active=True)


class AdminTestimonialListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAdminRole]
    pagination_class = None
    serializer_class = TestimonialSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Testimonial.objects.none()
        ensure_default_testimonials_seeded()
        return Testimonial.objects.all()

    def perform_create(self, serializer):
        obj = serializer.save()
        record_audit_event(
            event_type="admin.testimonial_created",
            actor=self.request.user,
            resource_type="testimonial",
            resource_id=obj.id,
            request=self.request,
        )


class AdminTestimonialDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAdminRole]
    serializer_class = TestimonialSerializer
    queryset = Testimonial.objects.all()
    lookup_url_kwarg = "testimonial_id"


class PublicEnquiryCreateView(APIView):
    permission_classes = (permissions.AllowAny,)
    authentication_classes = ()

    throttle_scope = "audit_enquiry"

    @extend_schema(auth=[], request=PublicEnquiryCreateSerializer, responses={201: dict})
    def post(self, request):
        serializer = PublicEnquiryCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ip = extract_client_ip(request)
        geo = resolve_ip_location(request, ip)
        location_str = serializer.validated_data.get("location") or ", ".join(
            p for p in (geo.get("city"), geo.get("country")) if p
        )
        enquiry = Enquiry.objects.create(
            **{k: v for k, v in serializer.validated_data.items() if k != "location"},
            ip_address=ip,
            location=location_str[:180],
        )
        return Response({"ok": True, "id": str(enquiry.id)}, status=status.HTTP_201_CREATED)


class AdminEnquiryCountView(APIView):
    permission_classes = [IsAdminRole]

    @extend_schema(responses={200: dict})
    def get(self, request):
        return Response({"count": Enquiry.objects.filter(status="new").count()})


class AdminEnquiryListView(generics.ListAPIView):
    permission_classes = [IsAdminRole]
    serializer_class = AdminEnquirySerializer
    filterset_fields = ["status", "industry"]
    search_fields = ["name", "email", "website", "industry"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Enquiry.objects.none()
        latest = (
            EnquiryAuditReport.objects.select_related("crawl")
            .defer("report_json", "report_html", "error_details", "error_message", "email_error")
            .order_by("-created_at", "-id")[:1]
        )
        return Enquiry.objects.order_by("-created_at", "-id").prefetch_related(
            Prefetch("audit_reports", queryset=latest, to_attr="latest_audits")
        )


class AdminEnquiryDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAdminRole]
    serializer_class = AdminEnquirySerializer
    queryset = Enquiry.objects.all()
    lookup_url_kwarg = "enquiry_id"


class PublicTelemetryVisitView(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "telemetry"

    @extend_schema(auth=[], request=TelemetryVisitSerializer, responses={201: dict})
    def post(self, request):
        serializer = TelemetryVisitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session = record_visitor_visit(request=request, data=serializer.validated_data)
        return Response(
            {"ok": True, "session_id": str(session.id), "country": session.country},
            status=status.HTTP_201_CREATED,
        )


class PublicTelemetryHeartbeatView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "telemetry"

    @extend_schema(auth=[], request=TelemetryHeartbeatSerializer, responses={200: dict})
    def post(self, request):
        serializer = TelemetryHeartbeatSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session = record_visitor_heartbeat(**serializer.validated_data)
        return Response(
            {"ok": bool(session), "total_time_spent_seconds": session.total_time_spent_seconds if session else 0}
        )
