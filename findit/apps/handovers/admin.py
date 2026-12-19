from django.contrib import admin
from .models import Handover


@admin.register(Handover)
class HandoverAdmin(admin.ModelAdmin):
    list_display = (
        "handover_reference",
        "found_report",
        "finder",
        "claimant",
        "finder_confirmed",
        "claimant_confirmed",
        "status",
        "code_expires_at",
    )
    list_filter = ("status", "campus", "finder_confirmed", "claimant_confirmed")
    search_fields = ("handover_reference", "found_report__reference_code")
