"""Same-origin web login. Only the opaque Django session cookie goes to the browser."""

from django.middleware.csrf import get_token, rotate_token
from drf_spectacular.utils import extend_schema
from rest_framework import permissions
from rest_framework.authentication import SessionAuthentication
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.authentication import (
    SESSION_KEY,
    BrowserAuthentication,
    clear_browser_session,
)
from accounts.serializers import LoginSerializer, UserMeSerializer
from accounts.services import authenticate_user
from core.security.audit import record_audit_event


class BrowserSessionView(APIView):
    permission_classes = (permissions.AllowAny,)
    authentication_classes = (BrowserAuthentication,)

    def get_throttles(self):
        if self.request.method == "POST":
            self.throttle_scope = "auth_login"
        return super().get_throttles()

    @extend_schema(responses={200: dict})
    def get(self, request):
        return Response(
            {
                "csrfToken": get_token(request),
                "user": UserMeSerializer(request.user).data
                if request.user.is_authenticated
                else None,
            }
        )

    @extend_schema(request=LoginSerializer, responses={200: dict})
    def post(self, request):
        # Enforce CSRF even before authentication, including the initial sign-in.
        SessionAuthentication().enforce_csrf(request)
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = authenticate_user(
            **serializer.validated_data, request=request, browser=True
        )
        clear_browser_session(request)
        request.session[SESSION_KEY] = result["session_id"]
        rotate_token(request)
        return Response(
            {
                "user": UserMeSerializer(result["user"]).data,
                "csrfToken": get_token(request),
            }
        )

    @extend_schema(responses={204: None})
    def delete(self, request):
        SessionAuthentication().enforce_csrf(request)
        if request.user.is_authenticated:
            record_audit_event(
                event_type="auth.logout", actor=request.user, request=request
            )
        clear_browser_session(request)
        rotate_token(request)
        return Response(status=204)
