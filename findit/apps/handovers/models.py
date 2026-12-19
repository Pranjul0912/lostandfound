import secrets
from django.conf import settings
from django.db import models
from apps.campuses.models import Campus, TimeStampedModel
from apps.claims.models import OwnershipClaim
from apps.reports.models import FoundReport, generate_reference_code


def generate_handover_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(8))


class Handover(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING_CONFIRMATION = "PENDING_CONFIRMATION", "Pending Confirmation"
        COMPLETED = "COMPLETED", "Completed"
        DISPUTED = "DISPUTED", "Disputed"
        EXPIRED = "EXPIRED", "Code Expired"
        CANCELLED = "CANCELLED", "Cancelled"

    handover_reference = models.CharField(max_length=32, unique=True, db_index=True, blank=True)
    found_report = models.OneToOneField(
        FoundReport,
        on_delete=models.CASCADE,
        related_name="handover",
    )
    claim = models.OneToOneField(
        OwnershipClaim,
        on_delete=models.CASCADE,
        related_name="handover",
    )
    campus = models.ForeignKey(
        Campus,
        on_delete=models.PROTECT,
        related_name="handovers",
    )
    finder = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="finder_handovers",
    )
    claimant = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="claimant_handovers",
    )
    handover_code = models.CharField(max_length=16, blank=True)
    code_expires_at = models.DateTimeField()
    meeting_location = models.CharField(max_length=200, blank=True)
    scheduled_time = models.DateTimeField(null=True, blank=True)
    finder_confirmed = models.BooleanField(default=False)
    finder_confirmed_at = models.DateTimeField(null=True, blank=True)
    claimant_confirmed = models.BooleanField(default=False)
    claimant_confirmed_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.PENDING_CONFIRMATION,
        db_index=True,
    )
    dispute_reason = models.TextField(blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="resolved_handovers",
    )
    resolution_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.handover_reference:
            code = generate_reference_code("HND")
            while Handover.objects.filter(handover_reference=code).exists():
                code = generate_reference_code("HND")
            self.handover_reference = code
        if not self.handover_code:
            self.handover_code = generate_handover_code()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.handover_reference} · {self.found_report.reference_code} [{self.status}]"
