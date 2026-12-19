from apps.campuses.models import Campus
from .models import Notification


def notification_summary(request):
    active_campuses = list(Campus.objects.filter(is_active=True).order_by("id")[:2])
    primary_campus = active_campuses[0] if active_campuses else None
    single_campus_mode = len(active_campuses) <= 1

    base = {
        "primary_campus": primary_campus,
        "single_campus_mode": single_campus_mode,
    }
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {**base, "unread_notifications_count": 0, "recent_notifications": []}

    qs = Notification.objects.filter(recipient=request.user).order_by("-created_at")
    return {
        **base,
        "unread_notifications_count": qs.filter(is_read=False).count(),
        "recent_notifications": list(qs[:6]),
    }
