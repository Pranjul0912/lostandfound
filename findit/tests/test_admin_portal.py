from django.urls import reverse
from .base import FindItBaseTestCase


class AdminPortalTests(FindItBaseTestCase):
    def test_non_admin_denied_admin_portal_and_csv_export(self):
        self.client.force_login(self.user_a1)
        r1 = self.client.get(reverse("admin_portal:dashboard"))
        self.assertEqual(r1.status_code, 403)
        r2 = self.client.get(reverse("admin_portal:export_csv"))
        self.assertEqual(r2.status_code, 403)

    def test_authorized_admin_can_access_dashboard_and_export_csv(self):
        self.client.force_login(self.admin_user)
        r1 = self.client.get(reverse("admin_portal:dashboard"))
        self.assertEqual(r1.status_code, 200)
        self.assertContains(r1, "System Administration Dashboard")

        r2 = self.client.get(reverse("admin_portal:export_csv"))
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2["Content-Type"], "text/csv")
        self.assertIn("Type,Reference,Title", r2.content.decode("utf-8"))
