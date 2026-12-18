"""Project lifecycle and membership management services."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import exceptions

from accounts.models import User
from core.security.audit import record_audit_event
from core.security.ssrf import validate_public_url
from projects.models import Project, ProjectMembership, ProjectMembershipRole
from projects.selectors import get_project_for_user


def _validate_optional_domain(domain_url: str) -> str:
    if not domain_url:
        return ""
    allow_http = getattr(settings, "SSRF_ALLOW_HTTP_IN_DEV", False)
    try:
        validate_public_url(domain_url, allow_http=allow_http)
    except DjangoValidationError as exc:
        raise exceptions.ValidationError({"domain_url": list(exc.messages)})
    return domain_url.strip()


@transaction.atomic
def create_project(
    *,
    user: User,
    name: str,
    domain_url: str = "",
    niche: str = "",
    target_country: str = "us",
    target_language: str = "en",
    project_settings: dict[str, Any] | None = None,
    request: Any = None,
) -> Project:
    cleaned_url = _validate_optional_domain(domain_url)
    project = Project.objects.create(
        owner=user,
        name=name.strip(),
        domain_url=cleaned_url,
        niche=niche.strip(),
        target_country=target_country.lower(),
        target_language=target_language.lower(),
        settings=project_settings or {},
    )
    ProjectMembership.objects.create(
        project=project,
        user=user,
        role=ProjectMembershipRole.OWNER,
        invited_by=user,
    )
    if hasattr(user, "profile"):
        user.profile.active_project_id = project.id
        user.profile.save(update_fields=["active_project_id", "updated_at"])

    record_audit_event(
        event_type="project.created",
        actor=user,
        project_id=project.id,
        resource_type="project",
        resource_id=project.id,
        request=request,
        metadata={"name": project.name},
    )
    return project


def switch_active_project(*, user: User, project_id: UUID | str, request: Any = None) -> Project:
    project = get_project_for_user(user, project_id)
    profile = user.profile
    profile.active_project_id = project.id
    profile.save(update_fields=["active_project_id", "updated_at"])
    record_audit_event(
        event_type="project.switched",
        actor=user,
        project_id=project.id,
        resource_type="project",
        resource_id=project.id,
        request=request,
    )
    return project


@transaction.atomic
def add_project_member(
    *,
    actor: User,
    project: Project,
    member_email: str,
    role: str,
    request: Any = None,
) -> ProjectMembership:
    if project.owner_id != actor.id:
        raise exceptions.PermissionDenied("Only the project owner can manage members.")
    target_user = User.objects.filter(email__iexact=member_email.strip().lower(), is_active=True).first()
    if not target_user:
        raise exceptions.ValidationError({"email": "Active user with this email was not found."})
    if target_user.id == project.owner_id:
        raise exceptions.ValidationError({"email": "Project owner already has full access."})

    membership, _created = ProjectMembership.objects.update_or_create(
        project=project,
        user=target_user,
        defaults={"role": role, "invited_by": actor},
    )
    record_audit_event(
        event_type="project.member_added",
        actor=actor,
        project_id=project.id,
        resource_type="project_membership",
        resource_id=membership.id,
        request=request,
        metadata={"member_email": target_user.email, "role": role},
    )
    return membership
