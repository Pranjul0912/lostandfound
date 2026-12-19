from django.urls import path
from . import views

app_name = "reports"

urlpatterns = [
    path("dashboard/", views.user_dashboard, name="user_dashboard"),
    path("lost/", views.lost_report_list, name="lost_list"),
    path("lost/new/", views.lost_report_create, name="lost_create"),
    path("lost/<int:pk>/", views.lost_report_detail, name="lost_detail"),
    path("lost/<int:pk>/status/", views.lost_report_status_json, name="lost_status_json"),
    path("found/", views.found_report_list, name="found_list"),
    path("found/new/", views.found_report_create, name="found_create"),
    path("found/<int:pk>/", views.found_report_detail, name="found_detail"),
    path("matches/", views.suggested_matches_view, name="matches"),
    path("recovery-history/", views.recovery_history_view, name="recovery_history"),
    path("disputes/new/", views.submit_dispute_view, name="dispute_create"),
]
