from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from core.models import TimeStampedUUIDModel


class ArticleStatus(models.TextChoices):
    PENDING_APPROVAL = "pending_approval", "Pending Approval"
    SUBMITTED = "submitted", "Submitted for Approval"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    PUBLISHED = "published", "Published"


class Article(TimeStampedUUIDModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="articles",
    )
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        related_name="articles",
    )
    keyword = models.CharField(max_length=255, db_index=True)
    title = models.CharField(max_length=300)
    slug = models.SlugField(max_length=320, blank=True, default="")
    meta_description = models.TextField(blank=True, default="")
    body_markdown = models.TextField(blank=True, default="")
    body_html = models.TextField(blank=True, default="")
    faq = models.JSONField(default=list, blank=True)
    key_takeaways = models.JSONField(default=list, blank=True)
    image_briefs = models.JSONField(default=list, blank=True)
    generated_images = models.JSONField(default=list, blank=True)
    experience_notes = models.TextField(blank=True, default="")

    status = models.CharField(
        max_length=24,
        choices=ArticleStatus.choices,
        default=ArticleStatus.PENDING_APPROVAL,
        db_index=True,
    )
    approved_content_hash = models.CharField(max_length=64, blank=True, default="")
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="approved_articles",
    )
    approved_at = models.DateTimeField(null=True, blank=True)

    rating = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
    )
    quality_report = models.JSONField(default=dict, blank=True)
    writer_provider = models.CharField(max_length=40, blank=True, default="")
    research_summary = models.JSONField(default=dict, blank=True)
    extra = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["project", "status"]),
            models.Index(fields=["user", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.title} [{self.status}]"


class ArticleVersion(TimeStampedUUIDModel):
    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name="versions")
    version_number = models.PositiveIntegerField()
    title = models.CharField(max_length=300)
    meta_description = models.TextField(blank=True, default="")
    body_markdown = models.TextField()
    note = models.CharField(max_length=255, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )

    class Meta:
        ordering = ["-version_number"]
        constraints = [
            models.UniqueConstraint(fields=["article", "version_number"], name="unique_article_version_number"),
        ]
