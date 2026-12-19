from functools import wraps
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse


def get_client_ip(request) -> str:
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "unknown")


def role_required(*allowed_roles):
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect(f"{reverse('accounts:login')}?next={request.get_full_path()}")
            if request.user.is_superuser and "ADMIN" in allowed_roles:
                return view_func(request, *args, **kwargs)
            if request.user.role not in allowed_roles:
                raise PermissionDenied("You do not have permission to access this portal.")
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator


class RoleRequiredMixin(LoginRequiredMixin):
    allowed_roles = ()

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if request.user.is_superuser and "ADMIN" in self.allowed_roles:
            return super().dispatch(request, *args, **kwargs)
        if self.allowed_roles and request.user.role not in self.allowed_roles:
            raise PermissionDenied("You do not have permission to access this portal.")
        return super().dispatch(request, *args, **kwargs)


def enforce_campus_access(user, campus_id):
    if not user.is_authenticated:
        raise PermissionDenied("Authentication required.")
    if user.is_superuser or user.role == user.Role.ADMIN:
        return
    if not user.campus_id or str(user.campus_id) != str(campus_id):
        raise PermissionDenied("Cross-campus access is strictly prohibited.")


def rate_limit(key_prefix: str, limit: int = 20, window_seconds: int = 60):
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if request.method in ("POST", "PUT", "PATCH", "DELETE"):
                ident = (
                    f"user:{request.user.pk}"
                    if request.user.is_authenticated
                    else f"ip:{get_client_ip(request)}"
                )
                cache_key = f"rl:{key_prefix}:{ident}"
                count = cache.get(cache_key, 0)
                if count >= limit:
                    messages.error(
                        request,
                        "Too many requests in a short period. Please wait a moment and try again.",
                    )
                    return HttpResponse("Rate limit exceeded. Please try again shortly.", status=429)
                cache.set(cache_key, count + 1, timeout=window_seconds)
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator
