from django.conf import settings


class IframeSafeCookieMiddleware:
    """
    When running in development behind an HTTPS reverse proxy (e.g. Cloud Run preview
    embedded inside an AI Studio cross-site iframe), mark auth/CSRF cookies as
    SameSite=None; Secure so browsers do not drop them inside cross-site iframes.
    Plain HTTP local requests (localhost:3000) and test client requests keep SameSite=Lax.
    """

    COOKIE_NAMES = ("csrftoken", "sessionid", "messages")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if settings.DEBUG and request.is_secure():
            for name in self.COOKIE_NAMES:
                if name in response.cookies:
                    response.cookies[name]["samesite"] = "None"
                    response.cookies[name]["secure"] = True
        return response
