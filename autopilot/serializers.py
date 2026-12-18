from rest_framework import serializers
from autopilot.models import TaskExecution, WorkflowExecution


class AutopilotKeywordsRequestSerializer(serializers.Serializer):
    project_id = serializers.UUIDField(required=False)
    topic = serializers.CharField(max_length=255, required=False, default="", allow_blank=True)
    country = serializers.CharField(max_length=10, required=False, default="", allow_blank=True)
    language = serializers.CharField(max_length=10, required=False, default="", allow_blank=True)
    idempotency_key = serializers.CharField(max_length=128, required=False, default="")


class AutopilotDraftRequestSerializer(serializers.Serializer):
    project_id = serializers.UUIDField(required=False)
    keyword = serializers.CharField(max_length=255)
    country = serializers.CharField(max_length=10, required=False, default="us")
    language = serializers.CharField(max_length=10, required=False, default="en")
    images = serializers.BooleanField(required=False, default=False)
    metrics = serializers.DictField(required=False, default=dict)
    experience = serializers.CharField(required=False, default="", allow_blank=True)
    verify_links = serializers.BooleanField(required=False, default=False)
    idempotency_key = serializers.CharField(max_length=128, required=False, default="")


class AutopilotPublishRequestSerializer(serializers.Serializer):
    project_id = serializers.UUIDField(required=False)
    article_id = serializers.UUIDField()
    target_id = serializers.UUIDField()


class TaskExecutionSerializer(serializers.ModelSerializer):
    class Meta:
        model = TaskExecution
        fields = ("id", "celery_task_id", "task_name", "status", "progress_pct", "retries", "result_id", "error_message", "created_at")
        read_only_fields = fields


class WorkflowExecutionSerializer(serializers.ModelSerializer):
    tasks = TaskExecutionSerializer(many=True, read_only=True)

    class Meta:
        model = WorkflowExecution
        fields = (
            "id",
            "project",
            "phase",
            "status",
            "progress_pct",
            "result_payload",
            "error_message",
            "started_at",
            "completed_at",
            "tasks",
            "created_at",
        )
        read_only_fields = fields
