from celery import shared_task
from django.contrib.auth import get_user_model
from django.utils import timezone

from articles.services import generate_article_draft, get_article_for_user, run_article_quality_checks
from autopilot.models import TaskExecution, WorkflowExecution, WorkflowStatus
from notifications.services import notify_workflow_event
from projects.selectors import get_project_for_user
from publishing.services import get_target_for_user, publish_article_to_target
from research.services import discover_keywords

User = get_user_model()


def _revalidate_task_context(workflow_id: str, user_id: str, project_id: str):
    workflow = WorkflowExecution.objects.filter(id=workflow_id, user_id=user_id, project_id=project_id).first()
    if not workflow:
        return None, None, None
    user = User.objects.filter(id=user_id, is_active=True, is_email_verified=True, deleted_at=None).first()
    if not user:
        workflow.status = WorkflowStatus.FAILED
        workflow.error_message = "User account is inactive or unauthorized."
        workflow.save(update_fields=["status", "error_message", "updated_at"])
        return None, None, None
    project = get_project_for_user(user, project_id, require_write=True)
    return workflow, user, project


@shared_task(bind=True, max_retries=2, default_retry_delay=30)
def run_autopilot_keywords_task(self, workflow_id: str, user_id: str, project_id: str) -> str:
    workflow, user, project = _revalidate_task_context(workflow_id, user_id, project_id)
    if not workflow:
        return "aborted"

    task_rec = TaskExecution.objects.create(
        workflow=workflow,
        user=user,
        project=project,
        celery_task_id=self.request.id or "",
        task_name="autopilot.keywords",
        status=WorkflowStatus.RUNNING,
        progress_pct=15,
    )
    workflow.status = WorkflowStatus.RUNNING
    workflow.started_at = timezone.now()
    workflow.progress_pct = 20
    workflow.save(update_fields=["status", "started_at", "progress_pct", "updated_at"])

    try:
        inp = workflow.input_payload or {}
        record = discover_keywords(
            user=user,
            project=project,
            topic=inp.get("topic", ""),
            country=inp.get("country") or None,
            language=inp.get("language") or None,
        )
        workflow.status = WorkflowStatus.COMPLETED
        workflow.progress_pct = 100
        workflow.completed_at = timezone.now()
        workflow.result_payload = {
            "research_id": str(record.id),
            "provider_used": record.provider_used,
            "seed_keyword": record.seed_keyword,
            "candidates": (record.data or {}).get("candidates", [])[:10],
        }
        workflow.save()

        task_rec.status = WorkflowStatus.COMPLETED
        task_rec.progress_pct = 100
        task_rec.result_id = str(record.id)
        task_rec.save()
        notify_workflow_event(
            user=user, project_id=project.id, workflow_id=workflow.id, phase=workflow.phase, status_label="completed"
        )
        return str(record.id)
    except Exception as exc:
        workflow.status = WorkflowStatus.FAILED
        workflow.error_message = f"Workflow step failed ({type(exc).__name__})."
        workflow.save(update_fields=["status", "error_message", "updated_at"])
        task_rec.status = WorkflowStatus.FAILED
        task_rec.error_message = f"Workflow step failed ({type(exc).__name__})."
        task_rec.save(update_fields=["status", "error_message", "updated_at"])
        notify_workflow_event(
            user=user, project_id=project.id, workflow_id=workflow.id, phase=workflow.phase, status_label="failed"
        )
        raise


@shared_task(bind=True, max_retries=2, default_retry_delay=30)
def run_autopilot_draft_task(self, workflow_id: str, user_id: str, project_id: str) -> str:
    workflow, user, project = _revalidate_task_context(workflow_id, user_id, project_id)
    if not workflow:
        return "aborted"

    task_rec = TaskExecution.objects.create(
        workflow=workflow,
        user=user,
        project=project,
        celery_task_id=self.request.id or "",
        task_name="autopilot.draft",
        status=WorkflowStatus.RUNNING,
        progress_pct=10,
    )
    workflow.status = WorkflowStatus.RUNNING
    workflow.started_at = timezone.now()
    workflow.progress_pct = 10
    workflow.save(update_fields=["status", "started_at", "progress_pct", "updated_at"])

    try:
        inp = workflow.input_payload or {}
        article = generate_article_draft(
            user=user,
            project=project,
            keyword=inp["keyword"],
            country=inp.get("country", "us"),
            language=inp.get("language", "en"),
            generate_images=bool(inp.get("images", False)),
            metrics=inp.get("metrics"),
            experience=inp.get("experience", ""),
        )
        workflow.progress_pct = 75
        workflow.save(update_fields=["progress_pct", "updated_at"])

        quality = run_article_quality_checks(article=article, verify_links=bool(inp.get("verify_links", False)))

        workflow.status = WorkflowStatus.COMPLETED
        workflow.progress_pct = 100
        workflow.completed_at = timezone.now()
        workflow.result_payload = {
            "article_id": str(article.id),
            "status": article.status,
            "writer_used": article.writer_provider,
            "approved_current": False,
            "quality_report": quality,
        }
        workflow.save()

        task_rec.status = WorkflowStatus.COMPLETED
        task_rec.progress_pct = 100
        task_rec.result_id = str(article.id)
        task_rec.save()
        notify_workflow_event(
            user=user, project_id=project.id, workflow_id=workflow.id, phase=workflow.phase, status_label="completed"
        )
        return str(article.id)
    except Exception as exc:
        workflow.status = WorkflowStatus.FAILED
        workflow.error_message = f"Workflow step failed ({type(exc).__name__})."
        workflow.save(update_fields=["status", "error_message", "updated_at"])
        task_rec.status = WorkflowStatus.FAILED
        task_rec.error_message = f"Workflow step failed ({type(exc).__name__})."
        task_rec.save(update_fields=["status", "error_message", "updated_at"])
        notify_workflow_event(
            user=user, project_id=project.id, workflow_id=workflow.id, phase=workflow.phase, status_label="failed"
        )
        raise


@shared_task(bind=True, max_retries=1, default_retry_delay=30)
def run_autopilot_publish_task(self, workflow_id: str, user_id: str, project_id: str) -> str:
    workflow, user, project = _revalidate_task_context(workflow_id, user_id, project_id)
    if not workflow:
        return "aborted"

    inp = workflow.input_payload or {}
    article = get_article_for_user(user, inp["article_id"])
    target = get_target_for_user(user, inp["target_id"])

    if article.project_id != project.id or target.project_id != project.id:
        return "aborted"
    log = publish_article_to_target(article=article, target=target, actor=user)
    workflow.status = WorkflowStatus.COMPLETED
    workflow.progress_pct = 100
    workflow.completed_at = timezone.now()
    workflow.result_payload = {"publication_id": str(log.id), "external_url": log.external_url}
    workflow.save()
    return str(log.id)
