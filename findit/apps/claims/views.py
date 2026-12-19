from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from apps.accounts.permissions import enforce_campus_access, rate_limit
from apps.reports.models import FoundReport
from apps.reports.services import evaluate_claim_eligibility
from .forms import ClaimReviewForm, OwnershipClaimForm
from .models import ClaimHistory, OwnershipClaim
from .services import (
    can_review_claim,
    can_view_claim_evidence,
    get_claims_for_ao_office,
    review_ownership_claim,
    submit_ownership_claim,
)


@login_required
@rate_limit("claim_submit", limit=10, window_seconds=60)
def submit_claim_view(request, found_pk: int):
    found = get_object_or_404(FoundReport.objects.select_related("campus", "category"), pk=found_pk)
    enforce_campus_access(request.user, found.campus_id)
    claim_eligibility = evaluate_claim_eligibility(found, request.user)

    if request.method == "POST":
        form = OwnershipClaimForm(request.POST, user=request.user, campus=found.campus)
        if not claim_eligibility["eligible"]:
            messages.error(request, claim_eligibility["reason"])
        elif form.is_valid():
            try:
                claim = submit_ownership_claim(
                    found_report=found,
                    claimant=request.user,
                    lost_report=form.cleaned_data["lost_report"],
                    ownership_explanation=form.cleaned_data["ownership_explanation"],
                    private_evidence=form.cleaned_data["private_evidence"],
                    distinctive_features=form.cleaned_data["distinctive_features"],
                    additional_notes=form.cleaned_data["additional_notes"],
                    request=request,
                )
                messages.success(request, f"Ownership claim {claim.claim_reference} submitted for review.")
                return redirect("claims:claim_detail", pk=claim.pk)
            except (ValidationError, PermissionDenied) as exc:
                messages.error(request, str(exc))
        else:
            messages.error(request, "Please complete all required ownership verification fields.")
    else:
        form = OwnershipClaimForm(user=request.user, campus=found.campus)

    return render(
        request,
        "claims/claim_form.html",
        {"found": found, "form": form, "claim_eligibility": claim_eligibility},
    )


@login_required
def claim_list_view(request):
    submitted_qs = OwnershipClaim.objects.filter(claimant=request.user).select_related(
        "found_report", "campus"
    )
    finder_received = list(
        OwnershipClaim.objects.filter(found_report__finder=request.user).select_related(
            "found_report", "claimant", "campus"
        )
    )
    received_by_id = {c.pk: c for c in finder_received}
    if request.user.role == request.user.Role.AO_OFFICER:
        ao_profile = getattr(request.user, "ao_profile", None)
        if ao_profile and ao_profile.is_active:
            for c in get_claims_for_ao_office(ao_profile.ao_office):
                received_by_id.setdefault(c.pk, c)

    received_claims = sorted(received_by_id.values(), key=lambda c: c.created_at, reverse=True)[:20]

    paginator = Paginator(submitted_qs, 10)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "claims/claim_list.html",
        {
            "page_obj": page_obj,
            "received_claims": received_claims,
        },
    )


@login_required
def claim_detail_view(request, pk: int):
    claim = get_object_or_404(
        OwnershipClaim.objects.select_related(
            "found_report",
            "found_report__finder",
            "claimant",
            "campus",
            "lost_report",
            "reviewed_by",
        ),
        pk=pk,
    )
    if not can_view_claim_evidence(request.user, claim):
        raise PermissionDenied("You are not authorized to view this ownership claim or its private evidence.")

    can_review = can_review_claim(request.user, claim)
    review_form = ClaimReviewForm(
        initial={"meeting_location": claim.found_report.current_storage_location}
    )

    if request.method == "POST":
        if not can_review:
            raise PermissionDenied("You are not authorized to review this ownership claim.")
        review_form = ClaimReviewForm(request.POST)
        if review_form.is_valid():
            try:
                review_ownership_claim(
                    claim=claim,
                    reviewer=request.user,
                    new_status=review_form.cleaned_data["new_status"],
                    note=review_form.cleaned_data["note"],
                    meeting_location=review_form.cleaned_data["meeting_location"],
                    request=request,
                )
                messages.success(request, f"Claim {claim.claim_reference} updated.")
                return redirect("claims:claim_detail", pk=claim.pk)
            except (ValidationError, PermissionDenied) as exc:
                msg = exc.message if hasattr(exc, "message") else str(exc)
                review_form.add_error(None, msg)
                messages.error(request, msg)
        else:
            messages.error(request, "Please correct the highlighted review fields below.")

    history = claim.history.select_related("actor").order_by("-created_at")
    handover = getattr(claim, "handover", None)

    return render(
        request,
        "claims/claim_detail.html",
        {
            "claim": claim,
            "can_review": can_review,
            "review_form": review_form,
            "history": history,
            "handover": handover,
        },
    )


@login_required
@require_POST
def withdraw_claim_view(request, pk: int):
    claim = get_object_or_404(OwnershipClaim.objects.select_related("found_report"), pk=pk, claimant=request.user)
    if claim.status not in (OwnershipClaim.Status.PENDING, OwnershipClaim.Status.UNDER_REVIEW):
        messages.error(request, "Only pending or under-review claims can be withdrawn.")
        return redirect("claims:claim_detail", pk=claim.pk)

    with transaction.atomic():
        old_status = claim.status
        claim.status = OwnershipClaim.Status.WITHDRAWN
        claim.save(update_fields=["status", "updated_at"])
        ClaimHistory.objects.create(
            claim=claim,
            actor=request.user,
            from_status=old_status,
            to_status=OwnershipClaim.Status.WITHDRAWN,
            note="Claim withdrawn by claimant.",
        )
        found = claim.found_report
        if found.status == FoundReport.Status.CLAIM_PENDING:
            other_active = found.claims.filter(
                status__in=[OwnershipClaim.Status.PENDING, OwnershipClaim.Status.UNDER_REVIEW]
            ).exists()
            if not other_active:
                found.status = FoundReport.Status.AVAILABLE
                found.save(update_fields=["status", "updated_at"])

    messages.info(request, f"Claim {claim.claim_reference} withdrawn.")
    return redirect("claims:claim_detail", pk=claim.pk)
