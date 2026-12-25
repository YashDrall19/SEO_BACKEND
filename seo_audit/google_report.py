"""Build one report per Google audit. Restrict sensitive sections at render time."""

import re

from django.template.loader import render_to_string

from seo_audit.google_client import CATEGORIES
from seo_audit.pagespeed_evidence import MEASURES, number, public_location

GOOGLE_REPORT_VERSION = 4
LABELS = {
    "performance": "Performance",
    "seo": "SEO",
    "accessibility": "Accessibility",
    "best-practices": "Best practices",
}
LAB_METRICS = {
    "first-contentful-paint": "First contentful paint",
    "largest-contentful-paint": "Largest contentful paint",
    "speed-index": "Speed index",
    "total-blocking-time": "Total blocking time",
    "cumulative-layout-shift": "Cumulative layout shift",
}
FIELD_METRICS = {
    "FIRST_CONTENTFUL_PAINT_MS": ("First contentful paint", " ms"),
    "EXPERIMENTAL_TIME_TO_FIRST_BYTE": ("Time to first byte", " ms"),
    "LARGEST_CONTENTFUL_PAINT_MS": ("Largest contentful paint", " ms"),
    "INTERACTION_TO_NEXT_PAINT": ("Interaction to next paint", " ms"),
    "CUMULATIVE_LAYOUT_SHIFT_SCORE": ("Cumulative layout shift", ""),
}


def _search_rows(rows):
    return [
        {
            "label": " / ".join(row.get("keys", [])),
            "clicks": row.get("clicks", 0),
            "impressions": row.get("impressions", 0),
            "ctr": round(100 * row.get("ctr", 0), 2),
            "position": round(row["position"], 2)
            if row.get("position") is not None
            else "N/A",
        }
        for row in rows
    ]


def _search(data):
    if not data.get("property"):
        return {}
    index = data.get("inspection", {}).get("indexStatusResult", {})
    result = {
        "property": data["property"],
        "start": data["startDate"],
        "end": data["endDate"],
        "coverage": index.get("coverageState") or index.get("verdict"),
        "totals": next(iter(_search_rows(data.get("totals", []))), None),
        "tables": {"Devices": _search_rows(data.get("devices", []))},
    }
    result["tables"].update(
        {
            "Top queries": _search_rows(data.get("queries", [])),
            "Top pages without URL parameters": _search_rows(data.get("pages", [])),
        }
    )
    result["index"] = {
        key: " · ".join(index[field])
        if isinstance(index.get(field), list)
        else index.get(field)
        for key, field in (
            ("Verdict", "verdict"),
            ("Indexing", "indexingState"),
            ("Robots", "robotsTxtState"),
            ("Google fetch", "pageFetchState"),
            ("Last crawl", "lastCrawlTime"),
            ("Crawled as", "crawledAs"),
            ("Google canonical", "googleCanonical"),
            ("Declared canonical", "userCanonical"),
            ("Sitemaps", "sitemap"),
            ("Referring URLs", "referringUrls"),
        )
        if index.get(field)
    }
    return result


# A recommendation is only used when the corresponding Lighthouse audit is present.
ADVICE = {
    "legacy-javascript-insight": "Serve modern JavaScript to supported browsers. Check which polyfills and transforms the build still needs.",
    "modern-http-insight": "Check protocol negotiation on the server and CDN. Serve eligible resources over HTTP/2 or HTTP/3 to reduce connection delays.",
    "render-blocking-insight": "Inline the CSS needed for the first screen and defer nonessential styles and scripts. Check that the initial layout stays stable.",
    "lcp-breakdown-insight": "Inspect the largest visible element. Check server response, resource discovery, download time and the delay before it appears.",
    "unused-javascript": "Use code coverage to find unused modules. Split bundles and load features when the visitor needs them.",
    "mainthread-work-breakdown": "Profile the busiest tasks in a browser trace. Break up long scripts and move nonessential work until after the first render.",
    "valid-source-maps": "Check that the deployed JavaScript bundles have matching source maps available to the debugging tools.",
    "image-delivery-insight": "Serve correctly sized images for each screen and compare compressed WebP or AVIF versions with the originals.",
    "cache-insight": "Check cache headers for static files. Use long lifetimes for versioned assets and revalidate changing content.",
    "unused-css-rules": "Check CSS coverage on this page. Separate unused styles from the rules needed for the initial view.",
    "font-display-insight": "Test a fallback font while web fonts load and match the font metrics to limit layout changes.",
    "long-tasks": "Inspect tasks longer than 50 ms and split work that delays input handling.",
    "bootup-time": "Profile script evaluation and defer JavaScript that is unnecessary for the first interaction.",
}
METRIC_HELP = {
    "first-contentful-paint": "First visible text or image",
    "largest-contentful-paint": "Largest visible element appears",
    "speed-index": "How quickly the screen fills in",
    "total-blocking-time": "Time long tasks block responses",
    "cumulative-layout-shift": "Unexpected movement on screen",
}
RATINGS = {"FAST": "Good", "AVERAGE": "Needs improvement", "SLOW": "Poor"}


