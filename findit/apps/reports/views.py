import json
import logging
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from apps.accounts.models import CampusMembership, CustomUser
from apps.accounts.permissions import enforce_campus_access, rate_limit, role_required
from apps.ao_management.models import AOAssignment, AOOffice, AOResponse
from apps.ao_management.services import distribute_lost_report, expire_overdue_assignments
from apps.audit.models import AuditLog
from apps.audit.services import record_audit
from apps.categories.models import Category
from apps.claims.models import OwnershipClaim
from apps.claims.services import is_responsible_ao_officer
from apps.handovers.models import Handover
from apps.locations.models import CampusLocation
from apps.messaging.models import ContactRequest, ConversationParticipant
from apps.notifications.models import Notification
from apps.security_management.models import CCTVRequest, SecurityOffice
from apps.security_management.services import evaluate_cctv_eligibility
from .forms import DisputeReportForm, FoundReportForm, LostReportForm
from .models import FoundReport, LostReport
from .services import (
    build_lost_report_timeline,
    compute_smart_matches_for_lost,
    evaluate_claim_eligibility,
    get_lost_report_next_action,
    notify_potential_matches_for_found,
)


logger = logging.getLogger(__name__)

AO_RESPONDED_STATUSES = [
    AOAssignment.Status.FOUND,
    AOAssignment.Status.NOT_FOUND,
    AOAssignment.Status.MORE_INFO,
]


def _with_ao_annotations(qs):
    return qs.annotate(
        ao_total_count=Count("ao_assignments", distinct=True),
        ao_responded_count=Count(
            "ao_assignments",
            filter=Q(ao_assignments__status__in=AO_RESPONDED_STATUSES),
            distinct=True,
        ),
        ao_found_count=Count(
            "ao_assignments",
            filter=Q(ao_assignments__status=AOAssignment.Status.FOUND),
            distinct=True,
        ),
        ao_pending_count=Count(
            "ao_assignments",
            filter=Q(ao_assignments__status=AOAssignment.Status.PENDING),
            distinct=True,
        ),
    ).order_by("-created_at")


def _resolve_authorized_campus(user):
    """Resolve the authenticated user's active campus from server-side records only."""
    if user.campus_id and user.campus and user.campus.is_active:
        rejected = CampusMembership.objects.filter(
            user=user,
            campus_id=user.campus_id,
            verification_status=CampusMembership.VerificationStatus.REJECTED,
        ).exists()
        if not rejected:
            return user.campus

    membership = (
        CampusMembership.objects.filter(user=user, campus__is_active=True)
        .exclude(verification_status=CampusMembership.VerificationStatus.REJECTED)
        .select_related("campus")
        .order_by("-created_at")
        .first()
    )
    if membership:
        if user.campus_id != membership.campus_id:
            user.campus = membership.campus
            user.save(update_fields=["campus", "updated_at"])
        return membership.campus
    return None


def _require_user_campus(request):
    campus = _resolve_authorized_campus(request.user)
    if not campus:
        messages.warning(
            request,
            "Please select an active campus in your profile before using campus portals.",
        )
        return None
    return campus


def _build_locations_json(campus):
    if not campus:
        return "{}"
    rows = CampusLocation.objects.filter(campus=campus, is_active=True).values(
        "id", "building_name", "floor_label", "room_or_area", "zone_name", "location_type"
    )
    data = {
        str(r["id"]): {
            "building": r["building_name"],
            "floor": r["floor_label"],
            "room": r["room_or_area"],
            "zone": r["zone_name"],
        }
        for r in rows
    }
    return json.dumps(data)


