import csv
import json
from django.contrib import messages
from django.core.management import call_command
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.db.models.functions import TruncMonth
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from apps.accounts.models import CampusMembership, CustomUser
from apps.accounts.permissions import role_required
from apps.ao_management.models import AOAssignment, AOOffice, AOOfficerProfile
from apps.ao_management.services import expire_overdue_assignments
from apps.campuses.models import Campus
from apps.categories.models import Category
from apps.claims.models import OwnershipClaim
from apps.handovers.models import Handover
from apps.handovers.services import resolve_handover_dispute
from apps.locations.models import CampusLocation
from apps.notifications.models import Notification
from apps.reports.models import FoundReport, LostReport
from apps.security_management.models import CCTVRequest, SecurityOffice, SecurityOfficerProfile
from .admin_forms import (
    AOOfficeForm,
    CampusForm,
    CampusLocationForm,
    CategoryForm,
    PrivilegedUserCreateForm,
    SecurityOfficeForm,
)
from .models import AuditLog, DisputeReport
from .services import record_audit


@role_required(CustomUser.Role.ADMIN)
def admin_dashboard(request):
    expire_overdue_assignments()
    total_lost = LostReport.objects.count()
    total_found = FoundReport.objects.count()
    recovered_count = FoundReport.objects.filter(status=FoundReport.Status.RECOVERED).count()
    recovery_rate = round((recovered_count / total_lost) * 100, 1) if total_lost else 0.0

    stats = {
        "campuses": Campus.objects.filter(is_active=True).count(),
        "users": CustomUser.objects.count(),
        "ao_offices": AOOffice.objects.filter(is_active=True).count(),
        "security_offices": SecurityOffice.objects.filter(is_active=True).count(),
        "lost_reports": total_lost,
        "found_reports": total_found,
        "demo_reports": LostReport.objects.filter(is_demo=True).count() + FoundReport.objects.filter(is_demo=True).count(),
        "recovered_items": recovered_count,
        "recovery_rate": recovery_rate,
        "pending_claims": OwnershipClaim.objects.filter(
            status__in=[OwnershipClaim.Status.PENDING, OwnershipClaim.Status.UNDER_REVIEW]
        ).count(),
        "pending_investigations": CCTVRequest.objects.filter(
            status__in=[
                CCTVRequest.Status.PENDING_REVIEW,
                CCTVRequest.Status.ACCEPTED,
                CCTVRequest.Status.IN_PROGRESS,
                CCTVRequest.Status.FOOTAGE_REVIEWED,
            ]
        ).count(),
        "open_disputes": DisputeReport.objects.filter(status=DisputeReport.Status.OPEN).count(),
        "notifications_total": Notification.objects.count(),
        "handovers_completed": Handover.objects.filter(status=Handover.Status.COMPLETED).count(),
    }

    ao_status_rows = (
        AOAssignment.objects.values("status")
        .annotate(total=Count("id"))
        .order_by("status")
    )
    ao_chart_labels = [dict(AOAssignment.Status.choices).get(r["status"], r["status"]) for r in ao_status_rows]
    ao_chart_values = [r["total"] for r in ao_status_rows]

    monthly_lost = (
        LostReport.objects.annotate(month=TruncMonth("created_at"))
        .values("month")
        .annotate(total=Count("id"))
        .order_by("month")[:6]
    )
    monthly_found = (
        FoundReport.objects.annotate(month=TruncMonth("created_at"))
        .values("month")
        .annotate(total=Count("id"))
        .order_by("month")[:6]
    )
    month_map = {}
    for row in monthly_lost:
        if row["month"]:
            label = row["month"].strftime("%b %Y")
            month_map.setdefault(label, {"lost": 0, "found": 0})["lost"] = row["total"]
    for row in monthly_found:
        if row["month"]:
            label = row["month"].strftime("%b %Y")
            month_map.setdefault(label, {"lost": 0, "found": 0})["found"] = row["total"]

    recent_audit = AuditLog.objects.select_related("actor", "campus").order_by("-created_at")[:10]
    campus_breakdown = Campus.objects.filter(is_active=True).annotate(
        lost_count=Count("lost_reports", distinct=True),
        found_count=Count("found_reports", distinct=True),
        ao_count=Count("ao_offices", distinct=True),
    )

    return render(
        request,
        "admin_dashboard/dashboard.html",
        {
            "stats": stats,
            "ao_chart_labels_json": json.dumps(ao_chart_labels),
            "ao_chart_values_json": json.dumps(ao_chart_values),
            "monthly_labels_json": json.dumps(list(month_map.keys())),
            "monthly_lost_json": json.dumps([v["lost"] for v in month_map.values()]),
            "monthly_found_json": json.dumps([v["found"] for v in month_map.values()]),
            "recent_audit": recent_audit,
            "campus_breakdown": campus_breakdown,
        },
    )


