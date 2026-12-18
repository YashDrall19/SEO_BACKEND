"""Google Search Console OAuth, rank tracking, and SSRF-safe backlink verification."""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import exceptions

from core.security.audit import record_audit_event
from core.security.ssrf import ssrf_safe_request, validate_public_url
from integrations.providers.google_search_console import GoogleSearchConsoleAdapter
from tracking.models import Backlink, GoogleConnection, GoogleOAuthState


def _hash_state(raw_state: str) -> str:
    return hashlib.sha256(raw_state.encode("utf-8")).hexdigest()


def initiate_gsc_oauth(*, user, project) -> str:
    raw_state = secrets.token_urlsafe(32)
    GoogleOAuthState.objects.create(
        state_token_hash=_hash_state(raw_state),
        user=user,
        project=project,
        expires_at=timezone.now() + timedelta(minutes=15),
    )
    return GoogleSearchConsoleAdapter().build_authorization_url(state=raw_state)


@transaction.atomic
def complete_gsc_oauth(*, state: str, code: str, site_property: str = "", request: Any = None) -> GoogleConnection:
    state_obj = (
        GoogleOAuthState.objects.select_for_update()
        .select_related("user", "project")
        .filter(state_token_hash=_hash_state(state), consumed_at__isnull=True)
        .first()
    )
    if not state_obj or state_obj.expires_at < timezone.now():
        raise exceptions.ValidationError({"state": "Invalid or expired OAuth state."})

    state_obj.consumed_at = timezone.now()
    state_obj.save(update_fields=["consumed_at", "updated_at"])

    token_data = GoogleSearchConsoleAdapter().exchange_code(code=code)
    expires_in = int(token_data.get("expires_in") or 3600)

    conn, _ = GoogleConnection.objects.get_or_create(
        project=state_obj.project,
        defaults={
            "user": state_obj.user,
            "site_property": site_property or state_obj.project.domain_url,
            "access_token_encrypted": "",
        },
    )
    conn.user = state_obj.user
    conn.site_property = site_property or conn.site_property or state_obj.project.domain_url
    conn.token_expires_at = timezone.now() + timedelta(seconds=expires_in)
    conn.scopes = (token_data.get("scope") or "").split()
    conn.set_tokens(
        access_token=token_data["access_token"],
        refresh_token=token_data.get("refresh_token", ""),
    )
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


def fetch_gsc_report(*, project, start_date: str, end_date: str) -> list[dict[str, Any]]:
    conn = GoogleConnection.objects.filter(project=project).first()
    if not conn:
        raise exceptions.ValidationError("Google Search Console is not connected for this project.")

    adapter = GoogleSearchConsoleAdapter()
    access_token = conn.get_access_token()
    if conn.token_expires_at and conn.token_expires_at <= timezone.now() and conn.get_refresh_token():
        refreshed = adapter.refresh_access_token(refresh_token=conn.get_refresh_token())
        access_token = refreshed["access_token"]
        conn.set_tokens(access_token=access_token)
        conn.token_expires_at = timezone.now() + timedelta(seconds=int(refreshed.get("expires_in") or 3600))
        conn.save(update_fields=["access_token_encrypted", "token_expires_at", "updated_at"])

    return adapter.query_search_analytics(
        access_token=access_token,
        site_url=conn.site_property or project.domain_url,
        start_date=start_date,
        end_date=end_date,
    )


def verify_backlink(*, backlink: Backlink) -> Backlink:
    """Verify a backlink via SSRF-safe request and check whether target_url appears on source page."""
    validate_public_url(backlink.source_url, allow_http=True)
    resp = ssrf_safe_request("GET", backlink.source_url, allow_http=True, allow_redirects=True, max_redirects=2)
    backlink.http_status = resp.status_code
    backlink.is_verified = (200 <= resp.status_code < 400) and (
        backlink.target_url.rstrip("/") in resp.text
    )
    backlink.last_checked_at = timezone.now()
    backlink.save(update_fields=["http_status", "is_verified", "last_checked_at", "updated_at"])
    return backlink


def get_backlink_for_user(user, backlink_id) -> Backlink:
    qs = Backlink.objects.filter(
        Q(project__owner=user) | Q(project__memberships__user=user)
    ).distinct()
    return get_object_or_404(qs, id=backlink_id)
