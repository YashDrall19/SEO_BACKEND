"""Authentication, verification, MFA, session, and account lifecycle services."""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta
from typing import Any

import pyotp
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework import exceptions
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import (
    AccountMode,
    EmailVerificationToken,
    PasswordResetToken,
    PhoneVerificationCode,
    PUBLIC_REGISTRATION_ROLES,
    User,
    UserProfile,
    UserRole,
    UserSession,
)
from core.middleware import client_ip
from core.security.audit import record_audit_event
from core.security.encryption import decrypt_secret, encrypt_secret

MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15
EMAIL_TOKEN_HOURS = 24
RESET_TOKEN_MINUTES = 15
PHONE_CODE_MINUTES = 10


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


@transaction.atomic
def register_user(
    *,
    email: str,
    password: str,
    full_name: str = "",
    phone: str = "",
    company: str = "",
    designation: str = "",
    mode: str = AccountMode.BRAND,
    request: Any = None,
) -> tuple[User, str]:
    """
    Create an unverified, inactive customer account and issue a single-use email token.
    Never allows creating admin or super_admin users via public registration.
    """
    normalized_email = email.strip().lower()
    if User.objects.filter(email__iexact=normalized_email).exists():
        raise exceptions.ValidationError({"email": "An account with this email already exists."})

    try:
        validate_password(password)
    except DjangoValidationError as exc:
        raise exceptions.ValidationError({"password": list(exc.messages)})

    role = UserRole.FREELANCER if mode == AccountMode.FREELANCER else UserRole.BRAND_OWNER
    if role not in PUBLIC_REGISTRATION_ROLES:
        role = UserRole.BRAND_OWNER

    user = User.objects.create_user(
        email=normalized_email,
        password=password,
        phone=phone,
        role=role,
        is_active=False,
        is_email_verified=False,
        credits=0,
    )
    UserProfile.objects.create(
        user=user,
        full_name=full_name.strip(),
        company=company.strip(),
        designation=designation.strip(),
        mode=mode if mode in AccountMode.values else AccountMode.BRAND,
    )

    raw_token = secrets.token_urlsafe(32)
    EmailVerificationToken.objects.create(
        user=user,
        token_hash=hash_token(raw_token),
        expires_at=timezone.now() + timedelta(hours=EMAIL_TOKEN_HOURS),
    )

    record_audit_event(
        event_type="auth.register",
        actor=user,
        resource_type="user",
        resource_id=user.id,
        request=request,
        metadata={"email": user.email, "role": user.role},
    )

    from notifications.services import dispatch_email_verification_notification

    dispatch_email_verification_notification(user=user, raw_token=raw_token)
    return user, raw_token


@transaction.atomic
def verify_email_token(*, raw_token: str, request: Any = None) -> User:
    token_obj = (
        EmailVerificationToken.objects.select_for_update()
        .select_related("user")
        .filter(token_hash=hash_token(raw_token), used_at__isnull=True)
        .first()
    )
    if not token_obj or token_obj.expires_at < timezone.now():
        raise exceptions.ValidationError({"token": "Invalid or expired verification token."})

    token_obj.used_at = timezone.now()
    token_obj.save(update_fields=["used_at", "updated_at"])

    user = token_obj.user
    was_verified = user.is_email_verified
    user.is_email_verified = True
    user.is_active = True
    user.save(update_fields=["is_email_verified", "is_active", "updated_at"])

    if not was_verified:
        from billing.services import grant_initial_trial_credits

        grant_initial_trial_credits(user=user)

    record_audit_event(
        event_type="auth.email_verified",
        actor=user,
        resource_type="user",
        resource_id=user.id,
        request=request,
    )
    return user


def issue_email_verification(*, email: str) -> str | None:
    user = User.objects.filter(email__iexact=email.strip().lower()).first()
    if not user or user.is_email_verified:
        return None
    raw_token = secrets.token_urlsafe(32)
    EmailVerificationToken.objects.create(
        user=user,
        token_hash=hash_token(raw_token),
        expires_at=timezone.now() + timedelta(hours=EMAIL_TOKEN_HOURS),
    )
    from notifications.services import dispatch_email_verification_notification

    dispatch_email_verification_notification(user=user, raw_token=raw_token)
    return raw_token


