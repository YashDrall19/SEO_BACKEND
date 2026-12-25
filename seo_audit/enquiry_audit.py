"""Dispatch Google audits after commit, locally in development and via Celery in production."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from urllib.parse import urlsplit

import httpx
from django.conf import settings
from django.db import connections, transaction
from django.utils import timezone

from analytics.models import Enquiry
from core.security.ssrf import SSRFProtectionError, validate_public_url
from seo_audit.diagnostics import measurements, record
from seo_audit.google_client import GoogleError, pagespeed, search_console
from seo_audit.google_report import dashboard_summary, google_document, report_data
from seo_audit.models import AuditReportStatus, EnquiryAuditReport, GoogleAuditRun
from seo_audit.scope import main_page_url

_local_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="dev-google-audit")


def _run_locally(report_id):
    try:
        execute_enquiry_audit(report_id)
    finally:
        connections.close_all()


def _dispatch(report_id):
    from seo_audit.tasks import run_enquiry_audit_task

    try:
        if settings.APP_ENV == "development":
            _local_pool.submit(_run_locally, report_id)
        else:
            run_enquiry_audit_task.delay(str(report_id))
    except Exception:  # noqa: BLE001 - dispatch can fail in either execution backend
        details = {}
        record(
            details, "worker", "dispatch_failed", "Could not start the Google audit."
        )
        now = timezone.now()
        EnquiryAuditReport.objects.filter(
            pk=report_id, status=AuditReportStatus.QUEUED
        ).update(
            status=AuditReportStatus.FAILED,
            completed_at=now,
            updated_at=now,
            error_details=details,
            google_summary={},
        )


@transaction.atomic
def enqueue_enquiry_audit(enquiry, *, trigger="automatic", requested_by=None):
    # Serialize concurrent clicks on the same enquiry. Never rewrite an earlier report.
    enquiry = Enquiry.objects.select_for_update().get(pk=enquiry.pk)
    active = enquiry.audit_reports.filter(status__in=["queued", "running"]).first()
    if active:
        if not active.retry_allowed:
            return active
        active.status = AuditReportStatus.FAILED
        active.google_summary = {}
        active.completed_at = timezone.now()
        record(active.error_details, "worker", "stale", "The audit stopped responding.")
        active.save(
            update_fields=[
                "status",
                "google_summary",
                "completed_at",
                "error_details",
                "updated_at",
            ]
        )
    report = EnquiryAuditReport.objects.create(
        enquiry=enquiry,
        target_url=enquiry.website,
        trigger=trigger,
        requested_by=requested_by,
    )
    transaction.on_commit(lambda: _dispatch(report.pk))
    return report


@transaction.atomic
def _claim(report_id, *, redelivered=False):
    report = (
        EnquiryAuditReport.objects.select_for_update()
        .filter(pk=report_id, provider="google")
        .first()
    )
    if not report:
        return None
    if report.status != AuditReportStatus.QUEUED:
        if report.status != AuditReportStatus.RUNNING:
            return None
        if not redelivered and not report.retry_allowed:
            return None
    clean = main_page_url(report.target_url)
    if not urlsplit(clean).path:
        clean += "/"
    run = GoogleAuditRun.objects.create(report=report, url=clean)
    report.attempt_id = run.pk
    report.started_at = report.started_at or timezone.now()
    report.status = AuditReportStatus.RUNNING
    report.google_summary = {"stage": "validating"}
    report.save(
        update_fields=[
            "attempt_id",
            "started_at",
            "status",
            "google_summary",
            "updated_at",
        ]
    )
    return report


def execute_enquiry_audit(report_id, *, redelivered=False):
    # Reserve time to persist the report before the production worker's soft limit.
    deadline = monotonic() + settings.CELERY_TASK_SOFT_TIME_LIMIT - 20
    report = _claim(report_id, redelivered=redelivered)
    if not report:
        return None
    # Each lease writes only to its own snapshot. A stale worker cannot publish it.
    owned = EnquiryAuditReport.objects.filter(
        pk=report.pk, attempt_id=report.attempt_id, status=AuditReportStatus.RUNNING
    )
    details = report.error_details
    try:
        run = report.google_runs.get(pk=report.attempt_id)
        validate_public_url(run.url, allow_http=True)
        with httpx.Client(trust_env=False, follow_redirects=False) as client:
            # Give both devices a first attempt before retrying a failed one.
            pending = deque(
                (source, None) for source in ("search_console", "mobile", "desktop")
            )
            while pending:
                source, retry_at = pending.popleft()
                if retry_at is not None:
                    if deadline - max(retry_at, monotonic()) < 30:
                        continue
                    sleep(max(0, retry_at - monotonic()))
                if not owned.update(
                    google_summary={"stage": source}, updated_at=timezone.now()
                ):
                    return None
                try:
                    raw = (
                        search_console(client, run.url, details)
                        if source == "search_console"
                        else pagespeed(
                            client,
                            run.url,
                            source,
                            timeout=max(1, min(180, deadline - monotonic())),
                        )
                    )
                    result = measurements(raw, details, source)
                    setattr(run, source, result)
                    # Validate each source before combining it with the others.
                    report_data(run)
                except Exception as exc:  # noqa: BLE001 - isolate independent providers
                    if isinstance(exc, GoogleError):
                        record(details, source, exc.code, str(exc))
                        if (
                            source != "search_console"
                            and retry_at is None
                            and exc.retry_after is not None
                        ):
                            pending.append((source, monotonic() + exc.retry_after))
                    else:
                        record(
                            details,
                            source,
                            "invalid_result",
                            "Could not process this source.",
                        )
                    setattr(run, source, {})
                run.save(update_fields=[source, "updated_at"])
                if not owned.update(error_details=details, updated_at=timezone.now()):
                    return None

        available = bool(run.search_console or run.mobile or run.desktop)
        data = report_data(run) if available else {}
        owned.update(
            report_json=data,
            report_html=google_document(data, allow_private=True) if available else "",
            google_summary=dashboard_summary(data) if available else {},
            completed_at=timezone.now(),
            status=AuditReportStatus.COMPLETED
            if available
            else AuditReportStatus.FAILED,
            error_details=details,
            updated_at=timezone.now(),
        )
    except Exception as exc:  # noqa: BLE001 - only persist fixed failure descriptions
        if isinstance(exc, SSRFProtectionError):
            record(
                details,
                "validation",
                "blocked_url",
                "The website address failed public site checks.",
            )
        else:
            record(
                details,
                "worker",
                "processing_failed",
                "Could not finish processing the audit.",
            )
        owned.update(
            completed_at=timezone.now(),
            status=AuditReportStatus.FAILED,
            google_summary={},
            error_details=details,
            updated_at=timezone.now(),
        )
    return EnquiryAuditReport.objects.filter(
        pk=report.pk, attempt_id=report.attempt_id
    ).first()
