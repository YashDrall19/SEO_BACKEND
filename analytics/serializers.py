from rest_framework import serializers

from analytics.models import Enquiry, Testimonial, VisitorSession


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
    message = serializers.CharField(required=False, default="", allow_blank=True)
    source = serializers.CharField(max_length=40, required=False, default="audit_form")
    location = serializers.CharField(max_length=180, required=False, default="", allow_blank=True)


class AdminEnquirySerializer(serializers.ModelSerializer):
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
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "ip_address", "created_at", "updated_at")


class TelemetryVisitSerializer(serializers.Serializer):
    visitor_id = serializers.CharField(max_length=64)
    session_key = serializers.CharField(max_length=64)
    path = serializers.CharField(max_length=500)
    title = serializers.CharField(max_length=255, required=False, default="", allow_blank=True)
    referrer = serializers.CharField(max_length=500, required=False, default="", allow_blank=True)
    timezone_name = serializers.CharField(max_length=80, required=False, default="", allow_blank=True)
    country = serializers.CharField(max_length=100, required=False, default="", allow_blank=True)
    city = serializers.CharField(max_length=100, required=False, default="", allow_blank=True)


class TelemetryHeartbeatSerializer(serializers.Serializer):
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
