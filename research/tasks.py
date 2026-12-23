from celery import shared_task
from django.contrib.auth import get_user_model

from projects.selectors import get_project_for_user
from research.services import analyze_competitors, discover_keywords, run_deep_research

User = get_user_model()


@shared_task(bind=True, max_retries=2, default_retry_delay=30)
def keyword_discovery_task(
    self, *, user_id: str, project_id: str, topic: str = "", country: str = "", language: str = ""
) -> str:
    user = User.objects.filter(id=user_id, is_active=True, deleted_at=None, is_email_verified=True).first()
    if not user:
        return "unauthorized"
    project = get_project_for_user(user, project_id, require_write=True)
    record = discover_keywords(user=user, project=project, topic=topic, country=country or None, language=language or None)
    return str(record.id)


@shared_task(bind=True, max_retries=2, default_retry_delay=30)
def competitor_analysis_task(self, *, user_id: str, project_id: str, keyword: str) -> str:
    user = User.objects.filter(id=user_id, is_active=True, deleted_at=None, is_email_verified=True).first()
    if not user:
        return "unauthorized"
    project = get_project_for_user(user, project_id, require_write=True)
    record = analyze_competitors(user=user, project=project, keyword=keyword)
    return str(record.id)


@shared_task(bind=True, max_retries=2, default_retry_delay=30)
def deep_research_task(self, *, user_id: str, project_id: str, keyword: str, country: str = "us", language: str = "en") -> str:
    user = User.objects.filter(id=user_id, is_active=True, deleted_at=None, is_email_verified=True).first()
    if not user:
        return "unauthorized"
    project = get_project_for_user(user, project_id, require_write=True)
    record = run_deep_research(user=user, project=project, keyword=keyword, country=country, language=language)
    return str(record.id)
