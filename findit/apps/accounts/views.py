from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from apps.audit.services import record_audit
from apps.notifications.models import Notification
from apps.notifications.services import notify_user
from .forms import (
    CampusMembershipRequestForm,
    FindItLoginForm,
    ProfileUpdateForm,
    PublicRegistrationForm,
)
from .models import CampusMembership, CustomUser
from .permissions import rate_limit


def get_portal_url_for_user(user: CustomUser) -> str:
    if user.is_superuser or user.role == CustomUser.Role.ADMIN:
        return reverse("admin_portal:dashboard")
    if user.role == CustomUser.Role.AO_OFFICER:
        return reverse("ao_management:dashboard")
    if user.role == CustomUser.Role.SECURITY_OFFICER:
        return reverse("security_management:dashboard")
    return reverse("reports:user_dashboard")


@login_required
def portal_redirect(request):
    return redirect(get_portal_url_for_user(request.user))


@rate_limit("register", limit=15, window_seconds=60)
def register_view(request):
    if request.user.is_authenticated:
        return redirect(get_portal_url_for_user(request.user))

    if request.method == "POST":
        form = PublicRegistrationForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                user = form.save()
                CampusMembership.objects.get_or_create(
                    user=user,
                    campus=user.campus,
                    defaults={
                        "member_type": user.member_type,
                        "identification_number": user.university_id,
                        "verification_status": CampusMembership.VerificationStatus.PENDING,
                    },
                )
                notify_user(
                    recipient=user,
                    campus=user.campus,
                    event_type=Notification.EventType.ACCOUNT_REGISTERED,
                    title="Welcome to FindIt Campus Portal",
                    message=(
                        f"Your account for {user.campus.name} is active. Your campus membership verification "
                        "has been queued for administrative review."
                    ),
                    link_url=reverse("accounts:profile"),
                )
                record_audit(
                    actor=user,
                    campus=user.campus,
                    action="USER_REGISTERED",
                    target_model="CustomUser",
                    target_id=user.pk,
                    summary=f"New public registration: {user.username} ({user.campus.code})",
                    request=request,
                )
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            messages.success(request, "Account created successfully. Welcome to FindIt!")
            return redirect("reports:user_dashboard")
    else:
        form = PublicRegistrationForm()

    return render(request, "accounts/register.html", {"form": form})


@method_decorator(rate_limit("login", limit=20, window_seconds=60), name="dispatch")
class FindItLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = FindItLoginForm
    redirect_authenticated_user = True

    def get_success_url(self):
        next_url = self.get_redirect_url()
        if next_url:
            return next_url
        return get_portal_url_for_user(self.request.user)

    def form_valid(self, form):
        response = super().form_valid(form)
        record_audit(
            actor=self.request.user,
            campus=self.request.user.campus,
            action="USER_LOGIN",
            target_model="CustomUser",
            target_id=self.request.user.pk,
            summary=f"Signed in: {self.request.user.username}",
            request=self.request,
        )
        return response


class FindItLogoutView(LogoutView):
    next_page = "public:landing"


@login_required
def profile_view(request):
    user = request.user
    memberships = user.memberships.select_related("campus", "verified_by").order_by("-created_at")

    if request.method == "POST":
        action = request.POST.get("action", "profile")
        if action == "membership":
            m_form = CampusMembershipRequestForm(request.POST)
            p_form = ProfileUpdateForm(instance=user)
            if m_form.is_valid():
                campus = m_form.cleaned_data["campus"]
                CampusMembership.objects.update_or_create(
                    user=user,
                    campus=campus,
                    defaults={
                        "member_type": m_form.cleaned_data["member_type"],
                        "identification_number": m_form.cleaned_data["identification_number"],
                        "notes": m_form.cleaned_data["notes"],
                        "verification_status": CampusMembership.VerificationStatus.PENDING,
                    },
                )
                if not user.campus_id:
                    user.campus = campus
                    user.save(update_fields=["campus", "updated_at"])
                messages.success(request, "Campus membership verification request submitted.")
                return redirect("accounts:profile")
        else:
            p_form = ProfileUpdateForm(request.POST, request.FILES, instance=user)
            m_form = CampusMembershipRequestForm(
                initial={"campus": user.campus, "member_type": user.member_type, "identification_number": user.university_id}
            )
            if p_form.is_valid():
                p_form.save()
                messages.success(request, "Profile updated successfully.")
                return redirect("accounts:profile")
    else:
        p_form = ProfileUpdateForm(instance=user)
        m_form = CampusMembershipRequestForm(
            initial={"campus": user.campus, "member_type": user.member_type, "identification_number": user.university_id}
        )

    return render(
        request,
        "accounts/profile.html",
        {
            "profile_form": p_form,
            "membership_form": m_form,
            "memberships": memberships,
        },
    )
