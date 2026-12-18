from rest_framework import serializers

from accounts.models import AccountMode, User, UserProfile, UserSession
from core.validators import validate_phone_number


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, min_length=12)
    full_name = serializers.CharField(max_length=150, required=False, default="")
    phone = serializers.CharField(max_length=20, required=False, default="", allow_blank=True)
    company = serializers.CharField(max_length=150, required=False, default="")
    designation = serializers.CharField(max_length=120, required=False, default="")
    mode = serializers.ChoiceField(choices=AccountMode.choices, required=False, default=AccountMode.BRAND)

    def validate_phone(self, value):
        return validate_phone_number(value)


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    otp_code = serializers.CharField(max_length=10, required=False, default="", allow_blank=True)


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class EmailVerifySerializer(serializers.Serializer):
    token = serializers.CharField()


class EmailResendSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PhoneRequestSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)

    def validate_phone(self, value):
        cleaned = validate_phone_number(value)
        if not cleaned:
            raise serializers.ValidationError("Phone number is required.")
        return cleaned


class PhoneVerifySerializer(serializers.Serializer):
    code = serializers.CharField(max_length=10)


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True, min_length=12)


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, min_length=12)


class MFAEnableSerializer(serializers.Serializer):
    otp_code = serializers.CharField(max_length=10)


class UserProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserProfile
        fields = (
            "full_name",
            "company",
            "designation",
            "mode",
            "site_url",
            "niche",
            "active_project_id",
        )
        read_only_fields = ("active_project_id",)


class UserSettingsSerializer(serializers.Serializer):
    settings = serializers.DictField()


class UserMeSerializer(serializers.ModelSerializer):
    profile = UserProfileSerializer(read_only=True)

    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "phone",
            "role",
            "is_active",
            "is_email_verified",
            "is_phone_verified",
            "mfa_enabled",
            "credits",
            "profile",
            "created_at",
        )
        read_only_fields = fields


class UserSessionSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserSession
        fields = ("id", "ip_address", "user_agent", "last_seen_at", "revoked_at", "created_at")
        read_only_fields = fields


class AdminUserSerializer(serializers.ModelSerializer):
    profile = UserProfileSerializer(read_only=True)

    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "role",
            "is_active",
            "is_email_verified",
            "mfa_enabled",
            "credits",
            "profile",
            "created_at",
        )
        read_only_fields = fields
