from django.db import models
from apps.campuses.models import Campus, TimeStampedModel


class CampusLocation(TimeStampedModel):
    class LocationType(models.TextChoices):
        ACADEMIC = "ACADEMIC", "Academic Building"
        LIBRARY = "LIBRARY", "Library"
        HOSTEL = "HOSTEL", "Hostel / Residence"
        CAFETERIA = "CAFETERIA", "Cafeteria / Dining"
        SPORTS = "SPORTS", "Sports Facility"
        PARKING = "PARKING", "Parking Area / Gate"
        ADMINISTRATIVE = "ADMINISTRATIVE", "Administrative Area"
        COMMON = "COMMON", "Common Area"
        AUDITORIUM = "AUDITORIUM", "Auditorium / Hall"
        OTHER = "OTHER", "Other Identifiable Location"

    campus = models.ForeignKey(
        Campus,
        on_delete=models.PROTECT,
        related_name="locations",
    )
    zone_name = models.CharField(
        max_length=120,
        blank=True,
        help_text="Campus area or zone configured by administrators.",
    )
    building_name = models.CharField(max_length=120)
    floor_label = models.CharField(max_length=60, blank=True)
    room_or_area = models.CharField(max_length=120)
    location_type = models.CharField(
        max_length=20,
        choices=LocationType.choices,
        default=LocationType.ACADEMIC,
    )
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["campus__name", "location_type", "building_name", "floor_label", "room_or_area"]
        constraints = [
            models.UniqueConstraint(
                fields=["campus", "building_name", "floor_label", "room_or_area"],
                name="uniq_campus_building_floor_room",
            )
        ]
        indexes = [
            models.Index(fields=["campus", "is_active", "building_name"]),
        ]

    def __str__(self) -> str:
        parts = []
        if self.zone_name:
            parts.append(self.zone_name)
        parts.append(self.building_name)
        if self.floor_label:
            parts.append(self.floor_label)
        parts.append(self.room_or_area)
        return " · ".join(parts)
