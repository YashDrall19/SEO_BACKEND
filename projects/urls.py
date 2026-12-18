from django.urls import path

from projects.views import (
    ProjectDetailView,
    ProjectListCreateView,
    ProjectMemberDeleteView,
    ProjectMemberListCreateView,
    ProjectSwitchView,
)

app_name = "projects"

urlpatterns = [
    path("", ProjectListCreateView.as_view(), name="project-list-create"),
    path("<uuid:project_id>/", ProjectDetailView.as_view(), name="project-detail"),
    path("<uuid:project_id>/switch/", ProjectSwitchView.as_view(), name="project-switch"),
    path("<uuid:project_id>/members/", ProjectMemberListCreateView.as_view(), name="project-members"),
    path("<uuid:project_id>/members/<uuid:member_id>/", ProjectMemberDeleteView.as_view(), name="project-member-delete"),
]
