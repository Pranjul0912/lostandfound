from django.contrib import admin
from .models import AuditLog, DisputeReport


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("action", "target_model", "target_id", "actor", "campus", "created_at")
    list_filter = ("action", "target_model", "campus")
    search_fields = ("summary", "target_id", "actor__username")
    readonly_fields = ("actor", "campus", "action", "target_model", "target_id", "summary", "metadata", "ip_address", "created_at")


@admin.register(DisputeReport)
class DisputeReportAdmin(admin.ModelAdmin):
    list_display = ("id", "target_type", "target_id", "reporter", "campus", "status", "created_at")
    list_filter = ("status", "target_type", "campus")
    search_fields = ("reason", "details", "reporter__username")
