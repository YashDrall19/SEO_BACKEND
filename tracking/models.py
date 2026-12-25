from django.conf import settings
from django.db import models

from core.models import TimeStampedUUIDModel
from core.security.encryption import decrypt_secret, encrypt_secret


class GoogleConnection(TimeStampedUUIDModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="google_connections",
    )
    project = models.OneToOneField(
        "projects.Project",
        on_delete=models.CASCADE,
        related_name="google_connection",
    )
    enquiry_audits = models.BooleanField(default=False)
    site_property = models.CharField(max_length=500, blank=True, default="")
    access_token_encrypted = models.TextField()
    refresh_token_encrypted = models.TextField(blank=True, default="")
    token_expires_at = models.DateTimeField(null=True, blank=True)
    scopes = models.JSONField(default=list, blank=True)

    def set_tokens(self, *, access_token: str, refresh_token: str = "") -> None:
        self.access_token_encrypted = encrypt_secret(access_token)
        if refresh_token:
            self.refresh_token_encrypted = encrypt_secret(refresh_token)

    def get_access_token(self) -> str:
        return decrypt_secret(self.access_token_encrypted)

    def get_refresh_token(self) -> str:
        return decrypt_secret(self.refresh_token_encrypted)


class GoogleOAuthState(TimeStampedUUIDModel):
    state_token_hash = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    project = models.ForeignKey("projects.Project", on_delete=models.CASCADE)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)


class RankCheck(TimeStampedUUIDModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    project = models.ForeignKey("projects.Project", on_delete=models.CASCADE, related_name="rank_checks")
    article = models.ForeignKey(
        "articles.Article",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="rank_checks",
    )
    keyword = models.CharField(max_length=255, db_index=True)
    position = models.FloatField(null=True, blank=True)
    url = models.URLField(max_length=1000, blank=True, default="")
    clicks = models.PositiveIntegerField(default=0)
    impressions = models.PositiveIntegerField(default=0)
    checked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-checked_at"]
        indexes = [
            models.Index(fields=["project", "keyword", "checked_at"]),
        ]


class Backlink(TimeStampedUUIDModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    project = models.ForeignKey("projects.Project", on_delete=models.CASCADE, related_name="backlinks")
    article = models.ForeignKey(
        "articles.Article",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="backlinks",
    )
    source_url = models.URLField(max_length=1000)
    target_url = models.URLField(max_length=1000)
    anchor_text = models.CharField(max_length=255, blank=True, default="")
    is_verified = models.BooleanField(default=False)
    http_status = models.PositiveIntegerField(null=True, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["project", "is_verified"]),
        ]
