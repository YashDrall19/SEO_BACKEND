"""Browser rendering of offline snapshots and trusted, escaped report templates."""

import logging
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from django.conf import settings
from playwright.sync_api import Error, sync_playwright

logger = logging.getLogger(__name__)
PROFILES = {"Mobile": (390, 844), "Desktop": (1440, 900)}
MEASURE = Path(__file__).with_name("measure.js").read_text(encoding="utf-8")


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


class DeviceInspector:
    """Reuse two isolated viewports for one crawl. No browser network access."""

    def __init__(self, pool, browser):
        self.pool = pool
        self.pages = {}
        for device, (width, height) in PROFILES.items():
            page = browser.new_page(
                viewport={"width": width, "height": height},
                is_mobile=device == "Mobile",
                has_touch=device == "Mobile",
                java_script_enabled=False,
                service_workers="block",
                offline=True,
                reduced_motion="reduce",
            )
            page.route("**/*", lambda route: route.abort())
            page.set_default_timeout(7000)
            self.pages[device] = page

    def inspect(self, html, url, load_css):
        soup = BeautifulSoup(html, "lxml")
        base = soup.find("base", href=True)
        try:
            base_url = urljoin(url, base["href"]) if base else url
        except ValueError:
            base_url = url
        # Keep the browser fully offline. Only the crawler can request same-site CSS.
        skipped = count = 0
        for link in soup.select('link[rel~="stylesheet" i][href]'):
            count += 1
            css = load_css(base_url, link["href"]) if count <= 16 else None
            if css is None:
                skipped += 1
                continue
            style = soup.new_tag("style")
            if link.get("media"):
                style["media"] = link["media"]
            style.string = css.replace("</", "<\\/")
            link.replace_with(style)
        for tag in soup.select("script,link,base,meta[http-equiv],iframe,object,embed"):
            tag.decompose()
        document = (
            '<!doctype html><meta http-equiv="Content-Security-Policy" '
            "content=\"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'\">"
            + str(soup)
        )
        return self.pool.submit(self._measure, document, skipped).result()

    def _measure(self, document, skipped):
        results = {"styles_skipped": skipped}
        for name, page in self.pages.items():
            try:
                page.set_content(document, wait_until="domcontentloaded")
                results[name] = page.evaluate(MEASURE)
            except Error:
                logger.warning("Unable to measure %s viewport", name)
        return results


@contextmanager
def device_inspector():
    if not settings.AUDIT_DEVICE_CHECKS:
        yield None
        return
    # Playwright owns an event loop. Keep all browser calls on one thread,
    # leaving the crawler's synchronous database connection on its own thread.
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="audit-browser") as pool:
        stack = ExitStack()

        def start():
            return DeviceInspector(pool, stack.enter_context(chromium()))

        try:
            try:
                inspector = pool.submit(start).result()
            except Error:
                logger.exception(
                    "Device checks unavailable. Verify the Chromium installation."
                )
                inspector = None
            yield inspector
        finally:
            pool.submit(stack.close).result()
