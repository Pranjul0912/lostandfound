from .models import AuditLog


def record_audit(
    *,
    actor=None,
    campus=None,
    action: str,
    target_model: str,
    target_id="",
    summary: str,
    metadata=None,
    request=None,
):
    ip = None
    if request is not None:
        xff = request.META.get("HTTP_X_FORWARDED_FOR")
        ip = xff.split(",")[0].strip() if xff else request.META.get("REMOTE_ADDR")
        if ip and ":" not in ip and "." not in ip:
            ip = None

    return AuditLog.objects.create(
        actor=actor if (actor and getattr(actor, "is_authenticated", False)) else None,
        campus=campus,
        action=action,
        target_model=target_model,
        target_id=str(target_id) if target_id is not None else "",
        summary=summary[:255],
        metadata=metadata or {},
        ip_address=ip,
    )
