from pathlib import Path
from urllib.parse import urlencode
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from apps.ao_management.models import AOOffice
from apps.audit.services import record_audit
from apps.campuses.models import Campus
from apps.categories.models import Category
from apps.locations.models import CampusLocation
from apps.reports.models import FoundReport, LostReport
from apps.security_management.models import SecurityOffice


PUBLIC_FOUND_STATUSES = [
    FoundReport.Status.AVAILABLE,
    FoundReport.Status.CLAIM_PENDING,
]


class PublicContactForm(forms.Form):
    name = forms.CharField(
        max_length=120,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Your full name"}),
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={"class": "form-control", "placeholder": "you@university.edu or campus email"}),
    )
    campus = forms.ModelChoiceField(
        queryset=Campus.objects.filter(is_active=True),
        required=False,
        empty_label="General Campus Support Desk",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    subject = forms.CharField(
        max_length=160,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "How can our campus team assist?"}),
    )
    message = forms.CharField(
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 4,
                "placeholder": "Describe your lost/found question or support request...",
            }
        ),
    )


def _get_campus_directory_context():
    campuses = list(
        Campus.objects.filter(is_active=True)
        .prefetch_related("ao_offices", "security_offices", "locations")
        .order_by("id")
    )
    primary = campuses[0] if campuses else None
    ao_offices = (
        AOOffice.objects.filter(is_active=True, campus__is_active=True)
        .select_related("campus")
        .order_by("name")
    )
    security_offices = (
        SecurityOffice.objects.filter(is_active=True, campus__is_active=True)
        .select_related("campus")
        .order_by("name")
    )
    location_types = CampusLocation.LocationType.choices
    return {
        "campuses": campuses,
        "primary_campus": primary,
        "ao_offices": ao_offices,
        "security_offices": security_offices,
        "location_types": location_types,
    }


def _apply_found_search_filter(qs, q: str):
    if not q:
        return qs
    return qs.filter(
        Q(reference_code__icontains=q)
        | Q(title__icontains=q)
        | Q(description__icontains=q)
        | Q(category__name__icontains=q)
        | Q(color__icontains=q)
        | Q(brand__icontains=q)
        | Q(building__icontains=q)
        | Q(specific_location__icontains=q)
    )


def landing_view(request):
    ctx = _get_campus_directory_context()
    q = request.GET.get("q", "").strip()
    category_id = request.GET.get("category", "").strip()

    found_qs = FoundReport.objects.filter(
        status__in=PUBLIC_FOUND_STATUSES,
        campus__is_active=True,
    ).select_related("campus", "category", "location")

    if q:
        found_qs = _apply_found_search_filter(found_qs, q)
    if category_id.isdigit():
        found_qs = found_qs.filter(category_id=int(category_id))

    total_matching = found_qs.count()
    limit = 12 if (q or category_id) else 6
    recent_found = list(found_qs.order_by("-created_at", "-found_date")[:limit])
    categories = Category.objects.filter(is_active=True).order_by("sort_order", "name")

    return render(
        request,
        "public/landing.html",
        {
            **ctx,
            "recent_found": recent_found,
            "total_matching": total_matching,
            "search_query": q,
            "selected_category": category_id,
            "categories": categories,
        },
    )


