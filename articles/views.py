from django.db.models import Q
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsVerifiedActiveUser
from articles.models import Article
from articles.serializers import (
    ArticleCreateSerializer,
    ArticleRatingSerializer,
    ArticleRefreshSerializer,
    ArticleSerializer,
    ArticleUpdateSerializer,
    ArticleVersionSerializer,
)
from articles.services import (
    create_manual_article,
    get_article_for_user,
    refresh_article,
    restore_article_version,
    run_article_quality_checks,
    update_article_content,
)
from projects.selectors import get_active_project_for_user


class ArticleListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsVerifiedActiveUser]
    serializer_class = ArticleSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Article.objects.none()
        return (
            Article.objects.filter(
                Q(project__owner=self.request.user) | Q(project__memberships__user=self.request.user)
            )
            .distinct()
            .order_by("-created_at")
        )

    @extend_schema(request=ArticleCreateSerializer, responses={201: ArticleSerializer})
    def create(self, request, *args, **kwargs):
        serializer = ArticleCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = get_active_project_for_user(
            request.user,
            explicit_project_id=serializer.validated_data.get("project_id"),
            require_write=True,
        )
        article = create_manual_article(
            user=request.user,
            project=project,
            keyword=serializer.validated_data["keyword"],
            title=serializer.validated_data["title"],
            meta_description=serializer.validated_data.get("meta_description", ""),
            body_markdown=serializer.validated_data.get("body_markdown", ""),
            faq=serializer.validated_data.get("faq", []),
            key_takeaways=serializer.validated_data.get("key_takeaways", []),
            experience_notes=serializer.validated_data.get("experience_notes", ""),
        )
        return Response(ArticleSerializer(article).data, status=status.HTTP_201_CREATED)


class ArticleDetailView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: ArticleSerializer})
    def get(self, request, article_id):
        article = get_article_for_user(request.user, article_id)
        return Response(ArticleSerializer(article).data)

    @extend_schema(request=ArticleUpdateSerializer, responses={200: ArticleSerializer})
    def patch(self, request, article_id):
        article = get_article_for_user(request.user, article_id)
        serializer = ArticleUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = update_article_content(article=article, actor=request.user, **serializer.validated_data)
        return Response(ArticleSerializer(updated).data)


class ArticleCheckView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=None, responses={200: dict})
    def post(self, request, article_id):
        article = get_article_for_user(request.user, article_id)
        report = run_article_quality_checks(article=article)
        return Response({"article_id": str(article.id), "quality_report": report})


class ArticleRatingView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=ArticleRatingSerializer, responses={200: ArticleSerializer})
    def post(self, request, article_id):
        article = get_article_for_user(request.user, article_id)
        serializer = ArticleRatingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        article.rating = serializer.validated_data["rating"]
        article.save(update_fields=["rating", "updated_at"])
        return Response(ArticleSerializer(article).data)


class ArticleVersionsView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: ArticleVersionSerializer(many=True)})
    def get(self, request, article_id):
        article = get_article_for_user(request.user, article_id)
        return Response(ArticleVersionSerializer(article.versions.all(), many=True).data)


class ArticleRestoreView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=None, responses={200: ArticleSerializer})
    def post(self, request, article_id, version_id):
        article = get_article_for_user(request.user, article_id)
        restored = restore_article_version(article=article, version_id=version_id, actor=request.user)
        return Response(ArticleSerializer(restored).data)


class ArticleRefreshView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=ArticleRefreshSerializer, responses={200: ArticleSerializer})
    def post(self, request, article_id):
        article = get_article_for_user(request.user, article_id)
        serializer = ArticleRefreshSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        refreshed = refresh_article(
            article=article,
            user=request.user,
            new_questions=serializer.validated_data.get("new_questions"),
        )
        return Response(ArticleSerializer(refreshed).data)