@role_required(CustomUser.Role.ADMIN)
def admin_users(request):
    create_form = PrivilegedUserCreateForm()
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "create_user":
            create_form = PrivilegedUserCreateForm(request.POST)
            if create_form.is_valid():
                cd = create_form.cleaned_data
                if CustomUser.objects.filter(
                    Q(username__iexact=cd["username"]) | Q(email__iexact=cd["email"])
                ).exists():
                    messages.error(request, "Username or email already exists.")
                else:
                    with transaction.atomic():
                        user = CustomUser.objects.create_user(
                            username=cd["username"].strip(),
                            email=cd["email"].strip().lower(),
                            password=cd["password"],
                            first_name=cd["first_name"].strip(),
                            last_name=cd["last_name"].strip(),
                            role=cd["role"],
                            campus=cd["campus"],
                            is_campus_verified=True,
                            is_staff=(cd["role"] == CustomUser.Role.ADMIN),
                        )
                        ident = cd["employee_or_badge_id"].strip() or f"EMP-{user.pk:04d}"
                        if cd["role"] == CustomUser.Role.AO_OFFICER and cd["ao_office"]:
                            AOOfficerProfile.objects.create(
                                user=user, ao_office=cd["ao_office"], employee_id=ident
                            )
                        elif cd["role"] == CustomUser.Role.SECURITY_OFFICER and cd["security_office"]:
                            SecurityOfficerProfile.objects.create(
                                user=user, security_office=cd["security_office"], badge_number=ident
                            )
                        record_audit(
                            actor=request.user,
                            campus=cd["campus"],
                            action="ADMIN_USER_CREATED",
                            target_model="CustomUser",
                            target_id=user.pk,
                            summary=f"Created user {user.username} with role {user.role}",
                            request=request,
                        )
                        messages.success(request, f"Account '{user.username}' created as {user.get_role_display()}.")
                        return redirect("admin_portal:users")
        elif action == "toggle_active":
            target = get_object_or_404(CustomUser, pk=request.POST.get("user_id"))
            if target.id == request.user.id:
                messages.error(request, "You cannot deactivate your own active admin account.")
            else:
                target.is_active = not target.is_active
                target.save(update_fields=["is_active", "updated_at"])
                record_audit(
                    actor=request.user,
                    campus=target.campus,
                    action="ADMIN_USER_TOGGLED",
                    target_model="CustomUser",
                    target_id=target.pk,
                    summary=f"{'Activated' if target.is_active else 'Deactivated'} user {target.username}",
                    request=request,
                )
                messages.success(request, f"Updated account status for {target.username}.")
            return redirect("admin_portal:users")
        elif action == "verify_membership":
            membership = get_object_or_404(CampusMembership, pk=request.POST.get("membership_id"))
            decision = request.POST.get("decision")
            if decision in (CampusMembership.VerificationStatus.VERIFIED, CampusMembership.VerificationStatus.REJECTED):
                membership.verification_status = decision
                membership.verified_by = request.user
                membership.verified_at = timezone.now()
                membership.save()
                if decision == CampusMembership.VerificationStatus.VERIFIED:
                    membership.user.is_campus_verified = True
                    membership.user.campus = membership.campus
                    membership.user.save(update_fields=["is_campus_verified", "campus", "updated_at"])
                messages.success(request, f"Membership for {membership.user.username} marked {decision}.")
            return redirect("admin_portal:users")

    users_qs = CustomUser.objects.select_related("campus").order_by("-date_joined")
    q = request.GET.get("q", "").strip()
    role = request.GET.get("role", "").strip()
    if q:
        users_qs = users_qs.filter(
            Q(username__icontains=q) | Q(email__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q)
        )
    if role:
        users_qs = users_qs.filter(role=role)

    page_obj = Paginator(users_qs, 15).get_page(request.GET.get("page"))
    pending_memberships = CampusMembership.objects.filter(
        verification_status=CampusMembership.VerificationStatus.PENDING
    ).select_related("user", "campus")[:15]

    return render(
        request,
        "admin_dashboard/users.html",
        {
            "create_form": create_form,
            "page_obj": page_obj,
            "pending_memberships": pending_memberships,
            "role_choices": CustomUser.Role.choices,
            "filters": {"q": q, "role": role},
        },
    )


