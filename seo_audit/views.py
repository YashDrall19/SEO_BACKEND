from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from playwright.sync_api import Error as BrowserError
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdminRole, IsSuperAdminRole, IsVerifiedActiveUser
from analytics.models import Enquiry
from analytics.serializers import EnquiryAuditSummarySerializer
from projects.models import Project
from projects.selectors import get_active_project_for_user
from seo_audit.browser import render_pdf
from seo_audit.diagnostics import record
from seo_audit.enquiry_audit import enqueue_enquiry_audit
from seo_audit.models import EnquiryAuditReport, SiteCrawl, audit_is_stale
from seo_audit.report_details import saved_document
from seo_audit.scope import main_page_url
from seo_audit.serializers import (
    CrawlTriggerSerializer,
    PublicAuditSerializer,
    SiteCrawlSerializer,
)
from seo_audit.services import create_crawl_job, execute_crawl
from seo_audit.tasks import run_site_crawl_task


class SiteCrawlTriggerView(APIView):
    permission_classes = (IsVerifiedActiveUser,)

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
            return Response(
                {"url": ["Provide a URL or configure a domain_url on the project."]},
                status=400,
            )

        crawl = create_crawl_job(
            user=request.user, project=project, root_url=target_url
        )
        run_site_crawl_task.delay(str(crawl.id), str(request.user.id), str(project.id))
        crawl.refresh_from_db()
        return Response(
            SiteCrawlSerializer(crawl).data, status=status.HTTP_202_ACCEPTED
        )


class SiteCrawlListView(generics.ListAPIView):
    permission_classes = (IsVerifiedActiveUser,)
    serializer_class = SiteCrawlSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return SiteCrawl.objects.none()
        return SiteCrawl.objects.filter(
            Q(project__owner=self.request.user)
            | Q(project__memberships__user=self.request.user)
        ).distinct()


class SiteCrawlLatestView(APIView):
    permission_classes = (IsVerifiedActiveUser,)

    @extend_schema(responses={200: SiteCrawlSerializer})
    def get(self, request):
        project = get_active_project_for_user(
            request.user, explicit_project_id=request.query_params.get("project_id")
        )
        crawl = (
            SiteCrawl.objects.filter(project=project).prefetch_related("pages").first()
        )
        if not crawl:
            return Response(
                {"detail": "No crawls found for this project."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(SiteCrawlSerializer(crawl).data)


class SiteCrawlDetailView(APIView):
    permission_classes = (IsVerifiedActiveUser,)

    @extend_schema(responses={200: SiteCrawlSerializer})
    def get(self, request, crawl_id):
        qs = SiteCrawl.objects.filter(
            Q(project__owner=request.user) | Q(project__memberships__user=request.user)
        ).prefetch_related("pages")
        crawl = get_object_or_404(qs, id=crawl_id)
        return Response(SiteCrawlSerializer(crawl).data)


class PublicSEOAuditView(APIView):
    """Publicly accessible rate-limited SEO audit (strictly capped at 3 pages and SSRF-protected)."""

    permission_classes = (permissions.AllowAny,)
    authentication_classes = ()
    throttle_scope = "public_audit"

    @extend_schema(
        auth=[], request=PublicAuditSerializer, responses={200: SiteCrawlSerializer}
    )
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


class AdminAuditProjectsView(APIView):
    permission_classes = (IsAdminRole,)

    def get(self, request):
        projects = (
            Project.objects.filter(owner=request.user, is_active=True)
            .exclude(domain_url="")
            .filter(
                Q(google_connection__isnull=True)
                | Q(
                    google_connection__user=request.user,
                    google_connection__enquiry_audits=True,
                )
            )
            .select_related("google_connection")
        )
        return Response(
            [
                {
                    "id": p.id,
                    "name": p.name,
                    "domain_url": p.domain_url,
                    "connected": hasattr(p, "google_connection"),
                }
                for p in projects
            ]
        )


class AdminAuditHistoryView(APIView):
    permission_classes = (IsAdminRole,)

    def get(self, request, enquiry_id):
        reports = EnquiryAuditReport.objects.filter(enquiry_id=enquiry_id).order_by(
            "-created_at", "-id"
        )
        rows = reports.values(
            "id",
            "enquiry_id",
            "target_url",
            "provider",
            "status",
            "trigger",
            "created_at",
            "updated_at",
            "started_at",
            "completed_at",
            "google_summary",
        )
        for row in rows:
            row["retry_allowed"] = audit_is_stale(row["status"], row["updated_at"])
            row["target_url"] = main_page_url(row["target_url"])
        return Response(list(rows), headers={"Cache-Control": "private, no-store"})


def _document_response(report, document, *, pdf):
    if not document:
        return Response({"detail": "No report is available."}, status=409)
    if pdf:
        try:
            content = render_pdf(document)
        except BrowserError:
            with transaction.atomic():
                current = EnquiryAuditReport.objects.select_for_update().get(
                    pk=report.pk
                )
                record(
                    current.error_details,
                    "pdf",
                    "render_failed",
                    "Could not render the PDF.",
                )
                current.save(update_fields=["error_details"])
            return HttpResponse(status=503)
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = (
            f'attachment; filename="rankpilot-audit-{report.pk}.pdf"'
        )
    else:
        response = Response({"report_html": document})
    response["Cache-Control"] = "private, no-store"
    return response


class AdminEnquiryAuditReportView(APIView):
    permission_classes = (IsAdminRole,)
    pdf = False

    def get(self, request, enquiry_id, report_id=None):
        reports = EnquiryAuditReport.objects.select_related("crawl").filter(
            enquiry_id=enquiry_id
        )
        if report_id:
            report = get_object_or_404(reports, pk=report_id)
        else:
            report = reports.order_by("-created_at", "-id").first()
            if not report:
                raise Http404
        if report.status != "completed":
            return Response({"detail": "The audit is not complete."}, status=409)
        return _document_response(
            report,
            saved_document(
                report, detailed=IsSuperAdminRole().has_permission(request, self)
            ),
            pdf=self.pdf,
        )


class AdminEnquiryAuditRunView(APIView):
    permission_classes = (IsAdminRole,)

    def post(self, request, enquiry_id):
        enquiry = get_object_or_404(Enquiry, id=enquiry_id)
        if not enquiry.website:
            return Response(
                {"detail": "Enquiry does not include a website URL."}, status=400
            )
        report = enqueue_enquiry_audit(
            enquiry, trigger="admin", requested_by=request.user
        )
        report.refresh_from_db()
        return Response(EnquiryAuditSummarySerializer(report).data, status=202)
