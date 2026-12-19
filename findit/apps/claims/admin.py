from django.contrib import admin
from .models import ClaimHistory, OwnershipClaim


@admin.register(OwnershipClaim)
class OwnershipClaimAdmin(admin.ModelAdmin):
    list_display = ("claim_reference", "found_report", "claimant", "campus", "status", "created_at")
    list_filter = ("status", "campus")
    search_fields = ("claim_reference", "found_report__reference_code", "claimant__username")


@admin.register(ClaimHistory)
class ClaimHistoryAdmin(admin.ModelAdmin):
    list_display = ("claim", "actor", "from_status", "to_status", "created_at")
    list_filter = ("to_status",)
