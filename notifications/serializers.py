from rest_framework import serializers
from notifications.models import Notification


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ("id", "project_id", "channel", "event_type", "subject", "body", "status", "read_at", "sent_at", "created_at")
        read_only_fields = fields
