from django.urls import reverse
from django.utils import timezone
from apps.ao_management.services import distribute_lost_report
from apps.reports.models import FoundReport, LostReport
from .base import FindItBaseTestCase


class CampusIsolationTests(FindItBaseTestCase):
    def setUp(self):
        self.lost_b = LostReport.objects.create(
            reporter=self.user_b1,
            campus=self.campus_b,
            category=self.category_elec,
            title="South Campus Tablet",
            description="Lost in South Campus",
            lost_date=timezone.localdate(),
            building="Main",
            specific_location="Room 1",
        )
        distribute_lost_report(self.lost_b, actor=self.user_b1)

        self.found_b = FoundReport.objects.create(
            finder=self.user_b1,
            campus=self.campus_b,
            category=self.category_elec,
            title="Found Tablet SC",
            description="Found in South Campus",
            found_date=timezone.localdate(),
            building="Main",
            specific_location="Room 2",
            current_storage_location="SC Main AO",
        )

    def test_user_cannot_access_other_campus_lost_or_found_or_submit_claim(self):
        self.client.force_login(self.user_a1)

        r1 = self.client.get(reverse("reports:lost_detail", args=[self.lost_b.pk]))
        self.assertEqual(r1.status_code, 403)

        r2 = self.client.get(reverse("reports:found_detail", args=[self.found_b.pk]))
        self.assertEqual(r2.status_code, 403)

        r3 = self.client.post(
            reverse("claims:submit_claim", args=[self.found_b.pk]),
            {
                "ownership_explanation": "Cross-campus attempt",
                "private_evidence": "Fake serial",
                "distinctive_features": "None",
            },
        )
        self.assertEqual(r3.status_code, 403)

    def test_ao_and_security_offices_belong_to_report_campus(self):
        assignments = self.lost_b.ao_assignments.all()
        self.assertEqual(assignments.count(), 1)
        self.assertEqual(assignments.first().ao_office.campus_id, self.campus_b.id)
        self.assertEqual(self.sec_a.campus_id, self.campus_a.id)
        self.assertEqual(self.sec_b.campus_id, self.campus_b.id)
