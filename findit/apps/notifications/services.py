from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone
from .models import Notification


def notify_user(
    *,
    recipient,
    event_type: str,
    title: str,
    message: str,
    campus=None,
    link_url: str = "",
    send_email: bool = False,
):
    notif = Notification.objects.create(
        recipient=recipient,
        campus=campus or getattr(recipient, "campus", None),
        event_type=event_type,
        title=title[:160],
        message=message,
        link_url=link_url[:255],
    )
    if send_email and getattr(recipient, "email", None):
        try:
            resolved_campus = campus or getattr(recipient, "campus", None)
            campus_label = (
                (resolved_campus.institution_label or resolved_campus.code or resolved_campus.name)
                if resolved_campus
                else "Campus Services"
            )
            send_mail(
                subject=f"[FindIt · {campus_label}] {title}",
                message=message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[recipient.email],
                fail_silently=True,
            )
        except Exception:
            pass
    return notif


def mark_notification_read(notification: Notification):
    if not notification.is_read:
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save(update_fields=["is_read", "read_at", "updated_at"])
