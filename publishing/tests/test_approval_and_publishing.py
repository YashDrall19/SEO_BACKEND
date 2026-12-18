import pytest

from articles.models import ArticleStatus
from articles.services import create_manual_article
from integrations.providers.webhook import compute_webhook_signature
from publishing.models import PublishTargetKind


@pytest.mark.django_db
def test_approval_gate_409_on_unapproved_or_tampered_and_webhook_signing(
    auth_client, user_factory, project_factory, monkeypatch
):
    alice = user_factory(email="pub-alice@example.com")
    project = project_factory(alice)
    alice_client = auth_client(alice)

    monkeypatch.setattr("publishing.services.validate_public_url", lambda url, allow_http=False: None)

    # Create webhook target -> returns secret once on creation, never in GET list
    target_resp = alice_client.post(
        "/api/v1/publishing/targets/",
        {
            "project_id": str(project.id),
            "kind": PublishTargetKind.WEBHOOK,
            "name": "Prod CMS Hook",
            "config": {"url": "https://cms.example.com/hook"},
        },
        format="json",
    )
    assert target_resp.status_code == 201
    webhook_secret = target_resp.data["webhook_secret"]
    target_id = target_resp.data["id"]

    list_resp = alice_client.get("/api/v1/publishing/targets/")
    assert "webhook_secret" not in str(list_resp.data)
    assert "secret_encrypted" not in str(list_resp.data)

    article = create_manual_article(
        user=alice,
        project=project,
        keyword="secure publishing",
        title="Secure Publishing",
        meta_description="Meta desc",
        body_markdown="# Hello\n\nBody text.",
    )

    # 1. Publishing before approval returns 409
    pub_unapproved = alice_client.post(
        f"/api/v1/articles/{article.id}/publish-to/",
        {"target_id": target_id},
        format="json",
    )
    assert pub_unapproved.status_code == 409

    # 2. Approve article -> stores SHA-256 hash
    app_resp = alice_client.post(
        f"/api/v1/articles/{article.id}/approval/",
        {"action": "approve", "note": "Looks solid"},
        format="json",
    )
    assert app_resp.status_code == 200
    assert app_resp.data["status"] == ArticleStatus.APPROVED
    assert app_resp.data["approved_current"] is True

    # 3. Direct DB tamper (simulating status bypass without re-approval) returns 409
    article.refresh_from_db()
    article.body_markdown = "Tampered body!"
    article.save(update_fields=["body_markdown"])

    pub_tampered = alice_client.post(
        f"/api/v1/articles/{article.id}/publish-to/",
        {"target_id": target_id},
        format="json",
    )
    assert pub_tampered.status_code == 409

    # 4. Re-approve and publish with signed webhook verification
    re_app = alice_client.post(
        f"/api/v1/articles/{article.id}/approval/",
        {"action": "approve", "note": "Re-approved"},
        format="json",
    )
    assert re_app.status_code == 200

    captured = {}

    class FakeResp:
        status_code = 200

    def fake_ssrf_req(method, url, **kwargs):
        captured["headers"] = kwargs["headers"]
        captured["content"] = kwargs["content"]
        return FakeResp()

    monkeypatch.setattr("integrations.providers.webhook.ssrf_safe_request", fake_ssrf_req)
    pub_ok = alice_client.post(
        f"/api/v1/articles/{article.id}/publish-to/",
        {"target_id": target_id},
        format="json",
    )
    assert pub_ok.status_code == 200
    expected_sig = compute_webhook_signature(
        secret=webhook_secret,
        timestamp=captured["headers"]["X-RankPilot-Timestamp"],
        raw_body=captured["content"],
    )
    assert captured["headers"]["X-RankPilot-Signature"] == expected_sig
