import pytest
from django.core.cache import cache

from core.security.ssrf import SafeHTTPResponse
from seo_audit.models import SiteCrawl
from seo_audit.services import FetchedPage, PlainHTMLFetcher, execute_crawl


@pytest.mark.django_db
def test_preview_and_project_crawl_deduplicate_before_page_limit(monkeypatch):
    base = "https://example.com"
    requests = []

    def fetch(method, url, **kwargs):
        requests.append(url)
        if url == base + "/":
            links = '<a href="/?mode=light">Home</a>'
            links += "".join(f'<a href="/blog?tag={i}">Blog</a>' for i in range(20))
            links += '<a href="/shop">Shop</a>'
            return SafeHTTPResponse(200, {}, links.encode(), url)
        if url == base + "/blog":
            kwargs["check_redirect"](base + "/shop?sort=asc")
            pytest.fail("Followed a query redirect")
        return SafeHTTPResponse(200, {}, b"<title>Shop</title>", url)

    monkeypatch.setattr("seo_audit.services.ssrf_safe_request", fetch)
    monkeypatch.setattr("seo_audit.services._check_robots_and_sitemap", lambda *a, **kw: ({}, {}))
    crawl = SiteCrawl.objects.create(root_url=base + "?ref=ad")
    execute_crawl(crawl, max_pages=3)
    assert requests == [base + "/", base + "/blog", base + "/shop"]
    assert crawl.pages_crawled == crawl.pages.count() == 2


@pytest.mark.django_db
def test_crawl_ssrf_and_hourly_rate_limit_and_isolation(auth_client, user_factory, project_factory, monkeypatch):
    alice = user_factory(email="crawler@example.com")
    bob = user_factory(email="other@example.com")
    project = project_factory(alice, domain_url="https://example.com")

    alice_client = auth_client(alice)
    bob_client = auth_client(bob)

    # SSRF attempt rejected
    ssrf_resp = alice_client.post(
        "/api/v1/seo-audit/crawls/run/",
        {"project_id": str(project.id), "url": "https://127.0.0.1/secret"},
        format="json",
    )
    assert ssrf_resp.status_code == 400

    # Mock URL validation & fetcher for valid public crawl
    monkeypatch.setattr("seo_audit.services.validate_public_url", lambda url, allow_http=False: None)
    monkeypatch.setattr("seo_audit.services._check_robots_and_sitemap", lambda url, allow_http=False: ({"present": True}, {"present": True}))
    monkeypatch.setattr(
        PlainHTMLFetcher,
        "fetch",
        lambda self, url: FetchedPage(
            url=url,
            status_code=200,
            html="<html><head><title>Example Home</title><meta name='description' content='Desc'></head><body><h1>Hero</h1><p>" + ("word " * 350) + "</p></body></html>",
        ),
    )

    crawl_ids = []
    for _ in range(5):
        r = alice_client.post(
            "/api/v1/seo-audit/crawls/run/",
            {"project_id": str(project.id), "url": "https://example.com"},
            format="json",
        )
        assert r.status_code == 202
        crawl_ids.append(r.data["id"])

    # 6th crawl within an hour is throttled
    r6 = alice_client.post(
        "/api/v1/seo-audit/crawls/run/",
        {"project_id": str(project.id), "url": "https://example.com"},
        format="json",
    )
    assert r6.status_code == 429

    # Bob receives 404 for Alice's crawl
    assert bob_client.get(f"/api/v1/seo-audit/crawls/{crawl_ids[0]}/").status_code == 404


@pytest.mark.django_db
def test_public_audit_rate_limit(api_client, monkeypatch):
    cache.clear()
    monkeypatch.setattr("seo_audit.services.validate_public_url", lambda url, allow_http=False: None)
    monkeypatch.setattr("seo_audit.services._check_robots_and_sitemap", lambda url, allow_http=False: ({"present": True}, {"present": True}))
    monkeypatch.setattr(
        PlainHTMLFetcher,
        "fetch",
        lambda self, url: FetchedPage(url=url, status_code=200, html="<html><title>Ok</title><h1>H1</h1></html>"),
    )

    for _ in range(5):
        resp = api_client.post("/api/v1/seo-audit/public/", {"url": "https://example.com"}, format="json")
        assert resp.status_code == 200

    blocked = api_client.post("/api/v1/seo-audit/public/", {"url": "https://example.com"}, format="json")
    assert blocked.status_code == 429
