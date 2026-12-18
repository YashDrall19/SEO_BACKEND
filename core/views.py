"""Core health check view."""

from django.core.cache import cache
from django.db import connection
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView


class HealthCheckView(APIView):
    """Reports database and cache readiness without exposing sensitive details."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = []

    @extend_schema(auth=[], responses={200: dict, 503: dict})
    def get(self, request):
        checks = {"database": "ok", "cache": "ok"}
        healthy = True

        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception:
            checks["database"] = "unavailable"
            healthy = False

        try:
            cache.set("rankpilot:health", "1", timeout=5)
            if cache.get("rankpilot:health") != "1":
                checks["cache"] = "unavailable"
                healthy = False
        except Exception:
            checks["cache"] = "unavailable"
            healthy = False

        return Response(
            {"status": "healthy" if healthy else "degraded", "checks": checks},
            status=status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE,
        )
