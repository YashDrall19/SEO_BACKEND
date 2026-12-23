from datetime import timedelta

import httpx
import pytest
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.utils import timezone

from accounts.models import User
from analytics.models import Enquiry
from core.security.ssrf import SafeHTTPResponse
from seo_audit.enquiry_audit import _claim, execute_enquiry_audit
from seo_audit.models import EnquiryAuditReport, SiteCrawl

pytestmark = pytest.mark.django_db
BASE = "https://acme.example"
ENDPOINT = "/api/v1/analytics/public/enquiries/"
FORM = {
    "name": "Aarav Mehta",
    "mobile": "9876543210",
    "country_name": "India",
    "country_code": "+91",
    "email": "aarav@acme.example",
    "website": BASE,
    "industry": "SaaS",
    "sub_industry": "B2B",
    "source": "audit_form",
}


@pytest.fixture(autouse=True)
def isolated(settings):
    cache.clear()
    settings.ENQUIRY_CRAWL_DELAY = 0
    settings.AUDIT_DEVICE_CHECKS = False
    yield
    cache.clear()


@pytest.fixture
def site(monkeypatch):
    requests = []
    monkeypatch.setattr(
        "core.security.ssrf._resolve_host_ips", lambda *args: ("93.184.216.34",)
    )

    def fetch(method, url, **kwargs):
        assert method == "GET"
        assert url.startswith(BASE + "/")
        requests.append(url)
        path = url[len(BASE) :]
        status = 200
        data = "<title>Page</title><h1>Hello</h1>"
        if path == "/robots.txt":
            data = f"User-agent: *\nDisallow: /private\nSitemap: {BASE}/index.xml"
        elif path == "/index.xml":
            data = f"<sitemapindex><sitemap><loc>{BASE}/pages.xml</loc></sitemap></sitemapindex>"
        elif path == "/pages.xml":
            data = (
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                + "".join(f"<url><loc>{BASE}/post/{i}</loc></url>" for i in range(15))
                + "<url><loc>https://elsewhere.example/page</loc></url></urlset>"
            )
        elif path == "/":
            data = """<title>Acme</title><h1>Welcome</h1><a href="/about">About</a>
            <a href="/about#top">Also about</a><a href="/private">Blocked</a>
            <a href="https://elsewhere.example/page">External</a><img src="/image.png">
            <a href="/jump">Redirect</a><a href="/missing">Link</a>
            <a href="/post/1">Post</a><a href="http://[">Malformed</a>"""
        elif path == "/jump":
            kwargs["check_redirect"]("http://127.0.0.1/private")
            pytest.fail("External redirect was followed")
        elif path == "/about":
            data += '<a href="/">Home</a><a href="/team">Team</a>'
        elif path == "/missing":
            status = 404
        return SafeHTTPResponse(
            status, {"content-type": "text/html"}, data.encode(), url
        )

    monkeypatch.setattr("seo_audit.enquiry_crawler.ssrf_safe_request", fetch)
    return requests


def submit(api_client, **overrides):
    resp = api_client.post(ENDPOINT, {**FORM, **overrides}, format="json")
    assert resp.status_code == 201, resp.data
    assert set(resp.data) == {"ok", "id"}
    return Enquiry.objects.get(pk=resp.data["id"])


