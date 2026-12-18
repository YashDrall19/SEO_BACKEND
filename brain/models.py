from django.conf import settings
from django.db import models

from core.models import TimeStampedUUIDModel


class BrainEntryKind(models.TextChoices):
    CRAWL = "crawl", "Crawl"
    KEYWORDS = "keywords", "Keywords"
    RESEARCH = "research", "Research"
    DRAFT = "draft", "Draft"
    APPROVAL = "approval", "Approval"
    PUBLICATION = "publication", "Publication"
    LEARNING = "learning", "Learning"
    NOTE = "note", "Note"


class BrainEntry(TimeStampedUUIDModel):
    """Per-project persistent memory strictly isolated by user and project."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="brain_entries",
    )
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        related_name="brain_entries",
    )
    kind = models.CharField(max_length=24, choices=BrainEntryKind.choices, db_index=True)
    title = models.CharField(max_length=255)
    content = models.TextField()
    tags = models.JSONField(default=list, blank=True)
    source_ref = models.CharField(max_length=128, blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    # Placeholder for future pgvector VectorField migration without changing service API
    embedding_vector = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["project", "kind", "created_at"]),
            models.Index(fields=["user", "project"]),
        ]

    def __str__(self) -> str:
        return f"[{self.kind}] {self.title}"
