from .base import *  # noqa: F401, F403

DEBUG = True

if not os.environ.get("SECRET_KEY"):
    SECRET_KEY = "findit-local-development-secret-key-preserve-sessions"

# Allow local preview framing inside AI Studio iframe while preserving security middleware
MIDDLEWARE = [
    "apps.accounts.middleware.IframeSafeCookieMiddleware",
    *[m for m in MIDDLEWARE if m != "django.middleware.clickjacking.XFrameOptionsMiddleware"],
]

ALLOWED_HOSTS = ["*"]

# Trust reverse-proxy HTTPS headers forwarded by Cloud Run / nginx
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = True

CSRF_TRUSTED_ORIGINS = list(
    dict.fromkeys(
        list(CSRF_TRUSTED_ORIGINS)
        + [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "https://*.run.app",
            "https://*.aistudio.google.com",
        ]
    )
)

# Default to Lax for plain HTTP localhost; IframeSafeCookieMiddleware upgrades to None; Secure over HTTPS
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
