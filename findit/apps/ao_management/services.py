import logging
from datetime import timedelta
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from apps.audit.services import record_audit
from apps.notifications.models import Notification
from apps.notifications.services import notify_user
from apps.reports.models import LostReport
from .models import AOAssignment, AOOffice, AOOfficerProfile, AOResponse

logger = logging.getLogger(__name__)


def _safe_notify(**kwargs) -> bool:
    """Create an optional notification inside its own savepoint so delivery failures never roll back core records."""
    try:
        with transaction.atomic():
            notify_user(**kwargs)
        return True
    except Exception:
        logger.exception("Optional notification failed for event=%s", kwargs.get("event_type"))
        return False


def _safe_audit(**kwargs):
    try:
        with transaction.atomic():
            record_audit(**kwargs)
    except Exception:
        logger.exception("Audit logging failed for action=%s", kwargs.get("action"))


def distribute_lost_report(lost_report: LostReport, actor=None, request=None):
    now = timezone.now()
    deadline = now + timedelta(hours=24)
    pending_officer_notifications = []

    with transaction.atomic():
        active_offices = list(
            AOOffice.objects.filter(campus=lost_report.campus, is_active=True).order_by("name")
        )
        if not active_offices:
            warning_msg = (
                f"No active Administrative Offices are configured for {lost_report.campus.name}. "
                "The report was saved, and campus administrators have been alerted."
            )
            lost_report.distribution_warning = warning_msg
            lost_report.save(update_fields=["distribution_warning", "updated_at"])
            _safe_audit(
                actor=actor or lost_report.reporter,
                campus=lost_report.campus,
                action="AO_DISTRIBUTION_WARNING",
                target_model="LostReport",
                target_id=lost_report.pk,
                summary=f"Distribution warning for {lost_report.reference_code}: no active AO offices",
                request=request,
            )
            return []

        created_assignments = []
        for office in active_offices:
            assignment, created = AOAssignment.objects.get_or_create(
                lost_report=lost_report,
                ao_office=office,
                defaults={
                    "assigned_at": now,
                    "deadline_at": deadline,
                    "status": AOAssignment.Status.PENDING,
                },
            )
            if created:
                officers = list(
                    AOOfficerProfile.objects.filter(
                        ao_office=office,
                        is_active=True,
                        user__is_active=True,
                    ).select_related("user")
                )
                pending_officer_notifications.append((assignment, officers))
                created_assignments.append(assignment)

        if lost_report.status == LostReport.Status.OPEN:
            lost_report.status = LostReport.Status.AO_INVESTIGATING
            lost_report.save(update_fields=["status", "updated_at"])

    # Dispatch optional notifications & audit outside the core assignment transaction/savepoints
    for assignment, officers in pending_officer_notifications:
        all_sent = True
        for profile in officers:
            ok = _safe_notify(
                recipient=profile.user,
                campus=lost_report.campus,
                event_type=Notification.EventType.AO_REPORT_DISTRIBUTED,
                title=f"New Lost Item Report: {lost_report.reference_code}",
                message=(
                    f"Lost item '{lost_report.title}' reported near {lost_report.building}. "
                    f"Please investigate and respond within 24 hours."
                ),
                link_url=reverse("ao_management:assignment_detail", args=[assignment.pk]),
            )
            if not ok:
                all_sent = False
        if all_sent:
            assignment.notification_sent = True
            assignment.notification_sent_at = timezone.now()
            assignment.save(update_fields=["notification_sent", "notification_sent_at", "updated_at"])

    if created_assignments:
        _safe_notify(
            recipient=lost_report.reporter,
            campus=lost_report.campus,
            event_type=Notification.EventType.LOST_REPORT_SUBMITTED,
            title=f"Report {lost_report.reference_code} Distributed to {len(active_offices)} AO Office(s)",
            message=(
                f"Your lost item report '{lost_report.title}' has been distributed to "
                f"{len(active_offices)} active AO office(s) at {lost_report.campus.name} with a 24-hour response window."
            ),
            link_url=reverse("reports:lost_detail", args=[lost_report.pk]),
        )
        _safe_audit(
            actor=actor or lost_report.reporter,
            campus=lost_report.campus,
            action="AO_REPORT_DISTRIBUTED",
            target_model="LostReport",
            target_id=lost_report.pk,
            summary=f"Distributed {lost_report.reference_code} to {len(created_assignments)} AO offices",
            metadata={"office_codes": [a.ao_office.code for a in created_assignments]},
            request=request,
        )

    return created_assignments


