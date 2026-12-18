from django.urls import path

from autopilot.views import (
    AutopilotDraftView,
    AutopilotKeywordsView,
    AutopilotPublishView,
    AutopilotQueueView,
    WorkflowCancelView,
    WorkflowDetailView,
)

app_name = "autopilot"

urlpatterns = [
    path("keywords/", AutopilotKeywordsView.as_view(), name="autopilot-keywords"),
    path("draft/", AutopilotDraftView.as_view(), name="autopilot-draft"),
    path("publish/", AutopilotPublishView.as_view(), name="autopilot-publish"),
    path("queue/", AutopilotQueueView.as_view(), name="autopilot-queue"),
    path("workflows/<uuid:workflow_id>/", WorkflowDetailView.as_view(), name="workflow-detail"),
    path("workflows/<uuid:workflow_id>/cancel/", WorkflowCancelView.as_view(), name="workflow-cancel"),
]
