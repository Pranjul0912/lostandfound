from datetime import timedelta
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone
from apps.ao_management.models import AOAssignment
from apps.ao_management.services import distribute_lost_report, expire_overdue_assignments
from apps.reports.models import LostReport
from apps.security_management.models import CCTVRequest
from apps.security_management.services import (
    add_investigation_progress,
    create_cctv_request,
    evaluate_cctv_eligibility,
    review_cctv_request,
)
from .base import FindItBaseTestCase


class CCTVAndSecurityTests(FindItBaseTestCase):
    def _create_lost_report(self):
        report = LostReport.objects.create(
            reporter=self.user_a1,
            campus=self.campus_a,
            category=self.category_elec,
            title="Silver Watch",
            description="Lost near Block 1 corridor",
            lost_date=timezone.localdate(),
            building="Block 1",
            specific_location="Corridor",
        )
        distribute_lost_report(report, actor=self.user_a1)
        return report

    def test_cctv_blocked_while_ao_pending_and_unlocked_after_expiry(self):
        report = self._create_lost_report()
        eligible, _ = evaluate_cctv_eligibility(report, self.user_a1)
        self.assertFalse(eligible)

        # Expire all AO assignments
        expire_overdue_assignments(now=timezone.now() + timedelta(hours=25))
        eligible_after, _ = evaluate_cctv_eligibility(report, self.user_a1)
        self.assertTrue(eligible_after)

        # Manual CCTV creation succeeds
        now = timezone.now()
        cctv_req = create_cctv_request(
            lost_report=report,
            requester=self.user_a1,
            security_office=self.sec_a,
            cctv_location="Block 1 North Corridor",
            time_range_start=now - timedelta(hours=4),
            time_range_end=now - timedelta(hours=2),
            explanation="Walked through corridor at 10am.",
        )
        self.assertEqual(cctv_req.status, CCTVRequest.Status.PENDING_REVIEW)

        # Duplicate active CCTV request must be prevented
        eligible_dup, _ = evaluate_cctv_eligibility(report, self.user_a1)
        self.assertFalse(eligible_dup)

    def test_security_rejection_requires_reason_and_acceptance_progresses_investigation(self):
        report = self._create_lost_report()
        expire_overdue_assignments(now=timezone.now() + timedelta(hours=25))
        now = timezone.now()
        cctv_req = create_cctv_request(
            lost_report=report,
            requester=self.user_a1,
            security_office=self.sec_a,
            cctv_location="Library Gate",
            time_range_start=now - timedelta(hours=3),
            time_range_end=now - timedelta(hours=1),
            explanation="Dropped near turnstile.",
        )

        # Reject without reason must fail
        with self.assertRaises(ValidationError):
            review_cctv_request(
                cctv_req=cctv_req,
                officer_user=self.sec_officer_a,
                decision=CCTVRequest.Status.REJECTED,
                rejection_reason="",
            )

        # Accept & record progress
        review_cctv_request(
            cctv_req=cctv_req,
            officer_user=self.sec_officer_a,
            decision=CCTVRequest.Status.ACCEPTED,
        )
        add_investigation_progress(
            cctv_req=cctv_req,
            officer_user=self.sec_officer_a,
            new_status=CCTVRequest.Status.FOOTAGE_REVIEWED,
            message="Reviewed entrance camera feed; item spotted near guard booth.",
            findings_summary="Item retrieved and held at Security Desk.",
        )
        add_investigation_progress(
            cctv_req=cctv_req,
            officer_user=self.sec_officer_a,
            new_status=CCTVRequest.Status.ITEM_FOUND,
            message="Item confirmed in security custody.",
        )
        cctv_req.refresh_from_db()
        report.refresh_from_db()
        self.assertEqual(cctv_req.status, CCTVRequest.Status.ITEM_FOUND)
        self.assertEqual(report.status, LostReport.Status.FOUND_BY_CCTV)

        # Officer from Campus B must be denied access to Campus A's CCTV request
        self.client.force_login(self.sec_officer_b)
        resp = self.client.get(reverse("security_management:request_detail", args=[cctv_req.pk]))
        self.assertEqual(resp.status_code, 403)
