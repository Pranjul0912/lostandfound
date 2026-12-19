from django.contrib import admin
from .models import FoundReport, LostReport


@admin.register(LostReport)
class LostReportAdmin(admin.ModelAdmin):
    list_display = ("reference_code", "title", "campus", "category", "reporter", "lost_date", "status", "created_at")
    list_filter = ("status", "campus", "category", "lost_date")
    search_fields = ("reference_code", "title", "description", "building", "reporter__username")


@admin.register(FoundReport)
class FoundReportAdmin(admin.ModelAdmin):
    list_display = ("reference_code", "title", "campus", "category", "finder", "found_date", "status", "created_at")
    list_filter = ("status", "campus", "category", "found_date")
    search_fields = ("reference_code", "title", "description", "building", "finder__username")
