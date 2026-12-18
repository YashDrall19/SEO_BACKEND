from django.urls import path

from publishing.views import (
    PublicationHistoryView,
    PublishTargetDeleteView,
    PublishTargetListCreateView,
    WordPressConnectionTestView,
)

app_name = "publishing"

urlpatterns = [
    path("targets/", PublishTargetListCreateView.as_view(), name="target-list-create"),
    path("targets/<uuid:target_id>/", PublishTargetDeleteView.as_view(), name="target-delete"),
    path("wordpress/test/", WordPressConnectionTestView.as_view(), name="wordpress-test"),
    path("history/", PublicationHistoryView.as_view(), name="publication-history"),
]
