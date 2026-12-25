import pytest
from django.core.cache import cache

from accounts.models import User
from analytics.models import Enquiry
from seo_audit.enquiry_audit import execute_enquiry_audit
from seo_audit.models import EnquiryAuditReport, SiteCrawl
from seo_audit.report_generator import build_enquiry_audit_report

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
def isolated():
    cache.clear()
    yield
    cache.clear()


def submit(api_client, **overrides):
    resp = api_client.post(ENDPOINT, {**FORM, **overrides}, format="json")
    assert resp.status_code == 201, resp.data
    assert set(resp.data) == {"ok", "id"}
    return Enquiry.objects.get(pk=resp.data["id"])


def test_legacy_report_survives_rerun(api_client, auth_client):
    enquiry = submit(api_client)
    old = enquiry.audit_report
    old.provider = "crawler"
    old.crawl = SiteCrawl.objects.create(root_url=BASE, status="completed")
    old.crawl.pages.create(url=BASE + "/", http_status=200, title="Legacy evidence")
    old.status = "completed"
    for key, value in build_enquiry_audit_report(
        enquiry=enquiry, crawl=old.crawl
    ).items():
        setattr(old, key, value)
    old.save()
    client = auth_client(
        User.objects.create_superuser(email="admin@example.org", password="test")
    )
    url = f"/api/v1/seo-audit/admin/enquiries/{enquiry.pk}/"
    assert client.post(url + "run-report/").status_code == 202
    assert enquiry.audit_report.pk != old.pk
    assert enquiry.audit_report.provider == "google"
    assert client.get(url + "report/").status_code == 409
    assert (
        "Legacy evidence"
        in client.get(url + f"history/{old.pk}/report/").data["report_html"]
    )


def test_unsafe_site_saved_but_never_requested(api_client):
    enquiry = submit(api_client, website="http://127.0.0.1/admin")
    report = execute_enquiry_audit(enquiry.audit_report.pk)
    assert report.status == "failed" and report.completed_at
    assert report.error_details["errors"][0]["code"] == "blocked_url"
    assert not report.error_message


def test_website_required_only_for_audit_form(api_client):
    assert (
        api_client.post(ENDPOINT, {**FORM, "website": ""}, format="json").status_code
        == 400
    )
    assert submit(api_client, source="contact", website="").audit_report is None
    assert submit(api_client, source="contact").audit_report.trigger == "automatic"
    assert EnquiryAuditReport.objects.count() == 1


def test_commit_dispatch_and_broker_failure(
    api_client, django_capture_on_commit_callbacks, monkeypatch
):
    def fail(report_id):
        raise RuntimeError("broker unavailable")

    monkeypatch.setattr("seo_audit.tasks.run_enquiry_audit_task.delay", fail)
    with django_capture_on_commit_callbacks(execute=True):
        enquiry = submit(api_client)
        assert enquiry.audit_report.status == "queued"
    assert enquiry.audit_report.status == "failed"
    assert enquiry.audit_report.completed_at
    assert enquiry.audit_report.error_details["errors"][0]["code"] == "dispatch_failed"


def test_atomic_queue_failure(api_client, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("cannot queue")

    monkeypatch.setattr("seo_audit.enquiry_audit.enqueue_enquiry_audit", fail)
    with pytest.raises(RuntimeError):
        submit(api_client)
    assert not Enquiry.objects.exists()


def test_creation_outside_public_view_queues_only_once(
    django_capture_on_commit_callbacks,
):
    with django_capture_on_commit_callbacks() as callbacks:
        enquiry = Enquiry.objects.create(**FORM)
        enquiry.admin_notes = "Reviewed"
        enquiry.save(update_fields=["admin_notes"])
    assert len(callbacks) == 1
    assert enquiry.audit_reports.get().trigger == "automatic"


def test_admin_can_find_older_enquiries_and_open_history(auth_client):
    first = Enquiry.objects.create(**FORM)
    for i in range(20):
        Enquiry.objects.create(**{**FORM, "name": f"Newer {i}"})
    admin = auth_client(
        User.objects.create_superuser(email="owner@example.org", password="test")
    )
    url = "/api/v1/analytics/admin/enquiries/"
    assert admin.get(url).data["next"]
    for params in ({"page": 2}, {"search": first.name, "status": "new"}):
        result = admin.get(url, params).data["results"]
        assert len(result) == 1 and result[0]["id"] == str(first.id)
        assert result[0]["audit_report"]["id"] == str(first.audit_report.id)
    history = admin.get(f"/api/v1/seo-audit/admin/enquiries/{first.id}/history/").data
    assert len(history) == 1 and history[0]["id"] == first.audit_report.id
