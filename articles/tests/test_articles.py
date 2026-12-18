import pytest

from articles.models import ArticleStatus
from articles.services import create_manual_article, restore_article_version, run_article_quality_checks
from publishing.models import ApprovalAction
from publishing.services import process_article_approval


@pytest.mark.django_db
def test_article_versioning_restore_and_cross_tenant_idor(auth_client, user_factory, project_factory):
    alice = user_factory(email="art-alice@example.com")
    bob = user_factory(email="art-bob@example.com")
    project = project_factory(alice)

    article = create_manual_article(
        user=alice,
        project=project,
        keyword="django security",
        title="Original Title",
        meta_description="Original Meta",
        body_markdown="# Heading\n\nOriginal body with [dead](https://dead.example/404).",
    )
    process_article_approval(article=article, actor=alice, action=ApprovalAction.APPROVE, note="Good")
    article.refresh_from_db()
    assert article.status == ArticleStatus.APPROVED

    alice_client = auth_client(alice)
    bob_client = auth_client(bob)

    # Bob gets 404 on Alice's article
    assert bob_client.get(f"/api/v1/articles/{article.id}/").status_code == 404

    # Editing via PATCH voids approval and creates v2
    patch_resp = alice_client.patch(
        f"/api/v1/articles/{article.id}/",
        {"title": "Edited Title", "note": "Tweaked title"},
        format="json",
    )
    assert patch_resp.status_code == 200
    assert patch_resp.data["status"] == ArticleStatus.PENDING_APPROVAL
    assert patch_resp.data["approved_current"] is False
    assert article.versions.count() == 2

    # Direct status bypass via PATCH is rejected
    bypass = alice_client.patch(
        f"/api/v1/articles/{article.id}/",
        {"status": "approved"},
        format="json",
    )
    assert bypass.status_code == 400

    # Restore v1 works and stays pending_approval
    v1 = article.versions.get(version_number=1)
    restored = restore_article_version(article=article, version_id=v1.id, actor=alice)
    assert restored.title == "Original Title"
    assert restored.status == ArticleStatus.PENDING_APPROVAL


@pytest.mark.django_db
def test_quality_check_removes_dead_links(user_factory, project_factory, monkeypatch):
    alice = user_factory(email="qc@example.com")
    project = project_factory(alice)
    article = create_manual_article(
        user=alice,
        project=project,
        keyword="seo audit",
        title="SEO Audit Guide",
        meta_description="Guide",
        body_markdown="Check [bad link](https://broken.example/page) and [good](https://good.example/ok).",
    )

    class FakeResp:
        def __init__(self, code):
            self.status_code = code

    def fake_req(method, url, **kwargs):
        return FakeResp(404 if "broken" in url else 200)

    monkeypatch.setattr("articles.services.ssrf_safe_request", fake_req)
    report = run_article_quality_checks(article=article, verify_links=True)
    assert len(report["removed_dead_links"]) == 1
    assert "https://broken.example/page" not in article.body_markdown
    assert "https://good.example/ok" in article.body_markdown
