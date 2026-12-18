from rest_framework import permissions

from projects.models import ProjectMembership, ProjectMembershipRole


class IsProjectMemberOrOwner(permissions.BasePermission):
    """Object-level check verifying user owns or is a member of obj (or obj.project)."""

    def has_object_permission(self, request, view, obj):
        project = getattr(obj, "project", obj)
        if project.owner_id == request.user.id:
            return True
        membership = ProjectMembership.objects.filter(project=project, user=request.user).first()
        if not membership:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        return membership.role in (ProjectMembershipRole.OWNER, ProjectMembershipRole.EDITOR)