def expire_overdue_assignments(now=None) -> int:
    current_time = now or timezone.now()
    expired_count = 0

    with transaction.atomic():
        overdue_qs = (
            AOAssignment.objects.select_for_update()
            .select_related("lost_report", "lost_report__reporter", "lost_report__campus", "ao_office")
            .filter(
                status=AOAssignment.Status.PENDING,
                deadline_at__lte=current_time,
            )
        )
        affected_reports = set()
        for assignment in overdue_qs:
            assignment.status = AOAssignment.Status.EXPIRED
            assignment.save(update_fields=["status", "updated_at"])
            expired_count += 1
            affected_reports.add(assignment.lost_report)

            notify_user(
                recipient=assignment.lost_report.reporter,
                campus=assignment.lost_report.campus,
                event_type=Notification.EventType.AO_DEADLINE_EXPIRED,
                title=f"24h AO Deadline Expired: {assignment.ao_office.name}",
                message=(
                    f"The 24-hour response deadline expired for {assignment.ao_office.name} on report "
                    f"{assignment.lost_report.reference_code} ({assignment.lost_report.title})."
                ),
                link_url=reverse("reports:lost_detail", args=[assignment.lost_report.pk]),
            )

            record_audit(
                campus=assignment.lost_report.campus,
                action="AO_ASSIGNMENT_EXPIRED",
                target_model="AOAssignment",
                target_id=assignment.pk,
                summary=f"Assignment expired for {assignment.lost_report.reference_code} at {assignment.ao_office.code}",
            )

        for report in affected_reports:
            assignments = list(report.ao_assignments.all())
            has_pending = any(a.status == AOAssignment.Status.PENDING for a in assignments)
            has_found = any(a.status == AOAssignment.Status.FOUND for a in assignments)
            if not has_pending and not has_found and report.status in (
                LostReport.Status.OPEN,
                LostReport.Status.AO_INVESTIGATING,
            ):
                report.status = LostReport.Status.AO_EXPIRED
                report.save(update_fields=["status", "updated_at"])

    return expired_count


def submit_ao_response(
    *,
    assignment: AOAssignment,
    officer_user,
    status: str,
    remarks: str,
    storage_note: str = "",
    request=None,
):
    profile = getattr(officer_user, "ao_profile", None)
    if not profile or not profile.is_active:
        raise PermissionDenied("Active AO Officer profile required.")
    if profile.ao_office_id != assignment.ao_office_id:
        raise PermissionDenied("You cannot respond on behalf of another AO office.")
    if officer_user.campus_id != assignment.ao_office.campus_id:
        raise PermissionDenied("Campus mismatch on AO response.")

    allowed_statuses = {
        AOAssignment.Status.FOUND,
        AOAssignment.Status.NOT_FOUND,
        AOAssignment.Status.MORE_INFO,
    }
    if status not in allowed_statuses:
        raise ValidationError("Invalid AO response status.")
    if not remarks or not remarks.strip():
        raise ValidationError("Investigation remarks are required.")

    with transaction.atomic():
        now = timezone.now()
        assignment.status = status
        assignment.responding_officer = officer_user
        assignment.responded_at = now
        assignment.latest_remarks = remarks.strip()
        assignment.save(
            update_fields=[
                "status",
                "responding_officer",
                "responded_at",
                "latest_remarks",
                "updated_at",
            ]
        )

        response_obj = AOResponse.objects.create(
            assignment=assignment,
            officer=officer_user,
            status=status,
            remarks=remarks.strip(),
            storage_note=storage_note.strip(),
        )

        report = assignment.lost_report
        if status == AOAssignment.Status.FOUND and report.status not in (
            LostReport.Status.RECOVERED,
            LostReport.Status.CLOSED,
        ):
            report.status = LostReport.Status.FOUND_BY_AO
            report.save(update_fields=["status", "updated_at"])
        elif report.status in (LostReport.Status.OPEN, LostReport.Status.AO_INVESTIGATING):
            remaining = list(report.ao_assignments.all())
            has_pending = any(a.status == AOAssignment.Status.PENDING for a in remaining)
            has_found = any(a.status == AOAssignment.Status.FOUND for a in remaining)
            if not has_pending and not has_found:
                report.status = LostReport.Status.AO_EXPIRED
                report.save(update_fields=["status", "updated_at"])

        notify_user(
            recipient=report.reporter,
            campus=report.campus,
            event_type=Notification.EventType.AO_RESPONSE_RECEIVED,
            title=f"AO Response from {assignment.ao_office.name}: {assignment.get_status_display()}",
            message=(
                f"{assignment.ao_office.name} updated report {report.reference_code} to "
                f"'{assignment.get_status_display()}'. Remarks: {remarks.strip()[:140]}"
            ),
            link_url=reverse("reports:lost_detail", args=[report.pk]),
        )

        record_audit(
            actor=officer_user,
            campus=report.campus,
            action="AO_RESPONSE_SUBMITTED",
            target_model="AOAssignment",
            target_id=assignment.pk,
            summary=f"{assignment.ao_office.code} responded {status} on {report.reference_code}",
            request=request,
        )
        return response_obj
