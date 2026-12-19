from django.urls import path
from . import public_views

app_name = "public"

urlpatterns = [
    path("", public_views.landing_view, name="landing"),
    path("items/", public_views.public_browse_found_view, name="browse_found"),
    path("items/<int:pk>/", public_views.public_found_detail_view, name="found_detail"),
    path("about/", public_views.about_view, name="about"),
    path("how-it-works/", public_views.how_it_works_view, name="how_it_works"),
    path("privacy/", public_views.privacy_view, name="privacy"),
    path("contact/", public_views.contact_view, name="contact"),
]
