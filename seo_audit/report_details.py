"""Derive both report views from one set of saved observations."""

from collections import Counter

from django.template.loader import render_to_string

from seo_audit.browser import PROFILES
from seo_audit.scope import REPORT_VERSION, interactive, page_exclusion

# Each finding carries a review priority, an explanation and a concrete next step.
GUIDANCE = {
    "Requires JS to render": (
        "Review",
        "The HTML contains text but the offline browser found no visible text elements.",
        "Verify hydration, hidden content and missing styles in a live browser with JavaScript enabled.",
    ),
    "Empty layout": (
        "Review",
        "No visible text or controls were measured in the offline browser.",
        "Confirm the page loads and inspect any interactive content in a live browser.",
    ),
    "Missing <title>": (
        "High",
        "The page lacks a clear search result title.",
        "Write a unique title describing the primary topic and intent.",
    ),
    "Title exceeds": (
        "Review",
        "A long title can obscure the main topic in search results.",
        "Move the distinguishing words to the beginning and remove repetition.",
    ),
    "Missing meta": (
        "Medium",
        "Search engines must choose a snippet without a suggested description.",
        "Summarize this page’s value in a distinct meta description.",
    ),
    "Meta description exceeds": (
        "Review",
        "Important information may be cut from the snippet.",
        "Lead with the core benefit and shorten repeated wording.",
    ),
    "Missing H1": (
        "Medium",
        "Readers may struggle to identify the main subject.",
        "Add a descriptive top-level heading to the main content.",
    ),
    "Multiple H1": (
        "Review",
        "Several top-level headings may make the hierarchy unclear.",
        "Review section nesting and use H2 and H3 for subordinate topics.",
    ),
    "Thin content": (
        "Review",
        "The extracted text is short. Some page types legitimately need little copy.",
        "Check intent and add useful answers only where information is missing.",
    ),
    "Missing canonical": (
        "Medium",
        "Similar URL variants may compete for indexing.",
        "Set an absolute canonical URL to the preferred indexable version.",
    ),
    "Missing mobile viewport": (
        "High",
        "A phone browser may shrink a desktop layout to fit.",
        "Set the viewport to width=device-width, initial-scale=1 and test without disabling zoom.",
    ),
    "image(s) missing alt": (
        "Medium",
        "Images without useful alternatives can hide meaning from screen reader users.",
        "Describe meaningful images. Keep empty alt attributes on decorative images.",
    ),
    "Slow server": (
        "Medium",
        "The observed HTTP download took over 800 ms, which can delay rendering.",
        "Profile redirects, caching, server work and payload size. Repeat the measurement.",
    ),
    "HTTP status 4": (
        "High",
        "The server rejected the request or could not find the page.",
        "Check access rules and referring links. Restore the URL or redirect to an equivalent page.",
    ),
    "HTTP status 5": (
        "High",
        "A server error prevented access to the page.",
        "Review server logs, dependencies and upstream timeouts. Retest the URL.",
    ),
    "Fetch failed": (
        "High",
        "The crawler could not obtain an HTML response.",
        "Check DNS, TLS, response size and redirect policy before retrying.",
    ),
    "Noindex": (
        "Review",
        "The page asks search engines to exclude it.",
        "Keep this for intentionally private content. Otherwise remove noindex from HTML and response headers.",
    ),
    "Duplicate title": (
        "Medium",
        "Multiple URLs use the same title, making their topics hard to distinguish.",
        "Differentiate the titles or consolidate equivalent pages.",
    ),
    "Duplicate description": (
        "Review",
        "The same snippet is suggested for multiple pages.",
        "Describe what is distinctive about this specific URL.",
    ),
    "Horizontal overflow": (
        "High",
        "Content extends past the layout width and may require sideways scrolling.",
        "Check fixed widths, tables and long strings. Use flexible widths and wrapping.",
    ),
    "Wide layout": (
        "High",
        "The browser uses a wider layout than the requested screen.",
        "Check viewport settings and remove fixed minimum widths from page containers.",
    ),
    "Small text": (
        "Medium",
        "Visible text below 12 CSS pixels may be hard to read.",
        "Increase the base font size and verify text remains readable at narrow widths.",
    ),
    "Small controls": (
        "Review",
        "Controls under 24 CSS pixels on either side can be difficult to select.",
        "Check spacing and inline-link exceptions. Increase padding where targets are crowded.",
    ),
    "Wide media": (
        "Medium",
        "An image, table or other element exceeds the layout width.",
        "Scale media responsively and contain wide tables in scrollable wrappers.",
    ),
    "Unnamed controls": (
        "High",
        "A visible control lacks an obvious accessible label in the captured markup.",
        "Check the accessible name and add a visible label, associated label or aria-label.",
    ),
}
DEVICE_RULES = {
    "smallText": ("Small text", "textBlocks", "text elements"),
    "smallTargets": ("Small controls", "controls", "controls"),
    "wideMedia": ("Wide media", "media", "media or table elements"),
    "unnamedControls": ("Unnamed controls", "controls", "controls"),
}