def public_browse_found_view(request):
    ctx = _get_campus_directory_context()
    qs = FoundReport.objects.filter(
        status__in=PUBLIC_FOUND_STATUSES,
        campus__is_active=True,
    ).select_related("campus", "category", "location")

    q = request.GET.get("q", "").strip()
    category_id = request.GET.get("category", "").strip()
    campus_id = request.GET.get("campus", "").strip()
    location_id = request.GET.get("location", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()
    sort = request.GET.get("sort", "-found_date")

    if q:
        qs = _apply_found_search_filter(qs, q)
    if category_id.isdigit():
        qs = qs.filter(category_id=int(category_id))
    if campus_id.isdigit():
        qs = qs.filter(campus_id=int(campus_id))
    if location_id.isdigit():
        qs = qs.filter(location_id=int(location_id))
    if date_from:
        qs = qs.filter(found_date__gte=date_from)
    if date_to:
        qs = qs.filter(found_date__lte=date_to)

    allowed_sorts = {"-found_date", "found_date", "-created_at", "title"}
    if sort not in allowed_sorts:
        sort = "-found_date"
    qs = qs.order_by(sort, "-created_at")

    paginator = Paginator(qs, 12)
    page_obj = paginator.get_page(request.GET.get("page"))

    query_params = {
        k: v
        for k, v in {
            "q": q,
            "category": category_id,
            "campus": campus_id,
            "location": location_id,
            "date_from": date_from,
            "date_to": date_to,
            "sort": sort if sort != "-found_date" else "",
        }.items()
        if v
    }

    locations_qs = CampusLocation.objects.filter(is_active=True, campus__is_active=True)
    if campus_id.isdigit():
        locations_qs = locations_qs.filter(campus_id=int(campus_id))

    return render(
        request,
        "public/browse_found.html",
        {
            **ctx,
            "page_obj": page_obj,
            "total_results": paginator.count,
            "query_suffix": urlencode(query_params),
            "categories": Category.objects.filter(is_active=True).order_by("sort_order", "name"),
            "locations": locations_qs.order_by("building_name", "room_or_area"),
            "filters": {
                "q": q,
                "category": category_id,
                "campus": campus_id,
                "location": location_id,
                "date_from": date_from,
                "date_to": date_to,
                "sort": sort,
            },
        },
    )


def public_found_detail_view(request, pk: int):
    ctx = _get_campus_directory_context()
    found = get_object_or_404(
        FoundReport.objects.select_related("campus", "category", "location"),
        pk=pk,
        campus__is_active=True,
    )

    if found.status not in PUBLIC_FOUND_STATUSES:
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        return redirect("reports:found_detail", pk=found.pk)

    campus_ao_offices = AOOffice.objects.filter(campus=found.campus, is_active=True).order_by("name")
    custody_office = None
    storage_lower = (found.current_storage_location or "").lower()
    for office in campus_ao_offices:
        if office.name.lower() in storage_lower or office.code.lower() in storage_lower:
            custody_office = office
            break

    same_campus_user = (
        request.user.is_authenticated
        and (request.user.is_portal_admin or request.user.campus_id == found.campus_id)
    )

    return render(
        request,
        "public/found_detail.html",
        {
            **ctx,
            "found": found,
            "custody_office": custody_office,
            "same_campus_user": same_campus_user,
        },
    )


def about_view(request):
    ctx = _get_campus_directory_context()
    return render(request, "public/about.html", ctx)


def how_it_works_view(request):
    ctx = _get_campus_directory_context()
    return render(request, "public/how_it_works.html", ctx)


def privacy_view(request):
    ctx = _get_campus_directory_context()
    return render(request, "public/privacy.html", ctx)


def contact_view(request):
    ctx = _get_campus_directory_context()
    if request.method == "POST":
        form = PublicContactForm(request.POST)
        if form.is_valid():
            target_campus = form.cleaned_data.get("campus") or ctx["primary_campus"]
            record_audit(
                actor=request.user if request.user.is_authenticated else None,
                campus=target_campus,
                action="PUBLIC_CONTACT_INQUIRY",
                target_model="ContactInquiry",
                summary=f"Contact inquiry from {form.cleaned_data['email']}: {form.cleaned_data['subject']}",
                metadata={
                    "name": form.cleaned_data["name"],
                    "email": form.cleaned_data["email"],
                    "message": form.cleaned_data["message"],
                },
                request=request,
            )
            messages.success(
                request,
                "Your inquiry has been logged for the campus FindIt administrative desk.",
            )
            return redirect("public:contact")
    else:
        initial = {"campus": ctx["primary_campus"].pk} if ctx["primary_campus"] else {}
        form = PublicContactForm(initial=initial)

    return render(request, "public/contact.html", {**ctx, "form": form})


def protected_media_view(request, file_path: str):
    media_root = Path(settings.MEDIA_ROOT).resolve()
    target = (media_root / file_path).resolve()

    if not str(target).startswith(str(media_root) + "/") or not target.is_file():
        raise Http404("Requested file not found.")

    rel_path = str(target.relative_to(media_root)).replace("\\", "/")

    # Publicly listed active found items can show item photos consistently on the public homepage & catalog
    # regardless of whether the viewer is anonymous or signed in to another campus.
    if rel_path.startswith("reports/found/"):
        public_item = FoundReport.objects.filter(
            Q(image=rel_path) | Q(secondary_image=rel_path),
            status__in=PUBLIC_FOUND_STATUSES,
            campus__is_active=True,
        ).first()
        if public_item:
            return FileResponse(open(target, "rb"))

    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())

    user = request.user
    if not (user.is_superuser or user.role == user.Role.ADMIN):
        if rel_path.startswith("profiles/"):
            from apps.accounts.models import CustomUser

            owner = CustomUser.objects.filter(profile_photo=rel_path).first()
            if owner and owner.id != user.id and owner.campus_id != user.campus_id:
                raise PermissionDenied("Cannot view profile photos outside your campus.")
        elif rel_path.startswith("reports/lost/"):
            report = LostReport.objects.filter(image=rel_path).first()
            if report and report.campus_id != user.campus_id:
                raise PermissionDenied("Cannot view report media from another campus.")
        elif rel_path.startswith("reports/found/"):
            report = FoundReport.objects.filter(Q(image=rel_path) | Q(secondary_image=rel_path)).first()
            if report and report.campus_id != user.campus_id:
                raise PermissionDenied("Cannot view found item media from another campus.")
        else:
            raise PermissionDenied("Unauthorized media path.")

    return FileResponse(open(target, "rb"))
