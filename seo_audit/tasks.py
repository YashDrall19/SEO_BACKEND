from celery import shared_task
from django.contrib.auth import get_user_model

from projects.selectors import get_project_for_user
from seo_audit.models import SiteCrawl
from seo_audit.services import execute_crawl

User = get_user_model()


@shared_task(bind=True, max_retries=2, default_retry_delay=30)
def run_site_crawl_task(self, crawl_id: str, user_id: str | None = None, project_id: str | None = None) -> str:
    crawl = SiteCrawl.objects.filter(id=crawl_id).first()
    if not crawl:
        return "missing"

    if user_id and project_id:
        user = User.objects.filter(id=user_id, is_active=True).first()
        if not user:
            return "unauthorized_user"
        get_project_for_user(user, project_id, require_write=True)

    execute_crawl(crawl, max_pages=3 if crawl.is_public else None)
    return crawl.status
