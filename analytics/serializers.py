from urllib.parse import urlsplit

from rest_framework import serializers

from analytics.models import Enquiry, Testimonial, VisitorSession
from seo_audit.scope import REPORT_VERSION, page_exclusion


class TestimonialSerializer(serializers.ModelSerializer):
    class Meta:
        model = Testimonial
        fields = (
            "id",
            "name",
            "role",
            "industry",
            "quote",
            "rating",
            "is_active",
            "display_order",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")


class PublicEnquiryCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=150)
    mobile = serializers.CharField(max_length=32)
    country_name = serializers.CharField(max_length=100, required=False, default="India")
    country_code = serializers.CharField(max_length=16, required=False, default="+91")
    email = serializers.EmailField()
    website = serializers.URLField(max_length=500, required=False, default="", allow_blank=True)
    designation = serializers.CharField(max_length=150, required=False, default="", allow_blank=True)
    industry = serializers.CharField(max_length=150, required=False, default="", allow_blank=True)
    sub_industry = serializers.CharField(max_length=150, required=False, default="", allow_blank=True)
    message = serializers.CharField(max_length=5000, required=False, default="", allow_blank=True)
    source = serializers.CharField(max_length=40, required=False, default="audit_form")
    location = serializers.CharField(max_length=180, required=False, default="", allow_blank=True)

    def validate_website(self, value):
        if value:
            url = urlsplit(value)
            if url.scheme not in {"http", "https"} or url.username is not None:
                raise serializers.ValidationError("Enter a public website URL without credentials.")
        return value

    def validate(self, attrs):
        if attrs["source"] == "audit_form" and not attrs["website"].lower().startswith(("https://", "http://")):
            raise serializers.ValidationError({"website": "Enter an HTTP or HTTPS website URL."})
        return attrs


class EnquiryAuditSummarySerializer(serializers.Serializer):
    retry_allowed = serializers.BooleanField(read_only=True)
    trigger = serializers.CharField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    started_at = serializers.DateTimeField(read_only=True)
    completed_at = serializers.DateTimeField(read_only=True)
    provider = serializers.CharField(read_only=True)
    google_summary = serializers.JSONField(read_only=True)
    pages_crawled = serializers.SerializerMethodField()
    progress = serializers.SerializerMethodField()

    def get_pages_crawled(self, obj):
        if not obj.crawl_id:
            return 0
        crawl = obj.crawl
        if crawl.summary.get("report_version") == REPORT_VERSION:
            return crawl.pages_crawled
        # Old reports can retain raw observations until their summaries are rebuilt.
        pages = crawl.pages.only("url", "canonical_url", "http_status", "noindex")
        return sum(not page_exclusion(page) for page in pages.iterator())

    def get_progress(self, obj):
        if not obj.crawl_id or obj.status != "running":
            return None
        return obj.crawl.summary.get("progress")

    id = serializers.UUIDField(read_only=True)
    status = serializers.CharField(read_only=True)
    overall_score = serializers.IntegerField(allow_null=True, read_only=True)
    technical_score = serializers.IntegerField(allow_null=True, read_only=True)
    onpage_score = serializers.IntegerField(allow_null=True, read_only=True)
    performance_score = serializers.IntegerField(allow_null=True, read_only=True)


class AdminEnquirySerializer(serializers.ModelSerializer):
    audit_report = EnquiryAuditSummarySerializer(read_only=True)

    class Meta:
        model = Enquiry
        fields = (
            "id",
            "name",
            "mobile",
            "country_name",
            "country_code",
            "email",
            "website",
            "designation",
            "industry",
            "sub_industry",
            "message",
            "source",
            "status",
            "admin_notes",
            "ip_address",
            "location",
            "audit_report",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "ip_address", "audit_report", "created_at", "updated_at")


class TelemetrySerializer(serializers.Serializer):
    def validate_path(self, value):
        path = value.partition("?")[0].partition("#")[0]
        if not path.startswith("/") or path.split("/")[1].lower() in {
            "admin", "dashboard", "login", "verify-email", "reset-password",
        }:
            raise serializers.ValidationError("Expected a public page path.")
        return path


class TelemetryVisitSerializer(TelemetrySerializer):
    def validate_referrer(self, value):
        try:
            origin = urlsplit(value)
            if origin.scheme in {"http", "https"} and origin.hostname and origin.username is None:
                return f"{origin.scheme}://{origin.netloc}"
        except ValueError:
            pass
        return ""

    visitor_id = serializers.CharField(max_length=64)
    session_key = serializers.CharField(max_length=64)
    path = serializers.CharField(max_length=500)
    title = serializers.CharField(max_length=255, required=False, default="", allow_blank=True)
    referrer = serializers.CharField(max_length=500, required=False, default="", allow_blank=True)
    timezone_name = serializers.CharField(max_length=80, required=False, default="", allow_blank=True)
    country = serializers.CharField(max_length=100, required=False, default="", allow_blank=True)
    city = serializers.CharField(max_length=100, required=False, default="", allow_blank=True)


class TelemetryHeartbeatSerializer(TelemetrySerializer):
    session_key = serializers.CharField(max_length=64)
    path = serializers.CharField(max_length=500, required=False, default="")
    elapsed_seconds = serializers.IntegerField(min_value=1, max_value=3600)


class VisitorSessionSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source="user.email", read_only=True, default=None)

    class Meta:
        model = VisitorSession
        fields = (
            "id",
            "visitor_id",
            "session_key",
            "user_email",
            "ip_address",
            "country",
            "region",
            "city",
            "timezone_name",
            "isp",
            "device_type",
            "browser",
            "os_name",
            "referrer",
            "landing_page",
            "current_page",
            "page_views_count",
            "total_time_spent_seconds",
            "last_seen_at",
            "created_at",
        )
        read_only_fields = fields
