"""SSRF-safe HTML crawler, technical SEO analyzer, and extensible fetcher interface."""

from __future__ import annotations

import json
import re
from collections import deque
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import exceptions

from core.security.audit import record_audit_event
from core.security.ssrf import SSRFProtectionError, ssrf_safe_request, validate_public_url
from seo_audit.models import CrawlStatus, CrawledPage, SiteCrawl


@dataclass(frozen=True)
class FetchedPage:
    url: str
    status_code: int
    html: str


class BasePageFetcher(Protocol):
    """Extensible interface so JS-rendering fetchers can replace PlainHTMLFetcher later."""

    def fetch(self, url: str) -> FetchedPage: ...


class PlainHTMLFetcher:
    def __init__(self, *, allow_http: bool = False) -> None:
        self.allow_http = allow_http

    def fetch(self, url: str) -> FetchedPage:
        resp = ssrf_safe_request(
            "GET",
            url,
            allow_http=self.allow_http,
            allow_redirects=True,
            max_redirects=3,
        )
        return FetchedPage(url=resp.final_url, status_code=resp.status_code, html=resp.text)


def parse_html_seo_signals(url: str, status_code: int, html: str) -> dict:
    soup = BeautifulSoup(html or "", "lxml")
    title = soup.title.string.strip()[:500] if soup.title and soup.title.string else ""
    meta_tag = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    meta_desc = (meta_tag.get("content") or "").strip() if meta_tag else ""

    h1_tags = [h.get_text(" ", strip=True) for h in soup.find_all("h1")]
    h2_tags = [h.get_text(" ", strip=True) for h in soup.find_all("h2")]
    h3_tags = [h.get_text(" ", strip=True) for h in soup.find_all("h3")]

    body_text = soup.get_text(" ", strip=True)
    word_count = len(body_text.split())

    schema_types: list[str] = []
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            payload = json.loads(script.string or "{}")
            items = payload if isinstance(payload, list) else [payload]
            for item in items:
                if isinstance(item, dict) and "@type" in item:
                    t = item["@type"]
                    schema_types.extend(t if isinstance(t, list) else [str(t)])
        except Exception:
            continue

    issues: list[str] = []
    if status_code >= 400 or status_code == 0:
        issues.append(f"HTTP status {status_code}")
    if not title:
        issues.append("Missing <title> tag")
    elif len(title) > 65:
        issues.append("Title exceeds 65 characters")
    if not meta_desc:
        issues.append("Missing meta description")
    elif len(meta_desc) > 160:
        issues.append("Meta description exceeds 160 characters")
    if not h1_tags:
        issues.append("Missing H1 heading")
    elif len(h1_tags) > 1:
        issues.append("Multiple H1 headings detected")
    if word_count < 300:
        issues.append("Thin content (< 300 words)")

    links: list[str] = []
    base_host = urlsplit(url).netloc.lower()
    for a in soup.find_all("a", href=True):
        href = urljoin(url, a["href"]).split("#")[0]
        parsed = urlsplit(href)
        if parsed.scheme in ("http", "https") and parsed.netloc.lower() == base_host:
            links.append(href)

    return {
        "title": title,
        "meta_description": meta_desc,
        "h1": h1_tags[0][:500] if h1_tags else "",
        "headings": {"h1": h1_tags[:5], "h2": h2_tags[:15], "h3": h3_tags[:15]},
        "word_count": word_count,
        "schema_types": sorted(set(schema_types)),
        "issues": issues,
        "internal_links": links,
    }


