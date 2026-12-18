import pytest

from accounts.models import User


@pytest.mark.django_db
def test_health_schema_and_analytics_isolation(api_client, auth_client, user_factory, project_factory):
    alice = user_factory(email="ana-alice@example.com")
    bob = user_factory(email="ana-bob@example.com")
    alice_project = project_factory(alice)

    health = api_client.get("/health/")
    assert health.status_code in (200, 503)
    assert "checks" in health.data

    schema = api_client.get("/api/schema/")
    assert schema.status_code == 200

    alice_client = auth_client(alice)
    bob_client = auth_client(bob)

    assert alice_client.get(f"/api/v1/analytics/projects/{alice_project.id}/summary/").status_code == 200
    assert bob_client.get(f"/api/v1/analytics/projects/{alice_project.id}/summary/").status_code == 404
    assert alice_client.get("/api/v1/analytics/admin/stats/").status_code == 403
    assert alice_client.get("/api/v1/analytics/admin/dashboard/").status_code == 403


@pytest.mark.django_db
def test_public_cms_telemetry_enquiries_and_admin_crud(api_client, auth_client, user_factory):
    # Public plans & testimonials auto-seed cleanly
    plans_resp = api_client.get("/api/v1/billing/plans/")
    assert plans_resp.status_code == 200
    assert len(plans_resp.data) >= 3

    testimonials_resp = api_client.get("/api/v1/analytics/public/testimonials/")
    assert testimonials_resp.status_code == 200
    assert len(testimonials_resp.data) >= 4

    # Public enquiry submission
    enq_resp = api_client.post(
        "/api/v1/analytics/public/enquiries/",
        {
            "name": "Ravi Sharma",
            "mobile": "9876543210",
            "country_name": "India",
            "country_code": "+91",
            "email": "ravi@example.com",
            "website": "https://example.com",
            "industry": "SaaS",
            "sub_industry": "B2B",
        },
        format="json",
    )
    assert enq_resp.status_code == 201

    # Visitor telemetry + heartbeat time spent
    visit_resp = api_client.post(
        "/api/v1/analytics/public/telemetry/visit/",
        {
            "visitor_id": "vis-123",
            "session_key": "sess-123",
            "path": "/pricing",
            "title": "Pricing",
            "timezone_name": "Asia/Kolkata",
            "country": "India",
            "city": "Bengaluru",
        },
        format="json",
    )
    assert visit_resp.status_code == 201

    hb_resp = api_client.post(
        "/api/v1/analytics/public/telemetry/heartbeat/",
        {"session_key": "sess-123", "path": "/pricing", "elapsed_seconds": 45},
        format="json",
    )
    assert hb_resp.status_code == 200
    assert hb_resp.data["total_time_spent_seconds"] == 45

    # Non-admin user cannot access admin endpoints
    member = user_factory(email="member@example.com")
    member_client = auth_client(member)
    assert member_client.get("/api/v1/analytics/admin/enquiries/").status_code == 403
    assert member_client.get("/api/v1/billing/admin/plans/").status_code == 403

    # Admin can inspect dashboard, manage testimonials, plans, and enquiries
    admin = User.objects.create_superuser(email="cmsadmin@example.com", password="Str0ng!AdminPass2026")
    admin_client = auth_client(admin)

    dash = admin_client.get("/api/v1/analytics/admin/dashboard/")
    assert dash.status_code == 200
    assert dash.data["kpis"]["unique_visitors"] >= 1
    assert dash.data["kpis"]["total_time_spent_seconds"] >= 45
    assert dash.data["kpis"]["total_enquiries"] >= 1

    t_create = admin_client.post(
        "/api/v1/analytics/admin/testimonials/",
        {
            "name": "Priya N.",
            "role": "VP Growth",
            "industry": "FinTech",
            "quote": "RankPilot doubled our organic signups.",
            "rating": 5,
            "is_active": True,
            "display_order": 5,
        },
        format="json",
    )
    assert t_create.status_code == 201

    p_create = admin_client.post(
        "/api/v1/billing/admin/plans/",
        {
            "name": "Scale",
            "slug": "scale",
            "price_display": "$99",
            "monthly_price_usd": "99.00",
            "billing_period": "month",
            "features": ["10 Sites", "API Access"],
            "cta_label": "Choose Scale",
            "is_popular": False,
            "is_active": True,
            "display_order": 4,
        },
        format="json",
    )
    assert p_create.status_code == 201
