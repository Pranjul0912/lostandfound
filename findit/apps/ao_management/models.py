from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from apps.campuses.models import Campus, TimeStampedModel
from apps.reports.models import LostReport


class AOOffice(TimeStampedModel):
    campus = models.ForeignKey(
        Campus,
        on_delete=models.PROTECT,
        related_name="ao_offices",
    )
    name = models.CharField(max_length=140)
    code = models.CharField(max_length=32)
    building = models.CharField(max_length=120)
    floor = models.CharField(max_length=60, blank=True)
    office_room = models.CharField(max_length=80, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=32, blank=True)
    operating_hours = models.CharField(max_length=160, blank=True)
    office_notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["campus__name", "name"]
        verbose_name = "AO Office"
        verbose_name_plural = "AO Offices"
        constraints = [
            models.UniqueConstraint(
                fields=["campus", "code"],
                name="uniq_ao_office_campus_code",
            )
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.campus.code})"


class AOOfficerProfile(TimeStampedModel):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="ao_profile",
    )
    ao_office = models.ForeignKey(
        AOOffice,
        on_delete=models.PROTECT,
        related_name="officers",
    )
    employee_id = models.CharField(max_length=64, unique=True)
    designation = models.CharField(max_length=120, default="Administrative Officer")
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        verbose_name = "AO Officer Profile"
        verbose_name_plural = "AO Officer Profiles"

    def clean(self):
        if self.user_id and self.ao_office_id and self.user.campus_id:
            if self.user.campus_id != self.ao_office.campus_id:
                raise ValidationError("AO Officer campus must match the AO Office campus.")

    def __str__(self) -> str:
        return f"{self.user.display_name} — {self.ao_office.name}"


class AOAssignment(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        FOUND = "FOUND", "Found"
        NOT_FOUND = "NOT_FOUND", "Not Found"
        MORE_INFO = "MORE_INFO", "More Information Required"
        EXPIRED = "EXPIRED", "Expired"

    lost_report = models.ForeignKey(
        LostReport,
        on_delete=models.CASCADE,
        related_name="ao_assignments",
    )
    ao_office = models.ForeignKey(
        AOOffice,
        on_delete=models.PROTECT,
        related_name="assignments",
    )
    assigned_at = models.DateTimeField(db_index=True)
    deadline_at = models.DateTimeField(db_index=True)
    notification_sent = models.BooleanField(default=False)
    notification_sent_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    responding_officer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ao_assignment_responses",
    )
    responded_at = models.DateTimeField(null=True, blank=True)
    latest_remarks = models.TextField(blank=True)

    class Meta:
        ordering = ["-assigned_at", "ao_office__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["lost_report", "ao_office"],
                name="uniq_lost_report_ao_office",
            )
        ]
        indexes = [
            models.Index(fields=["ao_office", "status", "deadline_at"]),
            models.Index(fields=["status", "deadline_at"]),
        ]

    def clean(self):
        if self.lost_report_id and self.ao_office_id:
            if self.lost_report.campus_id != self.ao_office.campus_id:
                raise ValidationError("AO assignment office must belong to the report's campus.")

    @property
    def is_completed(self) -> bool:
        return self.status in {
            self.Status.FOUND,
            self.Status.NOT_FOUND,
            self.Status.MORE_INFO,
        }

    def __str__(self) -> str:
        return f"{self.lost_report.reference_code} -> {self.ao_office.code} [{self.status}]"


class AOResponse(TimeStampedModel):
    assignment = models.ForeignKey(
        AOAssignment,
        on_delete=models.CASCADE,
        related_name="responses",
    )
    officer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="ao_responses",
    )
    status = models.CharField(
        max_length=20,
        choices=AOAssignment.Status.choices,
    )
    remarks = models.TextField()
    storage_note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "AO Response"
        verbose_name_plural = "AO Responses"

    def __str__(self) -> str:
        return f"{self.assignment} · {self.status} by {self.officer.username}"