@pytest.mark.django_db(transaction=True)
def test_private_full_site_report(api_client, site, auth_client, user_factory):
    enquiry = submit(api_client)
    report = enquiry.audit_report
    assert report.status == "queued" and not report.crawl_id
    assert enquiry.email == FORM["email"] and enquiry.website == BASE
    assert not site
    call_command("run_audit_worker", once=True)
    report.refresh_from_db()
    assert report.status == "completed", report.error_message
    assert report.crawl.status == "completed" and not report.crawl.is_public
    assert report.crawl.pages_crawled == len(report.report_json["pages"]) == 19
    assert report.report_json["crawl"]["coverage"] == "complete"
    assert "excluded" not in report.report_json["crawl"]
    assert report.report_json["sitemap"]["url_count"] == 16
    assert report.report_json["pillars"]["technical_seo"]["broken_pages_count"] == 1
    assert report.report_json["action_plan"] and report.overall_score > 0
    assert "Server &amp; HTML Health" in report.report_html
    assert BASE + "/post/14" in site and BASE + "/team" in site
    assert BASE + "/private" not in site and len(set(site)) == len(site)
    assert execute_enquiry_audit(report.id) is None
    assert SiteCrawl.objects.count() == 1

    url = f"/api/v1/seo-audit/admin/enquiries/{enquiry.pk}/"
    assert auth_client(user_factory()).get(url + "report/").status_code == 403
    admin = User.objects.create_superuser(
        email="admin@example.com", password="Str0ng!AdminPass2026"
    )
    client = auth_client(admin)
    summary = client.get(url + "report/").data
    assert "pages" not in summary["report_json"]
    assert "Findings by URL" not in summary["report_html"]
    assert "No saved layout measurements" in summary["report_html"]
    detail = client.get(url + "detailed-report/").data["report_html"]
    assert detail.index("Findings by URL") > detail.index("URL overview")
    assert "URL 19 / 19" in detail and "Duplicate title" in detail
    assert client.post(url + "resend-email/").status_code == 404
    assert client.post(url + "run-report/").status_code == 202
    call_command("run_audit_worker", once=True)
    report.refresh_from_db()
    assert report.status == "completed"
    assert not report.email_sent and not mail.outbox


def test_unsafe_site_saved_but_never_requested(api_client, site):
    enquiry = submit(api_client, website="http://127.0.0.1/admin")
    report = execute_enquiry_audit()
    assert enquiry.id == report.enquiry_id
    assert report.status == "failed" and report.crawl.status == "failed"
    assert "blocked" in report.error_message.lower()
    assert not site and not mail.outbox


def test_limit_and_stale_worker_recovery(api_client, site, settings):
    settings.ENQUIRY_CRAWL_MAX_PAGES = 2
    enquiry = submit(api_client)
    first = _claim(enquiry.audit_report.id)
    assert execute_enquiry_audit() is None
    EnquiryAuditReport.objects.update(updated_at=timezone.now() - timedelta(minutes=11))
    report = execute_enquiry_audit()
    assert report.crawl_id != first.crawl_id
    assert report.crawl.pages_crawled == 2
    assert report.report_json["crawl"]["coverage"] == "partial"
    assert "page limit" in report.report_json["crawl"]["limitations"]


def test_unavailable_page_does_not_abort_site(api_client, site, monkeypatch):
    from seo_audit import enquiry_crawler

    fetch = enquiry_crawler.ssrf_safe_request

    def flaky(method, url, **kwargs):
        if url == BASE + "/about":
            raise httpx.ReadTimeout("timeout")
        return fetch(method, url, **kwargs)

    monkeypatch.setattr(enquiry_crawler, "ssrf_safe_request", flaky)
    submit(api_client)
    report = execute_enquiry_audit()
    assert report.status == "completed"
    assert report.report_json["crawl"]["coverage"] == "partial"
    assert report.crawl.pages.filter(http_status=0).exists()
    assert report.crawl.pages.filter(url=BASE + "/post/14").exists()


def test_request_validation_and_no_contact_crawl(api_client):
    assert (
        api_client.post(ENDPOINT, {**FORM, "website": ""}, format="json").status_code
        == 400
    )
    submit(api_client, source="contact")
    assert not EnquiryAuditReport.objects.exists()


def test_atomic_queue_failure(api_client, monkeypatch):
    def fail(*args):
        raise RuntimeError("cannot queue")

    monkeypatch.setattr("seo_audit.enquiry_audit.enqueue_enquiry_audit", fail)
    with pytest.raises(RuntimeError):
        submit(api_client)
    assert not Enquiry.objects.exists()