@role_required(CustomUser.Role.USER)
def user_dashboard(request):
    expire_overdue_assignments()
    user = request.user
    membership_notice = ""
    if not user.campus_id:
        membership_notice = (
            "Your account does not have a campus selected yet. Please update your campus in your profile "
            "to submit reports and browse campus items."
        )
    elif not CampusMembership.objects.filter(user=user, campus_id=user.campus_id).exists():
        membership_notice = (
            "Your campus membership record is missing for your selected campus. Visit your profile to submit "
            "or refresh your campus membership verification."
        )

    lost_qs = LostReport.objects.filter(reporter=user)
    found_qs = FoundReport.objects.filter(finder=user)

    my_assignments = AOAssignment.objects.filter(lost_report__reporter=user)
    cctv_qs = CCTVRequest.objects.filter(requester=user)
    claims_qs = OwnershipClaim.objects.filter(claimant=user).select_related("found_report", "campus")
    recovered_lost_ids = set(
        lost_qs.filter(status=LostReport.Status.RECOVERED).values_list("id", flat=True)
    )
    completed_handovers = Handover.objects.filter(
        Q(claimant=user) | Q(finder=user),
        status=Handover.Status.COMPLETED,
    ).select_related("claim")
    extra_handover_count = sum(
        1
        for h in completed_handovers
        if not h.claim.lost_report_id or h.claim.lost_report_id not in recovered_lost_ids
    )
    recovered_count = len(recovered_lost_ids) + extra_handover_count

    pending_handovers = Handover.objects.filter(
        Q(claimant=user) | Q(finder=user),
        status=Handover.Status.PENDING_CONFIRMATION,
    ).select_related("found_report", "claim")

    stats = {
        "total_lost": lost_qs.count(),
        "total_found": found_qs.count(),
        "active_reports": lost_qs.exclude(
            status__in=[LostReport.Status.RECOVERED, LostReport.Status.CLOSED]
        ).count(),
        "pending_ao": my_assignments.filter(status=AOAssignment.Status.PENDING).count(),
        "expired_ao": my_assignments.filter(status=AOAssignment.Status.EXPIRED).count(),
        "cctv_requests": cctv_qs.count(),
        "active_claims": claims_qs.filter(
            status__in=[
                OwnershipClaim.Status.PENDING,
                OwnershipClaim.Status.UNDER_REVIEW,
                OwnershipClaim.Status.APPROVED,
            ]
        ).count(),
        "recovered_items": recovered_count,
        "pending_handovers": pending_handovers.count(),
    }

    open_lost = list(
        _with_ao_annotations(
            lost_qs.exclude(
                status__in=[LostReport.Status.RECOVERED, LostReport.Status.CLOSED]
            )
            .select_related("category", "campus", "location")
            .prefetch_related("ao_assignments__ao_office", "ao_assignments__responses", "linked_claims")
        )[:6]
    )

    suggested_matches = []
    for lr in open_lost[:3]:
        matches_for_lr = compute_smart_matches_for_lost(lr, limit=2)
        for m in matches_for_lr:
            suggested_matches.append({"lost_report": lr, **m})
        lr_assignments = list(lr.ao_assignments.all())
        latest_resp = None
        all_resps = []
        for a in lr_assignments:
            all_resps.extend(a.responses.all())
        if all_resps:
            all_resps.sort(key=lambda r: r.created_at, reverse=True)
            latest_resp = all_resps[0]
        lr.latest_ao_response = latest_resp
        eligible_cctv, cctv_reason = evaluate_cctv_eligibility(lr, user)
        lr.next_action_info = get_lost_report_next_action(
            lr,
            assignments=lr_assignments,
            cctv_eligible=eligible_cctv,
            cctv_reason=cctv_reason,
            smart_matches=matches_for_lr,
            linked_claims=list(lr.linked_claims.all()),
        )

    for lr in open_lost[3:]:
        lr_assignments = list(lr.ao_assignments.all())
        all_resps = []
        for a in lr_assignments:
            all_resps.extend(a.responses.all())
        all_resps.sort(key=lambda r: r.created_at, reverse=True)
        lr.latest_ao_response = all_resps[0] if all_resps else None
        eligible_cctv, cctv_reason = evaluate_cctv_eligibility(lr, user)
        lr.next_action_info = get_lost_report_next_action(
            lr,
            assignments=lr_assignments,
            cctv_eligible=eligible_cctv,
            cctv_reason=cctv_reason,
            smart_matches=[],
            linked_claims=list(lr.linked_claims.all()),
        )

    recent_activity = AuditLog.objects.filter(actor=user).order_by("-created_at")[:6]
    incoming_claims = OwnershipClaim.objects.filter(
        found_report__finder=user,
        status__in=[OwnershipClaim.Status.PENDING, OwnershipClaim.Status.UNDER_REVIEW],
    ).select_related("found_report", "claimant")[:5]

    recent_claims = claims_qs.order_by("-created_at")[:5]
    my_found_reports = found_qs.select_related("category").order_by("-created_at")[:4]
    recent_notifications = Notification.objects.filter(recipient=user).order_by("-created_at")[:5]

    unread_messages_count = 0
    for cp in ConversationParticipant.objects.filter(user=user).select_related("conversation"):
        unread_messages_count += cp.conversation.messages.filter(is_read=False).exclude(sender=user).count()

    campus_ao_offices = (
        AOOffice.objects.filter(campus=user.campus, is_active=True).order_by("name")
        if user.campus_id
        else AOOffice.objects.none()
    )
    campus_security_offices = (
        SecurityOffice.objects.filter(campus=user.campus, is_active=True).order_by("name")
        if user.campus_id
        else SecurityOffice.objects.none()
    )

    return render(
        request,
        "user/dashboard.html",
        {
            "stats": stats,
            "recent_lost": open_lost,
            "my_found_reports": my_found_reports,
            "recent_claims": recent_claims,
            "pending_handovers": pending_handovers[:4],
            "suggested_matches": suggested_matches[:5],
            "recent_activity": recent_activity,
            "recent_dashboard_notifications": recent_notifications,
            "incoming_claims": incoming_claims,
            "unread_messages_count": unread_messages_count,
            "membership_notice": membership_notice,
            "campus_ao_offices": campus_ao_offices,
            "campus_security_offices": campus_security_offices,
        },
    )


@login_required
@rate_limit("lost_create", limit=10, window_seconds=60)
def lost_report_create(request):
    if request.method == "POST":
        campus = _resolve_authorized_campus(request.user)
        if not campus:
            form = LostReportForm(request.POST, request.FILES, campus=None)
            form.add_error(
                None,
                "Your account does not have an authorized campus selected. Please update your campus in your profile before submitting.",
            )
            messages.error(
                request,
                "Unable to submit: your account does not have an authorized campus membership.",
            )
            return render(
                request,
                "user/lost_report_form.html",
                {"form": form, "campus": None, "locations_json": "{}", "campus_ao_offices": []},
            )

        form = LostReportForm(request.POST, request.FILES, campus=campus)
        if form.is_valid():
            try:
                with transaction.atomic():
                    report = form.save(commit=False)
                    report.reporter = request.user
                    report.campus = campus
                    report.save()
                    assignments = distribute_lost_report(report, actor=request.user, request=request)
            except (ValidationError, IntegrityError) as exc:
                logger.exception(
                    "Lost report validation/integrity failure for user=%s campus=%s",
                    request.user.pk,
                    campus.pk,
                )
                form.add_error(None, f"Could not save your lost report: {exc}")
                messages.error(
                    request,
                    "Unable to save your lost item report. Please review your details and try again.",
                )
                return render(
                    request,
                    "user/lost_report_form.html",
                    {
                        "form": form,
                        "campus": campus,
                        "locations_json": _build_locations_json(campus),
                        "campus_ao_offices": AOOffice.objects.filter(campus=campus, is_active=True),
                    },
                )
            except Exception:
                logger.exception(
                    "Unexpected failure saving/distributing lost report for user=%s campus=%s",
                    request.user.pk,
                    campus.pk,
                )
                form.add_error(
                    None,
                    "An unexpected error occurred while saving or distributing your report to AO offices. Your entered data has been preserved—please try again.",
                )
                messages.error(
                    request,
                    "Your lost item report could not be saved or distributed. Please try again.",
                )
                return render(
                    request,
                    "user/lost_report_form.html",
                    {
                        "form": form,
                        "campus": campus,
                        "locations_json": _build_locations_json(campus),
                        "campus_ao_offices": AOOffice.objects.filter(campus=campus, is_active=True),
                    },
                )

            if assignments:
                messages.success(
                    request,
                    f"Lost report {report.reference_code} submitted and distributed to {len(assignments)} AO office(s).",
                )
            else:
                messages.warning(
                    request,
                    f"Lost report {report.reference_code} saved, but no active AO offices exist for {campus.name}.",
                )
            return redirect("reports:lost_detail", pk=report.pk)

        messages.error(request, "Please correct the highlighted fields below before submitting.")
        return render(
            request,
            "user/lost_report_form.html",
            {
                "form": form,
                "campus": campus,
                "locations_json": _build_locations_json(campus),
                "campus_ao_offices": AOOffice.objects.filter(campus=campus, is_active=True),
            },
        )

    campus = _require_user_campus(request)
    if not campus:
        return redirect("accounts:profile")
    form = LostReportForm(campus=campus)
    return render(
        request,
        "user/lost_report_form.html",
        {
            "form": form,
            "campus": campus,
            "locations_json": _build_locations_json(campus),
            "campus_ao_offices": AOOffice.objects.filter(campus=campus, is_active=True),
        },
    )


