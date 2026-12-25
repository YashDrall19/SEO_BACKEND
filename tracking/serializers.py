from rest_framework import serializers

from tracking.models import Backlink, GoogleConnection, RankCheck


class GSCConnectSerializer(serializers.Serializer):
    enquiry_audits = serializers.BooleanField(default=False)
    project_id = serializers.UUIDField(required=False)


class GSCReportSerializer(serializers.Serializer):
    project_id = serializers.UUIDField(required=False)
    start_date = serializers.CharField(max_length=10)
    end_date = serializers.CharField(max_length=10)


class GoogleConnectionStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = GoogleConnection
        fields = ("id", "project", "site_property", "scopes", "token_expires_at", "created_at")
        read_only_fields = fields


class RankCheckSerializer(serializers.ModelSerializer):
    class Meta:
        model = RankCheck
        fields = ("id", "project", "article", "keyword", "position", "url", "clicks", "impressions", "checked_at")
        read_only_fields = ("id", "project", "article", "checked_at")


class BacklinkSerializer(serializers.ModelSerializer):
    class Meta:
        model = Backlink
        fields = (
            "id",
            "project",
            "article",
            "source_url",
            "target_url",
            "anchor_text",
            "is_verified",
            "http_status",
            "last_checked_at",
            "created_at",
        )
        read_only_fields = ("id", "project", "is_verified", "http_status", "last_checked_at", "created_at")
