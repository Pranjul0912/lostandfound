from django.contrib import admin
from .models import (
    CCTVRequest,
    InvestigationUpdate,
    SecurityInvestigation,
    SecurityOffice,
    SecurityOfficerProfile,
)


@admin.register(SecurityOffice)
class SecurityOfficeAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "campus", "email", "is_active")
    list_filter = ("campus", "is_active")


@admin.register(SecurityOfficerProfile)
class SecurityOfficerProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "security_office", "badge_number", "rank", "is_active")
    list_filter = ("security_office__campus", "is_active")


@admin.register(CCTVRequest)
class CCTVRequestAdmin(admin.ModelAdmin):
    list_display = ("request_reference", "lost_report", "requester", "security_office", "status", "created_at")
    list_filter = ("status", "campus", "security_office")
    search_fields = ("request_reference", "lost_report__reference_code", "cctv_location")


@admin.register(SecurityInvestigation)
class SecurityInvestigationAdmin(admin.ModelAdmin):
    list_display = ("cctv_request", "security_office", "lead_officer", "outcome", "started_at", "completed_at")


@admin.register(InvestigationUpdate)
class InvestigationUpdateAdmin(admin.ModelAdmin):
    list_display = ("investigation", "author", "status_snapshot", "is_visible_to_user", "created_at")
