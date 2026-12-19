from datetime import timedelta
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from apps.ao_management.models import AOOffice, AOOfficerProfile
from apps.audit.services import record_audit
from apps.handovers.models import Handover
from apps.notifications.models import Notification
from apps.notifications.services import notify_user
from apps.reports.models import FoundReport
from .models import ClaimHistory, OwnershipClaim


def get_responsible_ao_office_for_found(found_report: FoundReport):
    """Identify the active AO office responsible for a found item via custody desk matching or finder AO profile."""
    if not found_report or not found_report.campus_id:
        return None
    offices = list(
        AOOffice.objects.filter(campus_id=found_report.campus_id, is_active=True).order_by("id")
    )
    storage_lower = (found_report.current_storage_location or "").strip().lower()
    if storage_lower:
        for office in offices:
            if (
                (office.name and office.name.lower() in storage_lower)
                or (office.code and office.code.lower() in storage_lower)
            ):
                return office

    finder_profile = getattr(found_report.finder, "ao_profile", None) if found_report.finder_id else None
    if (
        finder_profile
        and finder_profile.is_active
        and finder_profile.ao_office
        and finder_profile.ao_office.is_active
        and finder_profile.ao_office.campus_id == found_report.campus_id
    ):
        return finder_profile.ao_office
    return None


def is_responsible_ao_officer(user, found_report: FoundReport) -> bool:
    if not user or not user.is_authenticated:
        return False
    if user.role != user.Role.AO_OFFICER or not user.campus_id or user.campus_id != found_report.campus_id:
        return False
    profile = getattr(user, "ao_profile", None)
    if not profile or not profile.is_active:
        return False
    office = get_responsible_ao_office_for_found(found_report)
    return bool(office and office.id == profile.ao_office_id)


def get_claims_for_ao_office(office: AOOffice):
    if not office:
        return []
    candidates = (
        OwnershipClaim.objects.filter(campus_id=office.campus_id)
        .filter(
            Q(found_report__current_storage_location__icontains=office.name)
            | Q(found_report__current_storage_location__icontains=office.code)
            | Q(found_report__finder__ao_profile__ao_office=office)
        )
        .select_related(
            "found_report",
            "found_report__finder",
            "found_report__category",
            "claimant",
            "lost_report",
            "campus",
            "handover",
        )
        .order_by("-created_at")
    )
    matched = []
    for claim in candidates:
        responsible = get_responsible_ao_office_for_found(claim.found_report)
        if responsible and responsible.id == office.id:
            matched.append(claim)
    return matched


def submit_ownership_claim(
    *,
    found_report: FoundReport,
    claimant,
    ownership_explanation: str,
    private_evidence: str,
    distinctive_features: str,
    lost_report=None,
    additional_notes: str = "",
    request=None,
):
    if claimant.campus_id != found_report.campus_id:
        raise PermissionDenied("You can only claim found items within your assigned campus.")
    if found_report.finder_id == claimant.id:
        raise ValidationError("You cannot submit an ownership claim on an item you reported as found.")
    if found_report.status in (
        FoundReport.Status.CLAIM_APPROVED,
        FoundReport.Status.HANDOVER_PENDING,
        FoundReport.Status.RECOVERED,
        FoundReport.Status.DISPUTED,
        FoundReport.Status.CLOSED,
    ):
        raise ValidationError(
            f"Claims cannot be submitted while this item is marked {found_report.get_status_display()}."
        )
    if OwnershipClaim.objects.filter(
        found_report=found_report,
        claimant=claimant,
        status__in=[
            OwnershipClaim.Status.PENDING,
            OwnershipClaim.Status.UNDER_REVIEW,
            OwnershipClaim.Status.APPROVED,
        ],
    ).exists():
        raise ValidationError("You already have an active ownership claim for this item.")

    if lost_report and (lost_report.reporter_id != claimant.id or lost_report.campus_id != found_report.campus_id):
        raise PermissionDenied("Invalid lost report linkage.")

    with transaction.atomic():
        claim = OwnershipClaim.objects.create(
            found_report=found_report,
            claimant=claimant,
            lost_report=lost_report,
            campus=found_report.campus,
            ownership_explanation=ownership_explanation.strip(),
            private_evidence=private_evidence.strip(),
            distinctive_features=distinctive_features.strip(),
            additional_notes=additional_notes.strip(),
            status=OwnershipClaim.Status.PENDING,
        )
        ClaimHistory.objects.create(
            claim=claim,
            actor=claimant,
            from_status="",
            to_status=OwnershipClaim.Status.PENDING,
            note="Ownership claim submitted for review.",
        )

        if found_report.status == FoundReport.Status.AVAILABLE:
            found_report.status = FoundReport.Status.CLAIM_PENDING
            found_report.save(update_fields=["status", "updated_at"])

        notified_ids = {found_report.finder_id}
        notify_user(
            recipient=found_report.finder,
            campus=found_report.campus,
            event_type=Notification.EventType.CLAIM_SUBMITTED,
            title=f"New Ownership Claim: {claim.claim_reference}",
            message=f"A campus member submitted an ownership claim for '{found_report.title}'.",
            link_url=reverse("claims:claim_detail", args=[claim.pk]),
        )

        responsible_office = get_responsible_ao_office_for_found(found_report)
        if responsible_office:
            ao_profiles = AOOfficerProfile.objects.filter(
                ao_office=responsible_office,
                is_active=True,
                user__is_active=True,
            ).select_related("user")
            for prof in ao_profiles:
                if prof.user_id not in notified_ids and prof.user_id != claimant.id:
                    notified_ids.add(prof.user_id)
                    notify_user(
                        recipient=prof.user,
                        campus=found_report.campus,
                        event_type=Notification.EventType.CLAIM_SUBMITTED,
                        title=f"AO Custody Claim: {claim.claim_reference}",
                        message=(
                            f"An ownership claim was submitted for '{found_report.title}' "
                            f"({found_report.reference_code}) at {responsible_office.name}."
                        ),
                        link_url=reverse("claims:claim_detail", args=[claim.pk]),
                    )

        record_audit(
            actor=claimant,
            campus=found_report.campus,
            action="CLAIM_SUBMITTED",
            target_model="OwnershipClaim",
            target_id=claim.pk,
            summary=f"Claim {claim.claim_reference} submitted for {found_report.reference_code}",
            request=request,
        )
        return claim


