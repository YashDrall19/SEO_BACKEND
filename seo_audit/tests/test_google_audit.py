import json
from datetime import timedelta
from unittest.mock import Mock

import httpx
import pytest
from django.core import mail
from django.core.cache import cache
from django.utils import timezone

from accounts.models import User
from analytics.serializers import EnquiryAuditSummarySerializer
from integrations.providers.google_search_console import GoogleSearchConsoleAdapter
from seo_audit.enquiry_audit import _claim, enqueue_enquiry_audit, execute_enquiry_audit
from seo_audit.google_client import CATEGORIES, matching_property
from seo_audit.models import EnquiryAuditReport, GoogleAuditRun, SiteCrawl
from seo_audit.tests.test_enquiry_audit_report import BASE, FORM, submit
from tracking.models import GoogleConnection

pytestmark = pytest.mark.django_db


def test_property_boundaries():
    def entry(url):
        return {"siteUrl": url, "permissionLevel": "siteFullUser"}

    properties = [
        entry("sc-domain:example.org"),
        entry("https://shop.example.org/news/"),
    ]
    assert (
        matching_property("https://shop.example.org/news/post", properties)
        == properties[1]["siteUrl"]
    )
    assert (
        matching_property("https://shop.example.org/newspaper", properties)
        == "sc-domain:example.org"
    )
    assert not matching_property("https://badexample.org/", properties)
    assert not matching_property("https://example.org.evil.com/", properties)
    assert not matching_property(
        "https://example.org/",
        [{"siteUrl": "sc-domain:example.org", "permissionLevel": "siteUnverifiedUser"}],
    )