def authenticate_user(
    *,
    email: str,
    password: str,
    otp_code: str = "",
    browser: bool = False,
    request: Any = None,
) -> dict[str, Any]:
    normalized_email = email.strip().lower()
    user = User.objects.filter(email__iexact=normalized_email).first()

    if user and user.locked_until and user.locked_until > timezone.now():
        record_audit_event(
            event_type="auth.login_locked",
            actor=None,
            resource_type="user",
            resource_id=user.id,
            request=request,
            metadata={"email": normalized_email},
        )
        raise exceptions.AuthenticationFailed("Account is temporarily locked due to failed attempts.")

    auth_user = authenticate(request=request, username=normalized_email, password=password)
    if auth_user is None:
        if user:
            user.failed_login_attempts += 1
            updates = ["failed_login_attempts", "updated_at"]
            if user.failed_login_attempts >= MAX_FAILED_LOGINS:
                user.locked_until = timezone.now() + timedelta(minutes=LOCKOUT_MINUTES)
                updates.append("locked_until")
            user.save(update_fields=updates)
        record_audit_event(
            event_type="auth.login_failed",
            actor=None,
            resource_type="user",
            resource_id=user.id if user else "",
            request=request,
            metadata={"email": normalized_email},
        )
        raise exceptions.AuthenticationFailed("Invalid credentials or inactive account.")

    if not auth_user.is_email_verified or not auth_user.is_active or auth_user.deleted_at is not None:
        raise exceptions.AuthenticationFailed("Email verification is required before login.")

    if auth_user.mfa_enabled:
        if not otp_code:
            raise exceptions.AuthenticationFailed("MFA verification code is required.")
        secret = decrypt_secret(auth_user.mfa_secret_encrypted)
        if not pyotp.TOTP(secret).verify(otp_code, valid_window=1):
            raise exceptions.AuthenticationFailed("Invalid MFA verification code.")

    auth_user.failed_login_attempts = 0
    auth_user.locked_until = None
    auth_user.save(update_fields=["failed_login_attempts", "locked_until", "updated_at"])

    refresh = None if browser else RefreshToken.for_user(auth_user)
    jti = secrets.token_hex(24) if browser else str(refresh["jti"])
    ip_addr = client_ip(request) if request else None
    ua = (request.META.get("HTTP_USER_AGENT") or "")[:512] if request else ""
    session = UserSession.objects.create(user=auth_user, jti=jti, ip_address=ip_addr, user_agent=ua)

    record_audit_event(
        event_type="auth.login_success",
        actor=auth_user,
        resource_type="user",
        resource_id=auth_user.id,
        request=request,
    )

    if browser:
        return {"session_id": str(session.id), "user": auth_user}
    refresh["sid"] = str(session.id)
    return {
        "access": str(refresh.access_token),
        "refresh": str(refresh),
        "user": auth_user,
    }


def logout_user(*, user: User, refresh_token: str, request: Any = None) -> None:
    try:
        token = RefreshToken(refresh_token)
        jti = str(token.get("jti", ""))
        if str(token["user_id"]) != str(user.pk):
            raise exceptions.ValidationError({"refresh": "Invalid refresh token."})
        token.blacklist()
        lookup = {"pk": token["sid"]} if token.get("sid") else {"jti": jti}
        UserSession.objects.filter(user=user, revoked_at__isnull=True, **lookup).update(revoked_at=timezone.now())
    except TokenError as exc:
        raise exceptions.ValidationError({"refresh": "Invalid or expired refresh token."}) from exc

    record_audit_event(
        event_type="auth.logout",
        actor=user,
        resource_type="user",
        resource_id=user.id,
        request=request,
    )


def request_password_reset(*, email: str, request: Any = None) -> str | None:
    user = User.objects.filter(email__iexact=email.strip().lower(), is_active=True).first()
    if not user:
        return None
    raw_token = secrets.token_urlsafe(32)
    PasswordResetToken.objects.create(
        user=user,
        token_hash=hash_token(raw_token),
        expires_at=timezone.now() + timedelta(minutes=RESET_TOKEN_MINUTES),
    )
    record_audit_event(
        event_type="auth.password_reset_requested",
        actor=user,
        resource_type="user",
        resource_id=user.id,
        request=request,
    )
    from notifications.services import dispatch_password_reset_notification

    dispatch_password_reset_notification(user=user, raw_token=raw_token)
    return raw_token