def test_redirect_to_www_and_compressed_sitemap(api_client, site, monkeypatch):
    import gzip

    destination = "https://www.acme.example"

    def fetch(method, url, **kwargs):
        site.append(url)
        if url.endswith("/robots.txt"):
            return SafeHTTPResponse(404, {}, b"", url)
        if url == BASE + "/":
            kwargs["check_redirect"](destination + "/")
            return SafeHTTPResponse(200, {}, b"<title>Home</title>", destination + "/")
        if url == destination + "/sitemap.xml":
            xml = f"<urlset><url><loc>{destination}/news</loc></url></urlset>"
            return SafeHTTPResponse(200, {}, gzip.compress(xml.encode()), url)
        assert url == destination + "/news"
        return SafeHTTPResponse(
            200, {"x-robots-tag": "noindex"}, b"<title>News</title>", url
        )

    monkeypatch.setattr("seo_audit.enquiry_crawler.ssrf_safe_request", fetch)
    submit(api_client)
    report = execute_enquiry_audit()
    assert report.status == "completed"
    assert report.report_json["crawl"]["redirects"] == {BASE + "/": destination + "/"}
    assert destination + "/robots.txt" in site
    assert not report.crawl.pages.filter(title="News").exists()
    assert report.crawl.pages_crawled == 1


def test_rate_limited_site_stops_with_partial_report(api_client, site, monkeypatch):
    from seo_audit import enquiry_crawler

    original = enquiry_crawler.ssrf_safe_request

    def fetch(method, url, **kwargs):
        if url == BASE + "/about":
            return SafeHTTPResponse(429, {}, b"", url)
        return original(method, url, **kwargs)

    monkeypatch.setattr(enquiry_crawler, "ssrf_safe_request", fetch)
    submit(api_client)
    report = execute_enquiry_audit()
    assert report.report_json["crawl"]["coverage"] == "partial"
    assert report.crawl.pages_crawled == 1
    assert "429" in report.report_json["crawl"]["limitations"][0]


def test_admin_cannot_access_detailed_data(api_client, site, auth_client):
    enquiry = submit(api_client)
    url = f"/api/v1/seo-audit/admin/enquiries/{enquiry.pk}/"
    admin = User.objects.create_superuser(
        email="ordinary-admin@example.com", password="test-pass", role="admin"
    )
    client = auth_client(admin)
    assert client.get(url + "report/pdf/").status_code == 409
    report = execute_enquiry_audit()
    assert report.status == "completed"
    assert client.get(url + "detailed-report/").status_code == 403
    assert client.get(url + "detailed-report/pdf/").status_code == 403
    summary = client.get(url + "report/?detailed=true")
    assert summary.status_code == 200
    assert "Findings by URL" not in summary.data["report_html"]
    assert "pages" not in summary.data["report_json"]
    assert "findings" not in summary.data["report_json"]
    assert {"private", "no-store"} <= set(summary["Cache-Control"].split(", "))


def test_measured_layout_and_pdf_downloads(
    api_client, site, settings, auth_client, monkeypatch
):
    settings.AUDIT_DEVICE_CHECKS = True
    from seo_audit import enquiry_crawler

    original = enquiry_crawler.ssrf_safe_request

    def fetch(method, url, **kwargs):
        if url == BASE + "/":
            content = b"""<meta name="viewport" content="width=device-width,initial-scale=1">
              <link rel="stylesheet" href="/styles.css?v=2">
              <link rel="stylesheet" href="https://elsewhere.example/third-party.css">
              <title>Private page title</title><p>Mobile evidence</p><button></button>
              <script>document.body.innerHTML='unexpected'</script>"""
            return SafeHTTPResponse(200, {"content-type": "text/html"}, content, url)
        if url == BASE + "/styles.css?v=2":
            return SafeHTTPResponse(
                200,
                {"content-type": "text/css"},
                b"@media(max-width:600px){p{width:620px;font-size:9px}}",
                url,
            )
        if url.endswith("/index.xml"):
            return SafeHTTPResponse(200, {}, b"<urlset/>", url)
        return original(method, url, **kwargs)

    monkeypatch.setattr(enquiry_crawler, "ssrf_safe_request", fetch)
    enquiry = submit(api_client)
    report = execute_enquiry_audit()
    assert report.status == "completed", report.error_message
    mobile, desktop = report.report_json["devices"]
    assert mobile["small_text"] == mobile["overflow"] == mobile["skipped"] == 1
    assert desktop["small_text"] == desktop["overflow"] == 0
    assert desktop["tested"] == mobile["tested"] == 1
    url = f"/api/v1/seo-audit/admin/enquiries/{enquiry.pk}/"
    admin = User.objects.create_superuser(
        email="test-admin@example.com", password="test-pass", role="admin"
    )
    superadmin = User.objects.create_superuser(
        email="super@example.com", password="test-pass"
    )
    summary = auth_client(admin).get(url + "report/")
    assert "Mobile evidence" not in str(summary.data)
    detail = auth_client(superadmin).get(url + "detailed-report/").data["report_html"]
    assert (
        "Mobile evidence" in detail
        and "9px" in detail
        and "Horizontal overflow" in detail
    )
    assert "Private page title" in detail and "Next step" in detail
    for actor, endpoint in [
        (admin, "report/pdf/"),
        (superadmin, "detailed-report/pdf/"),
    ]:
        response = auth_client(actor).get(url + endpoint)
        assert response.status_code == 200
        assert response["Content-Type"] == "application/pdf"
        assert "attachment;" in response["Content-Disposition"]
        assert response.content.startswith(b"%PDF-") and len(response.content) > 10000
    assert not mail.outbox


