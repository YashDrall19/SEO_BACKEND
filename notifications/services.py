"""Notification dispatch services."""

from __future__ import annotations

from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.security.encryption import encrypt_secret
from notifications.models import Notification, NotificationChannel, NotificationStatus
from notifications.tasks import send_notification_email_task


def _create_and_dispatch(
    *,
    user,
    event_type: str,
    subject: str,
    body: str,
    channel: str = NotificationChannel.EMAIL,
    project_id: UUID | None = None,
) -> Notification:
    notification = Notification.objects.create(
        user=user,
        project_id=project_id,
        channel=channel,
        event_type=event_type,
        subject=subject,
        body=encrypt_secret(body) if event_type.startswith("auth.") else body,
        status=NotificationStatus.SENT if channel == NotificationChannel.IN_APP else NotificationStatus.PENDING,
        sent_at=timezone.now() if channel == NotificationChannel.IN_APP else None,
    )
    if channel == NotificationChannel.EMAIL:
        transaction.on_commit(lambda: send_notification_email_task.delay(str(notification.id)))
    return notification


def dispatch_email_verification_notification(*, user, raw_token: str) -> Notification:
    verify_url = f"{settings.APP_URL}/verify-email?token={raw_token}"
    return _create_and_dispatch(
        user=user,
        event_type="auth.email_verification",
        subject="Verify your RankPilot account",
        body=f"Verify your RankPilot email address by visiting: {verify_url}",
    )


def dispatch_password_reset_notification(*, user, raw_token: str) -> Notification:
    reset_url = f"{settings.APP_URL}/reset-password?token={raw_token}"
    return _create_and_dispatch(
        user=user,
        event_type="auth.password_reset",
        subject="RankPilot password reset request",
        body=f"Reset your password using this single-use link (expires in 15 minutes): {reset_url}",
    )


def notify_article_approval_event(*, user, project_id: UUID, article_title: str, action: str) -> Notification:
    return _create_and_dispatch(
        user=user,
        project_id=project_id,
        channel=NotificationChannel.IN_APP,
        event_type=f"article.approval.{action}",
        subject=f"Article {action}: {article_title[:120]}",
        body=f"Article '{article_title}' status changed via '{action}'.",
    )


def notify_publication_event(*, user, project_id: UUID, article_title: str, destination: str, status_label: str) -> Notification:
    return _create_and_dispatch(
        user=user,
        project_id=project_id,
        channel=NotificationChannel.IN_APP,
        event_type="article.published",
        subject=f"Publication {status_label}: {article_title[:120]}",
        body=f"Article '{article_title}' publication to {destination} completed with status: {status_label}.",
    )


def notify_workflow_event(*, user, project_id: UUID, workflow_id: UUID, phase: str, status_label: str) -> Notification:
    return _create_and_dispatch(
        user=user,
        project_id=project_id,
        channel=NotificationChannel.IN_APP,
        event_type=f"workflow.{status_label}",
        subject=f"Autopilot {phase} {status_label}",
        body=f"Workflow {workflow_id} ({phase}) finished with status: {status_label}.",
    )