@login_required
def lost_report_list(request):
    expire_overdue_assignments()
    qs = _with_ao_annotations(
        LostReport.objects.filter(reporter=request.user).select_related("category", "campus", "location")
    )

    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()
    category_id = request.GET.get("category", "").strip()

    if q:
        qs = qs.filter(
            Q(reference_code__icontains=q)
            | Q(title__icontains=q)
            | Q(building__icontains=q)
            | Q(description__icontains=q)
        )
    if status:
        qs = qs.filter(status=status)
    if category_id.isdigit():
        qs = qs.filter(category_id=int(category_id))

    paginator = Paginator(qs, 10)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "user/lost_report_list.html",
        {
            "page_obj": page_obj,
            "categories": Category.objects.filter(is_active=True),
            "status_choices": LostReport.Status.choices,
            "filters": {"q": q, "status": status, "category": category_id},
        },
    )


def _build_lost_status_signature(report, *, assignments=None, cctv_requests=None, linked_claims=None):
    ao_items = (
        sorted(((a.id, a.status, a.updated_at) for a in assignments), key=lambda x: x[0])
        if assignments is not None
        else sorted(report.ao_assignments.values_list("id", "status", "updated_at"), key=lambda x: x[0])
    )
    cctv_items = (
        sorted(((c.id, c.status, c.updated_at) for c in cctv_requests), key=lambda x: x[0])
        if cctv_requests is not None
        else sorted(report.cctv_requests.values_list("id", "status", "updated_at"), key=lambda x: x[0])
    )
    claim_items = (
        sorted(((c.id, c.status, c.updated_at) for c in linked_claims), key=lambda x: x[0])
        if linked_claims is not None
        else sorted(report.linked_claims.values_list("id", "status", "updated_at"), key=lambda x: x[0])
    )
    return "|".join(
        [
            report.status,
            report.updated_at.isoformat(),
            ",".join(f"{pk_}:{st}:{dt.isoformat()}" for pk_, st, dt in ao_items),
            ",".join(f"{pk_}:{st}:{dt.isoformat()}" for pk_, st, dt in cctv_items),
            ",".join(f"{pk_}:{st}:{dt.isoformat()}" for pk_, st, dt in claim_items),
        ]
    )


@login_required
def lost_report_status_json(request, pk: int):
    expire_overdue_assignments()
    report = get_object_or_404(LostReport, pk=pk)
    enforce_campus_access(request.user, report.campus_id)
    if report.reporter_id != request.user.id and not request.user.is_portal_admin:
        raise PermissionDenied("You can only view your own lost item reports.")

    assignments = list(report.ao_assignments.order_by("id"))
    cctv_requests = list(report.cctv_requests.order_by("id"))
    linked_claims = list(report.linked_claims.order_by("id"))
    signature = _build_lost_status_signature(
        report,
        assignments=assignments,
        cctv_requests=cctv_requests,
        linked_claims=linked_claims,
    )
    return JsonResponse(
        {
            "reference_code": report.reference_code,
            "status": report.status,
            "status_display": report.get_status_display(),
            "updated_at": report.updated_at.isoformat(),
            "ao_statuses": [a.status for a in assignments],
            "cctv_statuses": [c.status for c in cctv_requests],
            "claim_statuses": [c.status for c in linked_claims],
            "signature": signature,
        }
    )