@pytest.fixture
def google(monkeypatch, settings):
    cache.clear()
    monkeypatch.setattr("seo_audit.enquiry_audit.sleep", lambda seconds: None)
    settings.GOOGLE_PAGESPEED_API_KEY = "private-key"
    monkeypatch.setattr(
        "core.security.ssrf._resolve_host_ips", lambda *args: ("93.184.216.34",)
    )
    calls = []
    errors = {}

    def respond(self, request):
        url = request.url
        assert url.host in {"www.googleapis.com", "searchconsole.googleapis.com"}
        if "pagespeedonline" in url.path:
            assert "Authorization" not in request.headers
            assert request.headers["x-goog-api-key"] == "private-key"
            assert url.params.get_list("category") == list(CATEGORIES)
            assert url.params["url"] == BASE + "/blog"
            strategy = url.params["strategy"]
            calls.append(strategy)
            if strategy == errors.get("timeout_once") and calls.count(strategy) == 1:
                raise httpx.ReadTimeout("private-key", request=request)
            if strategy in errors:
                return httpx.Response(errors[strategy], json={"error": "private-key"})
            return httpx.Response(
                200,
                json={
                    "loadingExperience": {
                        "metrics": {"CUMULATIVE_LAYOUT_SHIFT_SCORE": {"percentile": 14}}
                    },
                    "lighthouseResult": {
                        "runWarnings": ["private-warning"]
                        if errors.get("warnings")
                        else [],
                        "categories": {
                            "performance": {
                                "score": 0
                                if strategy == "mobile"
                                else errors.get("desktop_score", 0.88),
                                "auditRefs": [{"id": "slow"}],
                            },
                            "seo": {
                                "score": 1,
                                "auditRefs": [{"id": "meta-description"}],
                            },
                        },
                        "audits": {
                            "largest-contentful-paint": {"displayValue": "3.2 s"},
                            "slow": {
                                "title": "Reduce load",
                                "warnings": ["private-warning-check"]
                                if errors.get("warnings")
                                else [],
                                "score": 0.2,
                                "description": "Check scripts",
                                "details": {"data": "image-bytes"},
                            },
                            "meta-description": {
                                "title": "Has description",
                                "score": 1,
                            },
                        },
                    },
                },
            )
        if request.headers["Authorization"] == "Bearer rejected-token":
            calls.append("unauthorized")
            return httpx.Response(401)
        assert request.headers["Authorization"] == "Bearer test-token"
        assert "x-goog-api-key" not in request.headers
        if "/sites/sc-domain:acme.example" in url.path and request.method == "GET":
            calls.append("permission")
            if errors.get("revoked"):
                return httpx.Response(403)
            return httpx.Response(
                200,
                json={
                    "siteUrl": "sc-domain:acme.example",
                    "permissionLevel": "siteFullUser",
                },
            )
        if url.path.endswith("/sites"):
            calls.append("sites")
            return httpx.Response(
                200,
                json={
                    "siteEntry": [
                        {
                            "siteUrl": "sc-domain:acme.example",
                            "permissionLevel": "siteOwner",
                        }
                    ]
                    if not errors.get("property")
                    else []
                },
            )
        data = json.loads(request.content)
        if "index:inspect" in url.path:
            calls.append("inspection")
            if errors.get("inspection"):
                return httpx.Response(403)
            assert data["inspectionUrl"] == BASE + "/blog"
            assert data["siteUrl"] == "sc-domain:acme.example"
            return httpx.Response(
                200,
                json={
                    "inspectionResult": {
                        "indexStatusResult": {
                            "coverageState": "Indexed by Google",
                            "pageFetchState": "SUCCESS",
                        }
                    }
                },
            )
        assert url.path.endswith("/sc-domain:acme.example/searchAnalytics/query")
        grouping = (data["dimensions"] or ["totals"])[0]
        calls.append(grouping)
        if errors.get("analytics") or errors.get(grouping):
            return httpx.Response(403)
        label = {
            "query": "private <script>query</script>",
            "page": BASE + "/shop",
            "device": "MOBILE",
        }
        return httpx.Response(
            200,
            json={
                "rows": [
                    {
                        "clicks": 0,
                        "impressions": 550,
                        "position": 3.5,
                        "ctr": 0,
                        "keys": [label.get(grouping, "")],
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    yield calls, errors
    cache.clear()


def queue(api_client):
    return submit(api_client, website=BASE + "/blog?token=secret#here")


@pytest.fixture
def connected(google, user_factory, project_factory):
    user = User.objects.create_superuser(email="manager@example.org", password="test")
    project = project_factory(user, domain_url=BASE)
    conn = GoogleConnection(
        user=user,
        project=project,
        site_property=BASE,
        enquiry_audits=True,
        scopes=[GoogleSearchConsoleAdapter.READ_ONLY],
        token_expires_at=timezone.now() + timedelta(hours=1),
    )
    conn.set_tokens(access_token="test-token", refresh_token="private-refresh")
    conn.save()
    return conn


@pytest.fixture
def signed(connected, auth_client):
    return auth_client(connected.user)


@pytest.mark.parametrize("reason", ["expired", "unauthorized"])
def test_refresh_before_collection(signed, google, connected, monkeypatch, reason):
    if reason == "expired":
        connected.token_expires_at = timezone.now()
    connected.set_tokens(access_token="rejected-token")
    connected.save()
    refresh = Mock(
        return_value={
            "access_token": "test-token",
            "refresh_token": "rotated-token",
            "expires_in": 3600,
        }
    )
    monkeypatch.setattr(GoogleSearchConsoleAdapter, "refresh_access_token", refresh)
    report = execute_enquiry_audit(queue(signed).audit_report.pk)
    refresh.assert_called_once_with(refresh_token="private-refresh")
    assert google[0].count("unauthorized") == int(reason == "unauthorized")
    assert "inspection" in google[0]
    connected.refresh_from_db()
    assert connected.get_access_token() == "test-token"
    assert connected.get_refresh_token() == "rotated-token"
    assert connected.token_expires_at > timezone.now()
    assert "rotated-token" not in connected.refresh_token_encrypted
    for value in ["private-refresh", "rotated-token", "test-token"]:
        assert value not in str(report.report_json) + report.report_html + str(
            report.google_runs.get().search_console
        )


@pytest.mark.parametrize(
    "reason",
    [
        "no_opt_in",
        "non_admin",
        "project",
        "disconnected",
        "scope",
        "expired",
        "inactive",
        "pinned",
        "removed_member",
    ],
)
def test_ineligible_connection_keeps_pagespeed(
    api_client,
    signed,
    google,
    connected,
    monkeypatch,
    reason,
    user_factory,
    auth_client,
    project_factory,
):
    client = signed
    if reason == "no_opt_in":
        connected.enquiry_audits = False
        connected.save()
    elif reason == "non_admin":
        connected.user.role = "brand_owner"
        connected.user.save()
    elif reason == "project":
        connected.project.domain_url = "https://other.example"
        connected.project.save()
    elif reason == "pinned":
        connected.site_property = BASE + "/blog/"
        connected.save()
    elif reason == "removed_member":
        connected.project = project_factory(user_factory(), domain_url=BASE)
        connected.save()
    elif reason == "scope":
        connected.scopes = ["unrelated"]
        connected.save()
    elif reason == "expired":
        connected.token_expires_at = timezone.now()
        connected.save()
        monkeypatch.setattr(
            GoogleSearchConsoleAdapter,
            "refresh_access_token",
            Mock(side_effect=httpx.HTTPError("private-refresh")),
        )
    report = queue(client).audit_report
    if reason == "disconnected":
        connected.delete()
    elif reason == "inactive":
        connected.user.is_active = False
        connected.user.save()
    report = execute_enquiry_audit(report.pk)
    assert google[0] == ["mobile", "desktop"]
    assert report.status == "completed"
    assert "search_console" not in report.google_summary
    assert report.error_details["errors"][0]["source"] == "search_console"
    assert "private-refresh" not in str(report.report_json)


@pytest.mark.django_db(transaction=True)
def test_celery_google_and_pdfs(api_client, connected, google, auth_client):
    calls, _ = google
    enquiry = queue(api_client)
    # The shared Celery task runs eagerly after the real database commit in tests.
    report = EnquiryAuditReport.objects.get(enquiry=enquiry)
    assert report.status == "completed", report.error_details
    assert report.requested_by is None and not report.error_details
    assert not report.crawl_id and not SiteCrawl.objects.exists() and not mail.outbox
    assert calls == [
        "sites",
        "inspection",
        "totals",
        "device",
        "query",
        "page",
        "mobile",
        "desktop",
    ]
    run = report.google_runs.get()
    assert run.id == report.attempt_id
    assert run.search_console["totals"][0]["clicks"] == 0
    assert "image-bytes" not in str(run.mobile)
    assert "secret" not in report.report_html
    summary = EnquiryAuditSummarySerializer(report).data
    assert summary["google_summary"]["devices"]["Mobile"]["Performance"] == 0
    assert summary["google_summary"]["devices"]["Desktop"]["Performance"] == 88
    assert "Indexed by Google" in report.report_html and "3.2 s" in report.report_html
    assert "0.14" in report.report_html and "0%" in report.report_html
    assert execute_enquiry_audit(report.pk) is None
    url = f"/api/v1/seo-audit/admin/enquiries/{enquiry.pk}/"
    admin = auth_client(
        User.objects.create_superuser(
            email="a@example.org", password="test", role="admin"
        )
    )
    owner = auth_client(
        User.objects.create_superuser(email="s@example.org", password="test")
    )
    for prefix in ("", f"history/{report.pk}/"):
        for suffix in ("detailed-report/", "detailed-report/pdf/"):
            assert owner.get(url + prefix + suffix).status_code == 404
        ordinary = admin.get(url + prefix + "report/?detailed=true")
        assert ordinary.status_code == 200 and set(ordinary.data) == {"report_html"}
        assert "private" not in ordinary.data["report_html"]
        assert "Top queries" not in ordinary.data["report_html"]
        assert "Indexed by Google" in ordinary.data["report_html"]
        detail = owner.get(url + prefix + "report/").data["report_html"]
        assert detail == report.report_html
        assert "private &lt;script&gt;" in detail and "<script>" not in detail
        assert "Check scripts" in detail and "Has description" in detail
    for actor in (admin, owner):
        response = actor.get(url + "report/pdf/")
        assert f"rankpilot-audit-{report.pk}.pdf" in response["Content-Disposition"]
        assert response.status_code == 200 and response.content.startswith(b"%PDF-")
    assert len(calls) == 8
    retry = enqueue_enquiry_audit(enquiry)
    retry.refresh_from_db()
    assert retry.pk != report.pk and retry.attempt_id != run.pk
    assert enquiry.audit_reports.count() == 2 and report.google_runs.get() == run


@pytest.mark.parametrize("device", ["desktop", "mobile"])
def test_device_timeout_retries_only_missing_device(
    device, google, api_client, signed, monkeypatch
):
    calls, errors = google
    errors["timeout_once"] = device
    enquiry = queue(api_client)
    report = execute_enquiry_audit(enquiry.audit_report.pk)
    assert calls[-3:] == ["mobile", "desktop", device]
    assert calls.count("inspection") == 1
    assert report.status == "completed" and enquiry.audit_reports.count() == 1
    run = report.google_runs.get()
    assert run.mobile and run.desktop
    assert report.error_details["errors"][0]["code"] == "timeout"
    assert "private-key" not in str(report.error_details)
    base = f"/api/v1/seo-audit/admin/enquiries/{enquiry.pk}/"
    latest = signed.get("/api/v1/analytics/admin/enquiries/").data["results"][0][
        "audit_report"
    ]
    assert set(latest["google_summary"]["devices"]) == {"Mobile", "Desktop"}
    monkeypatch.setattr(
        "seo_audit.views.render_pdf", lambda document: document.encode()
    )
    url = base + f"history/{report.pk}/report/"
    preview = signed.get(url).data["report_html"]
    assert signed.get(url + "pdf/").content.decode() == preview
    assert "<h2>Mobile</h2>" in preview and "<h2>Desktop</h2>" in preview
    assert "timed out" not in preview
    assert calls.count(device) == 2


@pytest.mark.parametrize("status, attempts", [(403, 1), (429, 2), (503, 2)])
def test_persistent_desktop_failure_preserves_mobile(
    status, attempts, google, api_client
):
    calls, errors = google
    errors["desktop"] = status
    report = execute_enquiry_audit(queue(api_client).audit_report.pk)
    assert calls == ["mobile"] + ["desktop"] * attempts
    assert report.status == "completed"
    assert list(report.google_summary["devices"]) == ["Mobile"]
    assert report.google_runs.get().mobile
    assert "private-key" not in report.report_html


@pytest.mark.parametrize("failure", ["property", "credentials", "analytics"])
def test_partial_data(signed, google, connected, failure):
    calls, errors = google
    errors.update({failure: True, "mobile": 429})
    if failure == "credentials":
        connected.delete()
    enquiry = queue(signed)
    report = execute_enquiry_audit(enquiry.audit_report.pk)
    assert report.status == "completed"
    assert "quota" in str(report.error_details)
    assert "quota" not in report.report_html and "private-key" not in report.report_html
    assert not report.error_message and "Mobile" not in report.google_summary["devices"]
    assert report.google_summary["devices"]["Desktop"]["SEO"] == 100
    assert ("search_console" in report.google_summary) == (failure == "analytics")
    assert {e["source"] for e in report.error_details["errors"]} == {
        "search_console",
        "mobile",
    }
    assert "error" not in str(report.report_json)
    if failure != "analytics":
        assert "inspection" not in calls


def test_no_results_and_stale_lease(signed, google):
    _, errors = google
    errors.update(property=True, mobile=429, desktop=503)
    enquiry = queue(signed)
    old = _claim(enquiry.audit_report.pk)
    assert execute_enquiry_audit(old.pk) is None
    EnquiryAuditReport.objects.update(updated_at=timezone.now() - timedelta(minutes=11))
    report = execute_enquiry_audit(old.pk)
    assert report.status == "failed" and "quota" in str(report.error_details)
    assert report.attempt_id != old.attempt_id and GoogleAuditRun.objects.count() == 2
    assert "private-key" not in report.error_message and not report.report_html


def test_admin_only_history_and_reruns(
    api_client, google, user_factory, auth_client, signed, connected
):
    enquiry = queue(api_client)
    first = execute_enquiry_audit(enquiry.audit_report.pk)
    customer = auth_client(user_factory(email=enquiry.email))
    base = "/api/v1/seo-audit/"
    history = base + f"admin/enquiries/{enquiry.pk}/"
    for client in [api_client, customer]:
        for suffix in [
            "history/",
            "report/",
            "report/pdf/",
            f"history/{first.pk}/report/",
            f"history/{first.pk}/report/pdf/",
        ]:
            assert client.get(history + suffix).status_code in (401, 403)
        assert client.post(history + "run-report/").status_code in (401, 403)
        assert client.get("/api/v1/analytics/admin/enquiries/").status_code in (
            401,
            403,
        )
        assert client.get(base + "admin/search-console/projects/").status_code in (
            401,
            403,
        )
        for suffix in ["reports/", f"reports/{first.pk}/", f"reports/{first.pk}/pdf/"]:
            assert client.get(base + "my/" + suffix).status_code == 404
        assert (
            client.post(base + f"my/enquiries/{enquiry.pk}/run-report/").status_code
            == 404
        )
    assert signed.post(history + "run-report/").status_code == 202
    second = enquiry.audit_report
    assert second.requested_by == connected.user and second.pk != first.pk
    assert str(signed.post(history + "run-report/").data["id"]) == str(second.pk)
    execute_enquiry_audit(second.pk)
    rows = signed.get(history + "history/").data
    assert [row["trigger"] for row in rows] == ["admin", "automatic"]
    assert all(row["completed_at"] and row["started_at"] for row in rows)
    assert (
        signed.get(history + f"history/{first.pk}/report/").data["report_html"]
        == first.report_html
    )
    assert signed.get("/api/v1/analytics/admin/enquiries/").data["results"][0][
        "audit_report"
    ]["id"] == str(second.pk)
    assert not mail.outbox


def test_diagnostics_stay_in_database(api_client, signed, google, monkeypatch):
    calls, errors = google
    errors.update(warnings=True, totals=True, inspection=True, mobile=429)
    enquiry = queue(api_client)
    report = execute_enquiry_audit(enquiry.audit_report.pk)
    run = report.google_runs.get()
    assert report.status == "completed"
    assert "page" in calls and "query" in calls and "desktop" in calls
    assert run.desktop and run.search_console["queries"] and not run.mobile
    assert {item.get("part") for item in report.error_details["errors"]} == {
        "inspection",
        "totals",
        None,
    }
    assert len(report.error_details["warnings"]) == 2
    assert "private-warning" in str(report.error_details)
    base = f"/api/v1/seo-audit/admin/enquiries/{enquiry.pk}/"
    forbidden = [
        "private-warning",
        "private-key",
        "quota reached",
        "Google denied",
        "error_message",
        "error_details",
        "runWarnings",
        "warnings",
        "errors",
    ]
    visible = [
        str(run.desktop),
        str(run.search_console),
        report.report_html,
        str(report.report_json),
        str(signed.get("/api/v1/analytics/admin/enquiries/").data),
    ]
    for path in [
        "report/",
        "history/",
        f"history/{report.pk}/report/",
    ]:
        response = signed.get(base + path)
        assert response.status_code == 200
        visible.append(str(response.data))
    monkeypatch.setattr(
        "seo_audit.views.render_pdf", lambda document: document.encode()
    )
    for path in ["report/pdf/", f"history/{report.pk}/report/pdf/"]:
        response = signed.get(base + path)
        assert response.status_code == 200
        visible.append(response.content.decode())
    assert "3.2 s" in report.report_html
    for content in visible:
        assert not any(word in content for word in forbidden)
    assert not mail.outbox


def test_public_without_search_connection_keeps_both_devices(
    api_client, google, auth_client, user_factory
):
    customer = user_factory(email=FORM["email"])
    enquiry = queue(auth_client(customer))
    report = execute_enquiry_audit(enquiry.audit_report.pk)
    assert google[0] == ["mobile", "desktop"]
    assert report.status == "completed" and report.requested_by is None
    assert report.error_details["errors"][0]["code"] == "no_connection"
    assert "Search Console" not in report.report_html
    assert set(report.google_summary["devices"]) == {"Mobile", "Desktop"}
    assert not mail.outbox


@pytest.mark.django_db(transaction=True)
def test_local_submission_runs_without_broker(
    api_client, connected, google, monkeypatch, settings
):
    from seo_audit import enquiry_audit

    settings.APP_ENV = "development"
    futures = []
    submit_task = enquiry_audit._local_pool.submit

    def schedule(*args):
        futures.append(submit_task(*args))

    monkeypatch.setattr(enquiry_audit._local_pool, "submit", schedule)
    enquiry = queue(api_client)
    assert len(futures) == 1
    futures[0].result(timeout=10)
    assert enquiry.audit_report.status == "completed"
    assert len(google[0]) == 8


def test_admin_oauth_to_public_submission(
    google, settings, user_factory, project_factory, monkeypatch
):
    from urllib.parse import parse_qs, urlsplit

    from rest_framework.test import APIClient

    from accounts.tests.test_browser_sessions import PASSWORD, sign_in
    from seo_audit.tests.test_enquiry_audit_report import ENDPOINT

    settings.GOOGLE_CLIENT_ID = "mock-client"
    settings.GOOGLE_CLIENT_SECRET = "mock-secret"
    user = User.objects.create_superuser(email="admin@example.org", password=PASSWORD)
    project = project_factory(user, domain_url=BASE)
    client = APIClient(enforce_csrf_checks=True)
    csrf = sign_in(client, user)
    path = "/api/v1/tracking/search-console/"
    response = client.post(
        path + "connect/",
        {"project_id": str(project.pk), "enquiry_audits": True},
        format="json",
        HTTP_X_CSRFTOKEN=csrf,
    )
    query = parse_qs(urlsplit(response.data["authorization_url"]).query)
    assert query["scope"] == [GoogleSearchConsoleAdapter.READ_ONLY]
    assert query["access_type"] == ["offline"]
    assert query["redirect_uri"] == [settings.GOOGLE_REDIRECT_URI]
    assert "mock-secret" not in str(response.data)
    exchange = Mock(
        return_value={
            "access_token": "test-token",
            "refresh_token": "mock-refresh",
            "expires_in": 3600,
            "scope": GoogleSearchConsoleAdapter.READ_ONLY,
        }
    )
    monkeypatch.setattr(GoogleSearchConsoleAdapter, "exchange_code", exchange)
    callback = client.get(
        path + "callback/",
        {"state": query["state"][0], "code": "mock-code"},
        HTTP_SEC_FETCH_MODE="navigate",
    )
    assert callback.status_code == 302 and callback.url.endswith("/admin/enquiries")
    status = client.get("/api/v1/seo-audit/admin/search-console/projects/").data
    assert status[0]["connected"] and "test-token" not in str(status)
    submitted = APIClient().post(
        ENDPOINT, {**FORM, "website": BASE + "/blog"}, format="json"
    )
    assert set(submitted.data) == {"id", "ok"}
    report = EnquiryAuditReport.objects.get(enquiry_id=submitted.data["id"])
    assert report.requested_by_id is None
    result = execute_enquiry_audit(report.pk)
    assert "Indexed by Google" in result.report_html
    assert "mock-refresh" not in str(result.report_json)


def test_other_project_token_is_never_sent(signed, google, connected, project_factory):
    unrelated = project_factory(connected.user, domain_url="https://other.example")
    other = GoogleConnection(
        user=connected.user,
        project=unrelated,
        scopes=connected.scopes,
        token_expires_at=connected.token_expires_at,
    )
    other.set_tokens(access_token="other-project-token")
    other.save()
    report = execute_enquiry_audit(queue(signed).audit_report.pk)
    assert report.status == "completed" and google[0].count("sites") == 1
    assert (
        report.google_runs.get().search_console["property"] == "sc-domain:acme.example"
    )


def test_customer_cannot_designate_audit_grant(
    user_factory, auth_client, project_factory, google
):
    customer = user_factory()
    project = project_factory(customer, domain_url=BASE)
    response = auth_client(customer).post(
        "/api/v1/tracking/search-console/connect/",
        {"project_id": str(project.pk), "enquiry_audits": True},
        format="json",
    )
    assert response.status_code == 403


def test_rejected_refresh_is_bounded_and_preserves_original_refresh(
    signed, connected, google, monkeypatch
):
    connected.set_tokens(access_token="rejected-token")
    connected.save()
    refresh = Mock(return_value={"access_token": "rejected-token", "expires_in": 3600})
    monkeypatch.setattr(GoogleSearchConsoleAdapter, "refresh_access_token", refresh)
    result = execute_enquiry_audit(queue(signed).audit_report.pk)
    refresh.assert_called_once()
    connected.refresh_from_db()
    assert connected.get_refresh_token() == "private-refresh"
    assert google[0] == ["unauthorized", "unauthorized", "mobile", "desktop"]
    assert result.status == "completed"
    assert "rejected-token" not in result.report_html


def test_oauth_reconnect_cannot_mix_google_identities(
    signed, connected, settings, monkeypatch
):
    from urllib.parse import parse_qs, urlsplit

    settings.GOOGLE_CLIENT_ID = "mock-client"
    settings.GOOGLE_CLIENT_SECRET = "mock-secret"
    path = "/api/v1/tracking/search-console/"
    token = {"access_token": "different-token", "scope": "unrelated"}
    monkeypatch.setattr(
        GoogleSearchConsoleAdapter, "exchange_code", Mock(return_value=token)
    )

    def reconnect():
        url = signed.post(
            path + "connect/",
            {"project_id": str(connected.project_id), "enquiry_audits": True},
            format="json",
        ).data["authorization_url"]
        state = parse_qs(urlsplit(url).query)["state"][0]
        return signed.get(path + "callback/", {"state": state, "code": "fake-code"})

    assert reconnect().status_code == 503
    connected.refresh_from_db()
    assert connected.get_access_token() == "test-token"
    token["scope"] = GoogleSearchConsoleAdapter.READ_ONLY
    assert reconnect().status_code == 200
    connected.refresh_from_db()
    assert connected.get_access_token() == "different-token"
    assert not connected.refresh_token_encrypted


def test_historical_diagnostics_move_without_losing_measurements(
    api_client, google, signed
):
    from importlib import import_module
    from types import SimpleNamespace

    from django.apps import apps
    from django.db import connection

    from seo_audit.report_details import saved_document

    report = execute_enquiry_audit(queue(api_client).audit_report.pk)
    run = report.google_runs.get()
    run.search_console = {"error": "old-access-error"}
    run.mobile["lighthouseResult"]["runWarnings"] = ["old-mobile-warning"]
    run.save()
    report.report_html = "old-access-error old-mobile-warning"
    report.report_json["executive_summary"]["search"] = {"error": "old-access-error"}
    report.report_json["devices"][0]["warnings"] = ["old-mobile-warning"]
    report.google_summary["search_console"] = "unavailable"
    report.save()
    migration = import_module("seo_audit.migrations.0007_admin_audits")
    migration.separate_diagnostics(apps, SimpleNamespace(connection=connection))
    report.refresh_from_db()
    run.refresh_from_db()
    assert (
        run.search_console == {} and "runWarnings" not in run.mobile["lighthouseResult"]
    )
    assert "old-access-error" in str(report.error_details)
    assert "old-mobile-warning" in str(report.error_details)
    assert "old-" not in str(report.report_json) + report.report_html
    for detailed in (False, True):
        html = saved_document(report, detailed=detailed)
        assert "3.2 s" in html and "old-" not in html
    assert "search_console" not in report.google_summary


def test_pdf_error_is_database_only(api_client, google, signed, monkeypatch):
    from playwright.sync_api import Error as BrowserError

    report = execute_enquiry_audit(queue(api_client).audit_report.pk)
    monkeypatch.setattr(
        "seo_audit.views.render_pdf",
        Mock(side_effect=BrowserError("private-browser-details")),
    )
    result = signed.get(
        f"/api/v1/seo-audit/admin/enquiries/{report.enquiry_id}/report/pdf/"
    )
    assert result.status_code == 503 and not result.content
    report.refresh_from_db()
    assert report.error_details["errors"][0]["code"] == "render_failed"
    assert report.status == "completed" and not report.error_message


def test_unexpected_provider_failure_keeps_other_sources(
    google, api_client, signed, monkeypatch
):
    from seo_audit import enquiry_audit

    monkeypatch.setattr(
        enquiry_audit,
        "search_console",
        Mock(side_effect=RuntimeError("sensitive-input")),
    )
    report = execute_enquiry_audit(queue(api_client).audit_report.pk)
    assert report.status == "completed" and google[0] == ["mobile", "desktop"]
    assert "sensitive-input" not in str(report.error_details) + str(report.report_json)
    assert report.error_details["errors"][0]["source"] == "search_console"


@pytest.mark.django_db(transaction=True)
def test_repeated_admin_runs_append_independent_snapshots(api_client, signed, google):
    calls, settings = google
    enquiry = queue(api_client)
    url = f"/api/v1/seo-audit/admin/enquiries/{enquiry.pk}/"
    snapshots = {}
    for score in (88, 91, 42, 76):
        if snapshots:
            settings["desktop_score"] = score / 100
            response = signed.post(url + "run-report/")
            assert response.status_code == 202
        report = enquiry.audit_report
        assert report.status == "completed"
        assert report.pk not in snapshots
        assert report.google_summary["devices"]["Desktop"]["Performance"] == score
        assert report.google_runs.count() == 1
        assert report.trigger == ("admin" if snapshots else "automatic")
        assert signed.get(url + "report/").data["report_html"] == report.report_html
        snapshots[report.pk] = (
            EnquiryAuditReport.objects.values().get(pk=report.pk),
            GoogleAuditRun.objects.values().get(report_id=report.pk),
        )
        assert enquiry.audit_reports.count() == len(snapshots)
        assert [row["id"] for row in signed.get(url + "history/").data] == list(
            reversed(snapshots)
        )
        for key, (saved, run) in snapshots.items():
            assert EnquiryAuditReport.objects.values().get(pk=key) == saved
            assert GoogleAuditRun.objects.values().get(report_id=key) == run
            assert (
                signed.get(url + f"history/{key}/report/").data["report_html"]
                == saved["report_html"]
            )
    assert (
        calls.count("mobile")
        == calls.count("desktop")
        == calls.count("inspection")
        == 4
    )
    assert not mail.outbox
