from django.urls import path
from . import views

app_name = "claims"

urlpatterns = [
    path("", views.claim_list_view, name="claim_list"),
    path("submit/<int:found_pk>/", views.submit_claim_view, name="submit_claim"),
    path("<int:pk>/", views.claim_detail_view, name="claim_detail"),
    path("<int:pk>/withdraw/", views.withdraw_claim_view, name="withdraw_claim"),
]
