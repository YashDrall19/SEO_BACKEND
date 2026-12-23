"""Discover and inspect public HTML on the submitted site for a private enquiry."""

from __future__ import annotations

import gzip
import io
import time
import zlib
from collections import deque
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from django.conf import settings
from lxml import etree

from core.security.ssrf import (
    SSRFProtectionError,
    ssrf_safe_request,
    validate_public_url,
)
from seo_audit.browser import device_inspector
from seo_audit.models import CrawledPage, SiteCrawl
from seo_audit.scope import REPORT_VERSION, QueryRedirect, check_page_redirect, main_page_url
from seo_audit.services import parse_html_seo_signals

BOT = "RankPilotBot"
MAX_SITEMAPS = 100
ASSETS = (
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".avif",
    ".pdf",
    ".zip",
    ".mp4",
    ".mp3",
    ".woff",
    ".woff2",
    ".css",
    ".js",
    ".mov",
    ".webm",
)


class CrawlDeadline(Exception):
    pass


class SiteUnavailable(Exception):
    pass


class Excluded(Exception):
    pass


def site_url(base, href):
    """Normalize links without merging distinct queries or trailing slash paths."""
    try:
        parsed = urlsplit(urljoin(base, href.strip()))
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or "@" in parsed.netloc
        ):
            return None
        if parsed.port not in (None, 443 if parsed.scheme == "https" else 80):
            return None
        host = parsed.hostname.lower().rstrip(".")
        if host.removeprefix("www.") != urlsplit(base).hostname.lower().rstrip(
            "."
        ).removeprefix("www."):
            return None
        host = f"[{host}]" if ":" in host else host
        url = parsed._replace(
            netloc=host, path=parsed.path or "/", fragment=""
        ).geturl()
        return url if len(url) <= 1000 else None
    except (ValueError, UnicodeError):
        return None


def sitemap_entries(content):
    if content.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(content)) as stream:
            content = stream.read(settings.MAX_CRAWL_RESPONSE_BYTES + 1)
            if len(content) > settings.MAX_CRAWL_RESPONSE_BYTES:
                raise ValueError("Sitemap too large")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    root = etree.fromstring(content, parser)
    kind = etree.QName(root).localname
    if kind not in ("sitemapindex", "urlset"):
        raise ValueError("Invalid sitemap")
    child = "sitemap" if kind == "sitemapindex" else "url"
    return kind, (
        node.text.strip()
        for node in root.iterfind(f"{{*}}{child}/{{*}}loc")
        if node.text
    )


