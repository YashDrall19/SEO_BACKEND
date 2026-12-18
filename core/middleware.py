"""Middleware and context helpers for PostgreSQL tenant RLS session state."""

from contextlib import contextmanager
from django.db import connection


def set_postgres_tenant_context(user_id: str | None) -> None:
    """
    Set PostgreSQL session setting app.current_user_id when inside a PostgreSQL transaction.
    Safely no-ops on non-PostgreSQL connections.
    """
    if connection.vendor != "postgresql":
        return
    if not connection.in_atomic_block:
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('app.current_user_id', %s, true)", [str(user_id or "")])


class TenantRLSContextMiddleware:
    """Propagates authenticated user ID to PostgreSQL transaction-local RLS context."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if getattr(user, "is_authenticated", False):
            set_postgres_tenant_context(str(user.id))
        return self.get_response(request)


@contextmanager
def celery_tenant_context(user_id: str):
    """Context helper for Celery tasks running inside atomic blocks."""
    set_postgres_tenant_context(user_id)
    try:
        yield
    finally:
        set_postgres_tenant_context("")
