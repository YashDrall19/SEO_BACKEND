from django.urls import path

from seo_audit.views import (
    PublicSEOAuditView,
    SiteCrawlDetailView,
    SiteCrawlLatestView,
    SiteCrawlListView,
    SiteCrawlTriggerView,
)

app_name = "seo_audit"

urlpatterns = [
    path("crawls/", SiteCrawlListView.as_view(), name="crawl-list"),
    path("crawls/run/", SiteCrawlTriggerView.as_view(), name="crawl-trigger"),
    path("crawls/latest/", SiteCrawlLatestView.as_view(), name="crawl-latest"),
    path("crawls/<uuid:crawl_id>/", SiteCrawlDetailView.as_view(), name="crawl-detail"),
    path("public/", PublicSEOAuditView.as_view(), name="public-audit"),
]
