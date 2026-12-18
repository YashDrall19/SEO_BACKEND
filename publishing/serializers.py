from rest_framework import serializers

from publishing.models import ApprovalAction, PublicationLog, PublishTarget, PublishTargetKind


class ArticleApprovalSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=ApprovalAction.choices)
    note = serializers.CharField(required=False, default="", allow_blank=True)


class PublishTargetCreateSerializer(serializers.Serializer):
    project_id = serializers.UUIDField(required=False)
    kind = serializers.ChoiceField(choices=PublishTargetKind.choices)
    name = serializers.CharField(max_length=150)
    config = serializers.DictField()
    secret = serializers.CharField(write_only=True, required=False, default="", allow_blank=True)


class PublishTargetSerializer(serializers.ModelSerializer):
    """Never returns secret_encrypted or decrypted credentials."""

    class Meta:
        model = PublishTarget
        fields = ("id", "project", "kind", "name", "config", "is_active", "created_at")
        read_only_fields = fields


class PublishToTargetSerializer(serializers.Serializer):
    target_id = serializers.UUIDField()
    wp_status = serializers.ChoiceField(choices=["draft", "publish"], required=False, default="draft")


class WordPressTestSerializer(serializers.Serializer):
    site_url = serializers.URLField()
    username = serializers.CharField(max_length=150)
    app_password = serializers.CharField(write_only=True)


class PublicationLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = PublicationLog
        fields = (
            "id",
            "article",
            "target",
            "destination_kind",
            "status",
            "external_url",
            "commit_sha",
            "content_hash_snapshot",
            "response_code",
            "error_message",
            "created_at",
        )
        read_only_fields = fields
