from rest_framework import serializers
from research.models import ResearchRecord


class KeywordResearchRequestSerializer(serializers.Serializer):
    project_id = serializers.UUIDField(required=False)
    topic = serializers.CharField(max_length=255, required=False, default="", allow_blank=True)
    country = serializers.CharField(max_length=10, required=False, default="", allow_blank=True)
    language = serializers.CharField(max_length=10, required=False, default="", allow_blank=True)
    use_cache = serializers.BooleanField(required=False, default=True)


class KeywordTopicRequestSerializer(serializers.Serializer):
    project_id = serializers.UUIDField(required=False)
    keyword = serializers.CharField(max_length=255)
    country = serializers.CharField(max_length=10, required=False, default="us")
    language = serializers.CharField(max_length=10, required=False, default="en")


class GeoAuditRequestSerializer(serializers.Serializer):
    project_id = serializers.UUIDField(required=False)
    topic = serializers.CharField(max_length=255)
    brand_name = serializers.CharField(max_length=150, required=False, default="")


class ResearchRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = ResearchRecord
        fields = (
            "id",
            "project",
            "kind",
            "seed_keyword",
            "country",
            "language",
            "provider_used",
            "opportunity_score",
            "opportunity_label",
            "data",
            "expires_at",
            "created_at",
        )
        read_only_fields = fields
