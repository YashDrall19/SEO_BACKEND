from django.urls import path

from brain.views import (
    BrainAskView,
    BrainDeleteView,
    BrainEntryListView,
    BrainExportView,
    BrainNoteCreateView,
)

app_name = "brain"

urlpatterns = [
    path("", BrainEntryListView.as_view(), name="brain-list"),
    path("notes/", BrainNoteCreateView.as_view(), name="brain-note-create"),
    path("ask/", BrainAskView.as_view(), name="brain-ask"),
    path("export/", BrainExportView.as_view(), name="brain-export"),
    path("<uuid:entry_id>/", BrainDeleteView.as_view(), name="brain-delete"),
]
