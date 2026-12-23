from types import SimpleNamespace

import pytest

from seo_audit.browser import device_inspector
from seo_audit.report_details import analyze_pages
from seo_audit.scope import exclusion
from seo_audit.services import parse_html_seo_signals

BASE = "https://example.org"


def snapshot(path, *, words=80, text=5, examples=()):
    checks = {
        key: {"count": 0, "examples": []}
        for key in ("smallText", "smallTargets", "wideMedia", "unnamedControls")
    }
    checks["smallText"] = {"count": len(examples), "examples": list(examples)}
    return SimpleNamespace(
        url=BASE + path,
        canonical_url="",
        noindex=False,
        http_status=200,
        device_checks={
            "Mobile": {
                "textBlocks": text,
                "overflow": 0,
                "layoutWidth": 390,
                "controls": 0,
                "media": 0,
                "checks": checks,
            }
        },
        title=path,
        meta_description=path,
        issues=[],
        headings={},
        has_viewport=True,
        images_total=0,
        schema_types=[],
        word_count=words,
        response_time_ms=200,
    )


def test_query_and_relative_canonical_scope():
    url = BASE + "/news?page=2"
    assert not exclusion(url, "?page=2#top", False)
    assert not exclusion(url, "", False)
    assert exclusion(url, "/news", False)
    assert exclusion(url, url, True)
    assert not exclusion(BASE + "/", "https://EXAMPLE.org:443", False)
    signals = parse_html_seo_signals(
        url, 200, '<base href="/articles/"><link rel="canonical" href="item">'
    )
    assert signals["canonical_url"] == BASE + "/articles/item"


@pytest.mark.parametrize(
    "path", ["/learn-typing/chapter-105", "/games/type-runner", "/tools/calculator"]
)
def test_short_interactive_pages_retain_heading_checks(path):
    flags = parse_html_seo_signals(BASE + path, 200, "<p>Try it</p>")["issues"]
    assert "Missing H1 heading" in flags
    assert not any("Thin content" in flag for flag in flags)
    assert (
        "Thin content (< 300 words)"
        in parse_html_seo_signals(BASE + "/article", 200, "<p>Intro</p>")["issues"]
    )


def test_shared_elements_count_once_without_hiding_local_evidence():
    badge = "span · NEW · 9px"
    local = "span · Sidebar · 11px"
    pages = [snapshot(f"/{i}", examples=[badge]) for i in range(4)]
    pages.append(snapshot("/other", examples=[local]))
    assert not analyze_pages(pages)[2]  # Exactly 80% is below the threshold.
    pages.append(snapshot("/more", examples=[badge, badge, local]))
    rows, devices, shared = analyze_pages(pages)
    assert len(shared) == 1 and shared[0]["counts"] == {"Mobile": 5}
    assert devices[0]["small_text"] == 2
    assert devices[0]["template_only"] == 4 and devices[0]["clear"] == 0
    assert rows[-1]["issues"][0]["evidence"] == [local]


def test_blank_layout_not_counted_as_pass():
    rows, devices, _ = analyze_pages([snapshot("/app", words=51, text=0)])
    assert devices[0]["clear"] == 0 and devices[0]["blank"] == 1
    assert rows[0]["issues"][0]["label"] == "Requires JS to render"


def test_inline_links_and_standalone_targets_in_chromium(settings):
    settings.AUDIT_DEVICE_CHECKS = True
    with device_inspector() as inspector:
        result = inspector.inspect(
            """<style>body{font-size:14px}button{width:16px;height:16px}</style>
            <p>Read <a href="/text">this link</a> now</p>
            <footer><span>Created by <a href="/creator">Author</a></span></footer>
            <span><a href="/note">More information</a></span><nav><a href="/nav">Standalone</a></nav>
            <button aria-label="go"></button>""",
            BASE,
            lambda *_: None,
        )
    for device in ("Mobile", "Desktop"):
        view = result[device]
        assert view["controls"] == 5 and view["targetCandidates"] == 2
        assert view["checks"]["smallTargets"]["count"] == 2
        assert "Standalone" in str(view["checks"]["smallTargets"]["instances"])
