"""SSRF-safe HTML crawler, technical/on-page/performance SEO analyzer, and extensible fetcher."""

from __future__ import annotations

import json
import re
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Protocol
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import exceptions

from core.security.audit import record_audit_event
from core.security.ssrf import (
    SSRFProtectionError,
    ssrf_safe_request,
    validate_public_url,
)
from seo_audit.models import CrawledPage, CrawlStatus, SiteCrawl
from seo_audit.scope import (
    QueryRedirect,
    check_page_redirect,
    exclusion,
    interactive,
    main_page_url,
)


@dataclass(frozen=True)
class FetchedPage:
    url: str
    status_code: int
    html: str
    response_time_ms: int = 0
    page_size_bytes: int = 0
    headers: dict[str, str] = field(default_factory=dict)


class BasePageFetcher(Protocol):
    """Extensible interface so JS-rendering fetchers can replace PlainHTMLFetcher later."""

    def fetch(self, url: str) -> FetchedPage: ...


class PlainHTMLFetcher:
    def __init__(self, *, allow_http: bool = False) -> None:
        self.allow_http = allow_http

    def fetch(self, url: str) -> FetchedPage:
        started = time.perf_counter()
        resp = ssrf_safe_request(
            "GET",
            url,
            allow_http=self.allow_http,
            allow_redirects=True,
            check_redirect=check_page_redirect,
            max_redirects=3,
        )
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        return FetchedPage(
            url=resp.final_url,
            status_code=resp.status_code,
            html=resp.text,
            response_time_ms=elapsed_ms,
            page_size_bytes=len(resp.content or b""),
            headers=resp.headers,
        )