def explain(label, source="SEO", evidence=()):
    level, impact, fix = next(
        (advice for match, advice in GUIDANCE.items() if match in label),
        (
            "Review",
            "This check requires verification.",
            "Inspect the response and retest after correcting the cause.",
        ),
    )
    return {
        "label": label,
        "source": source,
        "level": level,
        "impact": impact,
        "fix": fix,
        "evidence": evidence,
    }


def element_counts(observed, key):
    check = observed["checks"][key]
    if "targetCandidates" in observed:
        return check.get("instances", {})
    # Older snapshots saved at most three examples. Only merge matching evidence.
    return Counter(
        example for example in check["examples"] if example.count(" · ") >= 2
    )


def template_findings(pages):
    shared = {}
    for name in PROFILES:
        views = [p.device_checks[name] for p in pages if p.device_checks.get(name)]
        frequency = Counter(
            (key, example)
            for view in views
            for key in DEVICE_RULES
            for example in element_counts(view, key)
        )
        for identity, count in frequency.items():
            if count >= 2 and count * 5 > len(views) * 4:
                shared.setdefault(identity, {})[name] = count
    return shared


def device_profile(page, name, width, shared):
    observed = page.device_checks.get(name)
    if not observed:
        return None
    checks = observed["checks"]
    issues = []
    strengths = []
    grouped = set()
    local = {}
    blank = observed["textBlocks"] == 0 and (
        page.word_count > 50 or not observed["controls"]
    )
    if blank:
        label = "Requires JS to render" if page.word_count > 50 else "Empty layout"
        issues.append(
            explain(
                label, name, [f"{page.word_count} HTML words · 0 visible text elements"]
            )
        )
    overflow = observed["overflow"]
    if overflow:
        issues.append(explain(f"Horizontal overflow · {overflow} px", name))
    elif not blank and observed["layoutWidth"] <= width + 1:
        strengths.append("Fits screen width")
    if observed["layoutWidth"] > width + 1:
        issues.append(
            explain(f"Wide layout · {observed['layoutWidth']} px on {width} px", name)
        )
    for key, (title, group, units) in DEVICE_RULES.items():
        instances = element_counts(observed, key)
        repeated = {e for e in instances if name in shared.get((key, e), {})}
        grouped.update((key, e) for e in repeated)
        count = checks[key]["count"] - sum(instances[e] for e in repeated)
        local[key] = count
        total = (
            observed.get("targetCandidates", observed[group])
            if key == "smallTargets"
            else observed[group]
        )
        examples = list(dict.fromkeys([*checks[key]["examples"], *instances]))
        if count:
            issues.append(
                explain(
                    f"{title} · {count} of {total} {units}",
                    name,
                    [e for e in examples if e not in repeated][:3],
                )
            )
        elif total and not repeated and not blank:
            strengths.append(
                {
                    "smallText": "Text ≥12 px",
                    "smallTargets": "Controls ≥24 px",
                    "wideMedia": "Media fits",
                    "unnamedControls": "Control labels detected",
                }[key]
            )
    return {
        **observed,
        "strengths": strengths,
        "issues": issues,
        "name": name,
        "blank": blank,
        "local": local,
        "grouped": len(grouped),
    }


