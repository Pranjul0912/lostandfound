import secrets
from django.conf import settings
from django.db import models
from django.utils import timezone
from apps.accounts.validators import validate_not_future_date, validate_uploaded_image
from apps.campuses.models import Campus, TimeStampedModel
from apps.categories.models import Category
from apps.locations.models import CampusLocation


def generate_reference_code(prefix: str) -> str:
    year = timezone.now().year
    token = secrets.token_hex(3).upper()
    return f"{prefix}-{year}-{token}"


class LostReport(TimeStampedModel):
    class ContactPreference(models.TextChoices):
        IN_APP = "IN_APP", "In-App Notifications & Portal"
        EMAIL_PLATFORM = "EMAIL_PLATFORM", "Platform Email Updates"
        AO_PICKUP = "AO_PICKUP", "Direct Administrative Office Contact"

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        AO_INVESTIGATING = "AO_INVESTIGATING", "AO Offices Investigating"
        AO_EXPIRED = "AO_EXPIRED", "AO Deadline Expired"
        CCTV_REQUESTED = "CCTV_REQUESTED", "CCTV Investigation Requested"
        FOUND_BY_AO = "FOUND_BY_AO", "Located by AO Office"
        FOUND_BY_CCTV = "FOUND_BY_CCTV", "Located via CCTV"
        RECOVERED = "RECOVERED", "Recovered"
        CLOSED = "CLOSED", "Closed"

    reference_code = models.CharField(max_length=32, unique=True, db_index=True, blank=True)
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="lost_reports",
    )
    campus = models.ForeignKey(
        Campus,
        on_delete=models.PROTECT,
        related_name="lost_reports",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="lost_reports",
    )
    location = models.ForeignKey(
        CampusLocation,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="lost_reports",
    )
    title = models.CharField(max_length=150)
    description = models.TextField()
    image = models.ImageField(
        upload_to="reports/lost/",
        blank=True,
        null=True,
        validators=[validate_uploaded_image],
    )
    lost_date = models.DateField(validators=[validate_not_future_date])
    lost_time_approx = models.TimeField(null=True, blank=True)
    building = models.CharField(max_length=120)
    floor = models.CharField(max_length=60, blank=True)
    specific_location = models.CharField(max_length=200)
    color = models.CharField(max_length=60, blank=True)
    brand = models.CharField(max_length=80, blank=True)
    identifying_features = models.TextField(blank=True)
    additional_info = models.TextField(blank=True)
    contact_preference = models.CharField(
        max_length=24,
        choices=ContactPreference.choices,
        default=ContactPreference.IN_APP,
    )
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.OPEN,
        db_index=True,
    )
    distribution_warning = models.TextField(blank=True)
    is_demo = models.BooleanField(default=False, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["campus", "status", "-created_at"]),
            models.Index(fields=["reporter", "-created_at"]),
        ]

    def save(self, *args, **kwargs):
        if not self.reference_code:
            code = generate_reference_code("LST")
            while LostReport.objects.filter(reference_code=code).exists():
                code = generate_reference_code("LST")
            self.reference_code = code
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.reference_code} · {self.title}"


class FoundReport(TimeStampedModel):
    class ContactPrivacy(models.TextChoices):
        PLATFORM_ONLY = "PLATFORM_ONLY", "Platform Messaging Only (Recommended)"
        HIDDEN_UNTIL_APPROVED = "HIDDEN_UNTIL_APPROVED", "Hidden Until Claim Approved"

    class Status(models.TextChoices):
        AVAILABLE = "AVAILABLE", "Available"
        CLAIM_PENDING = "CLAIM_PENDING", "Claim Pending"
        CLAIM_APPROVED = "CLAIM_APPROVED", "Claim Approved"
        HANDOVER_PENDING = "HANDOVER_PENDING", "Handover Pending"
        RECOVERED = "RECOVERED", "Recovered"
        DISPUTED = "DISPUTED", "Disputed"
        CLOSED = "CLOSED", "Closed"

    reference_code = models.CharField(max_length=32, unique=True, db_index=True, blank=True)
    finder = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="found_reports",
    )
    campus = models.ForeignKey(
        Campus,
        on_delete=models.PROTECT,
        related_name="found_reports",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="found_reports",
    )
    location = models.ForeignKey(
        CampusLocation,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="found_reports",
    )
    title = models.CharField(max_length=150)
    description = models.TextField()
    image = models.ImageField(
        upload_to="reports/found/",
        blank=True,
        null=True,
        validators=[validate_uploaded_image],
    )
    secondary_image = models.ImageField(
        upload_to="reports/found/",
        blank=True,
        null=True,
        validators=[validate_uploaded_image],
    )
    found_date = models.DateField(validators=[validate_not_future_date])
    found_time_approx = models.TimeField(null=True, blank=True)
    building = models.CharField(max_length=120)
    floor = models.CharField(max_length=60, blank=True)
    specific_location = models.CharField(max_length=200)
    color = models.CharField(max_length=60, blank=True)
    brand = models.CharField(max_length=80, blank=True)
    identifying_features = models.TextField(blank=True)
    current_storage_location = models.CharField(max_length=200)
    contact_privacy = models.CharField(
        max_length=24,
        choices=ContactPrivacy.choices,
        default=ContactPrivacy.PLATFORM_ONLY,
    )
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.AVAILABLE,
        db_index=True,
    )
    is_demo = models.BooleanField(default=False, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["campus", "status", "-created_at"]),
            models.Index(fields=["finder", "-created_at"]),
        ]

    def save(self, *args, **kwargs):
        if not self.reference_code:
            code = generate_reference_code("FND")
            while FoundReport.objects.filter(reference_code=code).exists():
                code = generate_reference_code("FND")
            self.reference_code = code
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.reference_code} · {self.title}"
