from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from apps.ao_management.models import AOAssignment
from apps.ao_management.services import expire_overdue_assignments
from apps.audit.services import record_audit
from apps.notifications.models import Notification
from apps.notifications.services import notify_user
from apps.reports.models import LostReport
from .models import (
    CCTVRequest,
    InvestigationUpdate,
    SecurityInvestigation,
    SecurityOffice,
    SecurityOfficerProfile,
)


def evaluate_cctv_eligibility(lost_report: LostReport, user):
    expire_overdue_assignments()
    lost_report.refresh_from_db()

    if lost_report.reporter_id != user.id:
        return False, "Only the original reporter can request a CCTV investigation."
    if not user.campus_id or lost_report.campus_id != user.campus_id:
        return False, "Campus mismatch prevents CCTV request."

    if lost_report.status in {
        LostReport.Status.FOUND_BY_AO,
        LostReport.Status.FOUND_BY_CCTV,
        LostReport.Status.RECOVERED,
        LostReport.Status.CLOSED,
    }:
        return False, "Item is already marked found, recovered, or closed."

    if lost_report.cctv_requests.filter(
        status__in=[
            CCTVRequest.Status.PENDING_REVIEW,
            CCTVRequest.Status.ACCEPTED,
            CCTVRequest.Status.IN_PROGRESS,
            CCTVRequest.Status.FOOTAGE_REVIEWED,
        ]
    ).exists():
        return False, "An active CCTV investigation request already exists for this report."

    assignments = list(lost_report.ao_assignments.all())
    if assignments:
        if any(a.status == AOAssignment.Status.FOUND for a in assignments):
            return False, "An AO office has already located this item."
        if any(a.status == AOAssignment.Status.PENDING for a in assignments):
            return (
                False,
                "CCTV requests are unlocked only after all 24-hour AO office assignments expire or complete without finding the item.",
            )
    else:
        if not lost_report.distribution_warning:
            return False, "No AO assignments exist yet for this report."

    active_sec = SecurityOffice.objects.filter(campus=lost_report.campus, is_active=True).exists()
    if not active_sec:
        return False, "No active Security Office is configured for this campus."

    return True, "Eligible for manual CCTV investigation request."


def create_cctv_request(
    *,
    lost_report: LostReport,
    requester,
    security_office: SecurityOffice,
    cctv_location: str,
    time_range_start,
    time_range_end,
    explanation: str,
    request=None,
):
    eligible, reason = evaluate_cctv_eligibility(lost_report, requester)
    if not eligible:
        raise ValidationError(reason)

    if security_office.campus_id != lost_report.campus_id or not security_office.is_active:
        raise ValidationError("Selected security office is invalid for this campus.")

    with transaction.atomic():
        cctv_req = CCTVRequest.objects.create(
            lost_report=lost_report,
            requester=requester,
            campus=lost_report.campus,
            security_office=security_office,
            cctv_location=cctv_location.strip(),
            time_range_start=time_range_start,
            time_range_end=time_range_end,
            explanation=explanation.strip(),
            status=CCTVRequest.Status.PENDING_REVIEW,
        )
        lost_report.status = LostReport.Status.CCTV_REQUESTED
        lost_report.save(update_fields=["status", "updated_at"])

        officers = SecurityOfficerProfile.objects.filter(
            security_office=security_office,
            is_active=True,
            user__is_active=True,
        ).select_related("user")

        for prof in officers:
            notify_user(
                recipient=prof.user,
                campus=lost_report.campus,
                event_type=Notification.EventType.CCTV_REQUEST_SUBMITTED,
                title=f"New CCTV Request: {cctv_req.request_reference}",
                message=(
                    f"CCTV review requested for {lost_report.reference_code} ({lost_report.title}) "
                    f"at {cctv_req.cctv_location}."
                ),
                link_url=reverse("security_management:request_detail", args=[cctv_req.pk]),
            )

        notify_user(
            recipient=requester,
            campus=lost_report.campus,
            event_type=Notification.EventType.CCTV_REQUEST_SUBMITTED,
            title=f"CCTV Request Submitted: {cctv_req.request_reference}",
            message=(
                f"Your CCTV investigation request for {lost_report.reference_code} has been routed to "
                f"{security_office.name}."
            ),
            link_url=reverse("reports:lost_detail", args=[lost_report.pk]),
        )

        record_audit(
            actor=requester,
            campus=lost_report.campus,
            action="CCTV_REQUEST_SUBMITTED",
            target_model="CCTVRequest",
            target_id=cctv_req.pk,
            summary=f"Created CCTV request {cctv_req.request_reference} for {lost_report.reference_code}",
            request=request,
        )
        return cctv_req


