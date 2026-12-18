from django.conf import settings
from django.db import models

from core.models import TimeStampedUUIDModel
from core.security.encryption import decrypt_secret, encrypt_secret


class IntegrationProvider(models.TextChoices):
    SEMRUSH = "semrush", "Semrush"
    UBERSUGGEST = "ubersuggest", "Ubersuggest"
    DATAFORSEO = "dataforseo", "DataForSEO"
    SERP = "serp", "Searlo SERP"
    CLAUDE = "claude", "Anthropic Claude"
    OPENAI = "openai", "OpenAI"
    GEMINI = "gemini", "Google Gemini"
    WORDPRESS = "wordpress", "WordPress"
    GITHUB = "github", "GitHub"
    WEBHOOK = "webhook", "Custom Webhook"
    GSC = "gsc", "Google Search Console"
    STRIPE = "stripe", "Stripe"


class IntegrationCredential(TimeStampedUUIDModel):
    """Encrypted credential store for optional per-project external integrations."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="integration_credentials",
    )
    project = models.ForeignKey(
        "projects.Project",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="integration_credentials",
    )
    provider = models.CharField(max_length=32, choices=IntegrationProvider.choices)
    label = models.CharField(max_length=120, blank=True, default="")
    secret_encrypted = models.TextField()
    config = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        indexes = [
            models.Index(fields=["user", "project", "provider"]),
        ]

    def set_secret(self, plaintext: str) -> None:
        self.secret_encrypted = encrypt_secret(plaintext)

    def get_secret(self) -> str:
        return decrypt_secret(self.secret_encrypted)
