"""Upgrade saved reports from stored observations, without crawling or emailing."""

from django.core.management.base import BaseCommand
from django.db import transaction

from seo_audit.models import EnquiryAuditReport
from seo_audit.scope import REPORT_VERSION
from seo_audit.report_generator import rebuild_saved_report


class Command(BaseCommand):
    help = "Recalculate older completed audit reports from saved page measurements."

    def add_arguments(self, parser):
        parser.add_argument("--report-id")

    def handle(self, report_id=None, **options):
        reports = EnquiryAuditReport.objects.filter(
            status="completed", crawl__isnull=False
        )
        if report_id:
            reports = reports.filter(pk=report_id)
        count = 0
        for pk in reports.values_list("pk", flat=True):
            with transaction.atomic():
                report = reports.select_for_update().filter(pk=pk).first()
                if not report or report.report_json.get("report_version", 0) >= REPORT_VERSION:
                    continue
                if not report.crawl.pages.exists():
                    continue
                rebuild_saved_report(report)
                count += 1
        self.stdout.write(f"Rebuilt {count} audit reports from saved pages.")
