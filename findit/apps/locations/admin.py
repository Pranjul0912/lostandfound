from django.contrib import admin
from .models import CampusLocation


@admin.register(CampusLocation)
class CampusLocationAdmin(admin.ModelAdmin):
    list_display = ("building_name", "floor_label", "room_or_area", "campus", "location_type", "is_active")
    list_filter = ("campus", "location_type", "is_active")
    search_fields = ("building_name", "room_or_area", "campus__name")
