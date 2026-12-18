from django.db.models import Q
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsVerifiedActiveUser
from projects.selectors import get_active_project_for_user
from seo_audit.models import SiteCrawl
from seo_audit.serializers import CrawlTriggerSerializer, PublicAuditSerializer, SiteCrawlSerializer
from seo_audit.services import create_crawl_job, execute_crawl
from seo_audit.tasks import run_site_crawl_task


class SiteCrawlTriggerView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=CrawlTriggerSerializer, responses={202: SiteCrawlSerializer})
    def post(self, request):
        serializer = CrawlTriggerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = get_active_project_for_user(
            request.user,
            explicit_project_id=serializer.validated_data.get("project_id"),
            require_write=True,
        )
        target_url = serializer.validated_data.get("url") or project.domain_url
        if not target_url:
            return Response({"url": ["Provide a URL or configure a domain_url on the project."]}, status=400)

        crawl = create_crawl_job(user=request.user, project=project, root_url=target_url)
        run_site_crawl_task.delay(str(crawl.id), str(request.user.id), str(project.id))
        crawl.refresh_from_db()
        return Response(SiteCrawlSerializer(crawl).data, status=status.HTTP_202_ACCEPTED)


class SiteCrawlListView(generics.ListAPIView):
    permission_classes = [IsVerifiedActiveUser]
    serializer_class = SiteCrawlSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return SiteCrawl.objects.none()
        return SiteCrawl.objects.filter(
            Q(project__owner=self.request.user) | Q(project__memberships__user=self.request.user)
        ).distinct()


class SiteCrawlLatestView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: SiteCrawlSerializer})
    def get(self, request):
        project = get_active_project_for_user(request.user, explicit_project_id=request.query_params.get("project_id"))
        crawl = SiteCrawl.objects.filter(project=project).prefetch_related("pages").first()
        if not crawl:
            return Response({"detail": "No crawls found for this project."}, status=status.HTTP_404_NOT_FOUND)
        return Response(SiteCrawlSerializer(crawl).data)


class SiteCrawlDetailView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: SiteCrawlSerializer})
    def get(self, request, crawl_id):
        qs = SiteCrawl.objects.filter(
            Q(project__owner=request.user) | Q(project__memberships__user=request.user)
        ).prefetch_related("pages")
        crawl = get_object_or_404(qs, id=crawl_id)
        return Response(SiteCrawlSerializer(crawl).data)


class PublicSEOAuditView(APIView):
    """Publicly accessible rate-limited SEO audit (strictly capped at 3 pages and SSRF-protected)."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_scope = "public_audit"

    @extend_schema(auth=[], request=PublicAuditSerializer, responses={200: SiteCrawlSerializer})
    def post(self, request):
        serializer = PublicAuditSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        crawl = create_crawl_job(
            user=None,
            project=None,
            root_url=serializer.validated_data["url"],
            max_pages=3,
            is_public=True,
        )
        execute_crawl(crawl, max_pages=3)
        crawl.refresh_from_db()
        return Response(SiteCrawlSerializer(crawl).data)
