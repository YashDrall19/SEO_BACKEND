from django.urls import path

from articles.views import (
    ArticleCheckView,
    ArticleDetailView,
    ArticleListCreateView,
    ArticleRatingView,
    ArticleRefreshView,
    ArticleRestoreView,
    ArticleVersionsView,
)
from publishing.views import (
    ArticleApprovalView,
    ArticlePublishToTargetView,
    ArticlePublishWordPressView,
)

app_name = "articles"

urlpatterns = [
    path("", ArticleListCreateView.as_view(), name="article-list-create"),
    path("<uuid:article_id>/", ArticleDetailView.as_view(), name="article-detail"),
    path("<uuid:article_id>/check/", ArticleCheckView.as_view(), name="article-check"),
    path("<uuid:article_id>/rating/", ArticleRatingView.as_view(), name="article-rating"),
    path("<uuid:article_id>/versions/", ArticleVersionsView.as_view(), name="article-versions"),
    path("<uuid:article_id>/restore/<uuid:version_id>/", ArticleRestoreView.as_view(), name="article-restore"),
    path("<uuid:article_id>/refresh/", ArticleRefreshView.as_view(), name="article-refresh"),
    path("<uuid:article_id>/approval/", ArticleApprovalView.as_view(), name="article-approval"),
    path("<uuid:article_id>/publish/", ArticlePublishWordPressView.as_view(), name="article-publish-wp"),
    path("<uuid:article_id>/publish-to/", ArticlePublishToTargetView.as_view(), name="article-publish-to"),
]
