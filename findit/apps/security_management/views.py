from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from apps.accounts.models import CustomUser
from apps.accounts.permissions import enforce_campus_access, rate_limit, role_required
from apps.reports.models import LostReport
from .forms import CCTVRequestCreateForm, CCTVReviewForm, InvestigationProgressForm
from .models import CCTVRequest, InvestigationUpdate
from .services import (
    add_investigation_progress,
    create_cctv_request,
    evaluate_cctv_eligibility,
    review_cctv_request,
)


def _get_security_profile(user):
    profile = getattr(user, "security_profile", None)
    if not profile or not profile.is_active:
        raise PermissionDenied("Active Security Officer profile required.")
    return profile


@login_required
@rate_limit("cctv_request", limit=8, window_seconds=60)
def user_request_cctv(request, lost_pk: int):
    lost_report = get_object_or_404(LostReport.objects.select_related("campus", "category"), pk=lost_pk)
    enforce_campus_access(request.user, lost_report.campus_id)

    eligible, reason = evaluate_cctv_eligibility(lost_report, request.user)
    if not eligible:
        messages.error(request, reason)
        return redirect("reports:lost_detail", pk=lost_report.pk)

    if request.method == "POST":
        form = CCTVRequestCreateForm(request.POST, campus=lost_report.campus)
        if form.is_valid():
            try:
                create_cctv_request(
                    lost_report=lost_report,
                    requester=request.user,
                    security_office=form.cleaned_data["security_office"],
                    cctv_location=form.cleaned_data["cctv_location"],
                    time_range_start=form.cleaned_data["time_range_start"],
                    time_range_end=form.cleaned_data["time_range_end"],
                    explanation=form.cleaned_data["explanation"],
                    request=request,
                )
                messages.success(request, "CCTV investigation request submitted to campus security.")
                return redirect("reports:lost_detail", pk=lost_report.pk)
            except ValidationError as exc:
                messages.error(request, str(exc))
    else:
        form = CCTVRequestCreateForm(
            campus=lost_report.campus,
            initial={"cctv_location": f"{lost_report.building} — {lost_report.specific_location}"},
        )

    return render(
        request,
        "user/cctv_request_form.html",
        {"lost_report": lost_report, "form": form},
    )


@login_required
def user_cctv_list(request):
    qs = CCTVRequest.objects.filter(requester=request.user).select_related(
        "lost_report", "security_office", "campus"
    ).prefetch_related("investigation__updates")
    paginator = Paginator(qs, 10)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(request, "user/cctv_list.html", {"page_obj": page_obj})


@role_required(CustomUser.Role.SECURITY_OFFICER)
def security_dashboard(request):
    profile = _get_security_profile(request.user)
    office = profile.security_office

    qs = CCTVRequest.objects.filter(
        security_office=office,
        campus=office.campus,
    ).select_related("lost_report", "lost_report__category", "requester")

    active_statuses = [
        CCTVRequest.Status.ACCEPTED,
        CCTVRequest.Status.IN_PROGRESS,
        CCTVRequest.Status.FOOTAGE_REVIEWED,
    ]
    completed_statuses = [
        CCTVRequest.Status.ITEM_FOUND,
        CCTVRequest.Status.ITEM_NOT_FOUND,
        CCTVRequest.Status.COMPLETED,
    ]

    stats = {
        "total": qs.count(),
        "pending_review": qs.filter(status=CCTVRequest.Status.PENDING_REVIEW).count(),
        "accepted": qs.filter(status=CCTVRequest.Status.ACCEPTED).count(),
        "rejected": qs.filter(status=CCTVRequest.Status.REJECTED).count(),
        "active_investigations": qs.filter(status__in=active_statuses).count(),
        "completed": qs.filter(status__in=completed_statuses).count(),
    }

    pending_requests = qs.filter(status=CCTVRequest.Status.PENDING_REVIEW).order_by("created_at")[:8]
    active_cases = qs.filter(status__in=active_statuses).order_by("-updated_at")[:6]
    rejected_requests = qs.filter(status=CCTVRequest.Status.REJECTED).order_by("-reviewed_at")[:4]
    recent_updates = (
        InvestigationUpdate.objects.filter(investigation__security_office=office)
        .select_related("investigation__cctv_request", "investigation__cctv_request__lost_report", "author")
        .order_by("-created_at")[:6]
    )
    eligible_campus_reports = (
        LostReport.objects.filter(
            campus=office.campus,
            status=LostReport.Status.AO_EXPIRED,
        )
        .exclude(
            cctv_requests__status__in=[
                CCTVRequest.Status.PENDING_REVIEW,
                *active_statuses,
            ]
        )
        .select_related("category")
        .order_by("-updated_at")[:5]
    )

    return render(
        request,
        "security/dashboard.html",
        {
            "office": office,
            "profile": profile,
            "stats": stats,
            "pending_requests": pending_requests,
            "active_cases": active_cases,
            "rejected_requests": rejected_requests,
            "recent_updates": recent_updates,
            "eligible_campus_reports": eligible_campus_reports,
        },
    )


