from django.contrib import admin

from core.models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "event_type", "actor_email", "resource_type", "resource_id", "ip_address")
    list_filter = ("event_type", "resource_type")
    search_fields = ("actor_email", "resource_id", "event_type")
    readonly_fields = (
        "id",
        "actor",
        "actor_email",
        "project_id",
        "event_type",
        "resource_type",
        "resource_id",
        "ip_address",
        "user_agent",
        "metadata",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
