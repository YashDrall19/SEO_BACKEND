import pytest

from tracking.models import GoogleConnection


@pytest.mark.django_db
def test_gsc_oauth_state_single_use_and_encrypted_tokens_and_backlink_ssrf(
    auth_client, api_client, user_factory, project_factory, monkeypatch
):
    alice = user_factory(email="gsc@example.com")
    project = project_factory(alice, domain_url="https://example.com")
    alice_client = auth_client(alice)

    monkeypatch.setattr(
        "integrations.providers.google_search_console.GoogleSearchConsoleAdapter.build_authorization_url",
        lambda self, state: f"https://accounts.google.com/o/oauth2/v2/auth?state={state}",
    )
    monkeypatch.setattr(
        "integrations.providers.google_search_console.GoogleSearchConsoleAdapter.exchange_code",
        lambda self, code: {
            "access_token": "ya29.secret-access",
            "refresh_token": "1//secret-refresh",
            "expires_in": 3600,
            "scope": "https://www.googleapis.com/auth/webmasters.readonly",
        },
    )

    conn_resp = alice_client.post(
        "/api/v1/tracking/search-console/connect/",
        {"project_id": str(project.id)},
        format="json",
    )
    assert conn_resp.status_code == 200
    state = conn_resp.data["authorization_url"].split("state=")[1]

    wrong_browser = api_client.get(f"/api/v1/tracking/search-console/callback/?state={state}&code=authcode123")
    assert wrong_browser.status_code == 400
    assert not GoogleConnection.objects.exists()
    cb = alice_client.get(f"/api/v1/tracking/search-console/callback/?state={state}&code=authcode123")
    assert cb.status_code == 200
    assert "ya29.secret-access" not in str(cb.data)

    conn = GoogleConnection.objects.get(project=project)
    assert conn.access_token_encrypted != "ya29.secret-access"
    assert conn.get_access_token() == "ya29.secret-access"
    assert conn.get_refresh_token() == "1//secret-refresh"

    # Replaying OAuth state fails
    replay = alice_client.get(f"/api/v1/tracking/search-console/callback/?state={state}&code=authcode123")
    assert replay.status_code == 400

    # Backlink SSRF blocked with 400
    ssrf_backlink = alice_client.post(
        "/api/v1/tracking/backlinks/",
        {
            "project_id": str(project.id),
            "source_url": "http://169.254.169.254/latest/meta-data/",
            "target_url": "https://example.com",
        },
        format="json",
    )
    assert ssrf_backlink.status_code == 400
