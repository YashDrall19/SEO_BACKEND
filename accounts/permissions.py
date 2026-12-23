from rest_framework import permissions

from accounts.models import ADMIN_ROLES, UserRole


class IsVerifiedActiveUser(permissions.BasePermission):
    """Requires an authenticated, active, non-deleted, email-verified user."""

    message = "Account must be active and email-verified."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and user.is_email_verified
            and user.deleted_at is None
        )


class IsAdminRole(permissions.BasePermission):
    """Restricts access to Admin or Super Admin roles."""

    message = "Administrator privileges are required."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and user.deleted_at is None
            and user.is_email_verified
            and user.is_staff
            and user.role in ADMIN_ROLES
        )


class IsMFAAdmin(IsAdminRole):
    """Requires administrator role with MFA enabled for sensitive admin actions."""

    message = "MFA-enabled administrator account is required."

    def has_permission(self, request, view):
        return super().has_permission(request, view) and bool(request.user.mfa_enabled)

class IsSuperAdminRole(IsAdminRole):
    message = "Super administrator privileges are required."

    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.role == UserRole.SUPER_ADMIN
