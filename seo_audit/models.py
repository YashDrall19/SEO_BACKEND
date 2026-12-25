from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from core.models import TimeStampedUUIDModel


class CrawlStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    RUNNING = "running", "Running"
    COMPLETED = "completed", "Completed"
    FAILED = "failed", "Failed"


class SiteCrawl(TimeStampedUUIDModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="site_crawls",
    )
    project = models.ForeignKey(
        "projects.Project",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="site_crawls",
    )
    root_url = models.URLField(max_length=500)
    status = models.CharField(max_length=20, choices=CrawlStatus.choices, default=CrawlStatus.QUEUED)
    seo_score = models.PositiveSmallIntegerField(null=True, blank=True)
    pages_crawled = models.PositiveIntegerField(default=0)
    summary = models.JSONField(default=dict, blank=True)
    findings = models.JSONField(default=list, blank=True)
    robots_txt_data = models.JSONField(default=dict, blank=True)
    sitemap_data = models.JSONField(default=dict, blank=True)
    error_message = models.TextField(blank=True, default="")
    is_public = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "created_at"]),
            models.Index(fields=["project", "created_at"]),
        ]


class CrawledPage(TimeStampedUUIDModel):
    crawl = models.ForeignKey(SiteCrawl, on_delete=models.CASCADE, related_name="pages")
    url = models.URLField(max_length=1000)
    http_status = models.PositiveIntegerField(default=0)
    response_time_ms = models.PositiveIntegerField(default=0)
    page_size_bytes = models.PositiveIntegerField(default=0)
    title = models.CharField(max_length=500, blank=True, default="")
    meta_description = models.TextField(blank=True, default="")
    canonical_url = models.CharField(max_length=1000, blank=True, default="")
    h1 = models.CharField(max_length=500, blank=True, default="")
    headings = models.JSONField(default=dict, blank=True)
    word_count = models.PositiveIntegerField(default=0)
    images_total = models.PositiveIntegerField(default=0)
    images_missing_alt = models.PositiveIntegerField(default=0)
    scripts_count = models.PositiveIntegerField(default=0)
    stylesheets_count = models.PositiveIntegerField(default=0)
    has_viewport = models.BooleanField(default=False)
    noindex = models.BooleanField(default=False)
    schema_types = models.JSONField(default=list, blank=True)
    device_checks = models.JSONField(default=dict, blank=True)
    issues = models.JSONField(default=list, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["crawl", "http_status"]),
        ]


class AuditReportStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    RUNNING = "running", "Running"
    COMPLETED = "completed", "Completed"
    FAILED = "failed", "Failed"


def audit_is_stale(status, updated_at):
    return status in ("queued", "running") and updated_at < timezone.now() - timedelta(minutes=10)


class EnquiryAuditReport(TimeStampedUUIDModel):
    """Automated technical, on-page, and performance audit report generated for an enquiry."""

    enquiry = models.ForeignKey(
        "analytics.Enquiry",
        on_delete=models.CASCADE,
        related_name="audit_reports",
    )
    crawl = models.OneToOneField(
        SiteCrawl,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="enquiry_report",
    )
    provider = models.CharField(
        max_length=16, choices=[("crawler", "Legacy crawler"), ("google", "Google")],
        default="google",
    )
    trigger = models.CharField(
        max_length=16, default="automatic",
        choices=[("automatic", "Automatic"), ("admin", "Admin"), ("user", "User"), ("legacy", "Historical")],
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="requested_audits",
    )
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    attempt_id = models.UUIDField(null=True, blank=True, editable=False)
    error_details = models.JSONField(default=dict, blank=True, editable=False)
    google_summary = models.JSONField(default=dict, blank=True)
    target_url = models.URLField(max_length=500)
    status = models.CharField(
        max_length=20,
        choices=AuditReportStatus.choices,
        default=AuditReportStatus.QUEUED,
    )
    overall_score = models.PositiveSmallIntegerField(null=True, blank=True)
    technical_score = models.PositiveSmallIntegerField(null=True, blank=True)
    onpage_score = models.PositiveSmallIntegerField(null=True, blank=True)
    performance_score = models.PositiveSmallIntegerField(null=True, blank=True)
    report_json = models.JSONField(default=dict, blank=True)
    report_html = models.TextField(blank=True, default="")
    @property
    def retry_allowed(self):
        return audit_is_stale(self.status, self.updated_at)

    email_sent = models.BooleanField(default=False)
    email_sent_at = models.DateTimeField(null=True, blank=True)
    email_error = models.TextField(blank=True, default="")
    error_message = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["enquiry", "-created_at", "-id"], name="audit_history_idx"),
        ]


class GoogleAuditRun(TimeStampedUUIDModel):
    """One private snapshot per worker attempt, retained across reruns."""

    report = models.ForeignKey(EnquiryAuditReport, on_delete=models.CASCADE, related_name="google_runs")
    url = models.URLField(max_length=1000)
    search_console = models.JSONField(default=dict, blank=True)
    mobile = models.JSONField(default=dict, blank=True)
    desktop = models.JSONField(default=dict, blank=True)