@role_required(CustomUser.Role.ADMIN)
def admin_campuses(request):
    edit_id = request.GET.get("edit")
    edit_instance = get_object_or_404(Campus, pk=edit_id) if (edit_id and edit_id.isdigit()) else None
    form = CampusForm(instance=edit_instance)

    if request.method == "POST":
        action = request.POST.get("action", "create")
        if action == "toggle":
            c = get_object_or_404(Campus, pk=request.POST.get("campus_id"))
            c.is_active = not c.is_active
            c.save(update_fields=["is_active", "updated_at"])
            messages.success(request, f"Campus '{c.name}' updated.")
            return redirect("admin_portal:campuses")
        if action == "update":
            target = get_object_or_404(Campus, pk=request.POST.get("campus_id"))
            form = CampusForm(request.POST, instance=target)
            if form.is_valid():
                c = form.save()
                record_audit(
                    actor=request.user,
                    campus=c,
                    action="CAMPUS_UPDATED",
                    target_model="Campus",
                    target_id=c.pk,
                    summary=f"Updated campus configuration {c.name} ({c.code})",
                    request=request,
                )
                messages.success(request, f"Campus '{c.name}' configuration updated.")
                return redirect("admin_portal:campuses")
            edit_instance = target
        else:
            form = CampusForm(request.POST)
            if form.is_valid():
                c = form.save()
                record_audit(
                    actor=request.user,
                    campus=c,
                    action="CAMPUS_CREATED",
                    target_model="Campus",
                    target_id=c.pk,
                    summary=f"Created campus {c.name} ({c.code})",
                    request=request,
                )
                messages.success(request, f"Campus '{c.name}' created.")
                return redirect("admin_portal:campuses")

    campuses = Campus.objects.annotate(
        ao_count=Count("ao_offices", distinct=True),
        sec_count=Count("security_offices", distinct=True),
        user_count=Count("users", distinct=True),
    ).order_by("-is_active", "name")
    return render(
        request,
        "admin_dashboard/campuses.html",
        {"campuses": campuses, "form": form, "edit_instance": edit_instance},
    )


@role_required(CustomUser.Role.ADMIN)
def admin_ao_offices(request):
    edit_id = request.GET.get("edit")
    edit_instance = get_object_or_404(AOOffice, pk=edit_id) if (edit_id and edit_id.isdigit()) else None
    form = AOOfficeForm(instance=edit_instance)

    if request.method == "POST":
        action = request.POST.get("action", "create")
        if action == "toggle":
            office = get_object_or_404(AOOffice, pk=request.POST.get("office_id"))
            office.is_active = not office.is_active
            office.save(update_fields=["is_active", "updated_at"])
            messages.success(request, f"AO Office '{office.name}' updated.")
            return redirect("admin_portal:ao_offices")
        if action == "update":
            target = get_object_or_404(AOOffice, pk=request.POST.get("office_id"))
            form = AOOfficeForm(request.POST, instance=target)
            if form.is_valid():
                office = form.save()
                record_audit(
                    actor=request.user,
                    campus=office.campus,
                    action="AO_OFFICE_UPDATED",
                    target_model="AOOffice",
                    target_id=office.pk,
                    summary=f"Updated AO office {office.name}",
                    request=request,
                )
                messages.success(request, f"AO Office '{office.name}' updated.")
                return redirect("admin_portal:ao_offices")
            edit_instance = target
        else:
            form = AOOfficeForm(request.POST)
            if form.is_valid():
                office = form.save()
                record_audit(
                    actor=request.user,
                    campus=office.campus,
                    action="AO_OFFICE_CREATED",
                    target_model="AOOffice",
                    target_id=office.pk,
                    summary=f"Created AO office {office.name}",
                    request=request,
                )
                messages.success(request, f"AO Office '{office.name}' created.")
                return redirect("admin_portal:ao_offices")

    offices = AOOffice.objects.select_related("campus").prefetch_related("officers__user").order_by("-is_active", "campus__name", "name")
    return render(
        request,
        "admin_dashboard/ao_offices.html",
        {"offices": offices, "form": form, "edit_instance": edit_instance},
    )


