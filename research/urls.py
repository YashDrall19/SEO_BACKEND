from django.urls import path

from research.views import (
    CompetitorAnalyzeView,
    CompetitorLatestView,
    ContentBriefView,
    ContentIdeasView,
    GeoAuditView,
    GeoHistoryView,
    KeywordResearchView,
)

app_name = "research"

urlpatterns = [
    path("keywords/", KeywordResearchView.as_view(), name="keyword-research"),
    path("competitors/analyze/", CompetitorAnalyzeView.as_view(), name="competitors-analyze"),
    path("competitors/latest/", CompetitorLatestView.as_view(), name="competitors-latest"),
    path("geo-audit/", GeoAuditView.as_view(), name="geo-audit"),
    path("geo-audit/history/", GeoHistoryView.as_view(), name="geo-history"),
    path("briefs/", ContentBriefView.as_view(), name="content-briefs"),
    path("ideas/", ContentIdeasView.as_view(), name="content-ideas"),
]
