from django.contrib import admin
from .models import AOAssignment, AOOffice, AOOfficerProfile, AOResponse


@admin.register(AOOffice)
class AOOfficeAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "campus", "building", "email", "is_active")
    list_filter = ("campus", "is_active")
    search_fields = ("name", "code", "building", "email")


@admin.register(AOOfficerProfile)
class AOOfficerProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "ao_office", "employee_id", "designation", "is_active")
    list_filter = ("ao_office__campus", "ao_office", "is_active")
    search_fields = ("user__username", "user__email", "employee_id")


@admin.register(AOAssignment)
class AOAssignmentAdmin(admin.ModelAdmin):
    list_display = ("lost_report", "ao_office", "status", "assigned_at", "deadline_at", "responding_officer")
    list_filter = ("status", "ao_office__campus", "ao_office")
    search_fields = ("lost_report__reference_code", "ao_office__name")


@admin.register(AOResponse)
class AOResponseAdmin(admin.ModelAdmin):
    list_display = ("assignment", "officer", "status", "created_at")
    list_filter = ("status",)
