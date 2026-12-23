"""Durable, database-only audit queue. The HTTP request never does crawl work."""

import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.security.ssrf import SSRFProtectionError
from seo_audit.enquiry_crawler import Excluded, SiteUnavailable, crawl_website
from seo_audit.models import (
    AuditReportStatus,
    CrawlStatus,
    EnquiryAuditReport,
    SiteCrawl,
)
from seo_audit.report_generator import build_enquiry_audit_report
from seo_audit.scope import main_page_url

logger = logging.getLogger(__name__)


@transaction.atomic
def enqueue_enquiry_audit(enquiry):
    """A single row represents the job and its eventual report."""
    report, created = EnquiryAuditReport.objects.select_for_update().get_or_create(
        enquiry=enquiry, defaults={"target_url": enquiry.website}
    )
    if not created and report.status in (
        AuditReportStatus.COMPLETED,
        AuditReportStatus.FAILED,
    ):
        report.target_url = enquiry.website
        report.status = AuditReportStatus.QUEUED
        report.error_message = ""
        report.overall_score = None
        report.technical_score = None
        report.onpage_score = None
        report.performance_score = None
        report.report_html = ""
        report.report_json = {}
        report.crawl = None
        report.save()
    return report


@transaction.atomic
def _claim(report_id):
    # Lock only while claiming. A crashed worker stops renewing its lease.
    expired = timezone.now() - timedelta(minutes=10)
    jobs = EnquiryAuditReport.objects.filter(
        Q(status=AuditReportStatus.QUEUED)
        | Q(status=AuditReportStatus.RUNNING, updated_at__lt=expired)
    )
    if report_id:
        jobs = jobs.filter(pk=report_id)
    report = (
        jobs.defer("report_html", "report_json")
        .select_for_update(skip_locked=True)
        .order_by("updated_at")
        .first()
    )
    if not report:
        return None
    if report.status == AuditReportStatus.RUNNING:
        SiteCrawl.objects.filter(pk=report.crawl_id, status=CrawlStatus.RUNNING).update(
            status=CrawlStatus.FAILED, error_message="Worker stopped responding."
        )
    report.crawl = SiteCrawl.objects.create(
        root_url=main_page_url(report.target_url), status=CrawlStatus.RUNNING
    )
    report.status = AuditReportStatus.RUNNING
    report.save(update_fields=["status", "crawl", "updated_at"])
    return report


def execute_enquiry_audit(report_id=None):
    report = _claim(report_id)
    if not report:
        return None

    # Matching the attempt's crawl ID prevents stale workers overwriting a retry.
    owned = EnquiryAuditReport.objects.filter(pk=report.pk, crawl_id=report.crawl_id)
    crawl = report.crawl

    def heartbeat():
        if not owned.update(updated_at=timezone.now()):
            raise RuntimeError("Audit cancelled or reassigned.")

    try:
        crawl_website(crawl, heartbeat)
        built = build_enquiry_audit_report(enquiry=report.enquiry, crawl=crawl)
        with transaction.atomic():
            if not owned.update(
                **built, status=AuditReportStatus.COMPLETED, updated_at=timezone.now()
            ):
                raise RuntimeError("Audit cancelled or reassigned.")
            crawl.status = CrawlStatus.COMPLETED
            crawl.seo_score = built["overall_score"]
            crawl.summary["seo_score"] = crawl.seo_score
            crawl.save(force_update=True)
    except Exception as exc:
        logger.warning("Enquiry audit %s failed (%s)", report.pk, type(exc).__name__)
        if isinstance(exc, SSRFProtectionError):
            error = "The website address was blocked by the public site checks."
        elif isinstance(exc, (Excluded, SiteUnavailable)):
            error = str(exc)[:250]
        elif isinstance(exc, ValueError) and str(exc).startswith("No accessible HTML pages"):
            error = "No accessible HTML pages. Check the website URL and crawl permissions."
        else:
            error = "The audit could not be completed. Please try again."
        with transaction.atomic():
            SiteCrawl.objects.filter(pk=crawl.pk).update(
                status=CrawlStatus.FAILED,
                error_message=error,
                updated_at=timezone.now(),
            )
            owned.update(
                status=AuditReportStatus.FAILED,
                error_message=error,
                updated_at=timezone.now(),
            )
    return owned.first()
