from django.urls import path
from notifications.views import NotificationListView, NotificationMarkReadView

app_name = "notifications"

urlpatterns = [
    path("", NotificationListView.as_view(), name="notification-list"),
    path("<uuid:notification_id>/read/", NotificationMarkReadView.as_view(), name="notification-read"),
]
