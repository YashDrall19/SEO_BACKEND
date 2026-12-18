from django.db.models import Q
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsVerifiedActiveUser
from autopilot.models import WorkflowExecution, WorkflowStatus
from autopilot.serializers import (
    AutopilotDraftRequestSerializer,
    AutopilotKeywordsRequestSerializer,
    AutopilotPublishRequestSerializer,
    WorkflowExecutionSerializer,
)
from autopilot.services import (
    start_draft_workflow,
    start_keywords_workflow,
    start_publish_workflow,
)
from projects.selectors import get_active_project_for_user


class AutopilotKeywordsView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=AutopilotKeywordsRequestSerializer, responses={202: WorkflowExecutionSerializer})
    def post(self, request):
        serializer = AutopilotKeywordsRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = get_active_project_for_user(
            request.user,
            explicit_project_id=serializer.validated_data.get("project_id"),
            require_write=True,
        )
        wf = start_keywords_workflow(user=request.user, project=project, payload=serializer.validated_data)
        return Response(WorkflowExecutionSerializer(wf).data, status=status.HTTP_202_ACCEPTED)


class AutopilotDraftView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=AutopilotDraftRequestSerializer, responses={202: WorkflowExecutionSerializer})
    def post(self, request):
        serializer = AutopilotDraftRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = get_active_project_for_user(
            request.user,
            explicit_project_id=serializer.validated_data.get("project_id"),
            require_write=True,
        )
        wf = start_draft_workflow(user=request.user, project=project, payload=serializer.validated_data)
        return Response(WorkflowExecutionSerializer(wf).data, status=status.HTTP_202_ACCEPTED)


class AutopilotPublishView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=AutopilotPublishRequestSerializer, responses={202: WorkflowExecutionSerializer})
    def post(self, request):
        serializer = AutopilotPublishRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = get_active_project_for_user(
            request.user,
            explicit_project_id=serializer.validated_data.get("project_id"),
            require_write=True,
        )
        wf = start_publish_workflow(
            user=request.user,
            project=project,
            article_id=str(serializer.validated_data["article_id"]),
            target_id=str(serializer.validated_data["target_id"]),
        )
        return Response(WorkflowExecutionSerializer(wf).data, status=status.HTTP_202_ACCEPTED)


class AutopilotQueueView(generics.ListAPIView):
    permission_classes = [IsVerifiedActiveUser]
    serializer_class = WorkflowExecutionSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return WorkflowExecution.objects.none()
        return WorkflowExecution.objects.filter(
            Q(project__owner=self.request.user) | Q(project__memberships__user=self.request.user)
        ).distinct()


class WorkflowDetailView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: WorkflowExecutionSerializer})
    def get(self, request, workflow_id):
        qs = WorkflowExecution.objects.filter(
            Q(project__owner=request.user) | Q(project__memberships__user=request.user)
        ).distinct()
        wf = get_object_or_404(qs, id=workflow_id)
        return Response(WorkflowExecutionSerializer(wf).data)


class WorkflowCancelView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=None, responses={200: WorkflowExecutionSerializer})
    def post(self, request, workflow_id):
        qs = WorkflowExecution.objects.filter(
            Q(project__owner=request.user) | Q(project__memberships__user=request.user)
        ).distinct()
        wf = get_object_or_404(qs, id=workflow_id)
        if wf.status in (WorkflowStatus.QUEUED, WorkflowStatus.RUNNING):
            wf.status = WorkflowStatus.CANCELLED
            wf.save(update_fields=["status", "updated_at"])
        return Response(WorkflowExecutionSerializer(wf).data)
