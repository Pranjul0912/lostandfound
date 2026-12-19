from django.urls import path
from . import views

app_name = "handovers"

urlpatterns = [
    path("<int:pk>/", views.handover_detail_view, name="detail"),
]
