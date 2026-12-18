"""Tenant-scoped project selectors."""

from uuid import UUID

from django.db.models import Q, QuerySet
from django.http import Http404
from rest_framework.exceptions import PermissionDenied, ValidationError

from projects.models import Project, ProjectMembership, ProjectMembershipRole


def get_accessible_projects(user) -> QuerySet[Project]:
    """Return all active projects owned by or explicitly shared with user."""
    if not user or not user.is_authenticated:
        return Project.objects.none()
    return (
        Project.objects.filter(
            Q(owner=user) | Q(memberships__user=user),
            is_active=True,
        )
        .distinct()
        .order_by("-created_at")
    )


def get_project_for_user(
    user,
    project_id: UUID | str,
    *,
    require_write: bool = False,
    require_owner: bool = False,
) -> Project:
    """
    Retrieve a project strictly scoped to user access.
    Returns 404 when inaccessible to prevent cross-tenant resource enumeration.
    """
    project = get_accessible_projects(user).filter(id=project_id).first()
    if project is None:
        raise Http404("Project not found.")

    if project.owner_id == user.id:
        return project

    if require_owner:
        raise PermissionDenied("Only the project owner may perform this action.")

    if require_write:
        membership = ProjectMembership.objects.filter(project=project, user=user).first()
        if not membership or membership.role == ProjectMembershipRole.VIEWER:
            raise PermissionDenied("Write permission is required on this project.")

    return project


def get_active_project_for_user(user, *, explicit_project_id: UUID | str | None = None, require_write: bool = False) -> Project:
    """Resolve explicit project_id, active profile project, or latest accessible project."""
    if explicit_project_id:
        return get_project_for_user(user, explicit_project_id, require_write=require_write)

    profile = getattr(user, "profile", None)
    if profile and profile.active_project_id:
        project = get_accessible_projects(user).filter(id=profile.active_project_id).first()
        if project:
            return get_project_for_user(user, project.id, require_write=require_write)

    project = get_accessible_projects(user).first()
    if project is None:
        raise ValidationError({"project": "No active project found. Create a project first."})
    return get_project_for_user(user, project.id, require_write=require_write)
