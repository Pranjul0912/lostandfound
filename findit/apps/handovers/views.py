from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from apps.audit.services import record_audit
from apps.claims.services import is_responsible_ao_officer
from apps.notifications.models import Notification
from apps.notifications.services import notify_user
from .forms import HandoverConfirmForm, HandoverScheduleForm
from .models import Handover
from .services import assert_handover_participant, confirm_handover


@login_required
def handover_detail_view(request, pk: int):
    handover = get_object_or_404(
        Handover.objects.select_related("found_report", "claim", "campus", "finder", "claimant"),
        pk=pk,
    )
    assert_handover_participant(request.user, handover)

    is_custodian_ao = is_responsible_ao_officer(request.user, handover.found_report) and request.user.id != handover.claimant_id
    can_confirm_handover = (
        request.user.id == handover.claimant_id
        or request.user.id == handover.finder_id
        or is_custodian_ao
    )

    confirm_form = HandoverConfirmForm()
    schedule_form = HandoverScheduleForm(
        initial={
            "meeting_location": handover.meeting_location,
            "scheduled_time": handover.scheduled_time,
        }
    )

    if request.method == "POST":
        action = request.POST.get("action", "confirm")
        if action == "schedule":
            if handover.status != Handover.Status.PENDING_CONFIRMATION:
                messages.error(request, "Meeting details cannot be changed once a handover is no longer pending.")
                return redirect("handovers:detail", pk=handover.pk)
            schedule_form = HandoverScheduleForm(request.POST)
            if schedule_form.is_valid():
                handover.meeting_location = schedule_form.cleaned_data["meeting_location"].strip()
                handover.scheduled_time = schedule_form.cleaned_data["scheduled_time"]
                handover.save(update_fields=["meeting_location", "scheduled_time", "updated_at"])
                for recipient in {handover.finder, handover.claimant}:
                    if recipient.id != request.user.id:
                        notify_user(
                            recipient=recipient,
                            campus=handover.campus,
                            event_type=Notification.EventType.HANDOVER_SCHEDULED,
                            title=f"Handover Meeting Updated ({handover.handover_reference})",
                            message=f"Meeting point updated to {handover.meeting_location}.",
                            link_url=reverse("handovers:detail", args=[handover.pk]),
                        )
                record_audit(
                    actor=request.user,
                    campus=handover.campus,
                    action="HANDOVER_SCHEDULE_UPDATED",
                    target_model="Handover",
                    target_id=handover.pk,
                    summary=f"Updated handover {handover.handover_reference} meeting point to {handover.meeting_location}",
                    request=request,
                )
                messages.success(request, "Handover meeting details updated.")
                return redirect("handovers:detail", pk=handover.pk)
            messages.error(request, "Please correct the highlighted meeting fields below.")
        else:
            confirm_form = HandoverConfirmForm(request.POST)
            if confirm_form.is_valid():
                try:
                    confirm_handover(
                        handover=handover,
                        user=request.user,
                        submitted_code=confirm_form.cleaned_data["handover_code"],
                        request=request,
                    )
                    handover.refresh_from_db()
                    if handover.status == Handover.Status.COMPLETED:
                        messages.success(request, "Handover confirmed by both parties! Item marked Recovered.")
                    else:
                        messages.success(
                            request,
                            "Your confirmation is recorded. Recovery completes once the other party also confirms.",
                        )
                    return redirect("handovers:detail", pk=handover.pk)
                except (ValidationError, PermissionDenied) as exc:
                    msg = exc.message if hasattr(exc, "message") else str(exc)
                    if "code" in msg.lower():
                        confirm_form.add_error("handover_code", msg)
                    else:
                        confirm_form.add_error(None, msg)
                    messages.error(request, msg)
            else:
                messages.error(request, "Please enter a valid handover verification code.")

    user_has_confirmed = (
        (request.user.id == handover.claimant_id and handover.claimant_confirmed)
        or ((request.user.id == handover.finder_id or is_custodian_ao) and handover.finder_confirmed)
    )

    return render(
        request,
        "handovers/detail.html",
        {
            "handover": handover,
            "confirm_form": confirm_form,
            "schedule_form": schedule_form,
            "user_has_confirmed": user_has_confirmed,
            "can_confirm_handover": can_confirm_handover,
        },
    )
