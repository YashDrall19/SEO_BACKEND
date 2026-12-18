from django.conf import settings
from django.db import models

from core.models import TimeStampedUUIDModel


class AutopilotPhase(models.TextChoices):
    RESEARCH = "research", "Research"
    CREATE = "create", "Create"
    OPTIMIZE = "optimize", "Optimize"
    PUBLISH = "publish", "Publish"
    TRACK_REFRESH = "track_refresh", "Track and Refresh"


class WorkflowStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    RUNNING = "running", "Running"
    COMPLETED = "completed", "Completed"
    FAILED = "failed", "Failed"
    CANCELLED = "cancelled", "Cancelled"


class WorkflowExecution(TimeStampedUUIDModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="workflow_executions",
    )
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        related_name="workflow_executions",
    )
    phase = models.CharField(max_length=24, choices=AutopilotPhase.choices, db_index=True)
    status = models.CharField(max_length=20, choices=WorkflowStatus.choices, default=WorkflowStatus.QUEUED)
    progress_pct = models.PositiveSmallIntegerField(default=0)
    idempotency_key = models.CharField(max_length=128, blank=True, default="", db_index=True)
    input_payload = models.JSONField(default=dict, blank=True)
    result_payload = models.JSONField(default=dict, blank=True)
    error_message = models.TextField(blank=True, default="")
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["project", "phase", "status"]),
            models.Index(fields=["user", "status"]),
        ]


class TaskExecution(TimeStampedUUIDModel):
    workflow = models.ForeignKey(
        WorkflowExecution,
        on_delete=models.CASCADE,
        related_name="tasks",
    )
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    project = models.ForeignKey("projects.Project", on_delete=models.CASCADE)
    celery_task_id = models.CharField(max_length=128, blank=True, default="", db_index=True)
    task_name = models.CharField(max_length=120)
    status = models.CharField(max_length=20, choices=WorkflowStatus.choices, default=WorkflowStatus.QUEUED)
    progress_pct = models.PositiveSmallIntegerField(default=0)
    retries = models.PositiveSmallIntegerField(default=0)
    max_retries = models.PositiveSmallIntegerField(default=2)
    result_id = models.CharField(max_length=128, blank=True, default="")
    error_message = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-created_at"]