def _assert_security_officer_access(officer_user, cctv_req: CCTVRequest):
    profile = getattr(officer_user, "security_profile", None)
    if not profile or not profile.is_active:
        raise PermissionDenied("Active Security Officer profile required.")
    if profile.security_office_id != cctv_req.security_office_id:
        raise PermissionDenied("You cannot access requests assigned to another security office.")
    if officer_user.campus_id != cctv_req.campus_id:
        raise PermissionDenied("Cross-campus CCTV access is prohibited.")
    return profile


def review_cctv_request(
    *,
    cctv_req: CCTVRequest,
    officer_user,
    decision: str,
    rejection_reason: str = "",
    request=None,
):
    _assert_security_officer_access(officer_user, cctv_req)
    if cctv_req.status != CCTVRequest.Status.PENDING_REVIEW:
        raise ValidationError("Only requests in Pending Review status can be accepted or rejected.")

    if decision not in (CCTVRequest.Status.ACCEPTED, CCTVRequest.Status.REJECTED):
        raise ValidationError("Invalid review decision.")

    if decision == CCTVRequest.Status.REJECTED and not (rejection_reason and rejection_reason.strip()):
        raise ValidationError("A rejection reason is mandatory when rejecting a CCTV request.")

    with transaction.atomic():
        now = timezone.now()
        cctv_req.status = decision
        cctv_req.reviewed_by = officer_user
        cctv_req.reviewed_at = now
        cctv_req.rejection_reason = rejection_reason.strip() if decision == CCTVRequest.Status.REJECTED else ""
        cctv_req.save(
            update_fields=["status", "reviewed_by", "reviewed_at", "rejection_reason", "updated_at"]
        )

        if decision == CCTVRequest.Status.ACCEPTED:
            inv, _ = SecurityInvestigation.objects.get_or_create(
                cctv_request=cctv_req,
                defaults={
                    "security_office": cctv_req.security_office,
                    "lead_officer": officer_user,
                    "started_at": now,
                    "outcome": CCTVRequest.Status.ACCEPTED,
                },
            )
            InvestigationUpdate.objects.create(
                investigation=inv,
                author=officer_user,
                status_snapshot=CCTVRequest.Status.ACCEPTED,
                message="CCTV investigation request accepted and queued for review.",
                is_visible_to_user=True,
            )
            notify_user(
                recipient=cctv_req.requester,
                campus=cctv_req.campus,
                event_type=Notification.EventType.CCTV_REQUEST_ACCEPTED,
                title=f"CCTV Request Accepted: {cctv_req.request_reference}",
                message=f"{cctv_req.security_office.name} accepted your CCTV investigation request.",
                link_url=reverse("reports:lost_detail", args=[cctv_req.lost_report.pk]),
            )
        else:
            notify_user(
                recipient=cctv_req.requester,
                campus=cctv_req.campus,
                event_type=Notification.EventType.CCTV_REQUEST_REJECTED,
                title=f"CCTV Request Rejected: {cctv_req.request_reference}",
                message=f"Reason: {cctv_req.rejection_reason}",
                link_url=reverse("reports:lost_detail", args=[cctv_req.lost_report.pk]),
            )

        record_audit(
            actor=officer_user,
            campus=cctv_req.campus,
            action=f"CCTV_REQUEST_{decision}",
            target_model="CCTVRequest",
            target_id=cctv_req.pk,
            summary=f"CCTV request {cctv_req.request_reference} marked {decision}",
            request=request,
        )


