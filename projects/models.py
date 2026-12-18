from django.conf import settings
from django.db import models

from core.models import TimeStampedUUIDModel


class ProjectMembershipRole(models.TextChoices):
    OWNER = "owner", "Owner"
    EDITOR = "editor", "Editor"
    VIEWER = "viewer", "Viewer"


class Project(TimeStampedUUIDModel):
    """Represents a customer website / SEO workspace owned by a user."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_projects",
    )
    name = models.CharField(max_length=150)
    domain_url = models.URLField(max_length=500, blank=True, default="")
    niche = models.CharField(max_length=150, blank=True, default="")
    target_country = models.CharField(max_length=10, default="us")
    target_language = models.CharField(max_length=10, default="en")
    settings = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["owner", "is_active"]),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.owner.email})"


class ProjectMembership(TimeStampedUUIDModel):
    """Explicit collaborator access control for shared projects."""

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="project_memberships",
    )
    role = models.CharField(
        max_length=20,
        choices=ProjectMembershipRole.choices,
        default=ProjectMembershipRole.EDITOR,
    )
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="sent_project_invitations",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["project", "user"], name="unique_project_membership"),
        ]
        indexes = [
            models.Index(fields=["user", "project"]),
        ]

    def __str__(self) -> str:
        return f"{self.user.email} -> {self.project.name} ({self.role})"
