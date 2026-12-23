"""Update layout observations on the existing crawl and rebuild its derived report."""

import httpx
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core.security.ssrf import SSRFProtectionError
from seo_audit.browser import PROFILES, device_inspector
from seo_audit.enquiry_crawler import (
    CrawlDeadline,
    Excluded,
    SiteUnavailable,
    WebsiteCrawler,
)
from seo_audit.models import EnquiryAuditReport
from seo_audit.report_generator import rebuild_saved_report
from seo_audit.scope import QueryRedirect, main_page_url, page_exclusion


class Command(BaseCommand):
    help = (
        "Measure missing responsive layouts from the public URLs of one saved report."
    )

    def add_arguments(self, parser):
        parser.add_argument("report_id")
        parser.add_argument(
            "--refresh-legacy",
            action="store_true",
            help="Also replace older measurements that lack inline-link context.",
        )

    def handle(self, report_id, **options):
        report = EnquiryAuditReport.objects.select_related("crawl").get(
            id=report_id, status="completed", crawl__isnull=False
        )
        pages = list(report.crawl.pages.order_by("created_at", "id"))
        changed = []
        with device_inspector() as inspector:
            if not inspector:
                raise CommandError("Device checks require Chromium.")
            crawler = WebsiteCrawler(report.crawl, lambda: None, inspector)
            for page in pages:
                if (
                    main_page_url(page.url) != page.url
                    or page_exclusion(page)
                    or not 200 <= page.http_status < 300
                    or all(
                        name in page.device_checks
                        and (
                            not options["refresh_legacy"]
                            or "targetCandidates" in page.device_checks[name]
                        )
                        for name in PROFILES
                    )
                ):
                    continue
                try:
                    resp, _ = crawler._get(page.url)
                    if (
                        resp.status_code != 200
                        or resp.final_url != page.url
                        or "html" not in resp.headers.get("content-type", "").lower()
                    ):
                        continue
                    checks = inspector.inspect(resp.text, page.url, crawler._load_css)
                    if any(name in checks for name in PROFILES):
                        page.device_checks.update(checks)
                        changed.append(page)
                except (CrawlDeadline, SiteUnavailable):
                    break
                except (
                    Excluded,
                    QueryRedirect,
                    SSRFProtectionError,
                    httpx.HTTPError,
                    OSError,
                    ValueError,
                ):
                    continue

        if changed:
            with transaction.atomic():
                locked = EnquiryAuditReport.objects.select_for_update().get(
                    pk=report.id,
                    crawl_id=report.crawl_id,
                    status="completed",
                    updated_at=report.updated_at,
                )
                report.crawl.pages.bulk_update(
                    changed, ["device_checks"], batch_size=50
                )
                rebuild_saved_report(locked, timezone.now().strftime("%d %b %Y, %H:%M"))
        self.stdout.write(
            f"Added layout measurements to {len(changed)} of {len(pages)} stored URLs."
        )
