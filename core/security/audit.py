"""Security audit logging helper with automatic secret redaction."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from core.models import AuditLog

SENSITIVE_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "token",
        "access_token",
        "refresh_token",
        "secret",
        "api_key",
        "webhook_secret",
        "authorization",
        "cookie",
        "app_password",
        "mfa_secret",
    }
)


def sanitize_audit_metadata(data: Any) -> Any:
    """Recursively redact sensitive keys from audit log metadata."""
    if isinstance(data, dict):
        sanitized = {}
        for k, v in data.items():
            key_lower = str(k).lower()
            if any(sensitive in key_lower for sensitive in SENSITIVE_KEYS):
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = sanitize_audit_metadata(v)
        return sanitized
    if isinstance(data, list):
        return [sanitize_audit_metadata(item) for item in data]
    if isinstance(data, UUID):
        return str(data)
    return data


def _extract_client_ip(request: Any) -> str | None:
    if request is None:
        return None
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def record_audit_event(
    *,
    event_type: str,
    actor: Any = None,
    resource_type: str = "",
    resource_id: str | UUID = "",
    project_id: UUID | str | None = None,
    request: Any = None,
    metadata: dict[str, Any] | None = None,
) -> AuditLog:
    """Create an immutable AuditLog entry safely."""
    actor_obj = actor if getattr(actor, "is_authenticated", False) else None
    actor_email = getattr(actor_obj, "email", "") if actor_obj else ""
    user_agent = ""
    if request is not None:
        user_agent = (request.META.get("HTTP_USER_AGENT") or "")[:512]

    return AuditLog.objects.create(
        actor=actor_obj,
        actor_email=actor_email,
        project_id=project_id,
        event_type=event_type,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else "",
        ip_address=_extract_client_ip(request),
        user_agent=user_agent,
        metadata=sanitize_audit_metadata(metadata or {}),
    )