def _format(value, unit):
    if not number(value):
        return ""
    if unit in ("bytes", "byte"):
        return f"{value / 1024:,.1f} KiB" if value >= 1024 else f"{value:g} B"
    if unit in ("ms", "millisecond"):
        return f"{value / 1000:,.2f} s" if value >= 1000 else f"{value:,.0f} ms"
    return f"{value:.1f}%" if unit == "%" else f"{value:g}"


def _field_data(payload):
    results = {}
    for key, scope in (
        ("originLoadingExperience", "Origin"),
        ("loadingExperience", "Page"),
    ):
        source = payload.get(key) or {}
        if source.get("origin_fallback") or source.get("originFallback"):
            scope = "Origin"
        values = []
        for code, (label, unit) in FIELD_METRICS.items():
            item = (source.get("metrics") or {}).get(code) or {}
            if not isinstance(item, dict) or not number(item.get("percentile")):
                continue
            value = item["percentile"]
            if code == "CUMULATIVE_LAYOUT_SHIFT_SCORE":
                value /= 100
            values.append(
                {
                    "label": label,
                    "value": f"{value:g}{unit}",
                    "rating": RATINGS.get(item.get("category"), ""),
                }
            )
        if values and scope not in results:
            results[scope] = {"scope": scope, "values": values}
    return list(reversed(results.values()))


def _description(value):
    text = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", value or "")
    text = re.sub(r"\s*Learn (?:more|how|about).*", "", text, flags=re.IGNORECASE)
    return text.replace("`", "").strip()


def _metric(key, audit):
    value = audit.get("displayValue") or _format(
        audit.get("numericValue"), audit.get("numericUnit")
    )
    score = audit.get("score")
    return {
        "name": LAB_METRICS.get(key, audit.get("title", key)),
        "help": METRIC_HELP.get(key, ""),
        "score": score if number(score) else None,
        "value": value,
        "rating": ""
        if not number(score)
        else "good"
        if score >= 0.9
        else "needs"
        if score >= 0.5
        else "low",
    }


def _finding(key, audit, category):
    savings = [
        f"{name} {_format(value, '' if name == 'CLS' else 'ms')}"
        for name, value in audit.get("metricSavings", {}).items()
        if number(value) and value > 0
    ]
    value = audit.get("displayValue") or ""
    if key == "dom-size-insight" and not value and number(audit.get("numericValue")):
        value = f"{audit['numericValue']:,} elements"
    if not value:
        for name, unit in (
            ("overallSavingsMs", "ms"),
            ("overallSavingsBytes", "bytes"),
        ):
            if audit.get(name):
                value = "Est. saving of " + _format(audit[name], unit)
                break
    rows = []
    for row in audit.get("evidence", []):
        values = []
        if "passed" in row:
            values.append("Passed" if row["passed"] else "Review")
        for name, raw in row["metrics"].items():
            label, unit = MEASURES[name]
            values.append(f"{label} {_format(raw, unit)}")
        rows.append(
            {
                "label": " · ".join(filter(None, [row["url"], row["label"]])),
                "values": " · ".join(values),
            }
        )
    return {
        "key": key,
        "category": category,
        "title": (audit.get("title") or key).replace("`", ""),
        "value": value,
        "savings": " · ".join(savings),
        "rows": rows,
        "description": ADVICE.get(key) or _description(audit.get("description")),
        "explanation": _description(audit.get("explanation")),
    }


