from django.urls import path

from analytics.views import (
    AdminAnalyticsView,
    AdminDashboardInsightsView,
    AdminEnquiryCountView,
    AdminEnquiryDetailView,
    AdminEnquiryListView,
    AdminTestimonialDetailView,
    AdminTestimonialListCreateView,
    ProjectAnalyticsView,
    PublicEnquiryCreateView,
    PublicTelemetryHeartbeatView,
    PublicTelemetryVisitView,
    PublicTestimonialListView,
    UserAnalyticsView,
)

app_name = "analytics"

urlpatterns = [
    path("projects/<uuid:project_id>/summary/", ProjectAnalyticsView.as_view(), name="project-analytics"),
    path("users/summary/", UserAnalyticsView.as_view(), name="user-analytics"),
    path("admin/stats/", AdminAnalyticsView.as_view(), name="admin-analytics"),
    path("admin/dashboard/", AdminDashboardInsightsView.as_view(), name="admin-dashboard"),
    path("public/testimonials/", PublicTestimonialListView.as_view(), name="public-testimonials"),
    path("admin/testimonials/", AdminTestimonialListCreateView.as_view(), name="admin-testimonials"),
    path("admin/testimonials/<uuid:testimonial_id>/", AdminTestimonialDetailView.as_view(), name="admin-testimonial-detail"),
    path("public/enquiries/", PublicEnquiryCreateView.as_view(), name="public-enquiries"),
    path("admin/enquiries/", AdminEnquiryListView.as_view(), name="admin-enquiries"),
    path("admin/enquiries/count/", AdminEnquiryCountView.as_view(), name="admin-enquiry-count"),
    path("admin/enquiries/<uuid:enquiry_id>/", AdminEnquiryDetailView.as_view(), name="admin-enquiry-detail"),
    path("public/telemetry/visit/", PublicTelemetryVisitView.as_view(), name="public-telemetry-visit"),
    path("public/telemetry/heartbeat/", PublicTelemetryHeartbeatView.as_view(), name="public-telemetry-heartbeat"),
]
