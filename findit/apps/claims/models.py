from django.conf import settings
from django.db import models
from apps.campuses.models import Campus, TimeStampedModel
from apps.reports.models import FoundReport, LostReport, generate_reference_code


class OwnershipClaim(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        UNDER_REVIEW = "UNDER_REVIEW", "Under Review"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        DISPUTED = "DISPUTED", "Disputed"
        WITHDRAWN = "WITHDRAWN", "Withdrawn"

    claim_reference = models.CharField(max_length=32, unique=True, db_index=True, blank=True)
    found_report = models.ForeignKey(
        FoundReport,
        on_delete=models.CASCADE,
        related_name="claims",
    )
    claimant = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="ownership_claims",
    )
    lost_report = models.ForeignKey(
        LostReport,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="linked_claims",
    )
    campus = models.ForeignKey(
        Campus,
        on_delete=models.PROTECT,
        related_name="claims",
    )
    ownership_explanation = models.TextField()
    private_evidence = models.TextField()
    distinctive_features = models.TextField()
    additional_notes = models.TextField(blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_claims",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_reason = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["found_report", "status"]),
            models.Index(fields=["claimant", "-created_at"]),
        ]

    def save(self, *args, **kwargs):
        if not self.claim_reference:
            code = generate_reference_code("CLM")
            while OwnershipClaim.objects.filter(claim_reference=code).exists():
                code = generate_reference_code("CLM")
            self.claim_reference = code
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.claim_reference} · {self.found_report.reference_code} [{self.status}]"


class ClaimHistory(TimeStampedModel):
    claim = models.ForeignKey(
        OwnershipClaim,
        on_delete=models.CASCADE,
        related_name="history",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="claim_history_actions",
    )
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20, choices=OwnershipClaim.Status.choices)
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "Claim histories"

    def __str__(self) -> str:
        return f"{self.claim.claim_reference}: {self.from_status or 'NEW'} -> {self.to_status}"