def add_investigation_progress(
    *,
    cctv_req: CCTVRequest,
    officer_user,
    new_status: str,
    message: str,
    findings_summary: str = "",
    internal_security_notes: str = "",
    is_visible_to_user: bool = True,
    request=None,
):
    _assert_security_officer_access(officer_user, cctv_req)
    valid_statuses = {
        CCTVRequest.Status.IN_PROGRESS,
        CCTVRequest.Status.FOOTAGE_REVIEWED,
        CCTVRequest.Status.ITEM_FOUND,
        CCTVRequest.Status.ITEM_NOT_FOUND,
        CCTVRequest.Status.COMPLETED,
    }
    if new_status not in valid_statuses:
        raise ValidationError("Invalid investigation progress status.")
    if cctv_req.status == CCTVRequest.Status.REJECTED:
        raise ValidationError("Cannot investigate a rejected CCTV request.")
    if not message or not message.strip():
        raise ValidationError("Progress update note is required.")

    with transaction.atomic():
        now = timezone.now()
        inv, _ = SecurityInvestigation.objects.get_or_create(
            cctv_request=cctv_req,
            defaults={
                "security_office": cctv_req.security_office,
                "lead_officer": officer_user,
                "started_at": now,
            },
        )
        if not inv.started_at:
            inv.started_at = now
        if new_status == CCTVRequest.Status.FOOTAGE_REVIEWED and not inv.footage_reviewed_at:
            inv.footage_reviewed_at = now
        if new_status in (
            CCTVRequest.Status.ITEM_FOUND,
            CCTVRequest.Status.ITEM_NOT_FOUND,
            CCTVRequest.Status.COMPLETED,
        ):
            inv.completed_at = now
        if findings_summary.strip():
            inv.findings_summary = findings_summary.strip()
        if internal_security_notes.strip():
            inv.internal_security_notes = internal_security_notes.strip()
        inv.lead_officer = inv.lead_officer or officer_user
        inv.outcome = new_status
        inv.save()

        cctv_req.status = new_status
        cctv_req.save(update_fields=["status", "updated_at"])

        InvestigationUpdate.objects.create(
            investigation=inv,
            author=officer_user,
            status_snapshot=new_status,
            message=message.strip(),
            is_visible_to_user=is_visible_to_user,
        )

        if new_status == CCTVRequest.Status.ITEM_FOUND:
            report = cctv_req.lost_report
            if report.status not in (LostReport.Status.RECOVERED, LostReport.Status.CLOSED):
                report.status = LostReport.Status.FOUND_BY_CCTV
                report.save(update_fields=["status", "updated_at"])

        event_type = (
            Notification.EventType.INVESTIGATION_COMPLETED
            if new_status in (CCTVRequest.Status.COMPLETED, CCTVRequest.Status.ITEM_FOUND, CCTVRequest.Status.ITEM_NOT_FOUND)
            else Notification.EventType.INVESTIGATION_UPDATE
        )
        if is_visible_to_user:
            notify_user(
                recipient=cctv_req.requester,
                campus=cctv_req.campus,
                event_type=event_type,
                title=f"CCTV Investigation Update ({cctv_req.request_reference})",
                message=f"Status: {cctv_req.get_status_display()}. {message.strip()[:160]}",
                link_url=reverse("reports:lost_detail", args=[cctv_req.lost_report.pk]),
            )

        record_audit(
            actor=officer_user,
            campus=cctv_req.campus,
            action="SECURITY_INVESTIGATION_UPDATED",
            target_model="CCTVRequest",
            target_id=cctv_req.pk,
            summary=f"Investigation {cctv_req.request_reference} updated to {new_status}",
            request=request,
        )