def can_review_claim(user, claim: OwnershipClaim) -> bool:
    if not user.is_authenticated:
        return False
    if user.is_superuser or user.role == user.Role.ADMIN:
        return True
    if user.campus_id != claim.campus_id or user.id == claim.claimant_id:
        return False
    if user.id == claim.found_report.finder_id:
        return True
    return is_responsible_ao_officer(user, claim.found_report)


def can_view_claim_evidence(user, claim: OwnershipClaim) -> bool:
    if not user.is_authenticated:
        return False
    if user.is_superuser or user.role == user.Role.ADMIN:
        return True
    if user.campus_id != claim.campus_id:
        return False
    if user.id in (claim.claimant_id, claim.found_report.finder_id):
        return True
    return is_responsible_ao_officer(user, claim.found_report)


def review_ownership_claim(
    *,
    claim: OwnershipClaim,
    reviewer,
    new_status: str,
    note: str = "",
    meeting_location: str = "",
    request=None,
):
    if not can_review_claim(reviewer, claim):
        raise PermissionDenied("You are not authorized to review this ownership claim.")

    valid_decisions = {
        OwnershipClaim.Status.UNDER_REVIEW,
        OwnershipClaim.Status.APPROVED,
        OwnershipClaim.Status.REJECTED,
        OwnershipClaim.Status.DISPUTED,
    }
    if new_status not in valid_decisions:
        raise ValidationError("Invalid claim review status.")
    if new_status in (OwnershipClaim.Status.REJECTED, OwnershipClaim.Status.DISPUTED) and not note.strip():
        raise ValidationError("A clear reason is required when rejecting or disputing a claim.")

    if claim.status == OwnershipClaim.Status.APPROVED:
        raise ValidationError("An approved claim cannot be reverted directly; resolve via handover dispute if needed.")
    if claim.status == OwnershipClaim.Status.WITHDRAWN:
        raise ValidationError("Withdrawn claims cannot be reviewed.")

    with transaction.atomic():
        found = FoundReport.objects.select_for_update().get(pk=claim.found_report_id)

        if new_status == OwnershipClaim.Status.APPROVED:
            if found.status in (
                FoundReport.Status.CLAIM_APPROVED,
                FoundReport.Status.HANDOVER_PENDING,
                FoundReport.Status.RECOVERED,
                FoundReport.Status.DISPUTED,
                FoundReport.Status.CLOSED,
            ):
                raise ValidationError(
                    f"Cannot approve claim because item status is already {found.get_status_display()}."
                )
            if (
                Handover.objects.filter(found_report=found).exists()
                or found.claims.filter(status=OwnershipClaim.Status.APPROVED).exclude(pk=claim.pk).exists()
            ):
                raise ValidationError("Another approved claim or handover already exists for this found item.")

        old_status = claim.status
        claim.status = new_status
        claim.reviewed_by = reviewer
        claim.reviewed_at = timezone.now()
        claim.review_reason = note.strip()
        claim.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_reason", "updated_at"])

        ClaimHistory.objects.create(
            claim=claim,
            actor=reviewer,
            from_status=old_status,
            to_status=new_status,
            note=note.strip() or f"Claim marked {claim.get_status_display()}",
        )

        if new_status == OwnershipClaim.Status.APPROVED:
            found.status = FoundReport.Status.HANDOVER_PENDING
            found.save(update_fields=["status", "updated_at"])

            # Close competing pending claims on the same item consistently
            competing_claims = found.claims.filter(
                status__in=[OwnershipClaim.Status.PENDING, OwnershipClaim.Status.UNDER_REVIEW]
            ).exclude(pk=claim.pk)
            for other_claim in competing_claims:
                other_old = other_claim.status
                other_claim.status = OwnershipClaim.Status.REJECTED
                other_claim.reviewed_by = reviewer
                other_claim.reviewed_at = timezone.now()
                other_claim.review_reason = "Another ownership claim for this item was verified and approved."
                other_claim.save(
                    update_fields=["status", "reviewed_by", "reviewed_at", "review_reason", "updated_at"]
                )
                ClaimHistory.objects.create(
                    claim=other_claim,
                    actor=reviewer,
                    from_status=other_old,
                    to_status=OwnershipClaim.Status.REJECTED,
                    note="Closed automatically after another ownership claim was approved.",
                )
                notify_user(
                    recipient=other_claim.claimant,
                    campus=found.campus,
                    event_type=Notification.EventType.CLAIM_REVIEWED,
                    title=f"Claim {other_claim.claim_reference}: Rejected",
                    message=f"Another claim for '{found.title}' was verified and approved for handover.",
                    link_url=reverse("claims:claim_detail", args=[other_claim.pk]),
                )

            # Create secure handover record (NEVER mark RECOVERED until both parties confirm!)
            handover, _ = Handover.objects.get_or_create(
                claim=claim,
                defaults={
                    "found_report": found,
                    "campus": found.campus,
                    "finder": found.finder,
                    "claimant": claim.claimant,
                    "code_expires_at": timezone.now() + timedelta(hours=72),
                    "meeting_location": meeting_location.strip() or found.current_storage_location,
                },
            )
            notify_user(
                recipient=claim.claimant,
                campus=found.campus,
                event_type=Notification.EventType.HANDOVER_SCHEDULED,
                title=f"Claim Approved — Handover Ready ({handover.handover_reference})",
                message=(
                    f"Your ownership claim for '{found.title}' was approved. Use your handover code "
                    f"at {handover.meeting_location} and confirm handover with the custodian."
                ),
                link_url=reverse("handovers:detail", args=[handover.pk]),
            )
            notify_user(
                recipient=found.finder,
                campus=found.campus,
                event_type=Notification.EventType.HANDOVER_SCHEDULED,
                title=f"Handover Initiated ({handover.handover_reference})",
                message=(
                    f"Claim {claim.claim_reference} was approved. Confirm handover using the secure verification code once returned."
                ),
                link_url=reverse("handovers:detail", args=[handover.pk]),
            )
        elif new_status == OwnershipClaim.Status.DISPUTED:
            found.status = FoundReport.Status.DISPUTED
            found.save(update_fields=["status", "updated_at"])
        elif new_status == OwnershipClaim.Status.REJECTED:
            other_active = found.claims.filter(
                status__in=[OwnershipClaim.Status.PENDING, OwnershipClaim.Status.UNDER_REVIEW]
            ).exists()
            if not other_active and found.status == FoundReport.Status.CLAIM_PENDING:
                found.status = FoundReport.Status.AVAILABLE
                found.save(update_fields=["status", "updated_at"])

        notify_user(
            recipient=claim.claimant,
            campus=found.campus,
            event_type=Notification.EventType.CLAIM_REVIEWED,
            title=f"Claim {claim.claim_reference}: {claim.get_status_display()}",
            message=note.strip() or f"Your claim for '{found.title}' is now {claim.get_status_display()}.",
            link_url=reverse("claims:claim_detail", args=[claim.pk]),
        )

        record_audit(
            actor=reviewer,
            campus=found.campus,
            action=f"CLAIM_{new_status}",
            target_model="OwnershipClaim",
            target_id=claim.pk,
            summary=f"Claim {claim.claim_reference} updated from {old_status} to {new_status}",
            request=request,
        )
