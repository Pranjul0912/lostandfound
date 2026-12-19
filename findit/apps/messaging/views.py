from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from apps.accounts.permissions import rate_limit
from apps.reports.models import FoundReport, LostReport
from .forms import ContactRequestForm, MessageForm
from .models import ContactRequest, Conversation, ConversationParticipant
from .services import (
    assert_conversation_participant,
    create_contact_request,
    respond_contact_request,
    send_private_message,
)


@login_required
def inbox_view(request):
    incoming_requests = ContactRequest.objects.filter(
        recipient=request.user
    ).select_related("requester", "found_report", "lost_report").order_by("-created_at")

    outgoing_requests = ContactRequest.objects.filter(
        requester=request.user
    ).select_related("recipient", "found_report", "lost_report").order_by("-created_at")

    memberships = ConversationParticipant.objects.filter(
        user=request.user
    ).select_related("conversation", "conversation__found_report").order_by("-conversation__updated_at")

    conversations_data = []
    for m in memberships:
        conv = m.conversation
        other_parts = conv.participants.exclude(user=request.user).select_related("user")
        unread = conv.messages.filter(is_read=False).exclude(sender=request.user).count()
        last_msg = conv.messages.order_by("-created_at").first()
        conversations_data.append(
            {
                "conversation": conv,
                "other_users": [p.user for p in other_parts],
                "unread_count": unread,
                "last_message": last_msg,
            }
        )

    return render(
        request,
        "messaging/inbox.html",
        {
            "incoming_requests": incoming_requests,
            "outgoing_requests": outgoing_requests,
            "conversations_data": conversations_data,
        },
    )


@login_required
@require_POST
@rate_limit("contact_request", limit=10, window_seconds=60)
def send_contact_request_view(request):
    found_id = request.POST.get("found_report_id")
    lost_id = request.POST.get("lost_report_id")
    form = ContactRequestForm(request.POST)

    found_report = get_object_or_404(FoundReport, pk=found_id) if found_id else None
    lost_report = get_object_or_404(LostReport, pk=lost_id) if lost_id else None

    if not found_report and not lost_report:
        messages.error(request, "A valid item reference is required to send a contact request.")
        return redirect("messaging:inbox")

    recipient = found_report.finder if found_report else lost_report.reporter
    if form.is_valid():
        try:
            create_contact_request(
                requester=request.user,
                recipient=recipient,
                initial_message=form.cleaned_data["initial_message"],
                found_report=found_report,
                lost_report=lost_report,
                request=request,
            )
            messages.success(request, "Contact request sent. Private chat opens once accepted.")
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, "Please include a valid message in your contact request.")

    if found_report:
        return redirect("reports:found_detail", pk=found_report.pk)
    return redirect("messaging:inbox")


@login_required
@require_POST
def respond_contact_request_view(request, pk: int):
    cr = get_object_or_404(ContactRequest, pk=pk)
    decision = request.POST.get("decision", "")
    block_reason = request.POST.get("block_reason", "")
    try:
        conv = respond_contact_request(
            contact_request=cr,
            recipient_user=request.user,
            decision=decision,
            block_reason=block_reason,
            request=request,
        )
        if conv:
            messages.success(request, "Contact request accepted. Private conversation started.")
            return redirect("messaging:conversation_detail", pk=conv.pk)
        messages.info(request, f"Contact request marked {cr.get_status_display()}.")
    except (ValidationError, PermissionDenied) as exc:
        messages.error(request, str(exc))
    return redirect("messaging:inbox")


@login_required
def conversation_detail_view(request, pk: int):
    conversation = get_object_or_404(
        Conversation.objects.select_related("campus", "found_report", "lost_report"),
        pk=pk,
    )
    assert_conversation_participant(request.user, conversation)

    if request.method == "POST":
        form = MessageForm(request.POST)
        if form.is_valid():
            try:
                send_private_message(
                    conversation=conversation,
                    sender=request.user,
                    body=form.cleaned_data["body"],
                )
                return redirect("messaging:conversation_detail", pk=conversation.pk)
            except (ValidationError, PermissionDenied) as exc:
                messages.error(request, str(exc))
    else:
        form = MessageForm()

    # Mark messages from others as read
    now = timezone.now()
    conversation.messages.filter(is_read=False).exclude(sender=request.user).update(
        is_read=True, read_at=now
    )
    ConversationParticipant.objects.filter(conversation=conversation, user=request.user).update(
        last_read_at=now
    )

    msg_qs = conversation.messages.select_related("sender").order_by("created_at")
    paginator = Paginator(msg_qs, 40)
    page_number = request.GET.get("page") or paginator.num_pages
    page_obj = paginator.get_page(page_number)
    other_participants = [
        p.user for p in conversation.participants.exclude(user=request.user).select_related("user")
    ]

    return render(
        request,
        "messaging/conversation_detail.html",
        {
            "conversation": conversation,
            "page_obj": page_obj,
            "form": form,
            "other_participants": other_participants,
        },
    )


@login_required
def conversation_poll_json(request, pk: int):
    conversation = get_object_or_404(Conversation, pk=pk)
    assert_conversation_participant(request.user, conversation)

    after_id = request.GET.get("after_id", "0")
    after_pk = int(after_id) if after_id.isdigit() else 0

    new_msgs = conversation.messages.filter(pk__gt=after_pk).select_related("sender").order_by("created_at")
    now = timezone.now()
    new_msgs.filter(is_read=False).exclude(sender=request.user).update(is_read=True, read_at=now)

    payload = [
        {
            "id": m.pk,
            "sender_name": m.sender.display_name,
            "is_self": m.sender_id == request.user.id,
            "body": m.body,
            "created_at": timezone.localtime(m.created_at).strftime("%b %d, %H:%M"),
        }
        for m in new_msgs
    ]
    return JsonResponse({"messages": payload})