def analyze_pages(pages):
    pages = [p for p in pages if not page_exclusion(p)]
    valid = [p for p in pages if 200 <= p.http_status < 300]
    shared = template_findings(valid)
    templates = [
        {**explain(DEVICE_RULES[key][0], "Template", [example]), "counts": counts}
        for (key, example), counts in shared.items()
    ]
    titles = Counter(p.title.casefold() for p in valid if p.title)
    descriptions = Counter(
        p.meta_description.casefold() for p in valid if p.meta_description
    )
    devices = {
        name: {
            "name": name,
            "width": w,
            "height": h,
            "tested": 0,
            "clear": 0,
            "blank": 0,
            "template_only": 0,
            "legacy": 0,
            "overflow": 0,
            "small_text": 0,
            "targets": 0,
            "unnamed": 0,
            "media": 0,
            "skipped": 0,
        }
        for name, (w, h) in PROFILES.items()
    }
    rows = []
    for page in pages:
        ok = 200 <= page.http_status < 300
        issues = [
            explain(label)
            for label in page.issues
            if not (
                label.startswith("Thin content")
                and interactive(page.url, page.schema_types)
            )
        ]
        strengths = []
        profiles = []
        if ok:
            for label, value, counter in [
                ("title", page.title, titles),
                ("description", page.meta_description, descriptions),
            ]:
                if value and counter[value.casefold()] > 1:
                    issues.append(
                        explain(
                            f"Duplicate {label} · shared by {counter[value.casefold()]} URLs"
                        )
                    )
            strengths = [
                label
                for passed, label in (
                    (
                        page.title and titles[page.title.casefold()] == 1,
                        "Distinct title",
                    ),
                    (
                        page.meta_description
                        and descriptions[page.meta_description.casefold()] == 1,
                        "Distinct description",
                    ),
                    (len(page.headings.get("h1", [])) == 1, "Single H1"),
                    (page.canonical_url, "Canonical declared"),
                    (page.has_viewport, "Viewport declared"),
                    (
                        page.images_total and not page.images_missing_alt,
                        "All images have alt text",
                    ),
                    (page.schema_types, "Structured data detected"),
                    (0 < page.response_time_ms <= 800, "Response within 800 ms"),
                )
                if passed
            ]
            for name, summary in devices.items():
                profile = device_profile(page, name, summary["width"], shared)
                if not profile:
                    continue
                profiles.append(profile)
                issues.extend(profile["issues"])
                summary["tested"] += 1
                summary["skipped"] += bool(page.device_checks.get("styles_skipped"))
                summary["blank"] += profile["blank"]
                summary["legacy"] += "targetCandidates" not in profile
                if not profile["issues"]:
                    summary["template_only" if profile["grouped"] else "clear"] += 1
                summary["overflow"] += bool(
                    profile["overflow"] or profile["layoutWidth"] > summary["width"] + 1
                )
                for key, metric in (
                    ("smallText", "small_text"),
                    ("smallTargets", "targets"),
                    ("unnamedControls", "unnamed"),
                    ("wideMedia", "media"),
                ):
                    summary[metric] += bool(profile["local"][key])
        rows.append(
            {
                "page": page,
                "ok": ok,
                "strengths": strengths,
                "devices": profiles,
                "issues": issues,
            }
        )
    return rows, list(devices.values()), templates


