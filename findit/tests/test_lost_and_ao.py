import io
from datetime import timedelta
from unittest.mock import patch
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from apps.ao_management.models import AOAssignment, AOResponse
from apps.ao_management.services import (
    distribute_lost_report,
    expire_overdue_assignments,
    submit_ao_response,
)
from apps.reports.models import LostReport
from .base import FindItBaseTestCase


def _make_valid_png():
    buf = io.BytesIO()
    img = Image.new("RGB", (32, 32), color=(53, 106, 230))
    img.save(buf, format="PNG")
    buf.seek(0)
    return SimpleUploadedFile("item.png", buf.read(), content_type="image/png")


class LostReportAndAOTests(FindItBaseTestCase):
    def test_create_lost_report_distributes_to_all_active_campus_ao_offices_without_duplicates(self):
        self.client.force_login(self.user_a1)
        resp = self.client.post(
            reverse("reports:lost_create"),
            {
                "title": "Black Scientific Calculator",
                "category": self.category_elec.pk,
                "description": "Casio FX-991EX left in lecture desk.",
                "image": _make_valid_png(),
                "lost_date": timezone.localdate().isoformat(),
                "building": "Block 1",
                "specific_location": "Hall 101",
                "color": "Black",
                "brand": "Casio",
                "contact_preference": LostReport.ContactPreference.IN_APP,
            },
        )
        self.assertEqual(resp.status_code, 302)
        report = LostReport.objects.get(title="Black Scientific Calculator")
        assignments = AOAssignment.objects.filter(lost_report=report)
        # Campus A has 2 active AO offices (ao_a1, ao_a2); Campus B's ao_b1 must NOT receive it
        self.assertEqual(assignments.count(), 2)
        office_ids = set(assignments.values_list("ao_office_id", flat=True))
        self.assertEqual(office_ids, {self.ao_a1.id, self.ao_a2.id})

        # Calling distribute again must not create duplicates
        second_run = distribute_lost_report(report, actor=self.user_a1)
        self.assertEqual(len(second_run), 0)
        self.assertEqual(AOAssignment.objects.filter(lost_report=report).count(), 2)

    def test_invalid_future_date_and_fake_image_rejected(self):
        self.client.force_login(self.user_a1)
        bad_file = SimpleUploadedFile("bad.exe", b"not-an-image", content_type="application/octet-stream")
        future = (timezone.localdate() + timedelta(days=3)).isoformat()
        resp = self.client.post(
            reverse("reports:lost_create"),
            {
                "title": "Invalid Item",
                "category": self.category_elec.pk,
                "description": "Invalid date and image",
                "image": bad_file,
                "lost_date": future,
                "building": "Block 1",
                "specific_location": "Room 2",
                "contact_preference": LostReport.ContactPreference.IN_APP,
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(LostReport.objects.filter(title="Invalid Item").exists())

    def test_independent_ao_responses_and_unauthorized_office_rejected(self):
        report = LostReport.objects.create(
            reporter=self.user_a1,
            campus=self.campus_a,
            category=self.category_docs,
            title="Campus ID Card",
            description="Dropped near library stairs",
            lost_date=timezone.localdate(),
            building="Library",
            specific_location="Stairs",
        )
        distribute_lost_report(report, actor=self.user_a1)
        a1 = AOAssignment.objects.get(lost_report=report, ao_office=self.ao_a1)
        a2 = AOAssignment.objects.get(lost_report=report, ao_office=self.ao_a2)

        # Officer 1 cannot respond to Office 2's assignment
        with self.assertRaises(PermissionDenied):
            submit_ao_response(
                assignment=a2,
                officer_user=self.ao_officer_1,
                status=AOAssignment.Status.NOT_FOUND,
                remarks="Unauthorized cross-office attempt",
            )

        # Officer 1 responds NOT_FOUND on a1; a2 remains PENDING independently
        submit_ao_response(
            assignment=a1,
            officer_user=self.ao_officer_1,
            status=AOAssignment.Status.NOT_FOUND,
            remarks="Checked Block 1 desk logbook.",
        )
        a1.refresh_from_db()
        a2.refresh_from_db()
        self.assertEqual(a1.status, AOAssignment.Status.NOT_FOUND)
        self.assertEqual(a2.status, AOAssignment.Status.PENDING)
        self.assertEqual(AOResponse.objects.filter(assignment=a1).count(), 1)

    def test_24_hour_expiry_marks_pending_expired_and_preserves_completed(self):
        report = LostReport.objects.create(
            reporter=self.user_a1,
            campus=self.campus_a,
            category=self.category_elec,
            title="Bluetooth Earbuds",
            description="White case",
            lost_date=timezone.localdate(),
            building="Block 1",
            specific_location="Lab 3",
        )
        distribute_lost_report(report, actor=self.user_a1)
        a1 = AOAssignment.objects.get(lost_report=report, ao_office=self.ao_a1)
        a2 = AOAssignment.objects.get(lost_report=report, ao_office=self.ao_a2)

        # Office 1 completes response BEFORE deadline
        submit_ao_response(
            assignment=a1,
            officer_user=self.ao_officer_1,
            status=AOAssignment.Status.NOT_FOUND,
            remarks="Not turned in at Block 1.",
        )

        # Simulate 25 hours elapsed
        expired_count = expire_overdue_assignments(now=timezone.now() + timedelta(hours=25))
        self.assertGreaterEqual(expired_count, 1)

        a1.refresh_from_db()
        a2.refresh_from_db()
        self.assertEqual(a1.status, AOAssignment.Status.NOT_FOUND)
        self.assertEqual(a2.status, AOAssignment.Status.EXPIRED)

    def test_notification_failure_does_not_roll_back_lost_report_or_ao_assignments(self):
        self.client.force_login(self.user_a1)
        with patch("apps.ao_management.services.notify_user", side_effect=RuntimeError("Notification service down")):
            resp = self.client.post(
                reverse("reports:lost_create"),
                {
                    "title": "Resilient Graphite Stylus",
                    "category": self.category_elec.pk,
                    "description": "Apple Pencil lost in Auditorium",
                    "lost_date": timezone.localdate().isoformat(),
                    "building": "Auditorium",
                    "specific_location": "Row C",
                    "contact_preference": LostReport.ContactPreference.IN_APP,
                },
            )
        self.assertEqual(resp.status_code, 302)
        report = LostReport.objects.get(title="Resilient Graphite Stylus")
        self.assertEqual(report.status, LostReport.Status.AO_INVESTIGATING)
        self.assertEqual(AOAssignment.objects.filter(lost_report=report).count(), 2)

    def test_ao_distribution_failure_rolls_back_report_and_preserves_form_data(self):
        self.client.force_login(self.user_a1)
        with patch("apps.reports.views.distribute_lost_report", side_effect=RuntimeError("Simulated AO outage")):
            resp = self.client.post(
                reverse("reports:lost_create"),
                {
                    "title": "Rollback Test Glasses",
                    "category": self.category_docs.pk,
                    "description": "Tortoiseshell glasses case",
                    "lost_date": timezone.localdate().isoformat(),
                    "building": "Science Hall",
                    "specific_location": "Desk 4",
                    "contact_preference": LostReport.ContactPreference.IN_APP,
                },
            )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(LostReport.objects.filter(title="Rollback Test Glasses").exists())
        self.assertContains(resp, "Rollback Test Glasses")
        self.assertContains(resp, "Tortoiseshell glasses case")
        self.assertContains(resp, "Please fix the following errors before submitting")

    def test_invalid_submission_preserves_entered_data_and_shows_field_errors(self):
        self.client.force_login(self.user_a1)
        resp = self.client.post(
            reverse("reports:lost_create"),
            {
                "title": "Preserved Brown Wallet",
                "category": self.category_docs.pk,
                "description": "Brown leather bifold wallet",
                "lost_date": "",
                "building": "Student Center",
                "specific_location": "",
                "contact_preference": LostReport.ContactPreference.IN_APP,
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(LostReport.objects.filter(title="Preserved Brown Wallet").exists())
        self.assertContains(resp, "Preserved Brown Wallet")
        self.assertContains(resp, "Brown leather bifold wallet")
        self.assertContains(resp, "is-invalid")
        self.assertContains(resp, "Please fix the following errors before submitting")

    def test_server_ignores_spoofed_fields_and_shows_report_on_dashboard_and_list(self):
        self.client.force_login(self.user_a1)
        resp = self.client.post(
            reverse("reports:lost_create"),
            {
                "title": "Silver Keychain Set",
                "category": self.category_docs.pk,
                "description": "Three brass keys with blue tag",
                "lost_date": timezone.localdate().isoformat(),
                "building": "Engineering Block",
                "specific_location": "Room 204",
                "contact_preference": LostReport.ContactPreference.IN_APP,
                "reporter": self.user_b1.pk,
                "campus": self.campus_b.pk,
                "status": LostReport.Status.RECOVERED,
            },
        )
        self.assertEqual(resp.status_code, 302)
        report = LostReport.objects.get(title="Silver Keychain Set")
        self.assertEqual(report.reporter, self.user_a1)
        self.assertEqual(report.campus, self.campus_a)
        self.assertEqual(report.status, LostReport.Status.AO_INVESTIGATING)
        self.assertTrue(report.reference_code.startswith("LST-"))

        # Check user dashboard and lost list
        dash_resp = self.client.get(reverse("reports:user_dashboard"))
        self.assertEqual(dash_resp.status_code, 200)
        self.assertContains(dash_resp, report.reference_code)
        self.assertContains(dash_resp, "Silver Keychain Set")
        self.assertContains(dash_resp, "Distributed (2)")
        self.assertContains(dash_resp, "0 / 2")

        list_resp = self.client.get(reverse("reports:lost_list"))
        self.assertEqual(list_resp.status_code, 200)
        self.assertContains(list_resp, report.reference_code)
        self.assertContains(list_resp, "Silver Keychain Set")
        self.assertContains(list_resp, self.category_docs.name)
        self.assertContains(list_resp, "Distributed (2)")
        self.assertContains(list_resp, "0 / 2")

        # Another user cannot view details or see report in their list
        self.client.force_login(self.user_a2)
        self.assertEqual(self.client.get(reverse("reports:lost_detail", args=[report.pk])).status_code, 403)
        other_list = self.client.get(reverse("reports:lost_list"))
        self.assertNotContains(other_list, report.reference_code)

    def test_post_without_authorized_campus_preserves_data_and_renders_error(self):
        self.user_a1.campus = None
        self.user_a1.save(update_fields=["campus"])
        self.client.force_login(self.user_a1)
        resp = self.client.post(
            reverse("reports:lost_create"),
            {
                "title": "No Campus Preserved Watch",
                "category": self.category_elec.pk,
                "description": "Digital wristwatch",
                "lost_date": timezone.localdate().isoformat(),
                "building": "Gym",
                "specific_location": "Locker 9",
                "contact_preference": LostReport.ContactPreference.IN_APP,
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(LostReport.objects.filter(title="No Campus Preserved Watch").exists())
        self.assertContains(resp, "No Campus Preserved Watch")
        self.assertContains(resp, "authorized campus")

