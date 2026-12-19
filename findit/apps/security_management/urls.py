from django.urls import path
from . import views

app_name = "security_management"

urlpatterns = [
    path("dashboard/", views.security_dashboard, name="dashboard"),
    path("requests/", views.cctv_request_list, name="request_list"),
    path("requests/<int:pk>/", views.cctv_request_detail, name="request_detail"),
    path("history/", views.investigation_history, name="history"),
    path("user/request/<int:lost_pk>/", views.user_request_cctv, name="user_request_cctv"),
    path("user/requests/", views.user_cctv_list, name="user_cctv_list"),
]
