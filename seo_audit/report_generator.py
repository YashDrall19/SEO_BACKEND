"""Structured SEO and Server & HTML Health Report builder (stored JSON and admin preview)."""

from __future__ import annotations

import json
from typing import Any

from seo_audit.models import SiteCrawl
from seo_audit.report_details import analyze_pages, render_document
from seo_audit.scope import REPORT_VERSION, main_page_url, page_exclusion


def _clamp_score(val: float) -> int:
    return max(0, min(100, round(val)))


def build_enquiry_audit_report(
    *,
    enquiry,
    crawl: SiteCrawl,
    device_check_date=None,
) -> dict[str, Any]:
    """
    Compile a complete Technical SEO, On-Page SEO, and Server & HTML Health audit report
    from observed HTML and HTTP responses.
    """
    observations = list(crawl.pages.order_by("created_at", "id"))
    rows, devices, templates = analyze_pages(observations)
    inspected = [row["page"] for row in rows]
    urls = {p.url for p in inspected}
    pages = [row["page"] for row in rows if row["ok"]]
    total_pages = len(pages)
    summary = crawl.summary
    robots = crawl.robots_txt_data or {}
    sitemap = crawl.sitemap_data or {}
    sec_headers = summary.get("security_headers") or {}

    is_https = summary.get("landing_url", crawl.root_url).lower().startswith("https://")
    broken_pages = [p for p in inspected if not 200 <= p.http_status < 300]
    missing_canonicals = [p for p in pages if not p.canonical_url]
    missing_viewport = [p for p in pages if not p.has_viewport]
    has_schema = any(bool(p.schema_types) for p in pages)

    missing_titles = [p for p in pages if not p.title]
    long_titles = [p for p in pages if len(p.title) > 65]
    missing_metas = [p for p in pages if not p.meta_description]
    long_metas = [p for p in pages if len(p.meta_description) > 160]
    missing_h1 = [p for p in pages if not p.h1]
    thin_pages = [r for r in rows if any(i["label"].startswith("Thin content") for i in r["issues"])]
    total_missing_alt = sum(p.images_missing_alt for p in pages)
    total_images = sum(p.images_total for p in pages)

    # Historical crawls sampled headers on the first HTML response, even for noindex.
    first_html = next((p for p in observations if 200 <= p.http_status < 300), None)
    if "scored_pages" not in summary and first_html and page_exclusion(first_html):
        sec_headers = {}
    avg_response_time = round(sum(p.response_time_ms for p in pages) / max(1, total_pages))
    avg_size = round(sum(p.page_size_bytes for p in pages) / max(1, total_pages))
    avg_size_kb = round(avg_size / 1024, 1)
    page_issues = sum(len(row["issues"]) for row in rows)
    # Older crawls retain their original evidence. Only report in-scope rows.
    crawl.pages_crawled = len(inspected)
    for key in ("excluded", "excluded_from_score"):
        summary.pop(key, None)
    if summary.get("landing_url") not in urls:
        summary.pop("landing_url", None)
    summary["redirects"] = {
        src: dest for src, dest in summary.get("redirects", {}).items()
        if main_page_url(src) == src and dest in urls
    }
    summary.update(
        report_version=REPORT_VERSION,
        pages_crawled=len(inspected), html_pages=total_pages, scored_pages=total_pages,
        progress={"processed": len(inspected), "discovered": len(inspected), "waiting": 0},
        avg_response_time_ms=avg_response_time, avg_page_size_bytes=avg_size,
        security_headers=sec_headers, total_issues=page_issues + len(templates),
    )
    avg_scripts = round(sum(p.scripts_count for p in pages) / total_pages, 1) if total_pages else 0
    avg_styles = round(sum(p.stylesheets_count for p in pages) / total_pages, 1) if total_pages else 0

    # --- Pillar Sub-scores ---
    tech_score = 100
    if not is_https:
        tech_score -= 20
    if not robots.get("present"):
        tech_score -= 10
    if not sitemap.get("present"):
        tech_score -= 10
    if broken_pages:
        tech_score -= min(25, len(broken_pages) * 10)
    if missing_canonicals:
        tech_score -= min(15, round((len(missing_canonicals) / max(1, total_pages)) * 15))
    if missing_viewport:
        tech_score -= 10
    if total_pages and not has_schema:
        tech_score -= 8
    if sec_headers.get("hsts") is False and is_https:
        tech_score -= 4
    technical_score = _clamp_score(tech_score)

    onpage_val = 100
    if total_pages > 0:
        onpage_val -= round((len(missing_titles) / total_pages) * 20)
        onpage_val -= round((len(long_titles) / total_pages) * 8)
        onpage_val -= round((len(missing_metas) / total_pages) * 18)
        onpage_val -= round((len(long_metas) / total_pages) * 6)
        onpage_val -= round((len(missing_h1) / total_pages) * 15)
        onpage_val -= round((len(thin_pages) / total_pages) * 18)
        if total_images > 0:
            onpage_val -= round((total_missing_alt / total_images) * 15)
    onpage_score = _clamp_score(onpage_val)

    perf_val = 100
    if avg_response_time > 1200:
        perf_val -= 30
    elif avg_response_time > 800:
        perf_val -= 18
    elif avg_response_time > 450:
        perf_val -= 8
    if avg_size_kb > 500:
        perf_val -= 15
    elif avg_size_kb > 200:
        perf_val -= 7
    if sec_headers.get("compression") is False:
        perf_val -= 10
    if avg_scripts > 15:
        perf_val -= 10
    performance_score = _clamp_score(perf_val)

    overall_score = _clamp_score(
        (technical_score * 0.35) + (onpage_score * 0.35) + (performance_score * 0.30)
    )

    if not total_pages:
        overall_score = technical_score = onpage_score = performance_score = None
    summary["seo_score"] = overall_score

    # --- Prioritized Action Plan ---
    action_plan: list[dict[str, str]] = []
    if not is_https:
        action_plan.append(
            {
                "priority": "High Impact",
                "pillar": "Technical SEO",
                "issue": "Website does not default to HTTPS",
                "recommendation": "Install an SSL/TLS certificate and enforce 301 redirects from HTTP to HTTPS.",
            }
        )
    if broken_pages:
        action_plan.append(
            {
                "priority": "High Impact",
                "pillar": "Technical SEO",
                "issue": f"{len(broken_pages)} page(s) could not be fetched successfully",
                "recommendation": "Fix broken URLs or configure 301 redirects to live equivalent pages.",
            }
        )
    if missing_titles or missing_metas:
        action_plan.append(
            {
                "priority": "High Impact",
                "pillar": "On-Page SEO",
                "issue": " · ".join(text for count, text in (
                    (len(missing_titles), f"Missing titles on {len(missing_titles)} pages"),
                    (len(missing_metas), f"Missing descriptions on {len(missing_metas)} pages"),
                ) if count),
                "recommendation": "Write unique keyword-targeted titles (50–60 chars) and meta descriptions (140–160 chars) for every page.",
            }
        )
    if not sitemap.get("present") or not robots.get("present"):
        action_plan.append(
            {
                "priority": "Quick Win",
                "pillar": "Technical SEO",
                "issue": "Missing robots.txt or XML sitemap",
                "recommendation": "Publish /robots.txt referencing an up-to-date /sitemap.xml and submit it in Google Search Console.",
            }
        )
    if missing_h1:
        action_plan.append(
            {
                "priority": "Quick Win",
                "pillar": "On-Page SEO",
                "issue": f"{len(missing_h1)} page(s) missing an H1 heading",
                "recommendation": "Ensure each indexable page contains exactly one descriptive H1 matching search intent.",
            }
        )
    if thin_pages:
        action_plan.append(
            {
                "priority": "Medium Impact",
                "pillar": "On-Page SEO",
                "issue": f"{len(thin_pages)} page(s) have thin content (< 300 words)",
                "recommendation": "Expand key service and landing pages with helpful FAQs, proof points, and structured subheadings.",
            }
        )
    if total_missing_alt > 0:
        action_plan.append(
            {
                "priority": "Quick Win",
                "pillar": "On-Page SEO",
                "issue": f"{total_missing_alt} of {total_images} images have missing or empty alt text",
                "recommendation": "Describe meaningful images and keep empty alt text on decorative ones.",
            }
        )
    if avg_response_time > 600 or sec_headers.get("compression") is False:
        action_plan.append(
            {
                "priority": "Medium Impact",
                "pillar": "Server & HTML Health",
                "issue": f"Average HTML fetch time is {avg_response_time} ms (compression: {'enabled' if sec_headers.get('compression') else 'not detected'})",
                "recommendation": "Enable Brotli/Gzip compression, page caching, and CDN edge delivery to bring response times under 450 ms.",
            }
        )
    if total_pages and not has_schema:
        action_plan.append(
            {
                "priority": "Quick Win",
                "pillar": "Technical SEO",
                "issue": "No JSON-LD structured data detected",
                "recommendation": "Add Organization, Article, Service, and FAQPage JSON-LD schema for richer SERP snippets.",
            }
        )

    if not total_pages:
        action_plan.insert(0, {
            "priority": "High Impact", "pillar": "Indexability",
            "issue": "No eligible HTML pages for scoring",
            "recommendation": "Verify noindex directives, canonical destinations and crawl access.",
        })
    page_rows = [
        {
            "url": p.url,
            "http_status": p.http_status,
            "response_time_ms": p.response_time_ms,
            "page_size_kb": round(p.page_size_bytes / 1024, 1),
            "title": p.title,
            "meta_description": p.meta_description,
            "canonical_url": p.canonical_url,
            "headings": p.headings,
            "noindex": p.noindex,
            "has_viewport": p.has_viewport,
            "schema_types": p.schema_types,
            "images_total": p.images_total,
            "scripts_count": p.scripts_count,
            "stylesheets_count": p.stylesheets_count,
            "word_count": p.word_count,
            "images_missing_alt": p.images_missing_alt,
            "issues_count": len(p.issues or []),
            "issues": p.issues or [],
        }
        for p in inspected
    ]

    report_json = {
        "crawl": summary,
        "robots": robots,
        "sitemap": sitemap,
        "findings": [f for f in crawl.findings if f.get("url") in urls],
        "executive_summary": {
            "target_url": main_page_url(crawl.root_url),
            "business_name": main_page_url(enquiry.website) if enquiry.website else enquiry.name,
            "industry": enquiry.industry,
            "sub_industry": enquiry.sub_industry,
            "overall_score": overall_score,
            "technical_score": technical_score,
            "onpage_score": onpage_score,
            "performance_score": performance_score,
            "pages_crawled": len(inspected),
            "scored_pages": total_pages,
            "template_issue_count": len(templates),
            "total_issues": summary["total_issues"],
        },
        "pillars": {
            "technical_seo": {
                "score": technical_score,
                "https": is_https,
                "robots_txt": robots.get("present", False),
                "sitemap_xml": sitemap.get("present", False),
                "sitemap_urls": sitemap.get("url_count", 0),
                "broken_pages_count": len(broken_pages),
                "missing_canonicals_count": len(missing_canonicals),
                "missing_viewport_count": len(missing_viewport),
                "schema_detected": has_schema,
                "security_headers": sec_headers,
            },
            "on_page_seo": {
                "score": onpage_score,
                "missing_titles_count": len(missing_titles),
                "long_titles_count": len(long_titles),
                "missing_meta_descriptions_count": len(missing_metas),
                "long_meta_descriptions_count": len(long_metas),
                "missing_h1_count": len(missing_h1),
                "thin_content_pages_count": len(thin_pages),
                "images_total": total_images,
                "images_missing_alt": total_missing_alt,
            },
            "performance": {
                "score": performance_score,
                "avg_response_time_ms": avg_response_time,
                "avg_page_size_kb": avg_size_kb,
                "avg_external_scripts": avg_scripts,
                "avg_stylesheets": avg_styles,
                "compression_enabled": sec_headers.get("compression"),
            },
        },
        "action_plan": action_plan,
        "pages": page_rows,
    }

    report_json["report_version"] = REPORT_VERSION
    report_json["template_issues"] = templates
    if device_check_date:
        report_json["executive_summary"]["device_check_date"] = device_check_date
    report_json["devices"] = devices
    for stored, row in zip(page_rows, rows, strict=True):
        stored["issues"] = [issue["label"] for issue in row["issues"]]
        stored["issues_count"] = len(row["issues"])
    report_json["executive_summary"]["page_issues"] = page_issues
    report_html = render_document(report_json, crawl, rows, devices)
    # Large audits can exceed MariaDB's packet limit if every page is copied
    # into one JSON value. Keep all details in the linked CrawledPage records.
    if sum(len(json.dumps(row)) for row in page_rows) + len(json.dumps(crawl.findings)) > 6_000_000:
        report_json["pages"] = [{"page_id": str(row["page"].pk), "issues_count": len(row["issues"])} for row in rows]
        report_json["findings"] = {"crawl_id": str(crawl.pk)}
        report_json["page_storage"] = "linked"
    return {
        "overall_score": overall_score,
        "technical_score": technical_score,
        "onpage_score": onpage_score,
        "performance_score": performance_score,
        "report_json": report_json,
        "report_html": report_html,
    }


def rebuild_saved_report(report, device_check_date=None):
    """Rebuild derived fields under the caller's report lock. Preserve page evidence."""
    crawl = report.crawl
    built = build_enquiry_audit_report(
        enquiry=report.enquiry, crawl=crawl,
        device_check_date=device_check_date or report.report_json.get("executive_summary", {}).get("device_check_date"),
    )
    for field, value in built.items():
        setattr(report, field, value)
    report.save(update_fields=[*built, "updated_at"])
    crawl.seo_score = report.overall_score
    crawl.save(update_fields=["seo_score", "summary", "pages_crawled"])
