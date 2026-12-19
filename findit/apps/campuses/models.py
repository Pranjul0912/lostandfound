from django.db import models


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Campus(TimeStampedModel):
    name = models.CharField(max_length=150, unique=True)
    code = models.CharField(max_length=24, unique=True, db_index=True)
    institution_label = models.CharField(
        max_length=150,
        blank=True,
        default="Lovely Professional University (LPU)",
        help_text="Institutional name displayed across campus portals.",
    )
    departments_summary = models.CharField(
        max_length=255,
        blank=True,
        help_text="Configured campus academic areas or schools (entered by Admin).",
    )
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100, blank=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=32, blank=True)
    service_hours = models.CharField(
        max_length=160,
        blank=True,
        help_text="Configured by campus administrators (leave blank until confirmed).",
    )
    support_notice = models.TextField(
        blank=True,
        help_text="Optional campus guidance or operating instructions configured by Admin.",
    )
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "Campuses"
        indexes = [
            models.Index(fields=["is_active", "name"]),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"