@login_required
def lost_report_detail(request, pk: int):
    expire_overdue_assignments()
    report = get_object_or_404(
        LostReport.objects.select_related("campus", "category", "location", "reporter"),
        pk=pk,
    )
    enforce_campus_access(request.user, report.campus_id)

    if report.reporter_id != request.user.id and not request.user.is_portal_admin:
        raise PermissionDenied("You can only view your own lost item reports.")

    assignments = list(
        report.ao_assignments.select_related("ao_office", "responding_officer")
        .prefetch_related("responses__officer")
        .order_by("ao_office__name")
    )
    all_ao_responses = list(
        AOResponse.objects.filter(assignment__lost_report=report)
        .select_related("assignment__ao_office", "officer")
        .order_by("-created_at")
    )
    cctv_eligible, cctv_reason = evaluate_cctv_eligibility(report, request.user)
    cctv_requests = list(
        report.cctv_requests.select_related("security_office", "reviewed_by")
        .prefetch_related("investigation__updates__author")
        .order_by("-created_at")
    )
    linked_claims = list(
        report.linked_claims.select_related("found_report", "claimant", "reviewed_by")
        .prefetch_related("history__actor")
        .order_by("-created_at")
    )
    smart_matches = compute_smart_matches_for_lost(report, limit=6)
    timeline = build_lost_report_timeline(
        report,
        assignments=assignments,
        cctv_requests=cctv_requests,
        linked_claims=linked_claims,
    )
    next_action = get_lost_report_next_action(
        report,
        assignments=assignments,
        cctv_eligible=cctv_eligible,
        cctv_reason=cctv_reason,
        smart_matches=smart_matches,
        linked_claims=linked_claims,
    )
    campus_security_offices = SecurityOffice.objects.filter(campus=report.campus, is_active=True)
    status_signature = _build_lost_status_signature(
        report,
        assignments=assignments,
        cctv_requests=cctv_requests,
        linked_claims=linked_claims,
    )

    return render(
        request,
        "user/lost_report_detail.html",
        {
            "report": report,
            "assignments": assignments,
            "all_ao_responses": all_ao_responses,
            "cctv_eligible": cctv_eligible,
            "cctv_reason": cctv_reason,
            "cctv_requests": cctv_requests,
            "linked_claims": linked_claims,
            "smart_matches": smart_matches,
            "timeline": timeline,
            "next_action": next_action,
            "campus_security_offices": campus_security_offices,
            "status_signature": status_signature,
        },
    )