def render_document(data, crawl, rows, devices, *, detailed=False):
    tech = data["pillars"]["technical_seo"]
    onpage = data["pillars"]["on_page_seo"]
    perf = data["pillars"]["performance"]
    total = sum(len(row["issues"]) for row in rows)
    priorities = Counter(issue["level"] for row in rows for issue in row["issues"])
    scored = sum(row["ok"] for row in rows)
    urls = {r["page"].url for r in rows}
    actions = list(data.get("action_plan", []))
    for d in devices:
        if d["blank"]:
            actions.append(
                {
                    "priority": "Review rendering",
                    "pillar": d["name"],
                    "issue": f"{d['blank']} pages had no measurable text",
                    "recommendation": "Check JavaScript rendering and CSS visibility in a live browser.",
                }
            )
        if (
            d["overflow"]
            or d["unnamed"]
            or d["targets"]
            or d["small_text"]
            or d["media"]
        ):
            checks = []
            if d["overflow"] or d["media"]:
                checks.append("check fixed widths and contain oversized elements")
            if d["small_text"]:
                checks.append("increase small text")
            if d["targets"] or d["unnamed"]:
                checks.append("review control labels and target sizes")
            steps = ", ".join(checks)
            actions.insert(
                0,
                {
                    "priority": "Review layout",
                    "pillar": d["name"],
                    "issue": f"{d['tested'] - d['clear'] - d['template_only']} of {d['tested']} pages need a layout review",
                    "recommendation": steps[0].upper() + steps[1:] + ".",
                },
            )
    actions.sort(key=lambda a: a["priority"] != "High Impact")
    return render_to_string(
        "seo_audit/report.html",
        {
            "detailed": detailed,
            "crawl": crawl,
            "audit": data["crawl"],
            "findings": [f for f in crawl.findings if f.get("url") in urls],
            "tech": tech,
            "onpage": onpage,
            "perf": perf,
            "summary": data["executive_summary"],
            "actions": actions,
            "scores": [
                ("Overall", data["executive_summary"]["overall_score"]),
                ("Technical SEO", tech["score"]),
                ("On-page SEO", onpage["score"]),
                ("Server & HTML Health", perf["score"]),
            ],
            "devices": devices,
            "rows": rows if detailed else rows[:10],
            "scored": scored,
            "templates": data.get("template_issues", []),
            "legacy": any(d["legacy"] for d in devices),
            "row_count": len(rows),
            "total": total,
            "high": priorities["High"],
            "medium": priorities["Medium"],
            "review": priorities["Review"],
            "affected": sum(bool(r["issues"]) for r in rows),
            "incomplete": any(d["tested"] < scored for d in devices),
        },
    )


def saved_document(report, *, detailed=False):
    if report.provider == "google":
        from seo_audit.google_report import (
            GOOGLE_REPORT_VERSION,
            google_document,
            report_data,
        )

        data = report.report_json
        if (
            data.get("report_version") != GOOGLE_REPORT_VERSION
            or not report.report_html
        ):
            # Older snapshots predate the unified report. Never rewrite their history.
            data = report_data(report.google_runs.get(pk=report.attempt_id))
        elif detailed:
            return report.report_html
        return google_document(data, allow_private=detailed)
    if not detailed and report.report_json.get("report_version") == REPORT_VERSION:
        return report.report_html
    if not report.crawl_id:
        return report.report_html
    if report.report_json.get("report_version", 0) < REPORT_VERSION:
        # Keep both views consistent until the stored scores are upgraded.
        from seo_audit.report_generator import build_enquiry_audit_report

        built = build_enquiry_audit_report(
            enquiry=report.enquiry,
            crawl=report.crawl,
            device_check_date=report.report_json.get("executive_summary", {}).get(
                "device_check_date"
            ),
        )
        for field, value in built.items():
            setattr(report, field, value)
        if not detailed:
            return report.report_html
    rows, devices, templates = analyze_pages(
        list(report.crawl.pages.order_by("created_at", "id"))
    )
    return render_document(
        {**report.report_json, "template_issues": templates},
        report.crawl,
        rows,
        devices,
        detailed=detailed,
    )
