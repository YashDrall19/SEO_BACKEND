from django.conf import settings
from django.db import models

from core.models import TimeStampedUUIDModel


class ResearchKind(models.TextChoices):
    KEYWORDS = "keywords", "Keyword Discovery"
    SERP = "serp", "SERP Research"
    COMPETITOR = "competitor", "Competitor Analysis"
    GEO_AUDIT = "geo_audit", "GEO AI-Search Audit"
    BRIEF = "brief", "Content Brief"
    IDEAS = "ideas", "Content Ideas"
    DEEP_RESEARCH = "deep_research", "Deep Multi-Search Research"


class OpportunityLabel(models.TextChoices):
    LOW_COMP_HIGH_OPP = "low_competition_high_opportunity", "Low Competition High Opportunity"
    STANDARD = "standard", "Standard"
    NEEDS_METRICS = "needs_metrics", "Needs Metrics"


class ResearchRecord(TimeStampedUUIDModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="research_records",
    )
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        related_name="research_records",
    )
    kind = models.CharField(max_length=32, choices=ResearchKind.choices, db_index=True)
    seed_keyword = models.CharField(max_length=255, db_index=True)
    country = models.CharField(max_length=10, default="us")
    language = models.CharField(max_length=10, default="en")
    provider_used = models.CharField(max_length=40, blank=True, default="")
    cache_key = models.CharField(max_length=128, db_index=True)
    opportunity_score = models.FloatField(null=True, blank=True)
    opportunity_label = models.CharField(
        max_length=40,
        choices=OpportunityLabel.choices,
        default=OpportunityLabel.NEEDS_METRICS,
    )
    data = models.JSONField(default=dict, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["project", "kind", "cache_key"]),
            models.Index(fields=["project", "created_at"]),
        ]
