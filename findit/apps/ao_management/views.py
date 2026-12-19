from datetime import timedelta
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from apps.accounts.models import CustomUser
from apps.accounts.permissions import role_required
from apps.categories.models import Category
from apps.claims.models import OwnershipClaim
from apps.claims.services import get_claims_for_ao_office
from .forms import AOResponseForm
from .models import AOAssignment, AOResponse
from .services import expire_overdue_assignments, submit_ao_response


def _get_ao_profile(user):
    profile = getattr(user, "ao_profile", None)
    if not profile or not profile.is_active:
        raise PermissionDenied("Active AO Officer profile is required to access this portal.")
    return profile


@role_required(CustomUser.Role.AO_OFFICER)
def ao_dashboard(request):
    expire_overdue_assignments()
    profile = _get_ao_profile(request.user)
    office = profile.ao_office
    now = timezone.now()
    soon_cutoff = now + timedelta(hours=6)

    qs = AOAssignment.objects.filter(
        ao_office=office,
        lost_report__campus=office.campus,
    ).select_related("lost_report", "lost_report__category", "lost_report__reporter", "lost_report__location")

    office_claims = get_claims_for_ao_office(office)
    pending_claims_count = sum(
        1
        for c in office_claims
        if c.status in (OwnershipClaim.Status.PENDING, OwnershipClaim.Status.UNDER_REVIEW)
    )

    stats = {
        "assigned_total": qs.count(),
        "pending": qs.filter(status=AOAssignment.Status.PENDING).count(),
        "responded": qs.filter(
            status__in=[
                AOAssignment.Status.FOUND,
                AOAssignment.Status.NOT_FOUND,
                AOAssignment.Status.MORE_INFO,
            ]
        ).count(),
        "found": qs.filter(status=AOAssignment.Status.FOUND).count(),
        "not_found": qs.filter(status=AOAssignment.Status.NOT_FOUND).count(),
        "more_info": qs.filter(status=AOAssignment.Status.MORE_INFO).count(),
        "expired": qs.filter(status=AOAssignment.Status.EXPIRED).count(),
        "due_soon": qs.filter(
            status=AOAssignment.Status.PENDING,
            deadline_at__lte=soon_cutoff,
            deadline_at__gt=now,
        ).count(),
        "pending_claims": pending_claims_count,
    }

    pending_assignments = qs.filter(status=AOAssignment.Status.PENDING).order_by("deadline_at")[:8]
    overdue_assignments = qs.filter(status=AOAssignment.Status.EXPIRED).order_by("-deadline_at")[:6]
    recent_updated = qs.exclude(status__in=[AOAssignment.Status.PENDING, AOAssignment.Status.EXPIRED]).order_by("-updated_at")[:6]
    recent_responses = (
        AOResponse.objects.filter(assignment__ao_office=office)
        .select_related("assignment", "assignment__lost_report", "officer")
        .order_by("-created_at")[:6]
    )

    return render(
        request,
        "ao/dashboard.html",
        {
            "office": office,
            "profile": profile,
            "stats": stats,
            "pending_assignments": pending_assignments,
            "overdue_assignments": overdue_assignments,
            "recent_updated": recent_updated,
            "recent_responses": recent_responses,
            "received_claims": office_claims[:10],
        },
    )


@role_required(CustomUser.Role.AO_OFFICER)
def assignment_list(request):
    expire_overdue_assignments()
    profile = _get_ao_profile(request.user)
    office = profile.ao_office

    base_qs = AOAssignment.objects.filter(
        ao_office=office,
        lost_report__campus=office.campus,
    ).select_related("lost_report", "lost_report__category", "lost_report__reporter", "responding_officer")

    quick_counts = {
        "all": base_qs.count(),
        "pending": base_qs.filter(status=AOAssignment.Status.PENDING).count(),
        "expired": base_qs.filter(status=AOAssignment.Status.EXPIRED).count(),
        "found": base_qs.filter(status=AOAssignment.Status.FOUND).count(),
        "not_found": base_qs.filter(status=AOAssignment.Status.NOT_FOUND).count(),
        "more_info": base_qs.filter(status=AOAssignment.Status.MORE_INFO).count(),
    }

    qs = base_qs
    status = request.GET.get("status", "").strip()
    category_id = request.GET.get("category", "").strip()
    location_q = request.GET.get("location", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    q = request.GET.get("q", "").strip()

    if status:
        qs = qs.filter(status=status)
    if category_id.isdigit():
        qs = qs.filter(lost_report__category_id=int(category_id))
    if location_q:
        qs = qs.filter(
            Q(lost_report__building__icontains=location_q)
            | Q(lost_report__specific_location__icontains=location_q)
        )
    if date_from:
        qs = qs.filter(lost_report__lost_date__gte=date_from)
    if q:
        qs = qs.filter(
            Q(lost_report__reference_code__icontains=q)
            | Q(lost_report__title__icontains=q)
            | Q(lost_report__description__icontains=q)
        )

    paginator = Paginator(qs.order_by("-assigned_at"), 12)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "ao/assignment_list.html",
        {
            "office": office,
            "page_obj": page_obj,
            "quick_counts": quick_counts,
            "categories": Category.objects.filter(is_active=True),
            "status_choices": AOAssignment.Status.choices,
            "filters": {
                "status": status,
                "category": category_id,
                "location": location_q,
                "date_from": date_from,
                "q": q,
            },
        },
    )


@role_required(CustomUser.Role.AO_OFFICER)
def assignment_detail(request, pk: int):
    expire_overdue_assignments()
    profile = _get_ao_profile(request.user)
    assignment = get_object_or_404(
        AOAssignment.objects.select_related(
            "lost_report",
            "lost_report__category",
            "lost_report__campus",
            "lost_report__location",
            "lost_report__reporter",
            "ao_office",
            "responding_officer",
        ),
        pk=pk,
    )

    if assignment.ao_office_id != profile.ao_office_id or assignment.lost_report.campus_id != profile.ao_office.campus_id:
        raise PermissionDenied("You are only permitted to access assignments routed to your own AO office.")

    if request.method == "POST":
        form = AOResponseForm(request.POST)
        if form.is_valid():
            try:
                submit_ao_response(
                    assignment=assignment,
                    officer_user=request.user,
                    status=form.cleaned_data["status"],
                    remarks=form.cleaned_data["remarks"],
                    storage_note=form.cleaned_data["storage_note"],
                    request=request,
                )
                messages.success(request, "AO office response recorded successfully.")
                return redirect("ao_management:assignment_detail", pk=assignment.pk)
            except (ValidationError, PermissionDenied) as exc:
                messages.error(request, str(exc))
    else:
        form = AOResponseForm(
            initial={"status": assignment.status if assignment.is_completed else AOAssignment.Status.NOT_FOUND}
        )

    history = assignment.responses.select_related("officer").order_by("-created_at")

    return render(
        request,
        "ao/assignment_detail.html",
        {
            "office": profile.ao_office,
            "assignment": assignment,
            "report": assignment.lost_report,
            "form": form,
            "history": history,
        },
    )


@role_required(CustomUser.Role.AO_OFFICER)
def ao_history(request):
    profile = _get_ao_profile(request.user)
    qs = AOResponse.objects.filter(
        assignment__ao_office=profile.ao_office,
    ).select_related("assignment", "assignment__lost_report", "officer").order_by("-created_at")

    paginator = Paginator(qs, 15)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "ao/history.html",
        {"office": profile.ao_office, "page_obj": page_obj},
    )
