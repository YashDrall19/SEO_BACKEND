"""Root URL configuration for RankPilot."""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

from core.views import HealthCheckView

api_v1_patterns = [
    path("", include("accounts.urls")),
    path("projects/", include("projects.urls")),
    path("seo-audit/", include("seo_audit.urls")),
    path("research/", include("research.urls")),
    path("autopilot/", include("autopilot.urls")),
    path("articles/", include("articles.urls")),
    path("publishing/", include("publishing.urls")),
    path("brain/", include("brain.urls")),
    path("tracking/", include("tracking.urls")),
    path("billing/", include("billing.urls")),
    path("analytics/", include("analytics.urls")),
    path("notifications/", include("notifications.urls")),
]

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path("health/", HealthCheckView.as_view(), name="health-check"),
    path("api/v1/", include((api_v1_patterns, "v1"))),
]

if settings.APP_ENV != "production":
    urlpatterns += [
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
        path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
    ]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
