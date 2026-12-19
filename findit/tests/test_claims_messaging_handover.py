from datetime import timedelta
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse
from django.utils import timezone
from apps.claims.models import ClaimHistory, OwnershipClaim
from apps.claims.services import review_ownership_claim, submit_ownership_claim
from apps.handovers.models import Handover
from apps.handovers.services import confirm_handover
from apps.messaging.models import ContactRequest
from apps.messaging.services import create_contact_request, respond_contact_request, send_private_message
from apps.reports.models import FoundReport, LostReport
from apps.reports.services import score_lost_vs_found
from .base import FindItBaseTestCase


class ClaimsMessagingHandoverTests(FindItBaseTestCase):
    def setUp(self):
        self.lost = LostReport.objects.create(
            reporter=self.user_a1,
            campus=self.campus_a,
            category=self.category_elec,
            title="Sony Wireless Headphones",
            description="Black Sony WH-1000XM5 headphones in fabric case.",
            lost_date=timezone.localdate(),
            building="Library",
            specific_location="Reading Hall",
            color="Black",
            brand="Sony",
        )
        self.found = FoundReport.objects.create(
            finder=self.user_a2,
            campus=self.campus_a,
            category=self.category_elec,
            title="Black Sony Headphones Case",
            description="Found wireless Sony headphones in black case at Library.",
            found_date=timezone.localdate(),
            building="Library",
            specific_location="Reading Hall",
            color="Black",
            brand="Sony",
            current_storage_location="NC Library AO",
        )

    def test_smart_matching_computes_weighted_score(self):
        result = score_lost_vs_found(self.lost, self.found)
        self.assertGreaterEqual(result["score"], 70)
        self.assertLessEqual(result["score"], 100)
        self.assertTrue(len(result["reasons"]) >= 3)

    def test_claim_evidence_privacy_approval_and_dual_handover_confirmation(self):
        claim = submit_ownership_claim(
            found_report=self.found,
            claimant=self.user_a1,
            lost_report=self.lost,
            ownership_explanation="Left on desk during morning study.",
            private_evidence="Serial ending in 9942X; inside pocket has blue microfiber cloth.",
            distinctive_features="Small scuff on left earcup.",
        )
        self.assertEqual(claim.status, OwnershipClaim.Status.PENDING)
        self.assertEqual(ClaimHistory.objects.filter(claim=claim).count(), 1)

        # Unrelated user in same campus cannot view private evidence
        other_user = self.ao_officer_1
        self.client.force_login(other_user)
        resp_forbidden = self.client.get(reverse("claims:claim_detail", args=[claim.pk]))
        self.assertEqual(resp_forbidden.status_code, 403)

        # Finder approves claim -> creates Handover, does NOT mark RECOVERED yet!
        review_ownership_claim(
            claim=claim,
            reviewer=self.user_a2,
            new_status=OwnershipClaim.Status.APPROVED,
            note="Verified microfiber cloth and serial number.",
        )
        self.found.refresh_from_db()
        self.assertEqual(self.found.status, FoundReport.Status.HANDOVER_PENDING)
        handover = Handover.objects.get(claim=claim)
        self.assertEqual(handover.status, Handover.Status.PENDING_CONFIRMATION)

        # Wrong code fails
        with self.assertRaises(ValidationError):
            confirm_handover(handover=handover, user=self.user_a1, submitted_code="WRONGCODE")

        # First party confirms -> still PENDING_CONFIRMATION, NOT RECOVERED yet
        confirm_handover(handover=handover, user=self.user_a1, submitted_code=handover.handover_code)
        handover.refresh_from_db()
        self.found.refresh_from_db()
        self.assertEqual(handover.status, Handover.Status.PENDING_CONFIRMATION)
        self.assertEqual(self.found.status, FoundReport.Status.HANDOVER_PENDING)

        # Second party confirms -> COMPLETED and RECOVERED!
        confirm_handover(handover=handover, user=self.user_a2, submitted_code=handover.handover_code)
        handover.refresh_from_db()
        self.found.refresh_from_db()
        self.lost.refresh_from_db()
        self.assertEqual(handover.status, Handover.Status.COMPLETED)
        self.assertEqual(self.found.status, FoundReport.Status.RECOVERED)
        self.assertEqual(self.lost.status, LostReport.Status.RECOVERED)

    def test_handover_code_expiry_blocks_confirmation(self):
        claim = submit_ownership_claim(
            found_report=self.found,
            claimant=self.user_a1,
            ownership_explanation="Mine",
            private_evidence="Secret tag",
            distinctive_features="Sticker",
        )
        review_ownership_claim(claim=claim, reviewer=self.user_a2, new_status=OwnershipClaim.Status.APPROVED)
        handover = Handover.objects.get(claim=claim)
        handover.code_expires_at = timezone.now() - timedelta(minutes=5)
        handover.save(update_fields=["code_expires_at"])

        with self.assertRaises(ValidationError):
            confirm_handover(handover=handover, user=self.user_a1, submitted_code=handover.handover_code)
        handover.refresh_from_db()
        self.assertEqual(handover.status, Handover.Status.EXPIRED)

    def test_contact_request_and_private_conversation_authorization(self):
        cr = create_contact_request(
            requester=self.user_a1,
            recipient=self.user_a2,
            found_report=self.found,
            initial_message="Does the case have a blue cloth inside?",
        )
        self.assertEqual(cr.status, ContactRequest.Status.PENDING)

        conv = respond_contact_request(
            contact_request=cr,
            recipient_user=self.user_a2,
            decision=ContactRequest.Status.ACCEPTED,
        )
        self.assertIsNotNone(conv)
        send_private_message(conversation=conv, sender=self.user_a2, body="Yes, it does!")

        # Unauthorized user cannot open private conversation
        self.client.force_login(self.user_b1)
        resp = self.client.get(reverse("messaging:conversation_detail", args=[conv.pk]))
        self.assertEqual(resp.status_code, 403)
