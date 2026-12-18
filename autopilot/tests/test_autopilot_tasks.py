import pytest
from django.http import Http404

from autopilot.models import WorkflowExecution, WorkflowStatus
from autopilot.tasks import run_autopilot_draft_task


@pytest.mark.django_db
def test_autopilot_draft_workflow_and_task_authorization(auth_client, user_factory, project_factory, monkeypatch):
    alice = user_factory(email="auto-alice@example.com", credits=3)
    bob = user_factory(email="auto-bob@example.com", credits=3)
    alice_project = project_factory(alice)

    # Mock SERP & LLM providers
    monkeypatch.setattr(
        "integrations.providers.serp.SearloSERPAdapter.search",
        lambda self, **kw: {
            "query": kw["query"],
            "organic": [{"title": "Rival Guide", "link": "https://rival.example/a", "snippet": "seo tips"}],
            "people_also_ask": [{"question": "How to rank?"}],
            "related_searches": [{"query": "rankpilot guide"}],
        },
    )
    monkeypatch.setattr(
        "integrations.providers.llm.LLMRouterAdapter.complete",
        lambda self, **kw: {
            "provider": "claude",
            "text": "{}",
            "json": {
                "title": "Hindi Book Summary Guide",
                "meta_description": "Best Hindi book summaries.",
                "markdown_body": "# Hindi Book Summary\n\nDetailed guide.",
                "faq": [{"question": "Why read summaries?", "answer": "Save time."}],
                "key_takeaways": ["Read faster"],
                "image_briefs": [],
            },
        },
    )

    alice_client = auth_client(alice)
    resp = alice_client.post(
        "/api/v1/autopilot/draft/",
        {
            "project_id": str(alice_project.id),
            "keyword": "hindi book summary",
            "country": "in",
            "language": "hi",
            "images": False,
        },
        format="json",
    )
    assert resp.status_code == 202
    assert resp.data["status"] == WorkflowStatus.COMPLETED
    assert resp.data["result_payload"]["status"] == "pending_approval"
    assert resp.data["result_payload"]["approved_current"] is False
    alice.refresh_from_db()
    assert alice.credits == 2

    # Background task rejects unauthorized tenant context
    wf = WorkflowExecution.objects.create(
        user=bob,
        project=alice_project,
        phase="create",
        input_payload={"keyword": "hacked"},
    )
    with pytest.raises(Http404):
        run_autopilot_draft_task.run(str(wf.id), str(bob.id), str(alice_project.id))
