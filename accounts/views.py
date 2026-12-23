from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenRefreshView

from accounts.authentication import SessionRefreshSerializer
from accounts.models import ADMIN_ROLES, User, UserRole, UserSession
from accounts.permissions import IsAdminRole, IsMFAAdmin, IsVerifiedActiveUser
from accounts.serializers import (
    AdminUserSerializer,
    EmailResendSerializer,
    EmailVerifySerializer,
    LoginSerializer,
    LogoutSerializer,
    MFAEnableSerializer,
    PasswordChangeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    PhoneRequestSerializer,
    PhoneVerifySerializer,
    RegisterSerializer,
    UserMeSerializer,
    UserProfileSerializer,
    UserSessionSerializer,
    UserSettingsSerializer,
)
from accounts.services import (
    authenticate_user,
    change_password,
    confirm_password_reset,
    confirm_phone_verification,
    enable_mfa,
    initiate_mfa_setup,
    issue_email_verification,
    logout_user,
    register_user,
    request_password_reset,
    request_phone_verification,
    revoke_all_user_tokens,
    verify_email_token,
)
from core.security.audit import record_audit_event


class RegisterView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = "auth_register"

    @extend_schema(request=RegisterSerializer, responses={201: UserMeSerializer})
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user, _ = register_user(**serializer.validated_data, request=request)
        return Response(
            {
                "message": "Registration successful. Please verify your email before logging in.",
                "user": UserMeSerializer(user).data,
            },
            status=status.HTTP_201_CREATED,
        )


class VerifyEmailView(APIView):
    permission_classes = [permissions.AllowAny]

    @extend_schema(request=EmailVerifySerializer, responses={200: UserMeSerializer})
    def post(self, request):
        serializer = EmailVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = verify_email_token(raw_token=serializer.validated_data["token"], request=request)
        return Response({"message": "Email verified successfully.", "user": UserMeSerializer(user).data})


class ResendEmailVerificationView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = "auth_register"

    @extend_schema(request=EmailResendSerializer, responses={200: dict})
    def post(self, request):
        serializer = EmailResendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        issue_email_verification(email=serializer.validated_data["email"])
        return Response({"message": "If the account exists and is unverified, a verification email was sent."})


class LoginView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = "auth_login"

    @extend_schema(request=LoginSerializer, responses={200: dict})
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = authenticate_user(**serializer.validated_data, request=request)
        return Response(
            {
                "access": result["access"],
                "refresh": result["refresh"],
                "user": UserMeSerializer(result["user"]).data,
            }
        )


class LogoutView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=LogoutSerializer, responses={200: dict})
    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        logout_user(
            user=request.user,
            refresh_token=serializer.validated_data["refresh"],
            request=request,
        )
        return Response({"message": "Logged out successfully."})


class SafeTokenRefreshView(TokenRefreshView):
    serializer_class = SessionRefreshSerializer
    permission_classes = [permissions.AllowAny]


class PasswordResetRequestView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = "password_reset"

    @extend_schema(request=PasswordResetRequestSerializer, responses={200: dict})
    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        request_password_reset(email=serializer.validated_data["email"], request=request)
        return Response({"message": "If an active account matches that email, reset instructions were sent."})


class PasswordResetConfirmView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = "password_reset"

    @extend_schema(request=PasswordResetConfirmSerializer, responses={200: dict})
    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        confirm_password_reset(
            raw_token=serializer.validated_data["token"],
            new_password=serializer.validated_data["new_password"],
            request=request,
        )
        return Response({"message": "Password reset successful. Please sign in again."})


class PasswordChangeView(APIView):
    throttle_scope = "account_security"
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=PasswordChangeSerializer, responses={200: dict})
    def post(self, request):
        serializer = PasswordChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        change_password(
            user=request.user,
            current_password=serializer.validated_data["current_password"],
            new_password=serializer.validated_data["new_password"],
            request=request,
        )
        return Response({"message": "Password changed successfully. All active sessions revoked."})


class PhoneVerificationRequestView(APIView):
    throttle_scope = "account_security"
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=PhoneRequestSerializer, responses={200: dict})
    def post(self, request):
        serializer = PhoneRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        request_phone_verification(user=request.user, phone=serializer.validated_data["phone"])
        return Response({"message": "Phone verification code dispatched."})


class PhoneVerificationConfirmView(APIView):
    throttle_scope = "account_security"
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=PhoneVerifySerializer, responses={200: UserMeSerializer})
    def post(self, request):
        serializer = PhoneVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = confirm_phone_verification(user=request.user, code=serializer.validated_data["code"])
        return Response({"message": "Phone verified.", "user": UserMeSerializer(user).data})


