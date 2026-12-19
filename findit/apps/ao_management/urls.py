from django.urls import path
from . import views

app_name = "ao_management"

urlpatterns = [
    path("dashboard/", views.ao_dashboard, name="dashboard"),
    path("assignments/", views.assignment_list, name="assignment_list"),
    path("assignments/<int:pk>/", views.assignment_detail, name="assignment_detail"),
    path("history/", views.ao_history, name="history"),
]
