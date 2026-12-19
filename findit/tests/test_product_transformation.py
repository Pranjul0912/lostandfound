from datetime import timedelta
from django.contrib.auth.models import AnonymousUser
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from apps.ao_management.models import AOAssignment
from apps.ao_management.services import (
    distribute_lost_report,
    expire_overdue_assignments,
    submit_ao_response,
)
from apps.claims.models import OwnershipClaim
from apps.claims.services import review_ownership_claim, submit_ownership_claim
from apps.handovers.models import Handover
from apps.handovers.services import confirm_handover
from apps.reports.models import FoundReport, LostReport
from apps.reports.services import (
    build_lost_report_timeline,
    evaluate_claim_eligibility,
    get_lost_report_next_action,
    score_lost_vs_found,
)
from apps.security_management.models import CCTVRequest
from apps.security_management.services import (
    add_investigation_progress,
    create_cctv_request,
    review_cctv_request,
)
from .base import FindItBaseTestCase


class ProductTransformationTests(FindItBaseTestCase):
    def test_score_lost_vs_found_factor_breakdown_and_cross_campus_guard(self):
        today = timezone.localdate()
        lost = LostReport.objects.create(
            reporter=self.user_a1,
            campus=self.campus_a,
            category=self.category_elec,
            title="Silver MacBook USB-C Charger",
            description="Apple 67W charger with robotics sticker",
            lost_date=today - timedelta(days=1),
            building="Central Library",
            specific_location="Reading Atrium Desk 4",
            color="Silver",
            brand="Apple",
            identifying_features="Blue robotics sticker",
        )
        found_same = FoundReport.objects.create(
            finder=self.user_a2,
            campus=self.campus_a,
            category=self.category_elec,
            title="Apple USB-C Charger",
            description="Silver 67W MacBook charger with robotics sticker",
            found_date=today,
            building="Central Library",
            specific_location="Reading Atrium Desk 4",
            color="Silver",
            brand="Apple",
            identifying_features="Blue sticker near cable",
            current_storage_location="NC Library AO",
        )
        found_other = FoundReport.objects.create(
            finder=self.user_b1,
            campus=self.campus_b,
            category=self.category_elec,
            title="Apple USB-C Charger",
            description="Silver charger",
            found_date=today,
            building="Main",
            specific_location="Desk 1",
            color="Silver",
            brand="Apple",
            current_storage_location="SC Main AO",
        )

        cross_res = score_lost_vs_found(lost, found_other)
        self.assertEqual(cross_res["score"], 0)
        self.assertEqual(cross_res["factor_breakdown"], [])

        res = score_lost_vs_found(lost, found_same)
        self.assertGreaterEqual(res["score"], 80)
        self.assertLessEqual(res["score"], 100)
        self.assertEqual(len(res["factor_breakdown"]), 6)
        total_max = sum(f["max_points"] for f in res["factor_breakdown"])
        self.assertEqual(total_max, 100)
        for factor in res["factor_breakdown"]:
            self.assertIn("label", factor)
            self.assertIn("points", factor)
            self.assertIn("max_points", factor)
            self.assertIn("matched", factor)
            self.assertIn("detail", factor)
            self.assertGreaterEqual(factor["points"], 0)
            self.assertLessEqual(factor["points"], factor["max_points"])

    def test_timeline_includes_handover_completion_without_completed_at_attribute(self):
        today = timezone.localdate()
        lost = LostReport.objects.create(
            reporter=self.user_a1,
            campus=self.campus_a,
            category=self.category_docs,
            title="Tan Leather Wallet",
            description="Tan wallet with campus metro pass",
            lost_date=today - timedelta(days=2),
            building="Block 1",
            specific_location="Room 101",
            color="Tan",
            brand="Woodland",
        )
        distribute_lost_report(lost, actor=self.user_a1)
        found = FoundReport.objects.create(
            finder=self.user_a2,
            campus=self.campus_a,
            category=self.category_docs,
            title="Tan Wallet with Pass",
            description="Found in Block 1",
            found_date=today - timedelta(days=1),
            building="Block 1",
            specific_location="Room 101",
            color="Tan",
            brand="Woodland",
            current_storage_location="NC Block 1 AO",
        )
        claim = submit_ownership_claim(
            found_report=found,
            claimant=self.user_a1,
            lost_report=lost,
            ownership_explanation="Dropped after morning lecture.",
            private_evidence="Transit pass ending 419 inside.",
            distinctive_features="Ink mark on inner seam.",
        )
        review_ownership_claim(
            claim=claim,
            reviewer=self.user_a2,
            new_status=OwnershipClaim.Status.APPROVED,
            note="Matches details.",
            meeting_location="NC Block 1 AO Desk",
        )
        handover = Handover.objects.get(claim=claim)
        confirm_handover(handover=handover, user=self.user_a2, submitted_code=handover.handover_code)
        confirm_handover(handover=handover, user=self.user_a1, submitted_code=handover.handover_code)

        lost.refresh_from_db()
        timeline = build_lost_report_timeline(lost)
        titles = [e["title"] for e in timeline]
        self.assertIn("Lost item report submitted", titles)
        self.assertIn(f"Handover scheduled ({handover.handover_reference})", titles)
        self.assertIn(f"Handover completed ({handover.handover_reference})", titles)
        timestamps = [e["timestamp"] for e in timeline]
        self.assertEqual(timestamps, sorted(timestamps))

        # Render both lost detail & handover detail pages to verify templates never reference completed_at
        self.client.force_login(self.user_a1)
        r_lost = self.client.get(reverse("reports:lost_detail", args=[lost.pk]))
        self.assertEqual(r_lost.status_code, 200)
        self.assertContains(r_lost, handover.handover_reference)

        r_handover = self.client.get(reverse("handovers:detail", args=[handover.pk]))
        self.assertEqual(r_handover.status_code, 200)
        self.assertContains(r_handover, handover.handover_reference)

    def test_get_lost_report_next_action_states(self):
        today = timezone.localdate()
        lost = LostReport.objects.create(
            reporter=self.user_a1,
            campus=self.campus_a,
            category=self.category_elec,
            title="Teal Bottle",
            description="Insulated steel bottle",
            lost_date=today,
            building="Library",
            specific_location="Atrium",
        )
        assignments = distribute_lost_report(lost, actor=self.user_a1)

        # Pending state
        action_pending = get_lost_report_next_action(lost, assignments=assignments)
        self.assertIn("AO office checks in progress", action_pending["title"])

        # MORE_INFO requested
        a1 = assignments[0]
        submit_ao_response(
            assignment=a1,
            officer_user=self.ao_officer_1,
            status=AOAssignment.Status.MORE_INFO,
            remarks="Confirm sticker on base.",
        )
        assignments = list(lost.ao_assignments.select_related("ao_office"))
        action_more = get_lost_report_next_action(lost, assignments=assignments)
        self.assertIn("requested additional details", action_more["title"])

        # FOUND by AO overrides MORE_INFO
        submit_ao_response(
            assignment=a1,
            officer_user=self.ao_officer_1,
            status=AOAssignment.Status.FOUND,
            remarks="Located matching bottle on Shelf B.",
            storage_note="Shelf B",
        )
        assignments = list(lost.ao_assignments.select_related("ao_office"))
        action_found = get_lost_report_next_action(lost, assignments=assignments)
        self.assertIn("Visit", action_found["title"])
        self.assertEqual(action_found["tone"], "success")

        # CCTV eligible when all assignments expired
        lost2 = LostReport.objects.create(
            reporter=self.user_a1,
            campus=self.campus_a,
            category=self.category_elec,
            title="Wireless Earbuds",
            description="White earbuds",
            lost_date=today - timedelta(days=2),
            building="Block 1",
            specific_location="Hall",
        )
        distribute_lost_report(lost2, actor=self.user_a1)
        expire_overdue_assignments(now=timezone.now() + timedelta(hours=25))
        lost2.refresh_from_db()
        action_cctv = get_lost_report_next_action(
            lost2,
            assignments=list(lost2.ao_assignments.select_related("ao_office")),
            cctv_eligible=True,
        )
        self.assertIn("CCTV", action_cctv["title"])

    def test_evaluate_claim_eligibility_codes(self):
        found = FoundReport.objects.create(
            finder=self.user_a2,
            campus=self.campus_a,
            category=self.category_elec,
            title="Graphite Stylus",
            description="White digital stylus",
            found_date=timezone.localdate(),
            building="Block 1",
            specific_location="Desk 2",
            current_storage_location="NC Block 1 AO",
        )

        self.assertEqual(evaluate_claim_eligibility(found, AnonymousUser())["code"], "AUTH_REQUIRED")
        self.assertEqual(evaluate_claim_eligibility(found, self.user_a2)["code"], "IS_FINDER")
        self.assertEqual(evaluate_claim_eligibility(found, self.user_b1)["code"], "CAMPUS_MISMATCH")

        ok = evaluate_claim_eligibility(found, self.user_a1)
        self.assertTrue(ok["eligible"])
        self.assertEqual(ok["code"], "ELIGIBLE")

        submit_ownership_claim(
            found_report=found,
            claimant=self.user_a1,
            ownership_explanation="Left after lab.",
            private_evidence="Name initials engraved near cap.",
            distinctive_features="Small nick on tip.",
        )
        dup = evaluate_claim_eligibility(found, self.user_a1)
        self.assertFalse(dup["eligible"])
        self.assertEqual(dup["code"], "ACTIVE_CLAIM_EXISTS")

        found.status = FoundReport.Status.RECOVERED
        found.save(update_fields=["status"])
        unavail = evaluate_claim_eligibility(found, self.admin_user)
        self.assertFalse(unavail["eligible"])
        self.assertEqual(unavail["code"], "ITEM_UNAVAILABLE")

    def test_ao_and_security_consoles_filters_and_scoping(self):
        lost = LostReport.objects.create(
            reporter=self.user_a1,
            campus=self.campus_a,
            category=self.category_docs,
            title="Expired Lab Notebook",
            description="Blue spiral notebook",
            lost_date=timezone.localdate() - timedelta(days=2),
            building="Block 1",
            specific_location="Bench 2",
        )
        distribute_lost_report(lost, actor=self.user_a1)
        expire_overdue_assignments(now=timezone.now() + timedelta(hours=25))

        # AO console shows overdue/expired assignments and quick filter works
        self.client.force_login(self.ao_officer_1)
        ao_dash = self.client.get(reverse("ao_management:dashboard"))
        self.assertEqual(ao_dash.status_code, 200)
        self.assertContains(ao_dash, lost.reference_code)

        ao_expired = self.client.get(reverse("ao_management:assignment_list") + "?status=EXPIRED")
        self.assertEqual(ao_expired.status_code, 200)
        self.assertContains(ao_expired, lost.reference_code)

        # Security console sees AO-expired report in eligible_campus_reports before CCTV request
        self.client.force_login(self.sec_officer_a)
        sec_dash = self.client.get(reverse("security_management:dashboard"))
        self.assertEqual(sec_dash.status_code, 200)
        self.assertContains(sec_dash, lost.reference_code)

        # Campus B security officer must not see Campus A's eligible report
        self.client.force_login(self.sec_officer_b)
        sec_dash_b = self.client.get(reverse("security_management:dashboard"))
        self.assertEqual(sec_dash_b.status_code, 200)
        self.assertNotContains(sec_dash_b, lost.reference_code)

        # Submit CCTV request and test active filter & progress
        now = timezone.now()
        cctv = create_cctv_request(
            lost_report=lost,
            requester=self.user_a1,
            security_office=self.sec_a,
            cctv_location="Block 1 Corridor",
            time_range_start=now - timedelta(hours=3),
            time_range_end=now - timedelta(hours=1),
            explanation="Left on bench outside lab.",
        )
        review_cctv_request(cctv_req=cctv, officer_user=self.sec_officer_a, decision=CCTVRequest.Status.ACCEPTED)
        add_investigation_progress(
            cctv_req=cctv,
            officer_user=self.sec_officer_a,
            new_status=CCTVRequest.Status.FOOTAGE_REVIEWED,
            message="Reviewed bench corridor feed.",
            internal_security_notes="Confidential cam clip ID",
            is_visible_to_user=True,
        )

        self.client.force_login(self.sec_officer_a)
        sec_active = self.client.get(reverse("security_management:request_list") + "?status=ACTIVE")
        self.assertEqual(sec_active.status_code, 200)
        self.assertContains(sec_active, cctv.request_reference)

        # Normal user must not see internal_security_notes on lost_detail
        self.client.force_login(self.user_a1)
        user_detail = self.client.get(reverse("reports:lost_detail", args=[lost.pk]))
        self.assertEqual(user_detail.status_code, 200)
        self.assertContains(user_detail, "Reviewed bench corridor feed.")
        self.assertNotContains(user_detail, "Confidential cam clip ID")

    def test_public_pages_render_db_campus_and_office_metadata(self):
        self.campus_a.institution_label = "North State University"
        self.campus_a.service_hours = "Mon-Fri 08:00-19:00"
        self.campus_a.save()
        self.ao_a1.operating_hours = "Mon-Fri 08:30-17:00"
        self.ao_a1.phone = "+91-555-0101"
        self.ao_a1.save()

        for url_name in ["public:landing", "public:about", "public:how_it_works", "public:contact"]:
            resp = self.client.get(reverse(url_name))
            self.assertEqual(resp.status_code, 200)

        contact = self.client.get(reverse("public:contact"))
        self.assertContains(contact, self.campus_a.name)
        self.assertContains(contact, self.ao_a1.name)
        self.assertContains(contact, self.sec_a.name)
        self.assertContains(contact, "Mon-Fri 08:30-17:00")

    def test_admin_clear_demo_preserves_live_reports_and_seed_is_idempotent(self):
        live_lost = LostReport.objects.create(
            reporter=self.user_a1,
            campus=self.campus_a,
            category=self.category_elec,
            title="Live Student Laptop Charger",
            description="Genuine user report",
            lost_date=timezone.localdate(),
            building="Block 1",
            specific_location="Lab 1",
            is_demo=False,
        )
        demo_lost = LostReport.objects.create(
            reporter=self.user_a1,
            campus=self.campus_a,
            category=self.category_elec,
            title="Sample Demo Charger",
            description="Demo report",
            lost_date=timezone.localdate(),
            building="Block 1",
            specific_location="Lab 2",
            is_demo=True,
        )

        self.client.force_login(self.admin_user)
        resp = self.client.post(reverse("admin_portal:operations"), {"action": "clear_demo"})
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(LostReport.objects.filter(pk=live_lost.pk).exists())
        self.assertFalse(LostReport.objects.filter(pk=demo_lost.pk).exists())

        # Running seed_demo_data twice produces deterministic counts
        call_command("seed_demo_data", password=self.TEST_PASSWORD)
        counts_first = (
            LostReport.objects.filter(is_demo=True).count(),
            FoundReport.objects.filter(is_demo=True).count(),
        )
        call_command("seed_demo_data", password=self.TEST_PASSWORD)
        counts_second = (
            LostReport.objects.filter(is_demo=True).count(),
            FoundReport.objects.filter(is_demo=True).count(),
        )
        self.assertEqual(counts_first, counts_second)
        self.assertGreaterEqual(counts_first[0], 8)
        self.assertGreaterEqual(counts_first[1], 6)