class WebsiteCrawler:
    def __init__(self, crawl, heartbeat, inspector):
        self.inspector = inspector
        self.css_cache = {}
        self.crawl = crawl
        self.heartbeat = heartbeat
        self.deadline = time.monotonic() + settings.ENQUIRY_CRAWL_MAX_SECONDS
        self.next_request = 0
        self.delay = max(0, settings.ENQUIRY_CRAWL_DELAY)
        self.limit = max(1, settings.ENQUIRY_CRAWL_MAX_PAGES)
        self.pending = deque()
        self.discovered = set()
        self.visited = set()
        self.policies = {}
        self.robots = {"present": False, "sitemaps": []}
        self.sitemap = {"present": False, "url_count": 0, "files": []}
        self.reasons = set()
        self.findings = []
        self.redirects = {}
        self.headers = {}
        self.non_html = self.attempted = self.success = self.recorded = 0
        self.scored = self.total_ms = self.total_bytes = self.page_issues = 0

    def _save_progress(self):
        self.crawl.summary["report_version"] = REPORT_VERSION
        self.crawl.summary["progress"] = {
            "discovered": self.recorded + len(self.pending),
            "processed": self.recorded,
            "waiting": len(self.pending),
        }
        SiteCrawl.objects.filter(pk=self.crawl.pk).update(
            summary=self.crawl.summary, pages_crawled=self.recorded
        )

    def _pace(self):
        now = time.monotonic()
        if max(now, self.next_request) >= self.deadline:
            raise CrawlDeadline
        self.heartbeat()
        if self.next_request > now:
            time.sleep(self.next_request - now)
        self.next_request = time.monotonic() + self.delay

    def _scope(self, url):
        if not site_url(self.crawl.root_url, url):
            raise Excluded("Redirect outside the submitted site")

    def _check_access(self, url):
        self._scope(url)
        origin = urljoin(url, "/")
        if origin not in self.policies:
            self._pace()
            robots_url = urljoin(origin, "robots.txt")

            def check_robots_redirect(dest):
                self._scope(dest)
                if urlsplit(dest).path != "/robots.txt":
                    raise Excluded("Unexpected robots.txt redirect")
                self._pace()

            resp = ssrf_safe_request(
                "GET",
                robots_url,
                allow_http=True,
                allow_redirects=True,
                check_redirect=check_robots_redirect,
            )
            policy = RobotFileParser(robots_url)
            if resp.status_code == 200:
                self.robots["present"] = True
                policy.parse(resp.text.lstrip("\ufeff").splitlines())
                sources = policy.site_maps() or []
                if len(sources) > MAX_SITEMAPS:
                    self.reasons.add("sitemap limit")
                self.robots["sitemaps"].extend(
                    url for url in sources[:MAX_SITEMAPS] if len(url) <= 1000
                )
                self.delay = max(self.delay, policy.crawl_delay(BOT) or 0)
                if self.delay > 300:
                    raise SiteUnavailable(
                        "Site requests a crawl delay over five minutes"
                    )
                self.next_request = max(
                    self.next_request, time.monotonic() + self.delay
                )
            elif resp.status_code in (404, 410, 204):
                policy.allow_all = True
            else:
                raise SiteUnavailable(
                    f"Cannot establish robots.txt policy (HTTP {resp.status_code})"
                )
            self.policies[origin] = policy
        if not self.policies[origin].can_fetch(BOT, url):
            raise Excluded("Disallowed by robots.txt")
        self._pace()

    def _get(self, url, *, page=True):
        def check_destination(dest):
            if page:
                check_page_redirect(dest)
            self._check_access(dest)

        check_destination(url)
        start = time.monotonic()
        response = ssrf_safe_request(
            "GET",
            url,
            allow_http=True,
            allow_redirects=True,
            check_redirect=check_destination,
            max_redirects=5,
        )
        if response.status_code == 429:
            raise SiteUnavailable("Site rate limited the crawl (HTTP 429)")
        return response, round((time.monotonic() - start) * 1000)

    def _add(self, base, href):
        url = site_url(base, main_page_url(href))
        if (
            not url
            or url in self.discovered
            or urlsplit(url).path.lower().endswith(ASSETS)
        ):
            return
        if len(self.discovered) >= 2 * self.limit:
            self.reasons.add("discovery limit")
            return
        self.discovered.add(url)
        self.pending.append(url)

    def _sitemaps(self, root):
        sources = self.robots["sitemaps"] or ["/sitemap.xml"]
        queue = deque(sources)
        seen = set()
        while queue:
            url = site_url(root, queue.popleft())
            if not url:
                self.reasons.add("out-of-scope sitemap")
                continue
            if url in seen:
                continue
            if len(seen) >= MAX_SITEMAPS:
                self.reasons.add("sitemap limit")
                break
            seen.add(url)
            try:
                resp, _ = self._get(url, page=False)
                if resp.status_code in (404, 410) and not self.robots["sitemaps"]:
                    continue
                if resp.status_code != 200:
                    raise ValueError(f"HTTP {resp.status_code}")
                kind, entries = sitemap_entries(resp.content)
                self.sitemap["present"] = True
                self.sitemap["files"].append(url)
                for entry in entries:
                    if kind == "sitemapindex":
                        if len(queue) < MAX_SITEMAPS:
                            queue.append(entry)
                        else:
                            self.reasons.add("sitemap limit")
                    else:
                        self.sitemap["url_count"] += 1
                        self._add(root, entry)
            except (
                ValueError,
                OSError,
                EOFError,
                zlib.error,
                etree.XMLSyntaxError,
                SSRFProtectionError,
                httpx.HTTPError,
                Excluded,
            ) as exc:
                self.reasons.add("sitemap unavailable")
                self.findings.append({"url": url, "issue": f"Sitemap unavailable ({type(exc).__name__})"})

    def _load_css(self, base, href):
        url = site_url(self.crawl.root_url, urljoin(base, href))
        if not url:
            return None
        if url in self.css_cache:
            return self.css_cache[url]
        if len(self.css_cache) >= 80:
            return None
        self.css_cache[url] = None
        try:
            resp, _ = self._get(url, page=False)
            if (
                resp.status_code == 200
                and len(resp.content) <= 512 * 1024
                and resp.headers.get("content-type", "").split(";")[0].lower()
                == "text/css"
            ):
                self.css_cache[url] = resp.text
        except (SSRFProtectionError, httpx.HTTPError, OSError, ValueError, Excluded):
            pass
        return self.css_cache[url]

    def _inspect(self, url):
        self.attempted += 1
        try:
            resp, elapsed = self._get(url)
        except QueryRedirect as redirect:
            # The clean destination goes through normal site, robots and dedup checks.
            self._add(url, redirect.destination)
            return
        except Excluded:
            if self.attempted == 1:
                raise
            return
        except (SSRFProtectionError, httpx.HTTPError, OSError, ValueError) as exc:
            issue = f"Fetch failed: {type(exc).__name__}"
            self.reasons.add("fetch errors")
            self.findings.append({"url": url, "issue": issue})
            self.recorded += 1
            CrawledPage.objects.create(
                crawl=self.crawl, url=url, http_status=0, issues=[issue]
            )
            return

        final = site_url(url, resp.final_url)
        if not final:
            raise Excluded("Invalid destination")
        if url != final:
            self.redirects[url] = final
        if final in self.visited:
            return
        self.visited.add(final)
        if "landing_url" not in self.crawl.summary:
            self.crawl.summary["landing_url"] = final
            self._add(final, "/")
        if not 200 <= resp.status_code < 300:
            issue = f"HTTP status {resp.status_code}"
            self.findings.append({"url": final, "issue": issue})
            self.recorded += 1
            CrawledPage.objects.create(
                crawl=self.crawl,
                url=final,
                http_status=resp.status_code,
                response_time_ms=elapsed,
                page_size_bytes=len(resp.content),
                issues=[issue],
            )
            if resp.status_code >= 500 or resp.status_code in (401, 403):
                self.reasons.add("inaccessible pages")
            return

        mime = (
            resp.headers.get("content-type", "text/html").split(";")[0].strip().lower()
        )
        if mime not in ("text/html", "application/xhtml+xml"):
            self.non_html += 1
            return
        self.success += 1
        signals = parse_html_seo_signals(
            final,
            resp.status_code,
            resp.text,
            response_time_ms=elapsed,
            page_size_bytes=len(resp.content),
            skip_excluded=True,
            robots_header=resp.headers.get("x-robots-tag", ""),
        )
        if signals is None:
            return
        if not self.headers:
            self.headers = {
                "hsts": "strict-transport-security" in resp.headers,
                "csp": "content-security-policy" in resp.headers,
                "x_content_type_options": "x-content-type-options" in resp.headers,
                "x_frame_options": "x-frame-options" in resp.headers,
                "compression": resp.headers.get("content-encoding", "").lower()
                in ("gzip", "br", "deflate", "zstd"),
            }
        for link in signals.pop("internal_links"):
            self._add(final, link)
        if self.inspector:
            try:
                signals["device_checks"] = self.inspector.inspect(
                    resp.text, final, self._load_css
                )
            except (ValueError, UnicodeError):
                signals["device_checks"] = {}
        CrawledPage.objects.create(
            crawl=self.crawl, url=final, http_status=resp.status_code, **signals
        )
        self.recorded += 1
        self.scored += 1
        self.page_issues += len(signals["issues"])
        self.total_ms += elapsed
        self.total_bytes += len(resp.content)

    def run(self):
        root = main_page_url(self.crawl.root_url)
        validate_public_url(root, allow_http=True)
        start = site_url(root, root)
        if not start:
            raise ValueError("Invalid site URL")
        self._add(start, start)
        self._add(start, "/")
        try:
            while self.pending:
                url = self.pending.popleft()
                if url in self.visited:
                    continue
                if self.attempted >= self.limit:
                    self.reasons.add("page limit")
                    break
                self._inspect(url)
                self.visited.add(url)
                self._save_progress()
                if self.attempted == 1:
                    self._sitemaps(self.crawl.summary.get("landing_url", start))
                    self._save_progress()
        except CrawlDeadline:
            self.reasons.add("time limit")
        except (Excluded, SiteUnavailable) as exc:
            if not self.success:
                raise
            self.reasons.add(str(exc))
        if not self.success:
            raise ValueError(
                "No accessible HTML pages. "
                + (self.findings[0]["issue"] if self.findings else "")
            )
        for present, label in [
            (self.robots["present"], "robots.txt"),
            (self.sitemap["present"], "XML sitemap"),
        ]:
            if not present:
                self.findings.append({"url": root, "issue": f"{label} not found"})
        self.crawl.robots_txt_data = self.robots
        self.crawl.sitemap_data = self.sitemap
        self.crawl.pages_crawled = self.recorded
        self.crawl.findings = self.findings
        self.crawl.summary.update(
            {
                "pages_crawled": self.crawl.pages_crawled,
                "html_pages": self.scored,
                "scored_pages": self.scored,
                "coverage": "partial" if self.reasons else "complete",
                "limitations": sorted(self.reasons),
                "non_html": self.non_html,
                "redirects": self.redirects,
                "total_issues": len(self.findings) + self.page_issues,
                "avg_response_time_ms": round(self.total_ms / max(1, self.scored)),
                "avg_page_size_bytes": round(self.total_bytes / max(1, self.scored)),
                "security_headers": self.headers,
            }
        )


def crawl_website(crawl, heartbeat):
    with device_inspector() as inspector:
        WebsiteCrawler(crawl, heartbeat, inspector).run()
