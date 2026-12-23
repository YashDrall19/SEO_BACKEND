"""Request-local database context and private API responses."""

from contextlib import contextmanager
from ipaddress import ip_address

from django.conf import settings
from django.db import connection
from django.utils.cache import add_never_cache_headers


def set_mariadb_tenant_context(user_id: str | None) -> None:
    # This is metadata for the database. Querysets must still enforce project access.
    if connection.vendor == "mysql":
        with connection.cursor() as cursor:
            cursor.execute("SET @rankpilot_tenant_id = %s", [str(user_id or "")])
        connection.rankpilot_tenant_set = bool(user_id)


def client_ip(request):
    """Only use a forwarded address when a trusted proxy chain is configured."""
    hops = settings.TRUSTED_PROXY_HOPS
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")
    raw = request.META.get("REMOTE_ADDR") or ""
    if hops > 0 and len(forwarded) >= hops and forwarded[-hops].strip():
        raw = forwarded[-hops].strip()
    try:
        return str(ip_address(raw))
    except ValueError:
        return None


class TenantRLSContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            if getattr(getattr(request, "user", None), "is_authenticated", False):
                set_mariadb_tenant_context(str(request.user.pk))
            response = self.get_response(request)
            if request.path.startswith("/api/"):
                add_never_cache_headers(response)
            return response
        finally:
            if getattr(connection, "rankpilot_tenant_set", False):
                if connection.needs_rollback:
                    connection.close()
                else:
                    set_mariadb_tenant_context(None)


@contextmanager
def celery_tenant_context(user_id: str):
    set_mariadb_tenant_context(user_id)
    try:
        yield
    finally:
        set_mariadb_tenant_context(None)
