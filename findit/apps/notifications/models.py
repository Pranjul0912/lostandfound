from django.conf import settings
from django.db import models
from apps.campuses.models import Campus, TimeStampedModel


class Notification(TimeStampedModel):
    class EventType(models.TextChoices):
        ACCOUNT_REGISTERED = "ACCOUNT_REGISTERED", "Account Registration"
        LOST_REPORT_SUBMITTED = "LOST_REPORT_SUBMITTED", "Lost Report Submitted"
        AO_REPORT_DISTRIBUTED = "AO_REPORT_DISTRIBUTED", "AO Report Distributed"
        AO_RESPONSE_RECEIVED = "AO_RESPONSE_RECEIVED", "AO Response Received"
        AO_DEADLINE_EXPIRED = "AO_DEADLINE_EXPIRED", "AO Deadline Expired"
        CCTV_REQUEST_SUBMITTED = "CCTV_REQUEST_SUBMITTED", "CCTV Request Submitted"
        CCTV_REQUEST_ACCEPTED = "CCTV_REQUEST_ACCEPTED", "CCTV Request Accepted"
        CCTV_REQUEST_REJECTED = "CCTV_REQUEST_REJECTED", "CCTV Request Rejected"
        INVESTIGATION_UPDATE = "INVESTIGATION_UPDATE", "Investigation Update"
        INVESTIGATION_COMPLETED = "INVESTIGATION_COMPLETED", "Investigation Completed"
        FOUND_ITEM_POSTED = "FOUND_ITEM_POSTED", "Found Item Posted"
        POSSIBLE_MATCH = "POSSIBLE_MATCH", "Possible Item Match"
        CLAIM_SUBMITTED = "CLAIM_SUBMITTED", "Ownership Claim Submitted"
        CLAIM_REVIEWED = "CLAIM_REVIEWED", "Ownership Claim Reviewed"
        CONTACT_REQUEST_RECEIVED = "CONTACT_REQUEST_RECEIVED", "Contact Request Received"
        CONTACT_REQUEST_REVIEWED = "CONTACT_REQUEST_REVIEWED", "Contact Request Reviewed"
        NEW_MESSAGE = "NEW_MESSAGE", "New Private Message"
        HANDOVER_SCHEDULED = "HANDOVER_SCHEDULED", "Handover Created"
        HANDOVER_CONFIRMED = "HANDOVER_CONFIRMED", "Handover Confirmation"
        ITEM_RECOVERED = "ITEM_RECOVERED", "Item Recovered"

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    campus = models.ForeignKey(
        Campus,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
    )
    event_type = models.CharField(
        max_length=40,
        choices=EventType.choices,
        db_index=True,
    )
    title = models.CharField(max_length=160)
    message = models.TextField()
    link_url = models.CharField(max_length=255, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["recipient", "is_read", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.recipient.username}: {self.title}"
