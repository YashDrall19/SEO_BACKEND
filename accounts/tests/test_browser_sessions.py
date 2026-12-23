import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import User, UserSession
from notifications.serializers import NotificationSerializer
from notifications.services import dispatch_password_reset_notification
from notifications.tasks import send_notification_email_task

pytestmark = pytest.mark.django_db
BROWSER = "/api/v1/auth/browser/"
COUNT = "/api/v1/analytics/admin/enquiries/count/"
ME = "/api/v1/users/me/"
PASSWORD = "Test-Only-Passphrase-97!"


def sign_in(client, user):
    data = {"email": user.email, "password": PASSWORD}
    bootstrap = client.get(BROWSER)
    assert bootstrap.data["user"] is None
    assert "no-store" in bootstrap["Cache-Control"]
    assert client.post(BROWSER, data, format="json").status_code == 403
    response = client.post(
        BROWSER, data, format="json", HTTP_X_CSRFTOKEN=bootstrap.data["csrfToken"]
    )
    assert response.status_code == 200
    assert set(response.data) == {"user", "csrfToken"}
    return response.data["csrfToken"]


def test_admin_reload_and_sign_out(settings):
    user = User.objects.create_superuser(email="browser@example.com", password=PASSWORD)
    client = APIClient(enforce_csrf_checks=True, REMOTE_ADDR="192.0.2.11")
    token = sign_in(client, user)
    cookie = client.cookies[settings.SESSION_COOKIE_NAME]
    assert cookie["httponly"] and client.cookies[settings.CSRF_COOKIE_NAME]["httponly"]
    assert client.get(BROWSER).data["user"]["email"] == user.email
    assert client.get(COUNT).data == {"count": 0}
    assert client.delete(BROWSER).status_code == 403
    assert client.delete(BROWSER, HTTP_X_CSRFTOKEN=token).status_code == 204
    client.cookies[settings.SESSION_COOKIE_NAME] = cookie.value
    assert client.get(ME).status_code == 401
    assert UserSession.objects.get(user=user).revoked_at


def test_non_admin_and_remote_revocation(user_factory):
    user = user_factory(password=PASSWORD)
    client = APIClient(enforce_csrf_checks=True, REMOTE_ADDR="192.0.2.12")
    sign_in(client, user)
    assert client.get(ME).status_code == 200
    assert client.get(COUNT).status_code == 403
    UserSession.objects.filter(user=user).update(revoked_at=timezone.now())
    assert client.get(ME).status_code == 401


def test_api_sessions_respect_revocation(api_client, user_factory):
    user = user_factory(password=PASSWORD)
    data = {"email": user.email, "password": PASSWORD}
    api_client.defaults["REMOTE_ADDR"] = "192.0.2.13"
    tokens = api_client.post("/api/v1/auth/login/", data, format="json").data
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + tokens["access"])
    assert api_client.get(ME).status_code == 200
    UserSession.objects.filter(user=user).update(revoked_at=timezone.now())
    assert api_client.get(ME).status_code == 401
    api_client.credentials()
    assert (
        api_client.post(
            "/api/v1/auth/token/refresh/", {"refresh": tokens["refresh"]}
        ).status_code
        == 401
    )
    api_client.credentials(
        HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(user).access_token}"
    )
    assert api_client.get(ME).status_code == 401


def test_reset_link_protected_and_sent_only_to_account(user_factory):
    user = user_factory()
    token = "private-reset-link"
    notice = dispatch_password_reset_notification(user=user, raw_token=token)
    assert token not in notice.body
    assert token not in str(NotificationSerializer(notice).data)
    send_notification_email_task.run(str(notice.id), "other@example.com")
    assert mail.outbox[-1].to == [user.email]
    assert token in mail.outbox[-1].body
    notice.refresh_from_db()
    assert notice.body == "Account notification delivered"


def test_admin_cannot_change_other_admin_access(auth_client):
    from accounts.models import UserRole

    admin = User.objects.create_superuser(
        email="staff@example.com",
        password=PASSWORD,
        role=UserRole.ADMIN,
        mfa_enabled=True,
    )
    target = User.objects.create_superuser(email="super@example.com", password=PASSWORD)
    client = auth_client(admin)
    for account in (target, admin):
        result = client.post(f"/api/v1/admin/users/{account.pk}/deactivate/")
        assert result.status_code == 403
        account.refresh_from_db()
        assert account.is_active


def test_browser_login_requires_mfa_and_trusted_origin():
    import pyotp

    from core.security.encryption import encrypt_secret

    secret = pyotp.random_base32()
    user = User.objects.create_superuser(
        email="mfa@example.com",
        password=PASSWORD,
        mfa_enabled=True,
        mfa_secret_encrypted=encrypt_secret(secret),
    )
    client = APIClient(enforce_csrf_checks=True, REMOTE_ADDR="192.0.2.14")
    token = client.get(BROWSER).data["csrfToken"]
    data = {"email": user.email, "password": PASSWORD}
    assert client.post(BROWSER, data, HTTP_X_CSRFTOKEN=token).status_code == 403
    assert not UserSession.objects.filter(user=user).exists()
    data["otp_code"] = pyotp.TOTP(secret).now()
    assert (
        client.post(
            BROWSER,
            data,
            HTTP_X_CSRFTOKEN=token,
            HTTP_ORIGIN="https://untrusted.example",
        ).status_code
        == 403
    )
    assert client.post(BROWSER, data, HTTP_X_CSRFTOKEN=token).status_code == 200
    assert client.get(COUNT).status_code == 200
