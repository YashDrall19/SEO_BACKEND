from django.conf import settings
from django.db import models

from core.models import TimeStampedUUIDModel
from core.security.encryption import decrypt_secret, encrypt_secret


class PublishTargetKind(models.TextChoices):
    WORDPRESS = "wordpress", "WordPress"
    GITHUB = "github", "GitHub"
    WEBHOOK = "webhook", "Custom Webhook"


class ApprovalAction(models.TextChoices):
    SUBMIT = "submit", "Submit"
    APPROVE = "approve", "Approve"
    REJECT = "reject", "Reject"


class PublishTarget(TimeStampedUUIDModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="publish_targets",
    )
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        related_name="publish_targets",
    )
    kind = models.CharField(max_length=24, choices=PublishTargetKind.choices)
    name = models.CharField(max_length=150)
    config = models.JSONField(default=dict, blank=True)
    secret_encrypted = models.TextField(blank=True, default="")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["project", "kind", "is_active"]),
        ]

    def set_secret(self, plaintext: str) -> None:
        self.secret_encrypted = encrypt_secret(plaintext)

    def get_secret(self) -> str:
        return decrypt_secret(self.secret_encrypted)


class ApprovalEvent(TimeStampedUUIDModel):
    article = models.ForeignKey(
        "articles.Article",
        on_delete=models.CASCADE,
        related_name="approval_events",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
    )
    action = models.CharField(max_length=20, choices=ApprovalAction.choices)
    note = models.TextField(blank=True, default="")
    content_hash = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        ordering = ["-created_at"]


class PublicationLog(TimeStampedUUIDModel):
    article = models.ForeignKey(
        "articles.Article",
        on_delete=models.CASCADE,
        related_name="publications",
    )
    target = models.ForeignKey(
        PublishTarget,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="publications",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
    )
    destination_kind = models.CharField(max_length=24, choices=PublishTargetKind.choices)
    status = models.CharField(max_length=20, default="success")
    external_url = models.URLField(max_length=1000, blank=True, default="")
    commit_sha = models.CharField(max_length=64, blank=True, default="")
    content_hash_snapshot = models.CharField(max_length=64)
    response_code = models.PositiveIntegerField(null=True, blank=True)
    error_message = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-created_at"]
