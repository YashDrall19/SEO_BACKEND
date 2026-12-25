from django.conf import settings
from django.db import models, transaction

from core.models import TimeStampedUUIDModel


class Testimonial(TimeStampedUUIDModel):
    name = models.CharField(max_length=120)
    role = models.CharField(max_length=120)
    industry = models.CharField(max_length=120)
    quote = models.TextField()
    rating = models.PositiveSmallIntegerField(default=5)
    is_active = models.BooleanField(default=True, db_index=True)
    display_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["display_order", "-created_at"]

    def __str__(self) -> str:
        return f"{self.name} ({self.industry})"


class EnquiryStatus(models.TextChoices):
    NEW = "new", "New"
    CONTACTED = "contacted", "Contacted"
    QUALIFIED = "qualified", "Qualified"
    CLOSED = "closed", "Closed"


class Enquiry(TimeStampedUUIDModel):
    name = models.CharField(max_length=150)
    mobile = models.CharField(max_length=32)
    country_name = models.CharField(max_length=100, default="India")
    country_code = models.CharField(max_length=16, default="+91")
    email = models.EmailField(db_index=True)
    website = models.URLField(max_length=500, blank=True, default="")
    designation = models.CharField(max_length=150, blank=True, default="")
    industry = models.CharField(max_length=150, blank=True, default="")
    sub_industry = models.CharField(max_length=150, blank=True, default="")
    message = models.TextField(blank=True, default="")
    source = models.CharField(max_length=40, default="audit_form")
    status = models.CharField(
        max_length=24,
        choices=EnquiryStatus.choices,
        default=EnquiryStatus.NEW,
        db_index=True,
    )
    admin_notes = models.TextField(blank=True, default="")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    location = models.CharField(max_length=180, blank=True, default="")

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "created_at"]),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding or not self.website:
            return super().save(*args, **kwargs)

        from seo_audit.enquiry_audit import enqueue_enquiry_audit

        # Every normal creation path saves the initial report atomically with the enquiry.
        with transaction.atomic():
            super().save(*args, **kwargs)
            enqueue_enquiry_audit(self)

    @property
    def audit_report(self):
        if hasattr(self, "latest_audits"):
            return next(iter(self.latest_audits), None)
        return self.audit_reports.order_by("-created_at", "-id").first()

    def __str__(self) -> str:
        return f"{self.name} <{self.email}> [{self.status}]"


class VisitorSession(TimeStampedUUIDModel):
    """Stores website visitor sessions, IP/geolocation, device signals, and cumulative time spent."""

    visitor_id = models.CharField(max_length=64, db_index=True)
    session_key = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="visitor_sessions",
    )
    ip_address = models.GenericIPAddressField(null=True, blank=True, db_index=True)
    country = models.CharField(max_length=100, blank=True, default="")
    region = models.CharField(max_length=100, blank=True, default="")
    city = models.CharField(max_length=100, blank=True, default="")
    timezone_name = models.CharField(max_length=80, blank=True, default="")
    isp = models.CharField(max_length=150, blank=True, default="")
    device_type = models.CharField(max_length=32, default="desktop")
    browser = models.CharField(max_length=64, blank=True, default="")
    os_name = models.CharField(max_length=64, blank=True, default="")
    user_agent = models.CharField(max_length=512, blank=True, default="")
    referrer = models.CharField(max_length=500, blank=True, default="")
    landing_page = models.CharField(max_length=500, blank=True, default="/")
    current_page = models.CharField(max_length=500, blank=True, default="/")
    page_views_count = models.PositiveIntegerField(default=1)
    total_time_spent_seconds = models.PositiveIntegerField(default=0)
    last_seen_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        ordering = ["-last_seen_at"]
        indexes = [
            models.Index(fields=["country", "created_at"]),
            models.Index(fields=["user", "last_seen_at"]),
        ]


class PageViewEvent(TimeStampedUUIDModel):
    session = models.ForeignKey(
        VisitorSession,
        on_delete=models.CASCADE,
        related_name="page_views",
    )
    path = models.CharField(max_length=500, db_index=True)
    title = models.CharField(max_length=255, blank=True, default="")
    duration_seconds = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["path", "created_at"]),
        ]
