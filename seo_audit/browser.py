"""Render stored reports in an offline Chromium context."""

import sys
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings
from playwright.sync_api import sync_playwright

PROFILES = {"Mobile": (390, 844), "Desktop": (1440, 900)}


@contextmanager
def chromium():
    with sync_playwright() as playwright:
        channel = getattr(settings, "AUDIT_BROWSER_CHANNEL", "") or None
        if (
            not channel
            and sys.platform == "darwin"
            and Path("/Applications/Google Chrome.app").exists()
        ):
            channel = "chrome"
        browser = playwright.chromium.launch(channel=channel, chromium_sandbox=True)
        try:
            yield browser
        finally:
            browser.close()


def render_pdf(document):
    with chromium() as browser:
        page = browser.new_page(
            java_script_enabled=False, offline=True, service_workers="block"
        )
        page.route("**/*", lambda route: route.abort())
        page.set_content(document, wait_until="domcontentloaded")
        return page.pdf(
            format="A4",
            print_background=True,
            display_header_footer=True,
            margin={"top": "14mm", "right": "13mm", "bottom": "17mm", "left": "13mm"},
            header_template="<span></span>",
            footer_template=(
                '<div style="width:100%;padding:0 13mm;font:9px Arial;color:#635d57">'
                "RankPilot &nbsp; / &nbsp; Website audit"
                '<span style="float:right"><span class="pageNumber"></span> / '
                '<span class="totalPages"></span></span></div>'
            ),
        )
