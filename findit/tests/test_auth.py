from django.core import mail
from django.test import Client, override_settings
from django.urls import reverse
from apps.accounts.models import CampusMembership, CustomUser
from .base import FindItBaseTestCase


class AuthenticationTests(FindItBaseTestCase):
    def test_public_registration_creates_user_campus_membership_logs_in_and_loads_dashboard(self):
        resp = self.client.post(
            reverse("accounts:register"),
            {
                "username": "new_student",
                "first_name": "Neha",
                "last_name": "Kapoor",
                "email": "neha@nc.local",
                "campus": self.campus_a.pk,
                "member_type": CustomUser.MemberType.STUDENT,
                "university_id": "NC2026-88",
                "phone_number": "9990001111",
                "password1": self.TEST_PASSWORD,
                "password2": self.TEST_PASSWORD,
                # Attempt privilege escalation via POST payload
                "role": CustomUser.Role.ADMIN,
                "is_superuser": "True",
                "is_staff": "True",
            },
            follow=True,
        )
        # Verify redirect landed on USER dashboard and returned 200 OK
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.redirect_chain[0][0], reverse("reports:user_dashboard"))
        self.assertContains(resp, "Campus Member Dashboard")

        # Confirm DB user + hashed password + USER role + CampusMembership
        created = CustomUser.objects.get(username="new_student")
        self.assertEqual(created.role, CustomUser.Role.USER)
        self.assertTrue(created.is_active)
        self.assertFalse(created.is_superuser)
        self.assertFalse(created.is_staff)
        self.assertNotEqual(created.password, self.TEST_PASSWORD)
        self.assertTrue(created.check_password(self.TEST_PASSWORD))
        self.assertTrue(
            CampusMembership.objects.filter(
                user=created,
                campus=self.campus_a,
                identification_number="NC2026-88",
            ).exists()
        )

        # Normal user cannot access AO, Security, or Admin dashboards
        self.assertEqual(self.client.get(reverse("ao_management:dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("security_management:dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin_portal:dashboard")).status_code, 403)

        # Log out and log back in as the newly registered user
        out = self.client.post(reverse("accounts:logout"))
        self.assertEqual(out.status_code, 302)
        login_resp = self.client.post(
            reverse("accounts:login"),
            {"username": "new_student", "password": self.TEST_PASSWORD},
            follow=True,
        )
        self.assertEqual(login_resp.status_code, 200)
        self.assertEqual(login_resp.redirect_chain[0][0], reverse("reports:user_dashboard"))
        self.assertContains(login_resp, "Campus Member Dashboard")

    @override_settings(DEBUG=True)
    def test_proxied_https_registration_with_csrf_succeeds_and_sets_iframe_safe_cookies(self):
        csrf_client = Client(enforce_csrf_checks=True)
        proxy_headers = {
            "HTTP_HOST": "localhost:3000",
            "HTTP_X_FORWARDED_HOST": "ais-dev-example.asia-southeast1.run.app",
            "HTTP_X_FORWARDED_PROTO": "https",
        }
        get_resp = csrf_client.get(reverse("accounts:register"), **proxy_headers)
        self.assertEqual(get_resp.status_code, 200)
        self.assertEqual(get_resp.cookies["csrftoken"]["samesite"], "None")
        self.assertTrue(get_resp.cookies["csrftoken"]["secure"])

        csrf_token = get_resp.cookies["csrftoken"].value
        post_resp = csrf_client.post(
            reverse("accounts:register"),
            {
                "csrfmiddlewaretoken": csrf_token,
                "username": "proxy_student",
                "first_name": "Rohan",
                "last_name": "Verma",
                "email": "rohan@nc.local",
                "campus": self.campus_a.pk,
                "member_type": CustomUser.MemberType.STUDENT,
                "university_id": "NC2026-99",
                "password1": self.TEST_PASSWORD,
                "password2": self.TEST_PASSWORD,
            },
            HTTP_ORIGIN="https://ais-dev-example.asia-southeast1.run.app",
            HTTP_REFERER="https://ais-dev-example.asia-southeast1.run.app/accounts/register/",
            **proxy_headers,
        )
        self.assertEqual(post_resp.status_code, 302)
        self.assertEqual(post_resp["Location"], reverse("reports:user_dashboard"))
        self.assertEqual(post_resp.cookies["sessionid"]["samesite"], "None")
        self.assertTrue(post_resp.cookies["sessionid"]["secure"])

        dash_resp = csrf_client.get(reverse("reports:user_dashboard"), **proxy_headers)
        self.assertEqual(dash_resp.status_code, 200)

    def test_role_dashboard_isolation_and_missing_profile_or_membership_handling(self):
        # AO Officer: only AO dashboard allowed
        self.client.force_login(self.ao_officer_1)
        self.assertEqual(self.client.get(reverse("ao_management:dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("reports:user_dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("security_management:dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin_portal:dashboard")).status_code, 403)

        # Security Officer: only Security dashboard allowed
        self.client.force_login(self.sec_officer_a)
        self.assertEqual(self.client.get(reverse("security_management:dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("reports:user_dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("ao_management:dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin_portal:dashboard")).status_code, 403)

        # Admin: only Admin dashboard allowed
        self.client.force_login(self.admin_user)
        self.assertEqual(self.client.get(reverse("admin_portal:dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("reports:user_dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("ao_management:dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("security_management:dashboard")).status_code, 403)

        # User missing CampusMembership receives a helpful banner on USER dashboard rather than a crash
        self.client.force_login(self.user_a1)
        dash = self.client.get(reverse("reports:user_dashboard"))
        self.assertEqual(dash.status_code, 200)
        self.assertContains(dash, "campus membership record is missing")

        # AO Officer missing active AO profile receives explanatory 403 message
        unassigned_ao = CustomUser.objects.create_user(
            username="ao_no_profile",
            email="ao_noprofile@nc.local",
            password=self.TEST_PASSWORD,
            role=CustomUser.Role.AO_OFFICER,
            campus=self.campus_a,
        )
        self.client.force_login(unassigned_ao)
        ao_resp = self.client.get(reverse("ao_management:dashboard"))
        self.assertEqual(ao_resp.status_code, 403)
        self.assertContains(ao_resp, "Active AO Officer profile is required", status_code=403)

    def test_login_and_logout_flow(self):
        login_ok = self.client.login(username="user_a1", password=self.TEST_PASSWORD)
        self.assertTrue(login_ok)
        resp = self.client.get(reverse("reports:user_dashboard"))
        self.assertEqual(resp.status_code, 200)

        out = self.client.post(reverse("accounts:logout"))
        self.assertEqual(out.status_code, 302)
        resp_after = self.client.get(reverse("reports:user_dashboard"))
        self.assertEqual(resp_after.status_code, 302)

    def test_password_reset_sends_reset_email(self):
        resp = self.client.post(
            reverse("accounts:password_reset"),
            {"email": self.user_a1.email},
        )
        self.assertRedirects(resp, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(self.user_a1.email, mail.outbox[0].to)
