import pytest

from brain.models import BrainEntry, BrainEntryKind
from brain.services import retrieve_relevant_entries, safe_record_brain_event


@pytest.mark.django_db
def test_brain_isolation_and_top6_retrieval(auth_client, user_factory, project_factory):
    alice = user_factory(email="brain-alice@example.com")
    bob = user_factory(email="brain-bob@example.com")
    alice_project = project_factory(alice, name="Alice Brain")
    bob_project = project_factory(bob, name="Bob Brain")

    for i in range(8):
        BrainEntry.objects.create(
            user=alice,
            project=alice_project,
            kind=BrainEntryKind.DRAFT,
            title=f"SEO Guide {i}",
            content=f"Technical seo checklist item {i}",
        )
    lesson = BrainEntry.objects.create(
        user=alice,
        project=alice_project,
        kind=BrainEntryKind.LEARNING,
        title="Always cite primary data",
        content="Include technical seo checklist benchmarks.",
    )
    bob_entry = BrainEntry.objects.create(
        user=bob,
        project=bob_project,
        kind=BrainEntryKind.NOTE,
        title="Bob confidential strategy",
        content="Secret seo checklist for Bob only.",
    )

    top6 = retrieve_relevant_entries(user=alice, project=alice_project, query="technical seo checklist", limit=6)
    assert len(top6) == 6
    ids = {e.id for e in top6}
    assert lesson.id in ids
    assert bob_entry.id not in ids

    # API cross-tenant access blocked with 404
    alice_client = auth_client(alice)
    assert alice_client.delete(f"/api/v1/brain/{bob_entry.id}/").status_code == 404

    ask_resp = alice_client.post(
        "/api/v1/brain/ask/",
        {"project_id": str(bob_project.id), "question": "What is Bob confidential strategy?"},
        format="json",
    )
    assert ask_resp.status_code == 404


@pytest.mark.django_db
def test_brain_write_failure_is_non_blocking(user_factory, project_factory, monkeypatch):
    alice = user_factory(email="nonblock@example.com")
    project = project_factory(alice)

    def boom(**kwargs):
        raise RuntimeError("DB failure")

    monkeypatch.setattr(BrainEntry.objects, "create", boom)
    res = safe_record_brain_event(
        user=alice,
        project=project,
        kind=BrainEntryKind.NOTE,
        title="Test",
        content="Body",
    )
    assert res is None
