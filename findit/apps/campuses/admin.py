from django.contrib import admin
from .models import Campus


@admin.register(Campus)
class CampusAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "city", "contact_email", "is_active", "created_at")
    list_filter = ("is_active", "city")
    search_fields = ("name", "code", "city", "contact_email")
