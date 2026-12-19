from django.core.cache import cache
from .services import expire_overdue_assignments


class AOExpiryMiddleware:
    """Server-side on-access expiry check throttled gently so local dev works without Redis/Celery."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not cache.get("ao_expiry_checked_recently"):
            try:
                expire_overdue_assignments()
                cache.set("ao_expiry_checked_recently", True, timeout=15)
            except Exception:
                # Safe during initial migrations or startup before tables exist
                pass
        return self.get_response(request)
