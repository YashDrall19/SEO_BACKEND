from celery import shared_task
from django.contrib.auth import get_user_model

from projects.selectors import get_project_for_user
from tracking.models import Backlink
from tracking.services import fetch_gsc_report, verify_backlink

User = get_user_model()


@shared_task(bind=True, max_retries=2, default_retry_delay=30)
def verify_backlink_task(self, backlink_id: str, user_id: str, project_id: str) -> bool:
    user = User.objects.filter(id=user_id, is_active=True, deleted_at=None, is_email_verified=True).first()
    if not user:
        return False
    project = get_project_for_user(user, project_id, require_write=True)
    backlink = Backlink.objects.filter(id=backlink_id, project=project).first()
    if not backlink:
        return False
    verify_backlink(backlink=backlink)
    return backlink.is_verified


@shared_task(bind=True, max_retries=2, default_retry_delay=30)
def sync_gsc_report_task(self, user_id: str, project_id: str, start_date: str, end_date: str) -> int:
    user = User.objects.filter(id=user_id, is_active=True, deleted_at=None, is_email_verified=True).first()
    if not user:
        return 0
    project = get_project_for_user(user, project_id)
    rows = fetch_gsc_report(project=project, start_date=start_date, end_date=end_date)
    return len(rows)