@transaction.atomic
def confirm_password_reset(*, raw_token: str, new_password: str, request: Any = None) -> None:
    token_obj = (
        PasswordResetToken.objects.select_for_update()
        .select_related("user")
        .filter(token_hash=hash_token(raw_token), used_at__isnull=True)
        .first()
    )
    if not token_obj or token_obj.expires_at < timezone.now():
        raise exceptions.ValidationError({"token": "Invalid or expired password reset token."})

    try:
        validate_password(new_password, user=token_obj.user)
    except DjangoValidationError as exc:
        raise exceptions.ValidationError({"new_password": list(exc.messages)})

    token_obj.used_at = timezone.now()
    token_obj.save(update_fields=["used_at", "updated_at"])

    user = token_obj.user
    user.set_password(new_password)
    user.failed_login_attempts = 0
    user.locked_until = None
    user.save(update_fields=["password", "failed_login_attempts", "locked_until", "updated_at"])

    revoke_all_user_tokens(user=user)
    record_audit_event(
        event_type="auth.password_reset_confirmed",
        actor=user,
        resource_type="user",
        resource_id=user.id,
        request=request,
    )


def change_password(*, user: User, current_password: str, new_password: str, request: Any = None) -> None:
    if not user.check_password(current_password):
        raise exceptions.ValidationError({"current_password": "Current password is incorrect."})
    try:
        validate_password(new_password, user=user)
    except DjangoValidationError as exc:
        raise exceptions.ValidationError({"new_password": list(exc.messages)})

    user.set_password(new_password)
    user.save(update_fields=["password", "updated_at"])
    revoke_all_user_tokens(user=user)
    record_audit_event(
        event_type="auth.password_changed",
        actor=user,
        resource_type="user",
        resource_id=user.id,
        request=request,
    )


def revoke_all_user_tokens(*, user: User) -> None:
    for outstanding in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=outstanding)
    UserSession.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=timezone.now())


def request_phone_verification(*, user: User, phone: str) -> str:
    user.phone = phone
    user.is_phone_verified = False
    user.save(update_fields=["phone", "is_phone_verified", "updated_at"])
    code = f"{secrets.randbelow(900000) + 100000}"
    PhoneVerificationCode.objects.create(
        user=user,
        code_hash=hash_token(code),
        expires_at=timezone.now() + timedelta(minutes=PHONE_CODE_MINUTES),
    )
    return code


@transaction.atomic
def confirm_phone_verification(*, user: User, code: str) -> User:
    code_obj = (
        PhoneVerificationCode.objects.select_for_update()
        .filter(user=user, code_hash=hash_token(code), used_at__isnull=True)
        .order_by("-created_at")
        .first()
    )
    if not code_obj or code_obj.expires_at < timezone.now():
        raise exceptions.ValidationError({"code": "Invalid or expired phone verification code."})
    code_obj.used_at = timezone.now()
    code_obj.save(update_fields=["used_at", "updated_at"])
    user.is_phone_verified = True
    user.save(update_fields=["is_phone_verified", "updated_at"])
    return user


def initiate_mfa_setup(*, user: User) -> dict[str, str]:
    if user.mfa_enabled:
        raise exceptions.ValidationError("Multi-factor authentication is already enabled.")
    secret = pyotp.random_base32()
    user.mfa_secret_encrypted = encrypt_secret(secret)
    user.mfa_enabled = False
    user.save(update_fields=["mfa_secret_encrypted", "mfa_enabled", "updated_at"])
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="RankPilot")
    return {"secret": secret, "provisioning_uri": uri}


def enable_mfa(*, user: User, otp_code: str, request: Any = None) -> None:
    if not user.mfa_secret_encrypted:
        raise exceptions.ValidationError("MFA setup has not been initiated.")
    secret = decrypt_secret(user.mfa_secret_encrypted)
    if not pyotp.TOTP(secret).verify(otp_code, valid_window=1):
        raise exceptions.ValidationError({"otp_code": "Invalid OTP code."})
    user.mfa_enabled = True
    user.save(update_fields=["mfa_enabled", "updated_at"])
    record_audit_event(
        event_type="auth.mfa_enabled",
        actor=user,
        resource_type="user",
        resource_id=user.id,
        request=request,
    )
