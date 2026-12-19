from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from .models import Notification
from .services import mark_notification_read


@login_required
def notification_list(request):
    qs = Notification.objects.filter(recipient=request.user).order_by("-created_at")
    status_filter = request.GET.get("status", "all")
    if status_filter == "unread":
        qs = qs.filter(is_read=False)

    paginator = Paginator(qs, 15)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "notifications/list.html",
        {
            "page_obj": page_obj,
            "status_filter": status_filter,
        },
    )


@login_required
def notification_open(request, pk: int):
    notif = get_object_or_404(Notification, pk=pk, recipient=request.user)
    mark_notification_read(notif)
    if notif.link_url:
        return redirect(notif.link_url)
    return redirect("notifications:list")


@login_required
@require_POST
def mark_all_read(request):
    Notification.objects.filter(recipient=request.user, is_read=False).update(
        is_read=True, read_at=timezone.now()
    )
    messages.success(request, "All notifications marked as read.")
    return redirect("notifications:list")
