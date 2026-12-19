from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from apps.campuses.models import Campus, TimeStampedModel
from apps.reports.models import LostReport, generate_reference_code


class SecurityOffice(TimeStampedModel):
    campus = models.ForeignKey(
        Campus,
        on_delete=models.PROTECT,
        related_name="security_offices",
    )
    name = models.CharField(max_length=140)
    code = models.CharField(max_length=32)
    location_details = models.CharField(max_length=200)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=32, blank=True)
    operating_hours = models.CharField(max_length=160, blank=True)
    office_notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["campus__name", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["campus", "code"],
                name="uniq_security_office_campus_code",
            )
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.campus.code})"


class SecurityOfficerProfile(TimeStampedModel):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="security_profile",
    )
    security_office = models.ForeignKey(
        SecurityOffice,
        on_delete=models.PROTECT,
        related_name="officers",
    )
    badge_number = models.CharField(max_length=64, unique=True)
    rank = models.CharField(max_length=80, default="Security Officer")
    is_active = models.BooleanField(default=True, db_index=True)

    def clean(self):
        if self.user_id and self.security_office_id and self.user.campus_id:
            if self.user.campus_id != self.security_office.campus_id:
                raise ValidationError("Security Officer campus must match Security Office campus.")

    def __str__(self) -> str:
        return f"{self.user.display_name} ({self.badge_number})"


class CCTVRequest(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING_REVIEW = "PENDING_REVIEW", "Pending Review"
        ACCEPTED = "ACCEPTED", "Accepted"
        REJECTED = "REJECTED", "Rejected"
        IN_PROGRESS = "IN_PROGRESS", "Investigation in Progress"
        FOOTAGE_REVIEWED = "FOOTAGE_REVIEWED", "Footage Reviewed"
        ITEM_FOUND = "ITEM_FOUND", "Item Found"
        ITEM_NOT_FOUND = "ITEM_NOT_FOUND", "Item Not Found"
        COMPLETED = "COMPLETED", "Completed"

    request_reference = models.CharField(max_length=32, unique=True, db_index=True, blank=True)
    lost_report = models.ForeignKey(
        LostReport,
        on_delete=models.CASCADE,
        related_name="cctv_requests",
    )
    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="cctv_requests",
    )
    campus = models.ForeignKey(
        Campus,
        on_delete=models.PROTECT,
        related_name="cctv_requests",
    )
    security_office = models.ForeignKey(
        SecurityOffice,
        on_delete=models.PROTECT,
        related_name="cctv_requests",
    )
    cctv_location = models.CharField(max_length=200)
    time_range_start = models.DateTimeField()
    time_range_end = models.DateTimeField()
    explanation = models.TextField()
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.PENDING_REVIEW,
        db_index=True,
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_cctv_requests",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["campus", "security_office", "status"]),
        ]

    def clean(self):
        if self.time_range_start and self.time_range_end and self.time_range_end <= self.time_range_start:
            raise ValidationError("End time must be after start time.")
        if self.lost_report_id and self.security_office_id:
            if self.lost_report.campus_id != self.security_office.campus_id:
                raise ValidationError("Security office must belong to the report's campus.")

    def save(self, *args, **kwargs):
        if not self.request_reference:
            code = generate_reference_code("CCTV")
            while CCTVRequest.objects.filter(request_reference=code).exists():
                code = generate_reference_code("CCTV")
            self.request_reference = code
        super().save(*args, **kwargs)

    @property
    def is_active_request(self) -> bool:
        return self.status in {
            self.Status.PENDING_REVIEW,
            self.Status.ACCEPTED,
            self.Status.IN_PROGRESS,
            self.Status.FOOTAGE_REVIEWED,
        }

    def __str__(self) -> str:
        return f"{self.request_reference} · {self.lost_report.reference_code} [{self.status}]"


class SecurityInvestigation(TimeStampedModel):
    cctv_request = models.OneToOneField(
        CCTVRequest,
        on_delete=models.CASCADE,
        related_name="investigation",
    )
    security_office = models.ForeignKey(
        SecurityOffice,
        on_delete=models.PROTECT,
        related_name="investigations",
    )
    lead_officer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="led_investigations",
    )
    started_at = models.DateTimeField(null=True, blank=True)
    footage_reviewed_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    findings_summary = models.TextField(blank=True)
    internal_security_notes = models.TextField(blank=True)
    outcome = models.CharField(
        max_length=24,
        choices=CCTVRequest.Status.choices,
        default=CCTVRequest.Status.IN_PROGRESS,
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Investigation for {self.cctv_request.request_reference}"


class InvestigationUpdate(TimeStampedModel):
    investigation = models.ForeignKey(
        SecurityInvestigation,
        on_delete=models.CASCADE,
        related_name="updates",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="investigation_updates",
    )
    status_snapshot = models.CharField(max_length=24, choices=CCTVRequest.Status.choices)
    message = models.TextField()
    is_visible_to_user = models.BooleanField(default=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Update on {self.investigation.cctv_request.request_reference} ({self.status_snapshot})"
