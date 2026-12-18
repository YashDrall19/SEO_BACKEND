from rest_framework import serializers
from brain.models import BrainEntry


class BrainEntrySerializer(serializers.ModelSerializer):
    class Meta:
        model = BrainEntry
        fields = ("id", "project", "kind", "title", "content", "tags", "source_ref", "metadata", "created_at")
        read_only_fields = fields


class BrainNoteCreateSerializer(serializers.Serializer):
    project_id = serializers.UUIDField(required=False)
    title = serializers.CharField(max_length=255)
    content = serializers.CharField()
    tags = serializers.ListField(child=serializers.CharField(max_length=50), required=False, default=list)


class BrainAskSerializer(serializers.Serializer):
    project_id = serializers.UUIDField(required=False)
    question = serializers.CharField(max_length=1000)
