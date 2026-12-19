from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from apps.audit.services import record_audit
from apps.claims.services import is_responsible_ao_officer
from apps.notifications.models import Notification
from apps.notifications.services import notify_user
from apps.reports.models import FoundReport, LostReport
from .models import Handover


def assert_handover_participant(user, handover: Handover):
    if user.is_superuser or user.role == user.Role.ADMIN:
        return
    if user.campus_id != handover.campus_id:
        raise PermissionDenied("Cross-campus handover access is prohibited.")
    if user.id in (handover.finder_id, handover.claimant_id):
        return
    if is_responsible_ao_officer(user, handover.found_report):
        return
    raise PermissionDenied("Only authorized handover participants can access this handover.")


def confirm_handover(*, handover: Handover, user, submitted_code: str, request=None):
    with transaction.atomic():
        handover = (
            Handover.objects.select_for_update()
            .select_related("found_report", "claim", "claim__lost_report", "campus", "finder", "claimant")
            .get(pk=handover.pk)
        )
        assert_handover_participant(user, handover)
        is_custodian_ao = is_responsible_ao_officer(user, handover.found_report) and user.id != handover.claimant_id
        if user.id not in (handover.finder_id, handover.claimant_id) and not is_custodian_ao:
            raise PermissionDenied("Only the finder, responsible AO custodian, or claimant can confirm handover.")

        if handover.status != Handover.Status.PENDING_CONFIRMATION:
            raise ValidationError(f"Handover cannot be confirmed while in status '{handover.get_status_display()}'.")

        now = timezone.now()
        expired = handover.code_expires_at <= now
        if expired:
            handover.status = Handover.Status.EXPIRED
            handover.save(update_fields=["status", "updated_at"])

    if expired:
        raise ValidationError("Handover code has expired. Request code regeneration or admin assistance.")

    with transaction.atomic():
        handover = (
            Handover.objects.select_for_update()
            .select_related("found_report", "claim", "claim__lost_report", "campus", "finder", "claimant")
            .get(pk=handover.pk)
        )
        if handover.status != Handover.Status.PENDING_CONFIRMATION:
            raise ValidationError(f"Handover cannot be confirmed while in status '{handover.get_status_display()}'.")

        if (submitted_code or "").strip().upper() != handover.handover_code.upper():
            raise ValidationError("Invalid handover verification code.")

        if user.id == handover.claimant_id:
            if handover.claimant_confirmed:
                raise ValidationError("You have already confirmed this handover.")
            handover.claimant_confirmed = True
            handover.claimant_confirmed_at = now
        elif user.id == handover.finder_id or is_custodian_ao:
            if handover.finder_confirmed:
                raise ValidationError("The finder or custody desk has already confirmed this handover.")
            handover.finder_confirmed = True
            handover.finder_confirmed_at = now

        both_confirmed = handover.finder_confirmed and handover.claimant_confirmed
        if both_confirmed:
            handover.status = Handover.Status.COMPLETED

        handover.save()

        other_party = handover.claimant if (user.id == handover.finder_id or is_custodian_ao) else handover.finder
        notify_user(
            recipient=other_party,
            campus=handover.campus,
            event_type=Notification.EventType.HANDOVER_CONFIRMED,
            title=f"Handover Confirmation Recorded ({handover.handover_reference})",
            message=(
                "Both parties have now confirmed! The item is officially marked Recovered."
                if both_confirmed
                else f"{user.display_name} confirmed the handover. Please enter your handover code to finalize recovery."
            ),
            link_url=reverse("handovers:detail", args=[handover.pk]),
        )

        if both_confirmed:
            found = FoundReport.objects.select_for_update().get(pk=handover.found_report_id)
            found.status = FoundReport.Status.RECOVERED
            found.save(update_fields=["status", "updated_at"])

            if handover.claim.lost_report_id:
                lost = LostReport.objects.select_for_update().get(pk=handover.claim.lost_report_id)
                lost.status = LostReport.Status.RECOVERED
                lost.save(update_fields=["status", "updated_at"])

            for party in (handover.finder, handover.claimant):
                notify_user(
                    recipient=party,
                    campus=handover.campus,
                    event_type=Notification.EventType.ITEM_RECOVERED,
                    title=f"Item Recovered: {found.title}",
                    message=f"Recovery completed for {found.reference_code} ({handover.handover_reference}).",
                    link_url=reverse("handovers:detail", args=[handover.pk]),
                )

            record_audit(
                actor=user,
                campus=handover.campus,
                action="HANDOVER_COMPLETED",
                target_model="Handover",
                target_id=handover.pk,
                summary=f"Handover {handover.handover_reference} completed and item marked RECOVERED",
                request=request,
            )
        else:
            record_audit(
                actor=user,
                campus=handover.campus,
                action="HANDOVER_PARTIAL_CONFIRM",
                target_model="Handover",
                target_id=handover.pk,
                summary=f"{user.username} confirmed handover {handover.handover_reference}",
                request=request,
            )


def resolve_handover_dispute(*, handover: Handover, admin_user, resolution_status: str, note: str, request=None):
    if not (admin_user.is_superuser or admin_user.role == admin_user.Role.ADMIN):
        raise PermissionDenied("Only administrators can resolve handover disputes.")
    if resolution_status not in (Handover.Status.COMPLETED, Handover.Status.CANCELLED):
        raise ValidationError("Invalid dispute resolution outcome.")

    with transaction.atomic():
        handover.status = resolution_status
        handover.resolved_by = admin_user
        handover.resolution_note = note.strip()
        if resolution_status == Handover.Status.COMPLETED:
            now = timezone.now()
            handover.finder_confirmed = True
            handover.claimant_confirmed = True
            handover.finder_confirmed_at = handover.finder_confirmed_at or now
            handover.claimant_confirmed_at = handover.claimant_confirmed_at or now
            handover.found_report.status = FoundReport.Status.RECOVERED
            handover.found_report.save(update_fields=["status", "updated_at"])
        else:
            handover.found_report.status = FoundReport.Status.AVAILABLE
            handover.found_report.save(update_fields=["status", "updated_at"])
        handover.save()

        record_audit(
            actor=admin_user,
            campus=handover.campus,
            action="HANDOVER_DISPUTE_RESOLVED",
            target_model="Handover",
            target_id=handover.pk,
            summary=f"Admin resolved handover {handover.handover_reference} as {resolution_status}",
            request=request,
        )
