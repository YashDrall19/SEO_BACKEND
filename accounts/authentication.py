"""Server-side web sessions and revocable access for API clients."""

from django.utils import timezone
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import UserSession
from core.middleware import set_mariadb_tenant_context

SESSION_KEY = "rankpilot_login"


def active_sessions():
    return UserSession.objects.filter(
        revoked_at__isnull=True,
        user__is_active=True,
        user__deleted_at__isnull=True,
        user__is_email_verified=True,
    )


class BrowserAuthentication(SessionAuthentication):
    def authenticate(self, request):
        session_id = request.session.get(SESSION_KEY)
        if not session_id:
            return None
        session = active_sessions().select_related("user").filter(pk=session_id).first()
        if not session:
            request.session.flush()
            return None
        self.enforce_csrf(request)
        set_mariadb_tenant_context(str(session.user_id))
        return session.user, None


def clear_browser_session(request):
    session_id = request.session.get(SESSION_KEY)
    if session_id:
        UserSession.objects.filter(pk=session_id, revoked_at__isnull=True).update(
            revoked_at=timezone.now()
        )
    request.session.flush()


def check_api_session(token):
    sid = token.get("sid")
    if (
        not sid
        or not active_sessions().filter(pk=sid, user_id=token["user_id"]).exists()
    ):
        raise AuthenticationFailed("Session has ended.")


class APIAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if user.deleted_at or not user.is_email_verified:
            raise AuthenticationFailed("Account unavailable.")
        check_api_session(validated_token)
        set_mariadb_tenant_context(str(user.pk))
        return user


class SessionRefreshSerializer(TokenRefreshSerializer):
    def validate(self, attrs):
        check_api_session(RefreshToken(attrs["refresh"]))
        return super().validate(attrs)