@role_required(CustomUser.Role.SECURITY_OFFICER)
def cctv_request_list(request):
    profile = _get_security_profile(request.user)
    office = profile.security_office

    base_qs = CCTVRequest.objects.filter(
        security_office=office,
        campus=office.campus,
    ).select_related("lost_report", "requester", "reviewed_by")

    active_statuses = [
        CCTVRequest.Status.ACCEPTED,
        CCTVRequest.Status.IN_PROGRESS,
        CCTVRequest.Status.FOOTAGE_REVIEWED,
    ]
    completed_statuses = [
        CCTVRequest.Status.ITEM_FOUND,
        CCTVRequest.Status.ITEM_NOT_FOUND,
        CCTVRequest.Status.COMPLETED,
    ]

    quick_counts = {
        "all": base_qs.count(),
        "pending_review": base_qs.filter(status=CCTVRequest.Status.PENDING_REVIEW).count(),
        "active": base_qs.filter(status__in=active_statuses).count(),
        "completed": base_qs.filter(status__in=completed_statuses).count(),
        "rejected": base_qs.filter(status=CCTVRequest.Status.REJECTED).count(),
    }

    qs = base_qs
    status = request.GET.get("status", "").strip()
    location_q = request.GET.get("location", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    q = request.GET.get("q", "").strip()

    if status == "ACTIVE":
        qs = qs.filter(status__in=active_statuses)
    elif status == "COMPLETED_GROUP":
        qs = qs.filter(status__in=completed_statuses)
    elif status:
        qs = qs.filter(status=status)

    if location_q:
        qs = qs.filter(cctv_location__icontains=location_q)
    if date_from:
        qs = qs.filter(created_at__date__gte=date_from)
    if q:
        qs = qs.filter(
            Q(request_reference__icontains=q)
            | Q(lost_report__reference_code__icontains=q)
            | Q(lost_report__title__icontains=q)
        )

    paginator = Paginator(qs.order_by("-created_at"), 12)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "security/request_list.html",
        {
            "office": office,
            "page_obj": page_obj,
            "quick_counts": quick_counts,
            "status_choices": CCTVRequest.Status.choices,
            "filters": {"status": status, "location": location_q, "date_from": date_from, "q": q},
        },
    )


@role_required(CustomUser.Role.SECURITY_OFFICER)
def cctv_request_detail(request, pk: int):
    profile = _get_security_profile(request.user)
    cctv_req = get_object_or_404(
        CCTVRequest.objects.select_related(
            "lost_report",
            "lost_report__category",
            "lost_report__campus",
            "lost_report__location",
            "requester",
            "security_office",
            "reviewed_by",
        ),
        pk=pk,
    )
    if cctv_req.security_office_id != profile.security_office_id or cctv_req.campus_id != profile.security_office.campus_id:
        raise PermissionDenied("You cannot access CCTV requests outside your assigned security office.")

    review_form = CCTVReviewForm()
    progress_form = InvestigationProgressForm(
        initial={
            "new_status": CCTVRequest.Status.IN_PROGRESS
            if cctv_req.status == CCTVRequest.Status.ACCEPTED
            else cctv_req.status
        }
    )

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "review":
            review_form = CCTVReviewForm(request.POST)
            if review_form.is_valid():
                try:
                    review_cctv_request(
                        cctv_req=cctv_req,
                        officer_user=request.user,
                        decision=review_form.cleaned_data["decision"],
                        rejection_reason=review_form.cleaned_data["rejection_reason"],
                        request=request,
                    )
                    messages.success(request, f"CCTV request {cctv_req.request_reference} updated.")
                    return redirect("security_management:request_detail", pk=cctv_req.pk)
                except (ValidationError, PermissionDenied) as exc:
                    messages.error(request, str(exc))
        elif action == "progress":
            progress_form = InvestigationProgressForm(request.POST)
            if progress_form.is_valid():
                try:
                    add_investigation_progress(
                        cctv_req=cctv_req,
                        officer_user=request.user,
                        new_status=progress_form.cleaned_data["new_status"],
                        message=progress_form.cleaned_data["message"],
                        findings_summary=progress_form.cleaned_data["findings_summary"],
                        internal_security_notes=progress_form.cleaned_data["internal_security_notes"],
                        is_visible_to_user=progress_form.cleaned_data["is_visible_to_user"],
                        request=request,
                    )
                    messages.success(request, "Investigation update recorded.")
                    return redirect("security_management:request_detail", pk=cctv_req.pk)
                except (ValidationError, PermissionDenied) as exc:
                    messages.error(request, str(exc))

    investigation = getattr(cctv_req, "investigation", None)
    updates = investigation.updates.select_related("author").order_by("-created_at") if investigation else []

    return render(
        request,
        "security/request_detail.html",
        {
            "office": profile.security_office,
            "cctv_req": cctv_req,
            "investigation": investigation,
            "updates": updates,
            "review_form": review_form,
            "progress_form": progress_form,
        },
    )


@role_required(CustomUser.Role.SECURITY_OFFICER)
def investigation_history(request):
    profile = _get_security_profile(request.user)
    qs = CCTVRequest.objects.filter(
        security_office=profile.security_office,
        campus=profile.security_office.campus,
    ).exclude(status=CCTVRequest.Status.PENDING_REVIEW).select_related("lost_report", "requester", "reviewed_by").order_by("-updated_at")

    paginator = Paginator(qs, 15)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(
        request,
        "security/history.html",
        {"office": profile.security_office, "page_obj": page_obj},
    )
