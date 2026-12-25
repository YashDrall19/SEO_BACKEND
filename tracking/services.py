"""Google Search Console OAuth, rank tracking, and SSRF-safe backlink verification."""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta
from typing import Any

import httpx
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import exceptions

from core.exceptions import ProviderUnavailableError
from core.security.audit import record_audit_event
from core.security.ssrf import ssrf_safe_request, validate_public_url
from integrations.providers.google_search_console import GoogleSearchConsoleAdapter
from projects.selectors import get_project_for_user
from tracking.models import Backlink, GoogleConnection, GoogleOAuthState


def _hash_state(raw_state: str) -> str:
    return hashlib.sha256(raw_state.encode("utf-8")).hexdigest()


def initiate_gsc_oauth(*, user, project, session, for_audits=False) -> str:
    raw_state = secrets.token_urlsafe(32)
    url = GoogleSearchConsoleAdapter().build_authorization_url(state=raw_state)
    session["gsc_state"] = _hash_state(raw_state)
    session["gsc_enquiry_audits"] = for_audits
    GoogleOAuthState.objects.create(
        state_token_hash=_hash_state(raw_state),
        user=user,
        project=project,
        expires_at=timezone.now() + timedelta(minutes=15),
    )
    return url


def _token_fields(data, *, previous_scopes=None):
    """Reject invalid grants before replacing any encrypted credentials."""
    try:
        scopes = data["scope"].split() if "scope" in data else previous_scopes
        token = data["access_token"]
        refresh = data.get("refresh_token", "")
        expires = int(data.get("expires_in", 3600))
        if (
            not scopes
            or GoogleSearchConsoleAdapter.READ_ONLY not in scopes
            or not isinstance(token, str)
            or not token.strip()
            or not isinstance(refresh, str)
            or not 0 < expires <= 86400
        ):
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        raise ProviderUnavailableError(
            "Google did not grant Search Console read access. Please reconnect."
        ) from None
    return token, refresh, scopes, timezone.now() + timedelta(seconds=expires)


@transaction.atomic
def complete_gsc_oauth(
    *, state: str, code: str, site_property: str = "", request: Any = None
) -> GoogleConnection:
    digest = _hash_state(state)
    if not request or not secrets.compare_digest(
        request.session.get("gsc_state", ""), digest
    ):
        raise exceptions.ValidationError({"state": "Invalid or expired OAuth state."})
    del request.session["gsc_state"]
    for_audits = request.session.pop("gsc_enquiry_audits", False)
    state_obj = (
        GoogleOAuthState.objects.select_for_update()
        .select_related("user", "project")
        .filter(state_token_hash=digest, consumed_at__isnull=True)
        .first()
    )
    if not state_obj or state_obj.expires_at < timezone.now():
        raise exceptions.ValidationError({"state": "Invalid or expired OAuth state."})

    user = state_obj.user
    if (
        not user.is_active
        or not user.is_email_verified
        or user.deleted_at
        or (request.user.is_authenticated and request.user.pk != user.pk)
    ):
        raise exceptions.PermissionDenied("The connecting account is unavailable.")
    get_project_for_user(user, state_obj.project_id, require_write=True)
    if for_audits and (
        not user.is_staff
        or not user.is_admin_role
        or state_obj.project.owner_id != user.pk
        or not state_obj.project.domain_url
    ):
        raise exceptions.PermissionDenied()
    if (
        GoogleConnection.objects.filter(project=state_obj.project)
        .exclude(user=user, enquiry_audits=for_audits)
        .exists()
    ):
        raise exceptions.PermissionDenied("Use a separate project for this connection.")
    state_obj.consumed_at = timezone.now()
    state_obj.save(update_fields=["consumed_at", "updated_at"])

    try:
        token_data = GoogleSearchConsoleAdapter().exchange_code(code=code)
    except (httpx.HTTPError, ValueError):
        raise ProviderUnavailableError(
            "Google authorization failed. Please reconnect."
        ) from None
    access, refresh, scopes, expiry = _token_fields(token_data)
    conn, _ = GoogleConnection.objects.select_for_update().get_or_create(
        project=state_obj.project, defaults={"user": user}
    )
    conn.user = user
    conn.enquiry_audits = for_audits
    conn.site_property = site_property or state_obj.project.domain_url
    conn.token_expires_at = expiry
    conn.scopes = scopes
    # A fresh consent may be for a different Google identity, even for the same user.
    conn.refresh_token_encrypted = ""
    conn.set_tokens(access_token=access, refresh_token=refresh)
    conn.save()

    record_audit_event(
        event_type="tracking.gsc_connected",
        actor=state_obj.user,
        project_id=state_obj.project_id,
        resource_type="google_connection",
        resource_id=conn.id,
        request=request,
    )
    return conn


