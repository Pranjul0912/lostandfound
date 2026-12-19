from django.contrib import admin
from django.shortcuts import render
from django.urls import include, path
from apps.campuses.public_views import protected_media_view


def custom_403_view(request, exception=None):
    detail = str(exception).strip() if exception else ""
    return render(request, "errors/403.html", {"error_detail": detail}, status=403)


def custom_404_view(request, exception=None):
    return render(request, "errors/404.html", status=404)


def custom_500_view(request):
    return render(request, "errors/500.html", status=500)


urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("", include("apps.campuses.public_urls", namespace="public")),
    path("accounts/", include("apps.accounts.urls", namespace="accounts")),
    path("portal/", include("apps.reports.urls", namespace="reports")),
    path("ao/", include("apps.ao_management.urls", namespace="ao_management")),
    path("security/", include("apps.security_management.urls", namespace="security_management")),
    path("claims/", include("apps.claims.urls", namespace="claims")),
    path("handovers/", include("apps.handovers.urls", namespace="handovers")),
    path("messages/", include("apps.messaging.urls", namespace="messaging")),
    path("notifications/", include("apps.notifications.urls", namespace="notifications")),
    path("admin-portal/", include("apps.audit.admin_urls", namespace="admin_portal")),
    path("protected-media/<path:file_path>", protected_media_view, name="protected_media"),
]

handler403 = custom_403_view
handler404 = custom_404_view
handler500 = custom_500_view
