"""Autopilot coordinator enforcing per-user concurrency limits, credit checks, and idempotency."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from rest_framework import exceptions

from autopilot.models import AutopilotPhase, WorkflowExecution, WorkflowStatus
from autopilot.tasks import (
    run_autopilot_draft_task,
    run_autopilot_keywords_task,
    run_autopilot_publish_task,
)
from core.exceptions import InsufficientCreditsError

MAX_ACTIVE_WORKFLOWS_PER_USER = 5


def _json_safe_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return {k: (str(v) if isinstance(v, UUID) else v) for k, v in payload.items()}


def _enforce_user_workload_limit(user) -> None:
    active_count = WorkflowExecution.objects.filter(
        user=user,
        status__in=[WorkflowStatus.QUEUED, WorkflowStatus.RUNNING],
    ).count()
    if active_count >= MAX_ACTIVE_WORKFLOWS_PER_USER:
        raise exceptions.Throttled(
            detail=f"Maximum {MAX_ACTIVE_WORKFLOWS_PER_USER} concurrent autopilot workflows allowed per user."
        )


def start_keywords_workflow(*, user, project, payload: dict[str, Any]) -> WorkflowExecution:
    _enforce_user_workload_limit(user)
    idem = payload.get("idempotency_key", "")
    if idem:
        existing = WorkflowExecution.objects.filter(project=project, idempotency_key=idem).first()
        if existing:
            return existing

    workflow = WorkflowExecution.objects.create(
        user=user,
        project=project,
        phase=AutopilotPhase.RESEARCH,
        status=WorkflowStatus.QUEUED,
        idempotency_key=idem,
        input_payload=_json_safe_payload(payload),
    )
    run_autopilot_keywords_task.delay(str(workflow.id), str(user.id), str(project.id))
    workflow.refresh_from_db()
    return workflow


def start_draft_workflow(*, user, project, payload: dict[str, Any]) -> WorkflowExecution:
    _enforce_user_workload_limit(user)
    if user.credits < 1:
        raise InsufficientCreditsError("At least 1 credit is required to start article generation.")

    idem = payload.get("idempotency_key", "")
    if idem:
        existing = WorkflowExecution.objects.filter(project=project, idempotency_key=idem).first()
        if existing:
            return existing

    workflow = WorkflowExecution.objects.create(
        user=user,
        project=project,
        phase=AutopilotPhase.CREATE,
        status=WorkflowStatus.QUEUED,
        idempotency_key=idem,
        input_payload=_json_safe_payload(payload),
    )
    run_autopilot_draft_task.delay(str(workflow.id), str(user.id), str(project.id))
    workflow.refresh_from_db()
    return workflow


def start_publish_workflow(*, user, project, article_id: str, target_id: str) -> WorkflowExecution:
    _enforce_user_workload_limit(user)
    workflow = WorkflowExecution.objects.create(
        user=user,
        project=project,
        phase=AutopilotPhase.PUBLISH,
        status=WorkflowStatus.QUEUED,
        input_payload={"article_id": article_id, "target_id": target_id},
    )
    run_autopilot_publish_task.delay(str(workflow.id), str(user.id), str(project.id))
    workflow.refresh_from_db()
    return workflow
