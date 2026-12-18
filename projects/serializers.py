from rest_framework import serializers

from projects.models import Project, ProjectMembership, ProjectMembershipRole


class ProjectSerializer(serializers.ModelSerializer):
    class Meta:
        model = Project
        fields = (
            "id",
            "name",
            "domain_url",
            "niche",
            "target_country",
            "target_language",
            "settings",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "is_active", "created_at", "updated_at")


class ProjectMembershipSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source="user.email", read_only=True)

    class Meta:
        model = ProjectMembership
        fields = ("id", "user_email", "role", "created_at")
        read_only_fields = fields


class ProjectMemberInviteSerializer(serializers.Serializer):
    email = serializers.EmailField()
    role = serializers.ChoiceField(
        choices=[ProjectMembershipRole.EDITOR, ProjectMembershipRole.VIEWER],
        default=ProjectMembershipRole.EDITOR,
    )
