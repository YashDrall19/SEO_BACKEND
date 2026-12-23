from django.urls import path

from seo_audit.views import (
    AdminEnquiryAuditReportView,
    AdminEnquiryAuditRunView,
    PublicSEOAuditView,
    SiteCrawlDetailView,
    SiteCrawlLatestView,
    SiteCrawlListView,
    SiteCrawlTriggerView,
)

app_name = "seo_audit"

urlpatterns = [
    path("crawls/", SiteCrawlListView.as_view(), name="crawl-list"),
    path("crawls/run/", SiteCrawlTriggerView.as_view(), name="crawl-trigger"),
    path("crawls/latest/", SiteCrawlLatestView.as_view(), name="crawl-latest"),
    path("crawls/<uuid:crawl_id>/", SiteCrawlDetailView.as_view(), name="crawl-detail"),
    path("public/", PublicSEOAuditView.as_view(), name="public-audit"),
    path(
        "admin/enquiries/<uuid:enquiry_id>/report/",
        AdminEnquiryAuditReportView.as_view(),
        name="admin-enquiry-report",
    ),
    path(
        "admin/enquiries/<uuid:enquiry_id>/report/pdf/",
        AdminEnquiryAuditReportView.as_view(pdf=True),
        name="admin-enquiry-pdf",
    ),
    path(
        "admin/enquiries/<uuid:enquiry_id>/detailed-report/",
        AdminEnquiryAuditReportView.as_view(detailed=True),
        name="superadmin-enquiry-report",
    ),
    path(
        "admin/enquiries/<uuid:enquiry_id>/detailed-report/pdf/",
        AdminEnquiryAuditReportView.as_view(detailed=True, pdf=True),
        name="superadmin-enquiry-pdf",
    ),
    path(
        "admin/enquiries/<uuid:enquiry_id>/run-report/",
        AdminEnquiryAuditRunView.as_view(),
        name="admin-enquiry-run-report",
    ),
]
