from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from apps.audit.services import record_audit
from apps.notifications.models import Notification
from apps.notifications.services import notify_user
from .models import ContactRequest, Conversation, ConversationParticipant, Message


def create_contact_request(
    *,
    requester,
    recipient,
    initial_message: str,
    found_report=None,
    lost_report=None,
    request=None,
):
    if requester.id == recipient.id:
        raise ValidationError("You cannot send a contact request to yourself.")
    if not requester.campus_id or requester.campus_id != recipient.campus_id:
        raise PermissionDenied("Cross-campus contact requests are not allowed.")

    if ContactRequest.objects.filter(
        requester=requester,
        recipient=recipient,
        status=ContactRequest.Status.BLOCKED,
    ).exists() or ContactRequest.objects.filter(
        requester=recipient,
        recipient=requester,
        status=ContactRequest.Status.BLOCKED,
    ).exists():
        raise PermissionDenied("Communication between these accounts has been blocked.")

    existing_pending = ContactRequest.objects.filter(
        requester=requester,
        recipient=recipient,
        found_report=found_report,
        lost_report=lost_report,
        status=ContactRequest.Status.PENDING,
    ).first()
    if existing_pending:
        raise ValidationError("A pending contact request already exists for this item.")

    with transaction.atomic():
        cr = ContactRequest.objects.create(
            requester=requester,
            recipient=recipient,
            campus=requester.campus,
            found_report=found_report,
            lost_report=lost_report,
            initial_message=initial_message.strip(),
            status=ContactRequest.Status.PENDING,
        )
        notify_user(
            recipient=recipient,
            campus=requester.campus,
            event_type=Notification.EventType.CONTACT_REQUEST_RECEIVED,
            title=f"New Contact Request from {requester.display_name}",
            message=initial_message.strip()[:140],
            link_url=reverse("messaging:inbox"),
        )
        record_audit(
            actor=requester,
            campus=requester.campus,
            action="CONTACT_REQUEST_SENT",
            target_model="ContactRequest",
            target_id=cr.pk,
            summary=f"Contact request sent to {recipient.username}",
            request=request,
        )
        return cr


def respond_contact_request(*, contact_request: ContactRequest, recipient_user, decision: str, block_reason: str = "", request=None):
    if contact_request.recipient_id != recipient_user.id:
        raise PermissionDenied("Only the recipient can respond to this contact request.")
    if contact_request.status != ContactRequest.Status.PENDING:
        raise ValidationError("This contact request has already been processed.")
    if decision not in (
        ContactRequest.Status.ACCEPTED,
        ContactRequest.Status.REJECTED,
        ContactRequest.Status.BLOCKED,
    ):
        raise ValidationError("Invalid decision.")

    with transaction.atomic():
        contact_request.status = decision
        contact_request.responded_at = timezone.now()
        if decision == ContactRequest.Status.BLOCKED:
            contact_request.block_reason = block_reason.strip()
        contact_request.save()

        conversation = None
        if decision == ContactRequest.Status.ACCEPTED:
            subject = (
                f"Regarding {contact_request.found_report.reference_code}: {contact_request.found_report.title}"
                if contact_request.found_report
                else (
                    f"Regarding {contact_request.lost_report.reference_code}: {contact_request.lost_report.title}"
                    if contact_request.lost_report
                    else f"Campus Conversation with {contact_request.requester.display_name}"
                )
            )
            conversation = Conversation.objects.create(
                campus=contact_request.campus,
                contact_request=contact_request,
                found_report=contact_request.found_report,
                lost_report=contact_request.lost_report,
                subject=subject[:180],
            )
            ConversationParticipant.objects.create(conversation=conversation, user=contact_request.requester)
            ConversationParticipant.objects.create(conversation=conversation, user=contact_request.recipient)
            Message.objects.create(
                conversation=conversation,
                sender=contact_request.requester,
                body=contact_request.initial_message,
            )

        notify_user(
            recipient=contact_request.requester,
            campus=contact_request.campus,
            event_type=Notification.EventType.CONTACT_REQUEST_REVIEWED,
            title=f"Contact Request {contact_request.get_status_display()}",
            message=(
                f"{recipient_user.display_name} accepted your contact request. You can now chat privately."
                if decision == ContactRequest.Status.ACCEPTED
                else f"Your contact request to {recipient_user.display_name} was {contact_request.get_status_display().lower()}."
            ),
            link_url=reverse("messaging:conversation_detail", args=[conversation.pk]) if conversation else reverse("messaging:inbox"),
        )
        return conversation


def assert_conversation_participant(user, conversation: Conversation):
    if not user.is_authenticated:
        raise PermissionDenied("Authentication required.")
    if user.campus_id != conversation.campus_id and not (user.is_superuser or user.role == user.Role.ADMIN):
        raise PermissionDenied("Cross-campus conversation access is prohibited.")
    if not ConversationParticipant.objects.filter(conversation=conversation, user=user).exists():
        raise PermissionDenied("You are not a participant in this private conversation.")


def send_private_message(*, conversation: Conversation, sender, body: str):
    assert_conversation_participant(sender, conversation)
    if not conversation.is_active:
        raise ValidationError("This conversation is closed.")
    if not body or not body.strip():
        raise ValidationError("Message text cannot be empty.")

    with transaction.atomic():
        msg = Message.objects.create(
            conversation=conversation,
            sender=sender,
            body=body.strip(),
        )
        conversation.save(update_fields=["updated_at"])

        other_participants = conversation.participants.exclude(user=sender).select_related("user")
        for part in other_participants:
            notify_user(
                recipient=part.user,
                campus=conversation.campus,
                event_type=Notification.EventType.NEW_MESSAGE,
                title=f"New Message from {sender.display_name}",
                message=body.strip()[:140],
                link_url=reverse("messaging:conversation_detail", args=[conversation.pk]),
            )
        return msg
