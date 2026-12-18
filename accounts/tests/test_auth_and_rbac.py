from datetime import timedelta
import pyotp
import pytest
from django.utils import timezone
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import EmailVerificationToken, PasswordResetToken, User, UserRole
from accounts.services.auth_service import hash_token


@pytest.mark.django_db
def test_registration_requires_email_verification_and_blocks_admin_signup(api_client):
    resp = api_client.post(
        "/api/v1/auth/register/",
        {
            "email": "newuser@example.com",
            "password": "Str0ng!Password2026",
            "full_name": "Alice",
            "phone": "+14155552671",
            "mode": "brand",
            "role": "super_admin",  # Attempted privilege escalation must be ignored
        },
        format="json",
    )
    assert resp.status_code == 201
    user = User.objects.get(email="newuser@example.com")
    assert user.role == UserRole.BRAND_OWNER
    assert user.is_active is False
    assert user.is_email_verified is False

    # Login blocked before verification
    login_resp = api_client.post(
        "/api/v1/auth/login/",
        {"email": "newuser@example.com", "password": "Str0ng!Password2026"},
        format="json",
    )
    assert login_resp.status_code == 401

    # Verify email using issued token
    EmailVerificationToken.objects.filter(user=user).delete()
    raw_token = "verified-token-12345"
    EmailVerificationToken.objects.create(
        user=user,
        token_hash=hash_token(raw_token),
        expires_at=timezone.now() + timedelta(hours=1),
    )
    verify_resp = api_client.post("/api/v1/auth/email/verify/", {"token": raw_token}, format="json")
    assert verify_resp.status_code == 200
    user.refresh_from_db()
    assert user.is_active is True
    assert user.is_email_verified is True
    assert user.credits == 5


@pytest.mark.django_db
def test_login_lockout_and_refresh_rotation_and_logout(api_client, user_factory):
    user = user_factory(email="lockout@example.com", password="Str0ng!Password2026")

    for _ in range(5):
        r = api_client.post(
            "/api/v1/auth/login/",
            {"email": "lockout@example.com", "password": "WrongPassword123!"},
            format="json",
        )
        assert r.status_code == 401

    # Even with right password, account is locked
    locked_resp = api_client.post(
        "/api/v1/auth/login/",
        {"email": "lockout@example.com", "password": "Str0ng!Password2026"},
        format="json",
    )
    assert locked_resp.status_code == 401

    # Reset lockout and verify refresh rotation + logout blacklist
    user.locked_until = None
    user.failed_login_attempts = 0
    user.save()

    ok_resp = api_client.post(
        "/api/v1/auth/login/",
        {"email": "lockout@example.com", "password": "Str0ng!Password2026"},
        format="json",
    )
    assert ok_resp.status_code == 200
    access = ok_resp.data["access"]
    refresh = ok_resp.data["refresh"]

    rot_resp = api_client.post("/api/v1/auth/token/refresh/", {"refresh": refresh}, format="json")
    assert rot_resp.status_code == 200
    new_refresh = rot_resp.data["refresh"]
    assert new_refresh != refresh

    # Old refresh is blacklisted
    reuse_old = api_client.post("/api/v1/auth/token/refresh/", {"refresh": refresh}, format="json")
    assert reuse_old.status_code == 401

    # Logout blacklists current refresh
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    logout_resp = api_client.post("/api/v1/auth/logout/", {"refresh": new_refresh}, format="json")
    assert logout_resp.status_code == 200
    reuse_after_logout = api_client.post("/api/v1/auth/token/refresh/", {"refresh": new_refresh}, format="json")
    assert reuse_after_logout.status_code == 401


@pytest.mark.django_db
def test_password_reset_single_use_and_mfa_admin_gate(api_client, auth_client, user_factory):
    user = user_factory(email="reset@example.com", password="Str0ng!Password2026")
    raw_reset = "reset-token-abc"
    PasswordResetToken.objects.create(
        user=user,
        token_hash=hash_token(raw_reset),
        expires_at=timezone.now() + timedelta(minutes=15),
    )

    resp = api_client.post(
        "/api/v1/auth/password-reset/confirm/",
        {"token": raw_reset, "new_password": "N3wStr0ng!Password2026"},
        format="json",
    )
    assert resp.status_code == 200

    # Reuse must fail
    reuse = api_client.post(
        "/api/v1/auth/password-reset/confirm/",
        {"token": raw_reset, "new_password": "An0ther!Password2026"},
        format="json",
    )
    assert reuse.status_code == 400

    # Admin without MFA cannot call MFA-gated admin operations
    admin_user = User.objects.create_superuser(email="admin@example.com", password="Str0ng!AdminPass2026")
    admin_client = auth_client(admin_user)
    denied = admin_client.post(f"/api/v1/admin/users/{user.id}/deactivate/")
    assert denied.status_code == 403

    # Enable MFA for admin
    setup = admin_client.post("/api/v1/auth/mfa/setup/").data
    code = pyotp.TOTP(setup["secret"]).now()
    assert admin_client.post("/api/v1/auth/mfa/enable/", {"otp_code": code}, format="json").status_code == 200

    allowed = admin_client.post(f"/api/v1/admin/users/{user.id}/deactivate/")
    assert allowed.status_code == 200
    user.refresh_from_db()
    assert user.is_active is False


@pytest.mark.django_db
def test_expired_jwt_is_rejected(api_client, user_factory):
    user = user_factory(email="exp@example.com")
    refresh = RefreshToken.for_user(user)
    access = refresh.access_token
    access.set_exp(lifetime=timedelta(seconds=-10))
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {str(access)}")
    resp = api_client.get("/api/v1/users/me/")
    assert resp.status_code == 401
