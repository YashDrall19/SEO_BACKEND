from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.http import HttpResponseRedirect
from drf_spectacular.utils import extend_schema
from rest_framework import exceptions, generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdminRole, IsVerifiedActiveUser
from articles.services import get_article_for_user
from core.security.ssrf import validate_public_url
from projects.selectors import get_active_project_for_user
from tracking.models import Backlink, GoogleConnection, RankCheck
from tracking.serializers import (
    BacklinkSerializer,
    GoogleConnectionStatusSerializer,
    GSCConnectSerializer,
    GSCReportSerializer,
    RankCheckSerializer,
)
from tracking.services import (
    complete_gsc_oauth,
    fetch_gsc_report,
    get_backlink_for_user,
    initiate_gsc_oauth,
    verify_backlink,
)


class GSCConnectView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=GSCConnectSerializer, responses={200: dict})
    def post(self, request):
        serializer = GSCConnectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = get_active_project_for_user(
            request.user, explicit_project_id=serializer.validated_data.get("project_id"), require_write=True
        )
        for_audits = serializer.validated_data["enquiry_audits"]
        if for_audits and (
            not IsAdminRole().has_permission(request, self)
            or project.owner_id != request.user.pk or not project.domain_url
        ):
            raise exceptions.PermissionDenied()
        auth_url = initiate_gsc_oauth(
            user=request.user, project=project, session=request.session, for_audits=for_audits
        )
        return Response({"authorization_url": auth_url})


class GSCCallbackView(APIView):
    permission_classes = [permissions.AllowAny]

    @extend_schema(auth=[], responses={200: GoogleConnectionStatusSerializer})
    def get(self, request):
        state = request.query_params.get("state", "")
        code = request.query_params.get("code", "")
        if not state or not code:
            return Response({"detail": "Missing state or code."}, status=status.HTTP_400_BAD_REQUEST)
        conn = complete_gsc_oauth(state=state, code=code, request=request)
        if request.headers.get("Sec-Fetch-Mode") == "navigate":
            destination = "/admin/enquiries" if conn.enquiry_audits else "/dashboard"
            response = HttpResponseRedirect(settings.APP_URL.rstrip("/") + destination)
            response["Referrer-Policy"] = "no-referrer"
            return response
        return Response(GoogleConnectionStatusSerializer(conn).data)


class GSCStatusView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: dict})
    def get(self, request):
        project = get_active_project_for_user(request.user, explicit_project_id=request.query_params.get("project_id"))
        conn = GoogleConnection.objects.filter(project=project, enquiry_audits=False).first()
        if not conn:
            return Response({"connected": False})
        return Response({
            "connected": True,
            "connected_by_me": conn.user_id == request.user.pk,
            "connection": GoogleConnectionStatusSerializer(conn).data,
        })

    @extend_schema(responses={204: None})
    def delete(self, request):
        project = get_active_project_for_user(
            request.user, explicit_project_id=request.query_params.get("project_id"), require_write=True
        )
        GoogleConnection.objects.filter(project=project).filter(Q(enquiry_audits=False) | Q(user=request.user)).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class GSCReportView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=GSCReportSerializer, responses={200: dict})
    def post(self, request):
        serializer = GSCReportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = get_active_project_for_user(
            request.user, explicit_project_id=serializer.validated_data.get("project_id")
        )
        rows = fetch_gsc_report(
            project=project,
            start_date=serializer.validated_data["start_date"],
            end_date=serializer.validated_data["end_date"],
        )
        return Response({"rows": rows})


class TrackerOverviewView(generics.ListAPIView):
    permission_classes = [IsVerifiedActiveUser]
    serializer_class = RankCheckSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return RankCheck.objects.none()
        return RankCheck.objects.filter(
            Q(project__owner=self.request.user) | Q(project__memberships__user=self.request.user)
        ).distinct()


class ArticleRankView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(responses={200: RankCheckSerializer(many=True)})
    def get(self, request, article_id):
        article = get_article_for_user(request.user, article_id)
        checks = RankCheck.objects.filter(article=article)
        return Response(RankCheckSerializer(checks, many=True).data)

    @extend_schema(request=RankCheckSerializer, responses={201: RankCheckSerializer})
    def post(self, request, article_id):
        article = get_article_for_user(request.user, article_id)
        serializer = RankCheckSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        rc = RankCheck.objects.create(
            user=request.user,
            project=article.project,
            article=article,
            keyword=serializer.validated_data.get("keyword") or article.keyword,
            position=serializer.validated_data.get("position"),
            url=serializer.validated_data.get("url", ""),
            clicks=serializer.validated_data.get("clicks", 0),
            impressions=serializer.validated_data.get("impressions", 0),
        )
        return Response(RankCheckSerializer(rc).data, status=status.HTTP_201_CREATED)


class BacklinkListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsVerifiedActiveUser]
    serializer_class = BacklinkSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Backlink.objects.none()
        return Backlink.objects.filter(
            Q(project__owner=self.request.user) | Q(project__memberships__user=self.request.user)
        ).distinct()

    def perform_create(self, serializer):
        project = get_active_project_for_user(
            self.request.user,
            explicit_project_id=self.request.data.get("project_id"),
            require_write=True,
        )
        try:
            validate_public_url(serializer.validated_data["source_url"], allow_http=True)
        except DjangoValidationError as exc:
            raise exceptions.ValidationError({"source_url": list(exc.messages)})
        serializer.save(user=self.request.user, project=project)


class BacklinkDetailView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=BacklinkSerializer, responses={200: BacklinkSerializer})
    def patch(self, request, backlink_id):
        backlink = get_backlink_for_user(request.user, backlink_id)
        serializer = BacklinkSerializer(backlink, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        if "source_url" in serializer.validated_data:
            try:
                validate_public_url(serializer.validated_data["source_url"], allow_http=True)
            except DjangoValidationError as exc:
                raise exceptions.ValidationError({"source_url": list(exc.messages)})
        serializer.save()
        return Response(serializer.data)

    @extend_schema(responses={204: None})
    def delete(self, request, backlink_id):
        backlink = get_backlink_for_user(request.user, backlink_id)
        backlink.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class BacklinkVerifyView(APIView):
    permission_classes = [IsVerifiedActiveUser]

    @extend_schema(request=None, responses={200: BacklinkSerializer})
    def post(self, request, backlink_id):
        backlink = get_backlink_for_user(request.user, backlink_id)
        updated = verify_backlink(backlink=backlink)
        return Response(BacklinkSerializer(updated).data)
