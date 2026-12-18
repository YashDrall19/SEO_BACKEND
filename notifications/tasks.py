import logging
from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from notifications.models import Notification, NotificationStatus

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def send_notification_email_task(self, notification_id: str, recipient_email: str) -> None:
    notification = Notification.objects.filter(id=notification_id).first()
    if not notification:
        return
    try:
        send_mail(
            subject=notification.subject,
            message=notification.body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[recipient_email],
            fail_silently=False,
        )
        notification.status = NotificationStatus.SENT
        notification.sent_at = timezone.now()
        notification.save(update_fields=["status", "sent_at", "updated_at"])
    except Exception as exc:
        logger.warning("Email notification delivery failed: %s", exc)
        notification.status = NotificationStatus.FAILED
        notification.save(update_fields=["status", "updated_at"])
        raise self.retry(exc=exc)