@role_required(CustomUser.Role.ADMIN)
def admin_security_offices(request):
    edit_id = request.GET.get("edit")
    edit_instance = get_object_or_404(SecurityOffice, pk=edit_id) if (edit_id and edit_id.isdigit()) else None
    form = SecurityOfficeForm(instance=edit_instance)

    if request.method == "POST":
        action = request.POST.get("action", "create")
        if action == "toggle":
            office = get_object_or_404(SecurityOffice, pk=request.POST.get("office_id"))
            office.is_active = not office.is_active
            office.save(update_fields=["is_active", "updated_at"])
            messages.success(request, f"Security Office '{office.name}' updated.")
            return redirect("admin_portal:security_offices")
        if action == "update":
            target = get_object_or_404(SecurityOffice, pk=request.POST.get("office_id"))
            form = SecurityOfficeForm(request.POST, instance=target)
            if form.is_valid():
                office = form.save()
                record_audit(
                    actor=request.user,
                    campus=office.campus,
                    action="SECURITY_OFFICE_UPDATED",
                    target_model="SecurityOffice",
                    target_id=office.pk,
                    summary=f"Updated Security office {office.name}",
                    request=request,
                )
                messages.success(request, f"Security Office '{office.name}' updated.")
                return redirect("admin_portal:security_offices")
            edit_instance = target
        else:
            form = SecurityOfficeForm(request.POST)
            if form.is_valid():
                office = form.save()
                record_audit(
                    actor=request.user,
                    campus=office.campus,
                    action="SECURITY_OFFICE_CREATED",
                    target_model="SecurityOffice",
                    target_id=office.pk,
                    summary=f"Created Security office {office.name}",
                    request=request,
                )
                messages.success(request, f"Security Office '{office.name}' created.")
                return redirect("admin_portal:security_offices")

    offices = SecurityOffice.objects.select_related("campus").prefetch_related("officers__user").order_by("-is_active", "campus__name", "name")
    return render(
        request,
        "admin_dashboard/security_offices.html",
        {"offices": offices, "form": form, "edit_instance": edit_instance},
    )


@role_required(CustomUser.Role.ADMIN)
def admin_taxonomy(request):
    cat_form = CategoryForm()
    loc_form = CampusLocationForm()

    if request.method == "POST":
        kind = request.POST.get("kind")
        if kind == "category":
            cat_form = CategoryForm(request.POST)
            if cat_form.is_valid():
                cat_form.save()
                messages.success(request, "Item category created.")
                return redirect("admin_portal:taxonomy")
        elif kind == "location":
            loc_form = CampusLocationForm(request.POST)
            if loc_form.is_valid():
                loc_form.save()
                messages.success(request, "Campus location created.")
                return redirect("admin_portal:taxonomy")
        elif kind == "toggle_location":
            loc = get_object_or_404(CampusLocation, pk=request.POST.get("location_id"))
            loc.is_active = not loc.is_active
            loc.save(update_fields=["is_active", "updated_at"])
            messages.success(request, f"Location '{loc.building_name}' updated.")
            return redirect("admin_portal:taxonomy")

    return render(
        request,
        "admin_dashboard/taxonomy.html",
        {
            "cat_form": cat_form,
            "loc_form": loc_form,
            "categories": Category.objects.all(),
            "locations": CampusLocation.objects.select_related("campus").all(),
        },
    )