def test_measure_existing_report_without_replacing_crawl(
    api_client, site, settings, monkeypatch
):
    submit(api_client)
    report = execute_enquiry_audit()
    before = (report.crawl_id, report.overall_score, report.created_at)
    settings.AUDIT_DEVICE_CHECKS = True
    call_command("measure_audit_layouts", str(report.pk))
    report.refresh_from_db()
    assert before == (report.crawl_id, report.overall_score, report.created_at)
    assert all(d["tested"] == 18 for d in report.report_json["devices"])
    assert "Layout measurements collected separately" in report.report_html
    assert "No saved layout measurements" not in report.report_html
    assert not mail.outbox


def test_only_main_pages_are_requested_and_reported(api_client, site, monkeypatch, settings):
    from seo_audit.report_details import saved_document

    settings.ENQUIRY_CRAWL_MAX_PAGES = 4
    requests = []

    def fetch(method, url, **kwargs):
        requests.append(url)
        path = url.removeprefix(BASE)
        if path == "/robots.txt":
            body = "User-agent: *\nAllow: /"
        elif path == "/sitemap.xml":
            body = (
                f"<urlset><url><loc>{BASE}/blogs?tag=extra</loc></url>"
                f"<url><loc>{BASE}/shop?sort=price</loc></url></urlset>"
            )
        elif path == "/blogs":
            body = "".join(f'<a href="?tag={i}">Tag</a>' for i in range(155))
            body += '<a href="/games?mode=fast#top">Play</a><a href="/games?car=red">Car</a>'
        else:
            body = "<title>Main</title>"
        return SafeHTTPResponse(200, {}, body.encode(), url)

    monkeypatch.setattr("seo_audit.enquiry_crawler.ssrf_safe_request", fetch)
    submit(api_client, website=BASE + "/blogs?utm_source=news")
    report = execute_enquiry_audit()
    assert report.status == "completed", report.error_message
    expected = {BASE + path for path in ("/", "/blogs", "/games", "/shop")}
    assert len(requests) == 6
    assert set(requests) == expected | {BASE + "/robots.txt", BASE + "/sitemap.xml"}
    assert set(report.crawl.pages.values_list("url", flat=True)) == expected
    assert report.crawl.summary["progress"] == {"discovered": 4, "processed": 4, "waiting": 0}
    assert report.crawl.summary["coverage"] == "complete"
    assert "excluded" not in report.crawl.summary
    assert report.report_json["executive_summary"]["scored_pages"] == 4
    detail = saved_document(report, detailed=True)
    assert "URL 4 / 4" in detail and "?tag=" not in detail and "?utm_source=" not in detail


def test_page_redirect_never_follows_query_variants(api_client, site, monkeypatch):
    def fetch(method, url, **kwargs):
        site.append(url)
        if url.endswith(("robots.txt", "sitemap.xml")):
            return SafeHTTPResponse(404, {}, b"", url)
        if url == BASE + "/":
            kwargs["check_redirect"](BASE + "/blogs?tag=latest")
            pytest.fail("Followed a query redirect")
        return SafeHTTPResponse(200, {}, b"<title>Blog</title>", url)

    monkeypatch.setattr("seo_audit.enquiry_crawler.ssrf_safe_request", fetch)
    submit(api_client)
    report = execute_enquiry_audit()
    assert report.status == "completed", report.error_message
    assert report.crawl.pages.get().url == BASE + "/blogs"
    assert report.crawl.summary["landing_url"] == BASE + "/blogs"
    assert all("?" not in url for url in site)


