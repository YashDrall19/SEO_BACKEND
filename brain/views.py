from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsVerifiedActiveUser
from brain.models import BrainEntry, BrainEntryKind
from brain.serializers import BrainAskSerializer, BrainEntrySerializer, BrainNoteCreateSerializer
from brain.services import (
    answer_brain_question,
    delete_brain_entry,
    list_brain_entries,
)
from core.security.audit import record_audit_event
from projects.selectors import get_active_project_for_user


class BrainEntryListView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: BrainEntrySerializer(many=True)})
    def get(self, request):
        project = get_active_project_for_user(request.user, explicit_project_id=request.query_params.get("project_id"))
        entries = list_brain_entries(
            user=request.user,
            project=project,
            query=request.query_params.get("q", ""),
            kind=request.query_params.get("kind", ""),
        )
        return Response(BrainEntrySerializer(entries, many=True).data)


class BrainNoteCreateView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=BrainNoteCreateSerializer, responses={201: BrainEntrySerializer})
    def post(self, request):
        serializer = BrainNoteCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = get_active_project_for_user(
            request.user,
            explicit_project_id=serializer.validated_data.get("project_id"),
            require_write=True,
        )
        entry = BrainEntry.objects.create(
            user=request.user,
            project=project,
            kind=BrainEntryKind.NOTE,
            title=serializer.validated_data["title"],
            content=serializer.validated_data["content"],
            tags=serializer.validated_data.get("tags", []),
        )
        return Response(BrainEntrySerializer(entry).data, status=status.HTTP_201_CREATED)


class BrainAskView(APIView):
    permission_classes = [IsVerifiedActiveUser]
    throttle_scope = "brain_ask"

    @extend_schema(request=BrainAskSerializer, responses={200: dict})
    def post(self, request):
        serializer = BrainAskSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = get_active_project_for_user(
            request.user,
            explicit_project_id=serializer.validated_data.get("project_id"),
        )
        result = answer_brain_question(
            user=request.user,
            project=project,
            question=serializer.validated_data["question"],
        )
        return Response(result)


class BrainExportView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: dict})
    def get(self, request):
        project = get_active_project_for_user(request.user, explicit_project_id=request.query_params.get("project_id"))
        entries = list_brain_entries(user=request.user, project=project)
        record_audit_event(
            event_type="brain.exported",
            actor=request.user,
            project_id=project.id,
            resource_type="project",
            resource_id=project.id,
            request=request,
        )
        return Response({"project_id": str(project.id), "entries": BrainEntrySerializer(entries, many=True).data})


class BrainDeleteView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={204: None})
    def delete(self, request, entry_id):
        delete_brain_entry(user=request.user, entry_id=entry_id)
        return Response(status=status.HTTP_204_NO_CONTENT)