def _device(name, payload):
    lh = payload["lighthouseResult"]
    audits = lh["audits"]
    scores, passed, information, evidence = {}, [], [], []
    groups = {"insights": [], "diagnostics": [], "other": []}
    metrics = dict(LAB_METRICS)
    seen = set()
    for category in CATEGORIES:
        group = lh["categories"].get(category) or {}
        score = group.get("score")
        if number(score):
            scores[LABELS[category]] = round(score * 100)
        for ref in group.get("auditRefs", []):
            key = ref.get("id")
            audit = audits.get(key) or {}
            mode = audit.get("scoreDisplayMode")
            section = ref.get("group")
            if (
                not audit
                or key in seen
                or section == "hidden"
                or mode in ("error", "notApplicable", "manual")
            ):
                continue
            seen.add(key)
            if section == "metrics" or key in metrics:
                metrics[key] = audit.get("title", key)
                continue
            score = audit.get("score")
            if category != "performance":
                section = "other"
            elif section in (
                "load-opportunities",
                "opportunities",
                "insights",
            ) or key.endswith("-insight"):
                section = "insights"
            else:
                section = "diagnostics"
            finding = _finding(key, audit, LABELS[category])
            if mode == "informative" or score is None:
                if finding["value"]:
                    information.append(finding)
            elif score == 1:
                passed.append(
                    {"title": finding["title"], "category": finding["category"]}
                )
                if section == "diagnostics" and finding["value"]:
                    information.append(finding)
            else:
                groups[section].append(finding)
            if finding["rows"] and (
                score != 1 or mode == "informative" or key == "lcp-breakdown-insight"
            ):
                evidence.append({"title": finding["title"], "rows": finding["rows"]})
            finding.pop("rows")
    measurements = [
        _metric(key, audits[key])
        for key in metrics
        if audits.get(key)
        and audits[key].get("scoreDisplayMode") not in ("error", "notApplicable")
    ]
    focus = sorted(
        (
            m
            for m in measurements
            if m["score"] is not None and m["score"] < 0.9 and m["value"]
        ),
        key=lambda m: m["score"],
    )
    resources = _finding(
        "resource-summary", audits.get("resource-summary") or {}, "Performance"
    )["rows"]
    return {
        "name": name,
        "resources": resources,
        "evidence": evidence,
        "focus": focus[:2],
        "rated": any(m["score"] is not None for m in measurements),
        "scores": scores,
        "metrics": [m for m in measurements if m["value"]],
        "field": _field_data(payload),
        "version": lh.get("lighthouseVersion"),
        "measured": lh.get("fetchTime") or payload.get("analysisUTCTimestamp"),
        "final_url": public_location(lh.get("finalUrl")),
        "issue_count": sum(map(len, groups.values())),
        **groups,
        "passed": passed,
        "information": information,
    }


def report_data(run):
    return {
        "provider": "google",
        "report_version": GOOGLE_REPORT_VERSION,
        "executive_summary": {
            "target_url": run.url,
            "date": run.created_at.isoformat(),
            "search": _search(run.search_console),
        },
        "devices": [
            _device(name, value)
            for name, value in (("Mobile", run.mobile), ("Desktop", run.desktop))
            if value.get("lighthouseResult")
        ],
    }


def google_document(data, *, allow_private):
    devices = data["devices"]
    # Line up metrics by name even when Google omits one on a device.
    rows = {}
    for index, device in enumerate(devices):
        for metric in device["metrics"]:
            row = rows.setdefault(
                metric["name"],
                {"help": metric["help"], "values": [None] * len(devices)},
            )
            row["values"][index] = metric
    passed = {}
    for device in devices:
        for item in device["passed"]:
            key = (item["category"], item["title"])
            passed.setdefault(key, []).append(device["name"])
    checks = {}
    for (label, title), names in passed.items():
        checks.setdefault((label, " + ".join(names)), []).append(title)
    return render_to_string(
        "seo_audit/google_report.html",
        {
            "summary": data["executive_summary"],
            "search": data["executive_summary"]["search"],
            "devices": devices,
            "metrics": rows,
            "checks": checks,
            "has_ratings": any(d["rated"] for d in devices),
            "has_field": any(d["field"] for d in devices),
            "allow_private": allow_private,
        },
    )


def dashboard_summary(data):
    search = data["executive_summary"]["search"]
    return {
        "stage": "completed",
        **(
            {
                "search_console": {
                    "property": search["property"],
                    "totals": search["totals"],
                }
            }
            if search
            else {}
        ),
        "devices": {d["name"]: d["scores"] for d in data["devices"] if d["scores"]},
    }
