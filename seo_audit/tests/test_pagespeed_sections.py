from datetime import UTC, datetime
from types import SimpleNamespace

from seo_audit import google_client
from seo_audit.diagnostics import measurements
from seo_audit.google_report import google_document, report_data
from seo_audit.pagespeed_evidence import evidence
from seo_audit.report_details import saved_document


def snapshot(monkeypatch):
    audits = {
        "speed-index": {
            "numericValue": 2250,
            "numericUnit": "millisecond",
            "score": 0.65,
        },
        "cumulative-layout-shift": {
            "score": 1,
            "numericValue": 0,
            "numericUnit": "unitless",
        },
        "render-blocking-insight": {
            "title": "Render-blocking requests",
            "displayValue": "Est savings of 510 ms",
            "score": 0,
            "metricSavings": {"LCP": 510, "CLS": 0},
            "details": {
                "type": "table",
                "items": [
                    {
                        "url": "https://cdn.example.org/main.css?token=never-include#fragment",
                        "wastedMs": 510,
                        "node": {"snippet": "never-include"},
                    }
                ],
            },
        },
        "unused-javascript": {
            "title": "Reduce unused JavaScript",
            "score": 0.5,
            "details": {
                "type": "opportunity",
                "overallSavingsBytes": 2048,
                "items": [],
            },
        },
        "diagnostic-note": {
            "title": "Tasks",
            "score": 1,
            "scoreDisplayMode": "informative",
            "displayValue": "4 tasks",
        },
        "passed": {"title": "Compression enabled", "score": 1},
        "internal": {"score": 0, "title": "Hidden title", "displayValue": "123 ms"},
        "manual": {"scoreDisplayMode": "manual", "title": "Manual test"},
        "na": {"scoreDisplayMode": "notApplicable", "title": "NA test"},
        "broken": {
            "score": 0,
            "scoreDisplayMode": "error",
            "title": "Broken test",
            "errorMessage": "diagnostic only",
        },
    }
    refs = [
        {"id": key, "group": group}
        for key, group in [
            ("speed-index", "metrics"),
            ("render-blocking-insight", "insights"),
            ("render-blocking-insight", "insights"),
            ("unused-javascript", "diagnostics"),
            ("diagnostic-note", "diagnostics"),
            ("passed", "insights"),
            ("internal", "hidden"),
            ("manual", "diagnostics"),
            ("na", "diagnostics"),
            ("broken", "diagnostics"),
        ]
    ]
    payload = {
        "lighthouseResult": {
            "categories": {"performance": {"score": 0.85, "auditRefs": refs}},
            "audits": audits,
            "fullPageScreenshot": {"data": "never-include"},
        }
    }
    monkeypatch.setattr(google_client, "_request", lambda *args, **kwargs: payload)
    details = {}
    result = measurements(
        google_client.pagespeed(None, "https://example.org/", "desktop"),
        details,
        "desktop",
    )
    assert details["errors"][0]["message"] == "diagnostic only"
    assert "never-include" not in str(result)
    return SimpleNamespace(
        url="https://example.org/",
        created_at=datetime.now(UTC),
        desktop=result,
        mobile={},
        search_console={},
    )


def test_report_sections_and_evidence_access(monkeypatch):
    data = report_data(snapshot(monkeypatch))
    (d,) = data["devices"]
    assert d["issue_count"] == 2
    assert [x["key"] for x in d["insights"]] == ["render-blocking-insight"]
    assert [x["key"] for x in d["diagnostics"]] == ["unused-javascript"]
    assert len(d["passed"]) == 1 and len(d["information"]) == 1
    assert [m["value"] for m in d["metrics"]] == ["2.25 s", "0"]
    for privileged in (True, False):
        html = google_document(data, allow_private=privileged)
        assert all(
            x in html
            for x in (
                "Metrics",
                "Insights",
                "Diagnostics",
                "510 ms",
                "2.0 KiB",
                "4 tasks",
                "Desktop",
            )
        )
        assert all(
            x not in html
            for x in (
                "Manual test",
                "NA test",
                "Broken test",
                "Hidden title",
                "diagnostic only",
                "never-include",
            )
        )
        assert ("cdn.example.org/main.css" in html) is privileged
        assert ("Compression enabled" in html) is privileged


def test_nested_evidence_is_bounded_and_filtered():
    rows = [
        {
            "label": "Resource load delay",
            "duration": 100.75,
            "node": {"selector": "hidden"},
        }
    ] * 30
    result = evidence({"details": {"type": "list", "items": [{"items": rows}]}})
    assert len(result["evidence"]) == 12
    assert result["evidence"][0]["metrics"] == {"duration": 100.75}
    assert "hidden" not in str(result)
    assert not evidence(
        {"details": {"items": [{"url": "data:text/html,hidden", "totalBytes": 200}]}}
    )
    result = evidence(
        {
            "details": {
                "type": "checklist",
                "items": {"compressed": {"label": "Compressed", "value": False}},
            }
        }
    )
    assert result["evidence"][0]["passed"] is False


def test_saved_report_reuses_original_snapshot(monkeypatch):
    run = snapshot(monkeypatch)
    run.desktop["loadingExperience"] = {
        "origin_fallback": True,
        "metrics": {
            "CUMULATIVE_LAYOUT_SHIFT_SCORE": {"percentile": 14, "category": "AVERAGE"}
        },
    }
    report = SimpleNamespace(
        provider="google",
        attempt_id=1,
        report_html="original",
        report_json={"report_version": 3},
        google_runs=SimpleNamespace(get=lambda pk: run),
    )
    html = saved_document(report, detailed=True)
    assert "Desktop · Origin" in html and "0.14" in html and "Needs improvement" in html
    assert "Insights" in html and "Diagnostics" in html
    assert report.report_html == "original" and report.report_json == {
        "report_version": 3
    }