def parse_html_seo_signals(
    url: str,
    status_code: int,
    html: str,
    *,
    response_time_ms: int = 0,
    page_size_bytes: int = 0,
    skip_excluded: bool = False,
    robots_header: str = "",
) -> dict | None:
    if skip_excluded and re.search(r"\b(noindex|none)\b", robots_header, re.I):
        return None
    soup = BeautifulSoup(html or "", "lxml")
    title = soup.title.string.strip()[:500] if soup.title and soup.title.string else ""
    meta_tag = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    meta_desc = (meta_tag.get("content") or "").strip() if meta_tag else ""

    canonical_tag = soup.find("link", attrs={"rel": lambda v: v and "canonical" in [x.lower() for x in (v if isinstance(v, list) else [v])]})
    canonical_url = (canonical_tag.get("href") or "").strip()[:1000] if canonical_tag else ""

    viewport_tag = soup.find("meta", attrs={"name": re.compile(r"^viewport$", re.I)})
    has_viewport = bool(viewport_tag and (viewport_tag.get("content") or "").strip())

    noindex = any(
        re.search(r"\b(noindex|none)\b", tag.get("content", ""), re.I)
        for tag in soup.find_all("meta", attrs={"name": re.compile(r"^robots$", re.I)})
    )

    base = soup.find("base", href=True)
    try:
        base_url = urljoin(url, base["href"]) if base else url
    except ValueError:
        base_url = url
    if canonical_url:
        try:
            canonical_url = urljoin(base_url, canonical_url)[:1000]
        except ValueError:
            canonical_url = ""
    if skip_excluded and exclusion(url, canonical_url, noindex):
        return None

    h1_tags = [h.get_text(" ", strip=True)[:500] for h in soup.find_all("h1")]
    h2_tags = [h.get_text(" ", strip=True)[:500] for h in soup.find_all("h2")]
    h3_tags = [h.get_text(" ", strip=True)[:500] for h in soup.find_all("h3")]

    imgs = soup.find_all("img")
    images_total = len(imgs)
    images_missing_alt = sum(1 for img in imgs if not (img.get("alt") or "").strip())

    scripts_count = len(soup.find_all("script", src=True))
    stylesheets_count = len(
        [
            lnk
            for lnk in soup.find_all("link", href=True)
            if "stylesheet" in [r.lower() for r in (lnk.get("rel") or [])]
        ]
    )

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
                    schema_types.extend(v[:150] for v in (t if isinstance(t, list) else [t]) if isinstance(v, str))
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
    if word_count < 300 and not interactive(url, schema_types, soup):
        issues.append("Thin content (< 300 words)")
    if not canonical_url:
        issues.append("Missing canonical tag")
    if not has_viewport:
        issues.append("Missing mobile viewport meta tag")
    if images_missing_alt > 0:
        issues.append(f"{images_missing_alt} image(s) missing alt text")
    if response_time_ms > 800:
        issues.append(f"Slow server response ({response_time_ms} ms > 800 ms)")

    links: list[str] = []
    base_host = urlsplit(url).netloc.lower()
    for a in soup.find_all("a", href=True):
        try:
            href = urljoin(base_url, a["href"]).split("#")[0]
            parsed = urlsplit(href)
        except ValueError:
            continue
        if parsed.scheme in ("http", "https") and parsed.netloc.lower() == base_host:
            links.append(href)

    return {
        "title": title,
        "meta_description": meta_desc[:2000],
        "canonical_url": canonical_url,
        "has_viewport": has_viewport,
        "noindex": noindex,
        "h1": h1_tags[0][:500] if h1_tags else "",
        "headings": {"h1": h1_tags[:5], "h2": h2_tags[:15], "h3": h3_tags[:15]},
        "word_count": word_count,
        "images_total": images_total,
        "images_missing_alt": images_missing_alt,
        "scripts_count": scripts_count,
        "stylesheets_count": stylesheets_count,
        "response_time_ms": response_time_ms,
        "page_size_bytes": page_size_bytes,
        "schema_types": sorted(set(schema_types))[:100],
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
        if s_resp.status_code == 200 and ("<urlset" in s_resp.text.lower() or "<sitemapindex" in s_resp.text.lower()):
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


def create_crawl_job(
    *,
    user,
    project,
    root_url: str,
    max_pages: int | None = None,
    is_public: bool = False,
    allow_http_override: bool | None = None,
) -> SiteCrawl:
    allow_http = (
        allow_http_override
        if allow_http_override is not None
        else getattr(settings, "SSRF_ALLOW_HTTP_IN_DEV", False)
    )
    try:
        validate_public_url(root_url, allow_http=allow_http)
    except (SSRFProtectionError, DjangoValidationError) as exc:
        raise exceptions.ValidationError({"url": list(exc.messages) if hasattr(exc, "messages") else str(exc)})

    if user and not is_public:
        enforce_crawl_rate_limit(user)

    crawl = SiteCrawl.objects.create(
        user=user,
        project=project,
        root_url=main_page_url(root_url.strip()),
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
    allow_http_override: bool | None = None,
) -> SiteCrawl:
    allow_http = (
        allow_http_override
        if allow_http_override is not None
        else getattr(settings, "SSRF_ALLOW_HTTP_IN_DEV", False)
    )
    page_cap = min(
        max_pages or getattr(settings, "MAX_CRAWL_PAGES", 12),
        getattr(settings, "MAX_CRAWL_PAGES", 12),
    )
    active_fetcher = fetcher or PlainHTMLFetcher(allow_http=allow_http)

    crawl.status = CrawlStatus.RUNNING
    crawl.save(update_fields=["status", "updated_at"])

    try:
        robots_data, sitemap_data = _check_robots_and_sitemap(crawl.root_url, allow_http=allow_http)
        queue: deque[str] = deque()
        discovered: set[str] = set()

        def enqueue(url: str) -> None:
            url = main_page_url(url)
            if not urlsplit(url).path:
                url += "/"
            if url not in discovered and len(discovered) < page_cap * 2:
                discovered.add(url)
                queue.append(url)

        enqueue(crawl.root_url)
        attempted = pages_count = 0
        all_findings: list[dict] = []
        issue_counter = 0
        security_headers: dict[str, bool] = {
            "hsts": False,
            "csp": False,
            "x_content_type_options": False,
            "x_frame_options": False,
            "compression": False,
        }
        response_times: list[int] = []
        page_sizes: list[int] = []

        while queue and attempted < page_cap:
            current_url = queue.popleft()
            attempted += 1

            try:
                fetched = active_fetcher.fetch(current_url)
            except QueryRedirect as redirect:
                dest = urlsplit(redirect.destination)
                if dest.scheme in ("http", "https") and dest.netloc.lower() == urlsplit(current_url).netloc.lower():
                    enqueue(redirect.destination)
                continue
            resp_ms = getattr(fetched, "response_time_ms", 0)
            size_bytes = getattr(fetched, "page_size_bytes", len((fetched.html or "").encode("utf-8")))
            hdrs = getattr(fetched, "headers", {}) or {}

            signals = parse_html_seo_signals(
                fetched.url,
                fetched.status_code,
                fetched.html,
                response_time_ms=resp_ms,
                page_size_bytes=size_bytes,
                skip_excluded=200 <= fetched.status_code < 300,
                robots_header=hdrs.get("x-robots-tag", ""),
            )
            if signals is None:
                continue
            if not response_times:
                security_headers["hsts"] = "strict-transport-security" in hdrs
                security_headers["csp"] = "content-security-policy" in hdrs
                security_headers["x_content_type_options"] = "x-content-type-options" in hdrs
                security_headers["x_frame_options"] = "x-frame-options" in hdrs
                security_headers["compression"] = any(
                    alg in (hdrs.get("content-encoding") or "").lower() for alg in ("gzip", "br", "deflate")
                )
            response_times.append(resp_ms)
            page_sizes.append(size_bytes)
            CrawledPage.objects.create(
                crawl=crawl,
                url=fetched.url[:1000],
                http_status=fetched.status_code,
                response_time_ms=signals["response_time_ms"],
                page_size_bytes=signals["page_size_bytes"],
                title=signals["title"],
                meta_description=signals["meta_description"],
                canonical_url=signals["canonical_url"],
                h1=signals["h1"],
                headings=signals["headings"],
                word_count=signals["word_count"],
                images_total=signals["images_total"],
                images_missing_alt=signals["images_missing_alt"],
                scripts_count=signals["scripts_count"],
                stylesheets_count=signals["stylesheets_count"],
                has_viewport=signals["has_viewport"],
                noindex=signals["noindex"],
                schema_types=signals["schema_types"],
                issues=signals["issues"],
            )
            for issue in signals["issues"]:
                issue_counter += 1
                all_findings.append({"url": fetched.url, "issue": issue})

            pages_count += 1
            for link in signals["internal_links"]:
                enqueue(link)

        penalty = min(80, issue_counter * 4)
        if not robots_data.get("present"):
            penalty += 5
            all_findings.append({"url": crawl.root_url, "issue": "robots.txt not found"})
        if not sitemap_data.get("present"):
            penalty += 5
            all_findings.append({"url": crawl.root_url, "issue": "XML sitemap not found"})
        if not crawl.root_url.lower().startswith("https://"):
            penalty += 10
            all_findings.append({"url": crawl.root_url, "issue": "Site does not default to HTTPS"})

        score = max(0, 100 - penalty) if response_times else None
        avg_fetch_ms = round(sum(response_times) / len(response_times)) if response_times else 0
        avg_size = round(sum(page_sizes) / len(page_sizes)) if page_sizes else 0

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
            "avg_response_time_ms": avg_fetch_ms,
            "scored_pages": len(response_times),
            "avg_page_size_bytes": avg_size,
            "security_headers": security_headers,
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
        crawl.error_message = f"Website crawl failed ({type(exc).__name__})."
        crawl.save(update_fields=["status", "error_message", "updated_at"])
        raise


def get_crawl_for_user(user, crawl_id):
    return SiteCrawl.objects.filter(id=crawl_id, project__owner=user).first() or SiteCrawl.objects.filter(
        id=crawl_id, project__memberships__user=user
    ).first()
