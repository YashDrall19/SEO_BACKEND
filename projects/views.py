from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsVerifiedActiveUser
from core.security.audit import record_audit_event
from projects.models import Project, ProjectMembership
from projects.permissions import IsProjectMemberOrOwner
from projects.selectors import get_accessible_projects, get_project_for_user
from projects.serializers import (
    ProjectMemberInviteSerializer,
    ProjectMembershipSerializer,
    ProjectSerializer,
)
from projects.services import add_project_member, create_project, switch_active_project


class ProjectListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsVerifiedActiveUser]
    serializer_class = ProjectSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Project.objects.none()
        return get_accessible_projects(self.request.user)

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = create_project(
            user=request.user,
            name=serializer.validated_data["name"],
            domain_url=serializer.validated_data.get("domain_url", ""),
            niche=serializer.validated_data.get("niche", ""),
            target_country=serializer.validated_data.get("target_country", "us"),
            target_language=serializer.validated_data.get("target_language", "en"),
            project_settings=serializer.validated_data.get("settings", {}),
            request=request,
        )
        return Response(ProjectSerializer(project).data, status=status.HTTP_201_CREATED)


class ProjectDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsVerifiedActiveUser, IsProjectMemberOrOwner]
    serializer_class = ProjectSerializer
    lookup_url_kwarg = "project_id"

    def get_object(self):
        require_write = self.request.method not in ("GET", "HEAD", "OPTIONS")
        return get_project_for_user(
            self.request.user,
            self.kwargs["project_id"],
            require_write=require_write,
            require_owner=self.request.method == "DELETE",
        )

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])
        record_audit_event(
            event_type="project.deactivated",
            actor=self.request.user,
            project_id=instance.id,
            resource_type="project",
            resource_id=instance.id,
            request=self.request,
        )


class ProjectSwitchView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=None, responses={200: ProjectSerializer})
    def post(self, request, project_id):
        project = switch_active_project(user=request.user, project_id=project_id, request=request)
        return Response({"active_project_id": str(project.id), "project": ProjectSerializer(project).data})


class ProjectMemberListCreateView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: ProjectMembershipSerializer(many=True)})
    def get(self, request, project_id):
        project = get_project_for_user(request.user, project_id)
        members = ProjectMembership.objects.filter(project=project).select_related("user")
        return Response(ProjectMembershipSerializer(members, many=True).data)

    @extend_schema(request=ProjectMemberInviteSerializer, responses={201: ProjectMembershipSerializer})
    def post(self, request, project_id):
        project = get_project_for_user(request.user, project_id, require_owner=True)
        serializer = ProjectMemberInviteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership = add_project_member(
            actor=request.user,
            project=project,
            member_email=serializer.validated_data["email"],
            role=serializer.validated_data["role"],
            request=request,
        )
        return Response(ProjectMembershipSerializer(membership).data, status=status.HTTP_201_CREATED)


class ProjectMemberDeleteView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={204: None})
    def delete(self, request, project_id, member_id):
        project = get_project_for_user(request.user, project_id, require_owner=True)
        membership = get_object_or_404(ProjectMembership, id=member_id, project=project)
        if membership.user_id == project.owner_id:
            return Response({"detail": "Cannot remove project owner."}, status=status.HTTP_400_BAD_REQUEST)
        membership.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
