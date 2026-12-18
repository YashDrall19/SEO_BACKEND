from django.urls import path

from tracking.views import (
    ArticleRankView,
    BacklinkDetailView,
    BacklinkListCreateView,
    BacklinkVerifyView,
    GSCCallbackView,
    GSCConnectView,
    GSCReportView,
    GSCStatusView,
    TrackerOverviewView,
)

app_name = "tracking"

urlpatterns = [
    path("search-console/connect/", GSCConnectView.as_view(), name="gsc-connect"),
    path("search-console/callback/", GSCCallbackView.as_view(), name="gsc-callback"),
    path("search-console/status/", GSCStatusView.as_view(), name="gsc-status"),
    path("search-console/report/", GSCReportView.as_view(), name="gsc-report"),
    path("tracker/", TrackerOverviewView.as_view(), name="tracker-overview"),
    path("articles/<uuid:article_id>/rank/", ArticleRankView.as_view(), name="article-rank"),
    path("backlinks/", BacklinkListCreateView.as_view(), name="backlink-list-create"),
    path("backlinks/<uuid:backlink_id>/", BacklinkDetailView.as_view(), name="backlink-detail"),
    path("backlinks/<uuid:backlink_id>/verify/", BacklinkVerifyView.as_view(), name="backlink-verify"),
]
