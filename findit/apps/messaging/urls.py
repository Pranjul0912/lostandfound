from django.urls import path
from . import views

app_name = "messaging"

urlpatterns = [
    path("", views.inbox_view, name="inbox"),
    path("request/", views.send_contact_request_view, name="send_contact_request"),
    path("request/<int:pk>/respond/", views.respond_contact_request_view, name="respond_contact_request"),
    path("<int:pk>/", views.conversation_detail_view, name="conversation_detail"),
    path("<int:pk>/poll/", views.conversation_poll_json, name="poll_json"),
]
