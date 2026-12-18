from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from drf_spectacular.utils import extend_schema
from rest_framework import exceptions, generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsVerifiedActiveUser
from articles.serializers import ArticleSerializer
from articles.services import get_article_for_user
from core.security.ssrf import validate_public_url
from integrations.providers.wordpress import WordPressAdapter
from projects.selectors import get_active_project_for_user
from publishing.models import PublicationLog, PublishTarget, PublishTargetKind
from publishing.serializers import (
    ArticleApprovalSerializer,
    PublicationLogSerializer,
    PublishTargetCreateSerializer,
    PublishTargetSerializer,
    PublishToTargetSerializer,
    WordPressTestSerializer,
)
from publishing.services import (
    create_publish_target,
    get_target_for_user,
    process_article_approval,
    publish_article_to_target,
)


class ArticleApprovalView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=ArticleApprovalSerializer, responses={200: ArticleSerializer})
    def post(self, request, article_id):
        article = get_article_for_user(request.user, article_id)
        serializer = ArticleApprovalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = process_article_approval(
            article=article,
            actor=request.user,
            action=serializer.validated_data["action"],
            note=serializer.validated_data.get("note", ""),
            request=request,
        )
        return Response(ArticleSerializer(updated).data)


class ArticlePublishWordPressView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=PublishToTargetSerializer, responses={200: PublicationLogSerializer})
    def post(self, request, article_id):
        article = get_article_for_user(request.user, article_id)
        target_id = request.data.get("target_id")
        if target_id:
            target = get_target_for_user(request.user, target_id)
        else:
            target = PublishTarget.objects.filter(
                project=article.project, kind=PublishTargetKind.WORDPRESS, is_active=True
            ).first()
            if not target:
                return Response(
                    {"detail": "No active WordPress publish target configured for this project."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        log = publish_article_to_target(
            article=article,
            target=target,
            actor=request.user,
            wp_status=request.data.get("wp_status", "draft"),
            request=request,
        )
        return Response(PublicationLogSerializer(log).data)


class ArticlePublishToTargetView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=PublishToTargetSerializer, responses={200: PublicationLogSerializer})
    def post(self, request, article_id):
        article = get_article_for_user(request.user, article_id)
        serializer = PublishToTargetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = get_target_for_user(request.user, serializer.validated_data["target_id"])
        log = publish_article_to_target(
            article=article,
            target=target,
            actor=request.user,
            wp_status=serializer.validated_data.get("wp_status", "draft"),
            request=request,
        )
        return Response(PublicationLogSerializer(log).data)


class PublishTargetListCreateView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: PublishTargetSerializer(many=True)})
    def get(self, request):
        targets = PublishTarget.objects.filter(
            Q(project__owner=request.user) | Q(project__memberships__user=request.user),
            is_active=True,
        ).distinct()
        return Response(PublishTargetSerializer(targets, many=True).data)

    @extend_schema(request=PublishTargetCreateSerializer, responses={201: PublishTargetSerializer})
    def post(self, request):
        serializer = PublishTargetCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = get_active_project_for_user(
            request.user,
            explicit_project_id=serializer.validated_data.get("project_id"),
            require_write=True,
        )
        target, one_time_secret = create_publish_target(
            user=request.user,
            project=project,
            kind=serializer.validated_data["kind"],
            name=serializer.validated_data["name"],
            config=serializer.validated_data["config"],
            secret=serializer.validated_data.get("secret", ""),
            request=request,
        )
        data = PublishTargetSerializer(target).data
        if one_time_secret:
            data["webhook_secret"] = one_time_secret
        return Response(data, status=status.HTTP_201_CREATED)


class PublishTargetDeleteView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={204: None})
    def delete(self, request, target_id):
        target = get_target_for_user(request.user, target_id)
        target.is_active = False
        target.save(update_fields=["is_active", "updated_at"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class WordPressConnectionTestView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=WordPressTestSerializer, responses={200: dict})
    def post(self, request):
        serializer = WordPressTestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        site_url = serializer.validated_data["site_url"]
        try:
            validate_public_url(site_url, allow_http=False)
        except DjangoValidationError as exc:
            raise exceptions.ValidationError({"site_url": list(exc.messages)})
        res = WordPressAdapter().test_connection(
            site_url=site_url,
            username=serializer.validated_data["username"],
            app_password=serializer.validated_data["app_password"],
        )
        return Response(res)


class PublicationHistoryView(generics.ListAPIView):
    permission_classes = [IsVerifiedActiveUser]
    serializer_class = PublicationLogSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return PublicationLog.objects.none()
        return PublicationLog.objects.filter(
            Q(article__project__owner=self.request.user)
            | Q(article__project__memberships__user=self.request.user)
        ).distinct()