@transaction.atomic
def connection_access_token(conn: GoogleConnection, *, rejected_token=None) -> str:
    """Serialize refresh and reuse a token already renewed by a concurrent audit."""
    current = (
        GoogleConnection.objects.select_for_update()
        .filter(
            pk=conn.pk,
            user_id=conn.user_id,
            project_id=conn.project_id,
            site_property=conn.site_property,
            enquiry_audits=conn.enquiry_audits,
        )
        .first()
    )
    if not current or GoogleSearchConsoleAdapter.READ_ONLY not in current.scopes:
        raise ProviderUnavailableError("Reconnect Search Console with read access.")
    access = current.get_access_token()
    now = timezone.now()
    if (
        access
        and access != rejected_token
        and current.token_expires_at
        and current.token_expires_at > now + timedelta(seconds=60)
    ):
        return access
    refresh = current.get_refresh_token()
    if not refresh:
        if (
            access
            and access != rejected_token
            and current.token_expires_at
            and current.token_expires_at > now
        ):
            return access
        raise ProviderUnavailableError("Reconnect Search Console to renew access.")
    try:
        data = GoogleSearchConsoleAdapter().refresh_access_token(refresh_token=refresh)
    except (httpx.HTTPError, ValueError):
        raise ProviderUnavailableError(
            "Could not renew Search Console access."
        ) from None
    access, rotated, current.scopes, current.token_expires_at = _token_fields(
        data, previous_scopes=current.scopes
    )
    current.set_tokens(access_token=access, refresh_token=rotated)
    current.save(
        update_fields=[
            "access_token_encrypted",
            "refresh_token_encrypted",
            "scopes",
            "token_expires_at",
            "updated_at",
        ]
    )
    return access


def fetch_gsc_report(
    *, project, start_date: str, end_date: str
) -> list[dict[str, Any]]:
    conn = GoogleConnection.objects.filter(
        project=project, enquiry_audits=False
    ).first()
    if not conn:
        raise exceptions.ValidationError(
            "Google Search Console is not connected for this project."
        )

    adapter = GoogleSearchConsoleAdapter()
    access_token = connection_access_token(conn)
    return adapter.query_search_analytics(
        access_token=access_token,
        site_url=conn.site_property or project.domain_url,
        start_date=start_date,
        end_date=end_date,
    )


def verify_backlink(*, backlink: Backlink) -> Backlink:
    """Verify a backlink via SSRF-safe request and check whether target_url appears on source page."""
    validate_public_url(backlink.source_url, allow_http=True)
    resp = ssrf_safe_request(
        "GET",
        backlink.source_url,
        allow_http=True,
        allow_redirects=True,
        max_redirects=2,
    )
    backlink.http_status = resp.status_code
    backlink.is_verified = (200 <= resp.status_code < 400) and (
        backlink.target_url.rstrip("/") in resp.text
    )
    backlink.last_checked_at = timezone.now()
    backlink.save(
        update_fields=["http_status", "is_verified", "last_checked_at", "updated_at"]
    )
    return backlink


def get_backlink_for_user(user, backlink_id) -> Backlink:
    qs = Backlink.objects.filter(
        Q(project__owner=user) | Q(project__memberships__user=user)
    ).distinct()
    return get_object_or_404(qs, id=backlink_id)
