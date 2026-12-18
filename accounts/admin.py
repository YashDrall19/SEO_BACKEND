from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from accounts.models import User, UserProfile


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ("-created_at",)
    list_display = ("email", "role", "is_active", "is_email_verified", "mfa_enabled", "credits")
    list_filter = ("role", "is_active", "is_email_verified", "mfa_enabled")
    search_fields = ("email",)
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Permissions & Role", {"fields": ("role", "is_active", "is_staff", "is_superuser", "is_email_verified", "is_phone_verified", "mfa_enabled")}),
        ("Credits", {"fields": ("credits",)}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "password1", "password2", "role")}),
    )


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "full_name", "company", "mode", "niche")
    search_fields = ("user__email", "company", "full_name")
