import logging

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from core.security.encryption import decrypt_secret
from notifications.models import Notification, NotificationStatus

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def send_notification_email_task(
    self, notification_id: str, recipient_email: str | None = None
) -> None:
    notification = (
        Notification.objects.select_related("user")
        .filter(
            id=notification_id,
            channel="email",
            user__deleted_at__isnull=True,
            sent_at__isnull=True,
        )
        .first()
    )
    if not notification:
        return
    # Old messages may still have a recipient argument. Resolve ownership from the DB.
    sensitive = notification.event_type.startswith("auth.")
    try:
        body = notification.body
        if sensitive and body.startswith("gAAAA"):
            body = decrypt_secret(body)
        send_mail(
            subject=notification.subject,
            message=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[notification.user.email],
            fail_silently=False,
        )
        notification.status = NotificationStatus.SENT
        notification.sent_at = timezone.now()
        if sensitive:
            notification.body = "Account notification delivered"
        notification.save(update_fields=["status", "sent_at", "body", "updated_at"])
    except Exception as exc:  # noqa: BLE001 - sanitize delivery errors before retrying
        logger.warning("Email notification delivery failed: %s", type(exc).__name__)
        notification.status = NotificationStatus.FAILED
        notification.save(update_fields=["status", "updated_at"])
        raise self.retry(exc=RuntimeError("Notification delivery failed")) from None
