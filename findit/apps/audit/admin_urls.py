from django.urls import path
from . import admin_views

app_name = "admin_portal"

urlpatterns = [
    path("dashboard/", admin_views.admin_dashboard, name="dashboard"),
    path("users/", admin_views.admin_users, name="users"),
    path("campuses/", admin_views.admin_campuses, name="campuses"),
    path("ao-offices/", admin_views.admin_ao_offices, name="ao_offices"),
    path("security-offices/", admin_views.admin_security_offices, name="security_offices"),
    path("taxonomy/", admin_views.admin_taxonomy, name="taxonomy"),
    path("operations/", admin_views.admin_operations, name="operations"),
    path("audit-logs/", admin_views.admin_audit_logs, name="audit_logs"),
    path("export/reports.csv", admin_views.export_reports_csv, name="export_csv"),
]
