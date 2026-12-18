from django.db.models import Q
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsVerifiedActiveUser
from projects.selectors import get_active_project_for_user
from research.models import ResearchKind, ResearchRecord
from research.serializers import (
    GeoAuditRequestSerializer,
    KeywordResearchRequestSerializer,
    KeywordTopicRequestSerializer,
    ResearchRecordSerializer,
)
from research.services import (
    analyze_competitors,
    discover_keywords,
    generate_content_brief,
    generate_topic_ideas,
    run_geo_audit,
)


def _user_research_qs(user):
    return ResearchRecord.objects.filter(
        Q(project__owner=user) | Q(project__memberships__user=user)
    ).distinct()


class KeywordResearchView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: ResearchRecordSerializer(many=True)})
    def get(self, request):
        qs = _user_research_qs(request.user).filter(kind=ResearchKind.KEYWORDS)[:25]
        return Response(ResearchRecordSerializer(qs, many=True).data)

    @extend_schema(request=KeywordResearchRequestSerializer, responses={200: ResearchRecordSerializer})
    def post(self, request):
        serializer = KeywordResearchRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = get_active_project_for_user(
            request.user,
            explicit_project_id=serializer.validated_data.get("project_id"),
            require_write=True,
        )
        record = discover_keywords(
            user=request.user,
            project=project,
            topic=serializer.validated_data.get("topic", ""),
            country=serializer.validated_data.get("country") or None,
            language=serializer.validated_data.get("language") or None,
            use_cache=serializer.validated_data.get("use_cache", True),
        )
        return Response(ResearchRecordSerializer(record).data)


class CompetitorAnalyzeView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=KeywordTopicRequestSerializer, responses={200: ResearchRecordSerializer})
    def post(self, request):
        serializer = KeywordTopicRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = get_active_project_for_user(
            request.user,
            explicit_project_id=serializer.validated_data.get("project_id"),
            require_write=True,
        )
        record = analyze_competitors(
            user=request.user,
            project=project,
            keyword=serializer.validated_data["keyword"],
            country=serializer.validated_data.get("country", "us"),
            language=serializer.validated_data.get("language", "en"),
        )
        return Response(ResearchRecordSerializer(record).data)


class CompetitorLatestView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: ResearchRecordSerializer})
    def get(self, request):
        project = get_active_project_for_user(request.user, explicit_project_id=request.query_params.get("project_id"))
        rec = _user_research_qs(request.user).filter(project=project, kind=ResearchKind.COMPETITOR).first()
        if not rec:
            return Response({"detail": "No competitor analysis found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(ResearchRecordSerializer(rec).data)


class GeoAuditView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=GeoAuditRequestSerializer, responses={200: ResearchRecordSerializer})
    def post(self, request):
        serializer = GeoAuditRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = get_active_project_for_user(
            request.user,
            explicit_project_id=serializer.validated_data.get("project_id"),
            require_write=True,
        )
        record = run_geo_audit(
            user=request.user,
            project=project,
            topic=serializer.validated_data["topic"],
            brand_name=serializer.validated_data.get("brand_name", ""),
        )
        return Response(ResearchRecordSerializer(record).data)


class GeoHistoryView(generics.ListAPIView):
    permission_classes = [IsVerifiedActiveUser]
    serializer_class = ResearchRecordSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return ResearchRecord.objects.none()
        return _user_research_qs(self.request.user).filter(kind=ResearchKind.GEO_AUDIT)


class ContentBriefView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: ResearchRecordSerializer(many=True)})
    def get(self, request):
        qs = _user_research_qs(request.user).filter(kind=ResearchKind.BRIEF)[:25]
        return Response(ResearchRecordSerializer(qs, many=True).data)

    @extend_schema(request=KeywordTopicRequestSerializer, responses={201: ResearchRecordSerializer})
    def post(self, request):
        serializer = KeywordTopicRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = get_active_project_for_user(
            request.user,
            explicit_project_id=serializer.validated_data.get("project_id"),
            require_write=True,
        )
        record = generate_content_brief(
            user=request.user,
            project=project,
            keyword=serializer.validated_data["keyword"],
        )
        return Response(ResearchRecordSerializer(record).data, status=status.HTTP_201_CREATED)


class ContentIdeasView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=KeywordTopicRequestSerializer, responses={201: ResearchRecordSerializer})
    def post(self, request):
        serializer = KeywordTopicRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = get_active_project_for_user(
            request.user,
            explicit_project_id=serializer.validated_data.get("project_id"),
            require_write=True,
        )
        record = generate_topic_ideas(
            user=request.user,
            project=project,
            seed=serializer.validated_data["keyword"],
        )
        return Response(ResearchRecordSerializer(record).data, status=status.HTTP_201_CREATED)