@login_required
@rate_limit("found_create", limit=10, window_seconds=60)
def found_report_create(request):
    if request.method == "POST":
        campus = _resolve_authorized_campus(request.user)
        if not campus:
            form = FoundReportForm(request.POST, request.FILES, campus=None)
            form.add_error(
                None,
                "Your account does not have an authorized campus selected. Please update your campus in your profile before publishing.",
            )
            messages.error(
                request,
                "Unable to publish: your account does not have an authorized campus membership.",
            )
            return render(
                request,
                "user/found_report_form.html",
                {"form": form, "campus": None, "locations_json": "{}"},
            )

        form = FoundReportForm(request.POST, request.FILES, campus=campus)
        if form.is_valid():
            try:
                with transaction.atomic():
                    report = form.save(commit=False)
                    report.finder = request.user
                    report.campus = campus
                    report.save()
                    notified_count = 0
                    try:
                        with transaction.atomic():
                            notified_count = notify_potential_matches_for_found(report)
                    except Exception:
                        logger.exception(
                            "Failed sending match notifications for found report=%s",
                            report.pk,
                        )
                    record_audit(
                        actor=request.user,
                        campus=campus,
                        action="FOUND_REPORT_CREATED",
                        target_model="FoundReport",
                        target_id=report.pk,
                        summary=f"Created found item report {report.reference_code}",
                        request=request,
                    )
            except (ValidationError, IntegrityError) as exc:
                logger.exception(
                    "Found report validation/integrity failure for user=%s campus=%s",
                    request.user.pk,
                    campus.pk,
                )
                form.add_error(None, f"Could not publish your found report: {exc}")
                messages.error(
                    request,
                    "Unable to publish your found item report. Please review your details and try again.",
                )
                return render(
                    request,
                    "user/found_report_form.html",
                    {
                        "form": form,
                        "campus": campus,
                        "locations_json": _build_locations_json(campus),
                    },
                )

            messages.success(
                request,
                f"Found item {report.reference_code} published. {notified_count} potential owner match notification(s) sent.",
            )
            return redirect("reports:found_detail", pk=report.pk)
        messages.error(request, "Please correct the highlighted fields below before publishing.")
        return render(
            request,
            "user/found_report_form.html",
            {
                "form": form,
                "campus": campus,
                "locations_json": _build_locations_json(campus),
            },
        )

    campus = _require_user_campus(request)
    if not campus:
        return redirect("accounts:profile")
    form = FoundReportForm(campus=campus)
    return render(
        request,
        "user/found_report_form.html",
        {
            "form": form,
            "campus": campus,
            "locations_json": _build_locations_json(campus),
        },
    )


@login_required
def found_report_list(request):
    user = request.user
    if user.is_portal_admin:
        qs = FoundReport.objects.all()
        locations_qs = CampusLocation.objects.filter(is_active=True)
    else:
        campus = _require_user_campus(request)
        if not campus:
            return redirect("accounts:profile")
        qs = FoundReport.objects.filter(campus=campus)
        locations_qs = CampusLocation.objects.filter(campus=campus, is_active=True)

    qs = qs.select_related("category", "campus", "location")

    q = request.GET.get("q", "").strip()
    category_id = request.GET.get("category", "").strip()
    location_id = request.GET.get("location", "").strip()
    status = request.GET.get("status", "").strip()
    building = request.GET.get("building", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()
    sort = request.GET.get("sort", "-created_at")

    if q:
        qs = qs.filter(
            Q(reference_code__icontains=q)
            | Q(title__icontains=q)
            | Q(description__icontains=q)
            | Q(color__icontains=q)
            | Q(brand__icontains=q)
            | Q(building__icontains=q)
            | Q(specific_location__icontains=q)
        )
    if category_id.isdigit():
        qs = qs.filter(category_id=int(category_id))
    if location_id.isdigit():
        qs = qs.filter(location_id=int(location_id))
    if status:
        qs = qs.filter(status=status)
    if building:
        qs = qs.filter(Q(building__icontains=building) | Q(specific_location__icontains=building))
    if date_from:
        qs = qs.filter(found_date__gte=date_from)
    if date_to:
        qs = qs.filter(found_date__lte=date_to)

    allowed_sorts = {"-created_at", "created_at", "-found_date", "found_date", "title"}
    if sort not in allowed_sorts:
        sort = "-created_at"
    qs = qs.order_by(sort)

    paginator = Paginator(qs, 12)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "user/found_report_list.html",
        {
            "page_obj": page_obj,
            "categories": Category.objects.filter(is_active=True),
            "locations": locations_qs.order_by("location_type", "building_name"),
            "status_choices": FoundReport.Status.choices,
            "filters": {
                "q": q,
                "category": category_id,
                "location": location_id,
                "status": status,
                "building": building,
                "date_from": date_from,
                "date_to": date_to,
                "sort": sort,
            },
        },
    )