@role_required(CustomUser.Role.ADMIN)
def admin_operations(request):
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "resolve_dispute":
            dispute = get_object_or_404(DisputeReport, pk=request.POST.get("dispute_id"))
            dispute.status = request.POST.get("status", DisputeReport.Status.RESOLVED)
            dispute.resolved_by = request.user
            dispute.resolution_notes = request.POST.get("resolution_notes", "").strip()
            dispute.save()
            messages.success(request, f"Dispute #{dispute.pk} updated.")
            return redirect("admin_portal:operations")
        elif action == "resolve_handover":
            handover = get_object_or_404(Handover, pk=request.POST.get("handover_id"))
            resolve_handover_dispute(
                handover=handover,
                admin_user=request.user,
                resolution_status=request.POST.get("resolution_status", Handover.Status.COMPLETED),
                note=request.POST.get("note", "Resolved by administrator."),
                request=request,
            )
            messages.success(request, f"Handover {handover.handover_reference} resolved.")
            return redirect("admin_portal:operations")
        elif action == "clear_demo":
            with transaction.atomic():
                demo_lost_count = LostReport.objects.filter(is_demo=True).delete()[0]
                demo_found_count = FoundReport.objects.filter(is_demo=True).delete()[0]
            record_audit(
                actor=request.user,
                action="DEMO_DATA_CLEARED",
                target_model="Reports",
                summary=f"Cleared {demo_lost_count + demo_found_count} demonstration records while preserving live reports.",
                request=request,
            )
            messages.success(
                request,
                f"Cleared demonstration records ({demo_lost_count + demo_found_count} related objects removed); live user records remain untouched.",
            )
            return redirect("admin_portal:operations")
        elif action == "seed_demo":
            call_command("seed_demo_data")
            record_audit(
                actor=request.user,
                action="DEMO_DATA_SEEDED",
                target_model="Reports",
                summary="Populated/refreshed idempotent campus demonstration dataset.",
                request=request,
            )
            messages.success(request, "Campus demonstration dataset seeded/refreshed successfully.")
            return redirect("admin_portal:operations")

    lost_reports = LostReport.objects.select_related("campus", "category", "reporter").order_by("-created_at")[:20]
    found_reports = FoundReport.objects.select_related("campus", "category", "finder").order_by("-created_at")[:20]
    claims = OwnershipClaim.objects.select_related("found_report", "claimant", "campus").order_by("-created_at")[:20]
    investigations = CCTVRequest.objects.select_related("lost_report", "security_office", "campus").order_by("-created_at")[:20]
    disputes = DisputeReport.objects.select_related("reporter", "campus").order_by("-created_at")[:20]
    handovers = Handover.objects.select_related("found_report", "finder", "claimant", "campus").order_by("-created_at")[:20]
    notifications_recent = Notification.objects.select_related("recipient", "campus").order_by("-created_at")[:12]

    demo_counts = {
        "lost_demo": LostReport.objects.filter(is_demo=True).count(),
        "found_demo": FoundReport.objects.filter(is_demo=True).count(),
        "lost_live": LostReport.objects.filter(is_demo=False).count(),
        "found_live": FoundReport.objects.filter(is_demo=False).count(),
    }

    return render(
        request,
        "admin_dashboard/operations.html",
        {
            "lost_reports": lost_reports,
            "found_reports": found_reports,
            "claims": claims,
            "investigations": investigations,
            "disputes": disputes,
            "handovers": handovers,
            "notifications_recent": notifications_recent,
            "demo_counts": demo_counts,
        },
    )


@role_required(CustomUser.Role.ADMIN)
def admin_audit_logs(request):
    qs = AuditLog.objects.select_related("actor", "campus").order_by("-created_at")
    action_q = request.GET.get("action", "").strip()
    if action_q:
        qs = qs.filter(action__icontains=action_q)
    page_obj = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(
        request,
        "admin_dashboard/audit_logs.html",
        {"page_obj": page_obj, "action_q": action_q},
    )


@role_required(CustomUser.Role.ADMIN)
def export_reports_csv(request):
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="findit_campus_reports_export.csv"'
    writer = csv.writer(response)
    writer.writerow(
        ["Type", "Reference", "Title", "Campus", "Category", "Building", "Date", "Status", "Reporter/Finder", "Demo", "Created At"]
    )
    for lr in LostReport.objects.select_related("campus", "category", "reporter").order_by("-created_at"):
        writer.writerow(
            [
                "LOST",
                lr.reference_code,
                lr.title,
                lr.campus.code,
                lr.category.name,
                lr.building,
                lr.lost_date.isoformat(),
                lr.get_status_display(),
                lr.reporter.username,
                "YES" if lr.is_demo else "NO",
                lr.created_at.isoformat(),
            ]
        )
    for fr in FoundReport.objects.select_related("campus", "category", "finder").order_by("-created_at"):
        writer.writerow(
            [
                "FOUND",
                fr.reference_code,
                fr.title,
                fr.campus.code,
                fr.category.name,
                fr.building,
                fr.found_date.isoformat(),
                fr.get_status_display(),
                fr.finder.username,
                "YES" if fr.is_demo else "NO",
                fr.created_at.isoformat(),
            ]
        )
    record_audit(
        actor=request.user,
        action="ADMIN_CSV_EXPORT",
        target_model="Reports",
        summary="Exported lost and found reports to CSV",
        request=request,
    )
    return response