def test_nonindexable_paths_do_not_change_report_scores_or_page_totals(api_client, site, monkeypatch):
    from seo_audit.report_details import saved_document

    def fetch(method, url, **kwargs):
        if url.endswith("robots.txt") or url.endswith("sitemap.xml"):
            return SafeHTTPResponse(404, {}, b"", url)
        html = '<title>Blog</title><meta name="description" content="Unique"><img alt="A">'
        headers = {}
        if url == BASE + "/":
            html += '<a href="/tag">Tag</a><a href="/page/2">Other</a><a href="/mode">Game</a>'
        elif url.endswith("/tag"):
            headers["x-robots-tag"] = "noindex"
        elif url.endswith("/mode"):
            html += '<link rel="canonical" href="/">'
        else:
            html = '<title>Page two</title><link rel="canonical" href="/page/2">'
        if url.endswith(("/tag", "/mode")):
            html += "<img>" * 500 + "a" * 600000
        return SafeHTTPResponse(200, headers, html.encode(), url)

    monkeypatch.setattr("seo_audit.enquiry_crawler.ssrf_safe_request", fetch)
    submit(api_client)
    report = execute_enquiry_audit()
    data = report.report_json
    assert report.crawl.pages.count() == report.crawl.pages_crawled == 2
    assert data["executive_summary"]["scored_pages"] == 2
    assert data["pillars"]["on_page_seo"]["images_total"] == 1
    assert data["pillars"]["performance"]["avg_page_size_kb"] < 1
    assert data["crawl"]["progress"] == {"discovered": 2, "processed": 2, "waiting": 0}
    assert {row["url"] for row in data["pages"]} == {BASE + "/", BASE + "/page/2"}
    assert not any("Duplicate" in issue for row in data["pages"] for issue in row["issues"])
    detail = saved_document(report, detailed=True)
    assert "URL 2 / 2" in detail and "Excluded" not in detail
    assert "Core Web Vitals" in report.report_html
    # Simulate an old worker that persisted every observed URL in version 3.
    from analytics.serializers import EnquiryAuditSummarySerializer

    crawl = report.crawl
    for path, fields in [
        ("/hidden", {"noindex": True}),
        ("/copy", {"canonical_url": BASE + "/"}),
        ("/?page=5", {}),
        ("/?tag=missing", {"http_status": 404}),
    ]:
        crawl.pages.create(url=BASE + path, **{"http_status": 200, **fields})
    crawl.pages_crawled = 6
    crawl.summary.pop("report_version")
    crawl.summary["progress"] = {"processed": 6, "discovered": 6, "waiting": 0}
    crawl.save()
    report.report_html = "stale"
    report.report_json["report_version"] = 3
    report.save()
    assert EnquiryAuditSummarySerializer(report).data["pages_crawled"] == 2
    assert "2 URLs reported" in saved_document(report)
    assert "URL 2 / 2" in saved_document(report, detailed=True)
    call_command("rebuild_audit_reports", report_id=str(report.pk))
    report.refresh_from_db()
    assert report.report_json["report_version"] == 4
    assert report.crawl.pages.count() == 6
    assert report.crawl.pages_crawled == len(report.report_json["pages"]) == 2
    assert "Excluded" not in saved_document(report, detailed=True)
    assert report.report_json["executive_summary"]["scored_pages"] == 2


def test_no_eligible_page_has_no_score(api_client, site, monkeypatch):
    def fetch(method, url, **kwargs):
        if url.endswith("robots.txt") or url.endswith("sitemap.xml"):
            return SafeHTTPResponse(404, {}, b"", url)
        return SafeHTTPResponse(200, {}, b'<meta name="robots" content="noindex">', url)

    monkeypatch.setattr("seo_audit.enquiry_crawler.ssrf_safe_request", fetch)
    submit(api_client)
    report = execute_enquiry_audit()
    assert report.status == "completed" and report.overall_score is None
    assert report.crawl.pages_crawled == 0 and not report.crawl.pages.exists()
    assert "No eligible HTML pages" in report.report_html
    assert "N/A" in report.report_html