def _check_robots_and_sitemap(root_url: str, *, allow_http: bool) -> tuple[dict, dict]:
    parsed = urlsplit(root_url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    robots_data = {"present": False, "sitemaps": []}
    sitemap_data = {"present": False, "url_count": 0}

    try:
        r_resp = ssrf_safe_request("GET", f"{base}/robots.txt", allow_http=allow_http, allow_redirects=False)
        if r_resp.status_code == 200:
            robots_data["present"] = True
            sitemaps = [
                line.split(":", 1)[1].strip()
                for line in r_resp.text.splitlines()
                if line.lower().startswith("sitemap:")
            ]
            robots_data["sitemaps"] = sitemaps[:5]
    except Exception:
        pass

    sitemap_url = robots_data["sitemaps"][0] if robots_data["sitemaps"] else f"{base}/sitemap.xml"
    try:
        s_resp = ssrf_safe_request("GET", sitemap_url, allow_http=allow_http, allow_redirects=False)
        if s_resp.status_code == 200 and "<urlset" in s_resp.text.lower() or "<sitemapindex" in s_resp.text.lower():
            sitemap_data["present"] = True
            sitemap_data["url_count"] = s_resp.text.lower().count("<loc>")
            sitemap_data["url"] = sitemap_url
    except Exception:
        pass

    return robots_data, sitemap_data


def enforce_crawl_rate_limit(user) -> None:
    limit = getattr(settings, "MAX_CRAWLS_PER_HOUR", 5)
    window_start = timezone.now() - timedelta(hours=1)
    recent_count = SiteCrawl.objects.filter(user=user, created_at__gte=window_start).count()
    if recent_count >= limit:
        raise exceptions.Throttled(detail=f"Crawl limit exceeded ({limit} crawls per hour per user).")


def create_crawl_job(*, user, project, root_url: str, max_pages: int | None = None, is_public: bool = False) -> SiteCrawl:
    allow_http = getattr(settings, "SSRF_ALLOW_HTTP_IN_DEV", False)
    try:
        validate_public_url(root_url, allow_http=allow_http)
    except (SSRFProtectionError, DjangoValidationError) as exc:
        raise exceptions.ValidationError({"url": list(exc.messages) if hasattr(exc, "messages") else str(exc)})

    if user and not is_public:
        enforce_crawl_rate_limit(user)

    crawl = SiteCrawl.objects.create(
        user=user,
        project=project,
        root_url=root_url.strip(),
        status=CrawlStatus.QUEUED,
        is_public=is_public,
    )
    if user:
        record_audit_event(
            event_type="seo_audit.crawl_queued",
            actor=user,
            project_id=project.id if project else None,
            resource_type="site_crawl",
            resource_id=crawl.id,
            metadata={"root_url": crawl.root_url},
        )
    return crawl


def execute_crawl(
    crawl: SiteCrawl,
    *,
    max_pages: int | None = None,
    fetcher: BasePageFetcher | None = None,
) -> SiteCrawl:
    allow_http = getattr(settings, "SSRF_ALLOW_HTTP_IN_DEV", False)
    page_cap = min(
        max_pages or getattr(settings, "MAX_CRAWL_PAGES", 12),
        getattr(settings, "MAX_CRAWL_PAGES", 12),
    )
    active_fetcher = fetcher or PlainHTMLFetcher(allow_http=allow_http)

    crawl.status = CrawlStatus.RUNNING
    crawl.save(update_fields=["status", "updated_at"])

    try:
        robots_data, sitemap_data = _check_robots_and_sitemap(crawl.root_url, allow_http=allow_http)
        queue: deque[str] = deque([crawl.root_url])
        visited: set[str] = set()
        all_findings: list[dict] = []
        issue_counter = 0

        while queue and len(visited) < page_cap:
            current_url = queue.popleft()
            if current_url in visited:
                continue
            visited.add(current_url)

            fetched = active_fetcher.fetch(current_url)
            signals = parse_html_seo_signals(fetched.url, fetched.status_code, fetched.html)
            CrawledPage.objects.create(
                crawl=crawl,
                url=fetched.url[:1000],
                http_status=fetched.status_code,
                title=signals["title"],
                meta_description=signals["meta_description"],
                h1=signals["h1"],
                headings=signals["headings"],
                word_count=signals["word_count"],
                schema_types=signals["schema_types"],
                issues=signals["issues"],
            )
            for issue in signals["issues"]:
                issue_counter += 1
                all_findings.append({"url": fetched.url, "issue": issue})

            for link in signals["internal_links"]:
                if link not in visited and len(visited) + len(queue) < page_cap * 2:
                    queue.append(link)

        pages_count = len(visited)
        penalty = min(80, issue_counter * 5)
        if not robots_data.get("present"):
            penalty += 5
            all_findings.append({"url": crawl.root_url, "issue": "robots.txt not found"})
        if not sitemap_data.get("present"):
            penalty += 5
            all_findings.append({"url": crawl.root_url, "issue": "XML sitemap not found"})

        score = max(0, 100 - penalty) if pages_count > 0 else 0

        crawl.status = CrawlStatus.COMPLETED
        crawl.pages_crawled = pages_count
        crawl.seo_score = score
        crawl.robots_txt_data = robots_data
        crawl.sitemap_data = sitemap_data
        crawl.findings = all_findings
        crawl.summary = {
            "pages_crawled": pages_count,
            "seo_score": score,
            "total_issues": len(all_findings),
            "robots_present": robots_data.get("present", False),
            "sitemap_present": sitemap_data.get("present", False),
        }
        crawl.save()

        if crawl.project_id and crawl.user_id:
            from brain.services import safe_record_brain_event

            safe_record_brain_event(
                user=crawl.user,
                project=crawl.project,
                kind="crawl",
                title=f"Site crawl for {crawl.root_url} (Score: {score}/100)",
                content=json.dumps(crawl.summary),
                source_ref=str(crawl.id),
            )
        return crawl

    except Exception as exc:
        crawl.status = CrawlStatus.FAILED
        crawl.error_message = str(exc)[:500]
        crawl.save(update_fields=["status", "error_message", "updated_at"])
        raise


def get_crawl_for_user(user, crawl_id):
    return SiteCrawl.objects.filter(id=crawl_id, project__owner=user).first() or SiteCrawl.objects.filter(
        id=crawl_id, project__memberships__user=user
    ).first()
