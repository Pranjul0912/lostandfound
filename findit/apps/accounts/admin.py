from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import CampusMembership, CustomUser


@admin.register(CustomUser)
class CustomUserAdmin(UserAdmin):
    list_display = (
        "username",
        "email",
        "first_name",
        "last_name",
        "role",
        "member_type",
        "campus",
        "is_campus_verified",
        "is_active",
    )
    list_filter = ("role", "member_type", "campus", "is_campus_verified", "is_active")
    search_fields = ("username", "email", "first_name", "last_name", "university_id")
    fieldsets = UserAdmin.fieldsets + (
        (
            "Campus & Portal Role",
            {
                "fields": (
                    "role",
                    "member_type",
                    "campus",
                    "university_id",
                    "phone_number",
                    "department",
                    "profile_photo",
                    "is_campus_verified",
                )
            },
        ),
    )


@admin.register(CampusMembership)
class CampusMembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "campus", "member_type", "verification_status", "verified_by", "verified_at")
    list_filter = ("verification_status", "campus", "member_type")
    search_fields = ("user__username", "user__email", "identification_number")