class MFASetupView(APIView):
    throttle_scope = "account_security"
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=None, responses={200: dict})
    def post(self, request):
        data = initiate_mfa_setup(user=request.user)
        return Response(data)


class MFAEnableView(APIView):
    throttle_scope = "account_security"
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=MFAEnableSerializer, responses={200: dict})
    def post(self, request):
        serializer = MFAEnableSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        enable_mfa(user=request.user, otp_code=serializer.validated_data["otp_code"], request=request)
        return Response({"message": "MFA enabled successfully."})


class UserMeView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: UserMeSerializer})
    def get(self, request):
        return Response(UserMeSerializer(request.user).data)


class UserProfileUpdateView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=UserProfileSerializer, responses={200: UserProfileSerializer})
    def put(self, request):
        profile = request.user.profile
        serializer = UserProfileSerializer(profile, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class UserSettingsUpdateView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=UserSettingsSerializer, responses={200: UserSettingsSerializer})
    def put(self, request):
        serializer = UserSettingsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = request.user.profile
        profile.settings = {**profile.settings, **serializer.validated_data["settings"]}
        profile.save(update_fields=["settings", "updated_at"])
        return Response({"settings": profile.settings})


class UserSessionListView(generics.ListAPIView):
    permission_classes = [IsVerifiedActiveUser]
    serializer_class = UserSessionSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return UserSession.objects.none()
        return UserSession.objects.filter(user=self.request.user).order_by("-created_at")


class UserSessionRevokeView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=None, responses={200: dict})
    def post(self, request, session_id):
        session = get_object_or_404(UserSession, id=session_id, user=request.user)
        session.revoked_at = timezone.now()
        session.save(update_fields=["revoked_at", "updated_at"])
        return Response({"message": "Session revoked."})


class UserDataExportView(APIView):
    """DPDP/GDPR compliant self-service export excluding secrets and password hashes."""

    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: dict})
    def get(self, request):
        user = request.user
        from projects.models import Project
        from articles.models import Article
        from brain.models import BrainEntry

        projects = list(
            Project.objects.filter(owner=user).values("id", "name", "domain_url", "niche", "created_at")
        )
        articles = list(
            Article.objects.filter(user=user).values(
                "id", "project_id", "keyword", "title", "status", "created_at"
            )
        )
        brain_entries = list(
            BrainEntry.objects.filter(user=user).values("id", "project_id", "kind", "title", "content", "created_at")
        )
        record_audit_event(
            event_type="user.data_export",
            actor=user,
            resource_type="user",
            resource_id=user.id,
            request=request,
        )
        return Response(
            {
                "user": UserMeSerializer(user).data,
                "projects": projects,
                "articles": articles,
                "brain_entries": brain_entries,
            }
        )


class AccountDeactivateView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=None, responses={200: dict})
    def post(self, request):
        user = request.user
        user.is_active = False
        user.deleted_at = timezone.now()
        user.save(update_fields=["is_active", "deleted_at", "updated_at"])
        revoke_all_user_tokens(user=user)
        record_audit_event(
            event_type="user.account_deactivated",
            actor=user,
            resource_type="user",
            resource_id=user.id,
            request=request,
        )
        return Response({"message": "Account deactivated and active tokens revoked."})


class AdminUserListView(generics.ListAPIView):
    permission_classes = [IsAdminRole]
    serializer_class = AdminUserSerializer
    queryset = User.objects.select_related("profile").order_by("-created_at")


class AdminUserActivationView(APIView):
    permission_classes = [IsMFAAdmin]

    @extend_schema(request=None, responses={200: AdminUserSerializer})
    def post(self, request, user_id, action):
        target = get_object_or_404(User, id=user_id)
        privileged = target.is_superuser or target.is_staff or target.role in ADMIN_ROLES
        if target.pk == request.user.pk or (privileged and request.user.role != UserRole.SUPER_ADMIN):
            return Response({"detail": "Account change not permitted."}, status=status.HTTP_403_FORBIDDEN)
        if action == "activate":
            target.is_active = True
            target.deleted_at = None
        elif action == "deactivate":
            target.is_active = False
            revoke_all_user_tokens(user=target)
        else:
            return Response({"detail": "Invalid action."}, status=status.HTTP_400_BAD_REQUEST)
        target.save(update_fields=["is_active", "deleted_at", "updated_at"])
        record_audit_event(
            event_type=f"admin.user_{action}",
            actor=request.user,
            resource_type="user",
            resource_id=target.id,
            request=request,
        )
        return Response(AdminUserSerializer(target).data)