@login_required
def found_report_detail(request, pk: int):
    found = get_object_or_404(
        FoundReport.objects.select_related("campus", "category", "location", "finder"),
        pk=pk,
    )
    enforce_campus_access(request.user, found.campus_id)

    is_finder = found.finder_id == request.user.id
    can_manage_claims = is_finder or is_responsible_ao_officer(request.user, found) or request.user.is_portal_admin
    user_claim = OwnershipClaim.objects.filter(
        found_report=found,
        claimant=request.user,
        status__in=[
            OwnershipClaim.Status.PENDING,
            OwnershipClaim.Status.UNDER_REVIEW,
            OwnershipClaim.Status.APPROVED,
        ],
    ).first()
    past_user_claim = (
        None
        if user_claim
        else OwnershipClaim.objects.filter(found_report=found, claimant=request.user)
        .order_by("-created_at")
        .first()
    )
    claim_eligibility = evaluate_claim_eligibility(found, request.user)
    finder_claims = (
        found.claims.select_related("claimant").order_by("-created_at")
        if can_manage_claims
        else None
    )
    existing_contact_req = ContactRequest.objects.filter(
        requester=request.user,
        recipient=found.finder,
        found_report=found,
    ).first()
    campus_ao_offices = AOOffice.objects.filter(campus=found.campus, is_active=True).order_by("name")
    custody_office = None
    storage_lower = (found.current_storage_location or "").lower()
    for office in campus_ao_offices:
        if office.name.lower() in storage_lower or office.code.lower() in storage_lower:
            custody_office = office
            break

    return render(
        request,
        "user/found_report_detail.html",
        {
            "found": found,
            "is_finder": is_finder,
            "can_manage_claims": can_manage_claims,
            "user_claim": user_claim,
            "past_user_claim": past_user_claim,
            "claim_eligibility": claim_eligibility,
            "finder_claims": finder_claims,
            "existing_contact_req": existing_contact_req,
            "custody_office": custody_office,
            "campus_ao_offices": campus_ao_offices,
        },
    )


@login_required
def suggested_matches_view(request):
    open_lost = LostReport.objects.filter(
        reporter=request.user,
    ).exclude(status__in=[LostReport.Status.RECOVERED, LostReport.Status.CLOSED]).select_related("category", "campus")

    groups = []
    for report in open_lost:
        matches = compute_smart_matches_for_lost(report, limit=6)
        groups.append({"lost_report": report, "matches": matches})

    return render(request, "user/suggested_matches.html", {"match_groups": groups})


@login_required
def recovery_history_view(request):
    handovers = Handover.objects.filter(
        Q(claimant=request.user) | Q(finder=request.user)
    ).select_related("found_report", "claim", "campus", "finder", "claimant").order_by("-created_at")

    recovered_lost = LostReport.objects.filter(
        reporter=request.user,
        status__in=[LostReport.Status.RECOVERED, LostReport.Status.FOUND_BY_AO, LostReport.Status.FOUND_BY_CCTV],
    ).order_by("-updated_at")

    return render(
        request,
        "user/recovery_history.html",
        {"handovers": handovers, "recovered_lost": recovered_lost},
    )


@login_required
def submit_dispute_view(request):
    campus = _require_user_campus(request)
    if not campus:
        return redirect("accounts:profile")

    initial = {}
    if request.GET.get("target_type"):
        initial["target_type"] = request.GET.get("target_type")
    if request.GET.get("target_id"):
        initial["target_id"] = request.GET.get("target_id")

    if request.method == "POST":
        form = DisputeReportForm(request.POST)
        if form.is_valid():
            dispute = form.save(commit=False)
            dispute.reporter = request.user
            dispute.campus = campus
            dispute.save()
            record_audit(
                actor=request.user,
                campus=campus,
                action="DISPUTE_SUBMITTED",
                target_model="DisputeReport",
                target_id=dispute.pk,
                summary=f"Dispute filed on {dispute.target_type} #{dispute.target_id}",
                request=request,
            )
            messages.success(request, "Your dispute or safety report has been submitted to campus administrators.")
            return redirect("reports:user_dashboard")
    else:
        form = DisputeReportForm(initial=initial)

    return render(request, "user/dispute_form.html", {"form": form})
