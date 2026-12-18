import pytest
from django.core.cache import cache

from seo_audit.services import FetchedPage, PlainHTMLFetcher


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
