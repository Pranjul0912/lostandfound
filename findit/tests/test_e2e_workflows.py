import io
from datetime import timedelta
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from apps.accounts.models import CampusMembership, CustomUser
from apps.ao_management.models import AOAssignment, AOResponse
from apps.ao_management.services import expire_overdue_assignments
from apps.claims.models import OwnershipClaim
from apps.handovers.models import Handover
from apps.messaging.models import ContactRequest, Conversation, Message
from apps.notifications.models import Notification
from apps.reports.models import FoundReport, LostReport
from apps.security_management.models import CCTVRequest
from .base import FindItBaseTestCase


def _make_jpeg(name="item.jpg", content_type="image/jpeg"):
    buf = io.BytesIO()
    img = Image.new("RGB", (40, 40), color=(24, 96, 178))
    img.save(buf, format="JPEG")
    buf.seek(0)
    return SimpleUploadedFile(name, buf.read(), content_type=content_type)


class EndToEndWorkflowsTests(FindItBaseTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.user_a3 = CustomUser.objects.create_user(
            username="user_a3",
            email="user_a3@nc.local",
            password=cls.TEST_PASSWORD,
            role=CustomUser.Role.USER,
            campus=cls.campus_a,
            is_campus_verified=True,
        )

    def setUp(self):
        super().setUp()
        cache.clear()

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def test_01_registration_auto_login_dashboard_and_first_lost_report(self):
        csrf_client = Client(enforce_csrf_checks=True)
        reg_get = csrf_client.get(reverse("accounts:register"))
        self.assertEqual(reg_get.status_code, 200)
        csrf_token = reg_get.cookies["csrftoken"].value

        reg_post = csrf_client.post(
            reverse("accounts:register"),
            {
                "csrfmiddlewaretoken": csrf_token,
                "username": "new_student_nc",
                "first_name": "Riya",
                "last_name": "Menon",
                "email": "riya.menon@nc.local",
                "campus": self.campus_a.pk,
                "member_type": CustomUser.MemberType.STUDENT,
                "university_id": "NC2026-881",
                "phone_number": "555-0192",
                "password1": "StrongStudentPass#2026",
                "password2": "StrongStudentPass#2026",
            },
            follow=True,
        )
        self.assertEqual(reg_post.status_code, 200)
        self.assertEqual(reg_post.request["PATH_INFO"], reverse("reports:user_dashboard"))

        new_user = CustomUser.objects.get(username="new_student_nc")
        self.assertEqual(new_user.role, CustomUser.Role.USER)
        self.assertEqual(new_user.campus_id, self.campus_a.pk)
        self.assertTrue(
            CampusMembership.objects.filter(user=new_user, campus=self.campus_a).exists()
        )

        # Newly registered user can immediately submit a lost item report
        lost_form_get = csrf_client.get(reverse("reports:lost_create"))
        self.assertEqual(lost_form_get.status_code, 200)
        csrf_token_2 = lost_form_get.cookies["csrftoken"].value
        lost_post = csrf_client.post(
            reverse("reports:lost_create"),
            {
                "csrfmiddlewaretoken": csrf_token_2,
                "title": "Blue Engineering Notebook",
                "category": self.category_docs.pk,
                "description": "Spiral notebook with circuit notes.",
                "lost_date": timezone.localdate().isoformat(),
                "building": "Block 1",
                "specific_location": "Room 202",
                "contact_preference": LostReport.ContactPreference.IN_APP,
            },
        )
        self.assertEqual(lost_post.status_code, 302)
        report = LostReport.objects.get(reporter=new_user, title="Blue Engineering Notebook")
        self.assertEqual(AOAssignment.objects.filter(lost_report=report).count(), 2)

    def test_02_lost_report_submission_validation_photo_upload_and_dashboard_visibility(self):
        self.client.force_login(self.user_a1)
        before_count = LostReport.objects.count()

        # Invalid submission preserves entered data & renders errors without saving
        bad_resp = self.client.post(
            reverse("reports:lost_create"),
            {
                "title": "Preserved Invalid Laptop Sleeve",
                "category": self.category_elec.pk,
                "description": "",
                "lost_date": "",
                "building": "Library",
                "specific_location": "Desk 3",
                "contact_preference": LostReport.ContactPreference.IN_APP,
            },
        )
        self.assertEqual(bad_resp.status_code, 200)
        self.assertEqual(LostReport.objects.count(), before_count)
        self.assertContains(bad_resp, "Preserved Invalid Laptop Sleeve")
        self.assertContains(bad_resp, "is-invalid")

        # Valid submission with image/jpg content type succeeds & distributes
        ok_resp = self.client.post(
            reverse("reports:lost_create"),
            {
                "title": "Graphite Laptop Sleeve",
                "category": self.category_elec.pk,
                "description": "14-inch padded sleeve with USB-C cable inside.",
                "image": _make_jpeg("sleeve.jpg", content_type="image/jpg"),
                "lost_date": timezone.localdate().isoformat(),
                "building": "Block 1",
                "specific_location": "Lab 2",
                "color": "Graphite",
                "brand": "Tomtoc",
                "contact_preference": LostReport.ContactPreference.IN_APP,
            },
        )
        self.assertEqual(ok_resp.status_code, 302)
        self.assertEqual(LostReport.objects.count(), before_count + 1)

        report = LostReport.objects.get(title="Graphite Laptop Sleeve")
        self.assertTrue(bool(report.image.name))
        self.assertEqual(report.status, LostReport.Status.AO_INVESTIGATING)
        self.assertEqual(
            set(report.ao_assignments.values_list("ao_office_id", flat=True)),
            {self.ao_a1.id, self.ao_a2.id},
        )

        # Visible on detail, list, and user dashboard
        detail_resp = self.client.get(reverse("reports:lost_detail", args=[report.pk]))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, report.reference_code)
        self.assertContains(detail_resp, self.ao_a1.name)
        self.assertContains(detail_resp, self.ao_a2.name)

        dash_resp = self.client.get(reverse("reports:user_dashboard"))
        self.assertContains(dash_resp, report.reference_code)

        list_resp = self.client.get(reverse("reports:lost_list"))
        self.assertContains(list_resp, report.reference_code)

    def test_03_and_04_live_tracking_json_and_independent_ao_investigation(self):
        self.client.force_login(self.user_a1)
        self.client.post(
            reverse("reports:lost_create"),
            {
                "title": "Titanium Water Bottle",
                "category": self.category_elec.pk,
                "description": "Matte grey insulated bottle with university sticker.",
                "lost_date": timezone.localdate().isoformat(),
                "building": "Block 1",
                "specific_location": "Auditorium Row B",
                "contact_preference": LostReport.ContactPreference.IN_APP,
            },
        )
        report = LostReport.objects.get(title="Titanium Water Bottle")
        status_url = reverse("reports:lost_status_json", args=[report.pk])
        init_json = self.client.get(status_url)
        self.assertEqual(init_json.status_code, 200)
        sig_initial = init_json.json()["signature"]

        # Unrelated user cannot poll live tracking JSON
        self.client.force_login(self.user_a2)
        self.assertEqual(self.client.get(status_url).status_code, 403)

        # AO Officer 1 inspects queue & updates their assignment independently
        a1 = AOAssignment.objects.get(lost_report=report, ao_office=self.ao_a1)
        a2 = AOAssignment.objects.get(lost_report=report, ao_office=self.ao_a2)
        self.client.force_login(self.ao_officer_1)
        ao_dash = self.client.get(reverse("ao_management:dashboard"))
        self.assertEqual(ao_dash.status_code, 200)
        self.assertContains(ao_dash, report.reference_code)

        # Officer 1 cannot access Officer 2's assignment
        self.assertEqual(
            self.client.get(reverse("ao_management:assignment_detail", args=[a2.pk])).status_code,
            403,
        )

        # Officer 1 marks FOUND on a1
        ao_post = self.client.post(
            reverse("ao_management:assignment_detail", args=[a1.pk]),
            {
                "status": AOAssignment.Status.FOUND,
                "remarks": "Turned in at Block 1 Reception Desk.",
                "storage_note": "Shelf B-4",
            },
        )
        self.assertEqual(ao_post.status_code, 302)
        a1.refresh_from_db()
        a2.refresh_from_db()
        report.refresh_from_db()
        self.assertEqual(a1.status, AOAssignment.Status.FOUND)
        self.assertEqual(a2.status, AOAssignment.Status.PENDING)
        self.assertEqual(report.status, LostReport.Status.FOUND_BY_AO)
        self.assertEqual(AOResponse.objects.filter(assignment=a1).count(), 1)

        # Live tracking JSON signature changes and detail shows AO response
        self.client.force_login(self.user_a1)
        updated_json = self.client.get(status_url)
        self.assertEqual(updated_json.status_code, 200)
        self.assertNotEqual(updated_json.json()["signature"], sig_initial)
        self.assertEqual(updated_json.json()["status"], LostReport.Status.FOUND_BY_AO)

        detail_after = self.client.get(reverse("reports:lost_detail", args=[report.pk]))
        self.assertContains(detail_after, "Turned in at Block 1 Reception Desk.")
        self.assertContains(detail_after, "Shelf B-4")

    def test_05_and_06_found_creation_matching_claims_approval_competition_and_withdraw(self):
        # User A1 reports a lost item
        self.client.force_login(self.user_a1)
        self.client.post(
            reverse("reports:lost_create"),
            {
                "title": "Black Leather Cardholder",
                "category": self.category_docs.pk,
                "description": "Slim black cardholder with transit pass.",
                "lost_date": timezone.localdate().isoformat(),
                "building": "Library",
                "specific_location": "Reading Hall",
                "color": "Black",
                "brand": "Fossil",
                "contact_preference": LostReport.ContactPreference.IN_APP,
            },
        )
        lost = LostReport.objects.get(title="Black Leather Cardholder")

        # User A2 publishes a matching found item
        self.client.force_login(self.user_a2)
        invalid_found = self.client.post(
            reverse("reports:found_create"),
            {"title": "Preserved Partial Found Cardholder", "description": ""},
        )
        self.assertEqual(invalid_found.status_code, 200)
        self.assertContains(invalid_found, "Preserved Partial Found Cardholder")

        valid_found = self.client.post(
            reverse("reports:found_create"),
            {
                "title": "Black Fossil Cardholder",
                "category": self.category_docs.pk,
                "description": "Found black leather cardholder near Reading Hall.",
                "image": _make_jpeg("found_cardholder.jpg"),
                "found_date": timezone.localdate().isoformat(),
                "building": "Library",
                "specific_location": "Reading Hall",
                "color": "Black",
                "brand": "Fossil",
                "current_storage_location": "Held by Finder",
                "contact_privacy": FoundReport.ContactPrivacy.PLATFORM_ONLY,
            },
        )
        self.assertEqual(valid_found.status_code, 302)
        found = FoundReport.objects.get(title="Black Fossil Cardholder")

        # User A1 submits a claim, then withdraws it -> FoundReport returns to AVAILABLE
        self.client.force_login(self.user_a1)
        claim_resp_1 = self.client.post(
            reverse("claims:submit_claim", args=[found.pk]),
            {
                "lost_report": lost.pk,
                "ownership_explanation": "Dropped while scanning books.",
                "private_evidence": "Contains blue metro card ending 4421.",
                "distinctive_features": "Gold F stamp faded on back.",
                "additional_notes": "",
            },
        )
        self.assertEqual(claim_resp_1.status_code, 302)
        claim_1 = OwnershipClaim.objects.get(found_report=found, claimant=self.user_a1)
        found.refresh_from_db()
        self.assertEqual(found.status, FoundReport.Status.CLAIM_PENDING)

        withdraw_resp = self.client.post(reverse("claims:withdraw_claim", args=[claim_1.pk]))
        self.assertEqual(withdraw_resp.status_code, 302)
        claim_1.refresh_from_db()
        found.refresh_from_db()
        self.assertEqual(claim_1.status, OwnershipClaim.Status.WITHDRAWN)
        self.assertEqual(found.status, FoundReport.Status.AVAILABLE)

        # User A1 re-submits claim and User A3 submits competing claim
        self.client.post(
            reverse("claims:submit_claim", args=[found.pk]),
            {
                "lost_report": lost.pk,
                "ownership_explanation": "Dropped while scanning books at desk 4.",
                "private_evidence": "Blue metro card ending 4421 inside.",
                "distinctive_features": "Faded Fossil stamp.",
                "additional_notes": "",
            },
        )
        claim_a1 = OwnershipClaim.objects.filter(
            found_report=found, claimant=self.user_a1, status=OwnershipClaim.Status.PENDING
        ).latest("created_at")

        self.client.force_login(self.user_a3)
        self.client.post(
            reverse("claims:submit_claim", args=[found.pk]),
            {
                "ownership_explanation": "Think it might be mine.",
                "private_evidence": "No card details.",
                "distinctive_features": "Black color.",
                "additional_notes": "",
            },
        )
        claim_a3 = OwnershipClaim.objects.get(found_report=found, claimant=self.user_a3)

        # Finder (User A2) approves User A1's claim via HTTP POST -> Handover created & User A3 rejected
        self.client.force_login(self.user_a2)
        review_resp = self.client.post(
            reverse("claims:claim_detail", args=[claim_a1.pk]),
            {
                "new_status": OwnershipClaim.Status.APPROVED,
                "note": "Metro card digits verified.",
                "meeting_location": "Library Main Lobby",
            },
        )
        self.assertEqual(review_resp.status_code, 302)
        claim_a1.refresh_from_db()
        claim_a3.refresh_from_db()
        found.refresh_from_db()
        self.assertEqual(claim_a1.status, OwnershipClaim.Status.APPROVED)
        self.assertEqual(claim_a3.status, OwnershipClaim.Status.REJECTED)
        self.assertEqual(found.status, FoundReport.Status.HANDOVER_PENDING)
        handover = Handover.objects.get(claim=claim_a1)
        self.assertEqual(handover.status, Handover.Status.PENDING_CONFIRMATION)

        # Competing/new claims are blocked once approved/handover pending
        self.client.force_login(self.user_a3)
        blocked_claim = self.client.post(
            reverse("claims:submit_claim", args=[found.pk]),
            {
                "ownership_explanation": "Trying again.",
                "private_evidence": "Guess",
                "distinctive_features": "Black",
            },
        )
        self.assertEqual(blocked_claim.status_code, 200)
        self.assertContains(blocked_claim, "Claim Unavailable")

        # Complete dual handover -> Found + Lost RECOVERED, dashboard recovered_items == 1 (no double count!)
        schedule_time = (timezone.localtime() + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
        self.client.force_login(self.user_a2)
        sched_resp = self.client.post(
            reverse("handovers:detail", args=[handover.pk]),
            {
                "action": "schedule",
                "meeting_location": "Library Security Desk",
                "scheduled_time": schedule_time,
            },
        )
        self.assertEqual(sched_resp.status_code, 302)

        # Invalid code rejected
        bad_code = self.client.post(
            reverse("handovers:detail", args=[handover.pk]),
            {"action": "confirm", "handover_code": "INVALID"},
        )
        self.assertEqual(bad_code.status_code, 200)
        handover.refresh_from_db()
        self.assertFalse(handover.finder_confirmed)

        # Finder confirms
        self.client.post(
            reverse("handovers:detail", args=[handover.pk]),
            {"action": "confirm", "handover_code": handover.handover_code},
        )
        handover.refresh_from_db()
        self.assertTrue(handover.finder_confirmed)
        self.assertEqual(handover.status, Handover.Status.PENDING_CONFIRMATION)

        # Claimant confirms
        self.client.force_login(self.user_a1)
        self.client.post(
            reverse("handovers:detail", args=[handover.pk]),
            {"action": "confirm", "handover_code": handover.handover_code},
        )
        handover.refresh_from_db()
        found.refresh_from_db()
        lost.refresh_from_db()
        self.assertEqual(handover.status, Handover.Status.COMPLETED)
        self.assertEqual(found.status, FoundReport.Status.RECOVERED)
        self.assertEqual(lost.status, LostReport.Status.RECOVERED)

        dash_after = self.client.get(reverse("reports:user_dashboard"))
        self.assertEqual(dash_after.context["stats"]["recovered_items"], 1)

    def test_07_and_08_ao_custody_claim_review_and_ao_handover_completion(self):
        # Found item posted by faculty/user_a2 held at AO Office 1 ("NC Block 1 AO")
        self.client.force_login(self.user_a2)
        self.client.post(
            reverse("reports:found_create"),
            {
                "title": "Silver Mechanical Key Ring",
                "category": self.category_docs.pk,
                "description": "Key ring with hostel fob handed to Block 1 desk.",
                "found_date": timezone.localdate().isoformat(),
                "building": "Block 1",
                "specific_location": "Lobby",
                "current_storage_location": "NC Block 1 AO (NC-AO-1)",
                "contact_privacy": FoundReport.ContactPrivacy.PLATFORM_ONLY,
            },
        )
        found_ao = FoundReport.objects.get(title="Silver Mechanical Key Ring")

        # User A1 claims it
        self.client.force_login(self.user_a1)
        self.client.post(
            reverse("claims:submit_claim", args=[found_ao.pk]),
            {
                "ownership_explanation": "Dropped near Block 1 elevator.",
                "private_evidence": "Green keychain tag #22.",
                "distinctive_features": "Two brass keys and one locker key.",
            },
        )
        claim = OwnershipClaim.objects.get(found_report=found_ao, claimant=self.user_a1)

        # Non-responsible AO officer (Library AO) is denied access & approval
        self.client.force_login(self.ao_officer_2)
        self.assertEqual(
            self.client.get(reverse("claims:claim_detail", args=[claim.pk])).status_code,
            403,
        )

        # Responsible AO officer (Block 1 AO) sees claim on AO Dashboard, Claims List, and Found Detail
        self.client.force_login(self.ao_officer_1)
        ao_dash = self.client.get(reverse("ao_management:dashboard"))
        self.assertContains(ao_dash, claim.claim_reference)
        claims_list = self.client.get(reverse("claims:claim_list"))
        self.assertContains(claims_list, claim.claim_reference)
        found_detail = self.client.get(reverse("reports:found_detail", args=[found_ao.pk]))
        self.assertContains(found_detail, claim.claim_reference)

        # Responsible AO officer approves claim via HTTP POST
        approve_resp = self.client.post(
            reverse("claims:claim_detail", args=[claim.pk]),
            {
                "new_status": OwnershipClaim.Status.APPROVED,
                "note": "Verified locker key #22 at Block 1 desk.",
                "meeting_location": "NC Block 1 AO",
            },
        )
        self.assertEqual(approve_resp.status_code, 302)
        handover = Handover.objects.get(claim=claim)

        # Responsible AO confirms custody release & Claimant confirms receipt
        ao_confirm = self.client.post(
            reverse("handovers:detail", args=[handover.pk]),
            {"action": "confirm", "handover_code": handover.handover_code},
        )
        self.assertEqual(ao_confirm.status_code, 302)
        handover.refresh_from_db()
        self.assertTrue(handover.finder_confirmed)
        self.assertFalse(handover.claimant_confirmed)
        self.assertEqual(handover.status, Handover.Status.PENDING_CONFIRMATION)

        self.client.force_login(self.user_a1)
        user_confirm = self.client.post(
            reverse("handovers:detail", args=[handover.pk]),
            {"action": "confirm", "handover_code": handover.handover_code},
        )
        self.assertEqual(user_confirm.status_code, 302)
        handover.refresh_from_db()
        found_ao.refresh_from_db()
        self.assertEqual(handover.status, Handover.Status.COMPLETED)
        self.assertEqual(found_ao.status, FoundReport.Status.RECOVERED)

    def test_09_ao_expiry_cctv_escalation_security_investigation_and_user_tracking(self):
        self.client.force_login(self.user_a1)
        self.client.post(
            reverse("reports:lost_create"),
            {
                "title": "Black Tripod Camera Case",
                "category": self.category_elec.pk,
                "description": "Compact black tripod bag.",
                "lost_date": timezone.localdate().isoformat(),
                "building": "Block 1",
                "specific_location": "Main Corridor",
                "contact_preference": LostReport.ContactPreference.IN_APP,
            },
        )
        lost = LostReport.objects.get(title="Black Tripod Camera Case")

        # Cannot request CCTV while AO assignments are active
        blocked_cctv = self.client.get(reverse("security_management:user_request_cctv", args=[lost.pk]))
        self.assertEqual(blocked_cctv.status_code, 302)

        # Expire AO assignments (24h elapsed)
        expire_overdue_assignments(now=timezone.now() + timedelta(hours=25))
        lost.refresh_from_db()
        self.assertEqual(lost.status, LostReport.Status.AO_EXPIRED)

        # Student submits CCTV request via HTTP POST
        start_dt = (timezone.localtime() - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")
        end_dt = (timezone.localtime() - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
        cctv_create = self.client.post(
            reverse("security_management:user_request_cctv", args=[lost.pk]),
            {
                "security_office": self.sec_a.pk,
                "cctv_location": "Block 1 Ground Corridor Camera 2",
                "time_range_start": start_dt,
                "time_range_end": end_dt,
                "explanation": "Left bag near notice board before seminar.",
            },
        )
        self.assertEqual(cctv_create.status_code, 302)
        cctv_req = CCTVRequest.objects.get(lost_report=lost)

        # Security officer reviews, accepts, and updates progress to ITEM_FOUND
        self.client.force_login(self.sec_officer_a)
        sec_dash = self.client.get(reverse("security_management:dashboard"))
        self.assertContains(sec_dash, cctv_req.request_reference)

        self.client.post(
            reverse("security_management:request_detail", args=[cctv_req.pk]),
            {"action": "review", "decision": CCTVRequest.Status.ACCEPTED, "rejection_reason": ""},
        )
        self.client.post(
            reverse("security_management:request_detail", args=[cctv_req.pk]),
            {
                "action": "progress",
                "new_status": CCTVRequest.Status.ITEM_FOUND,
                "message": "Camera feed showed staff securing the tripod bag at Main Gate.",
                "findings_summary": "Item held at NC Security Desk.",
                "internal_security_notes": "CAM-B1-02 clip archived.",
                "is_visible_to_user": "on",
            },
        )
        cctv_req.refresh_from_db()
        lost.refresh_from_db()
        self.assertEqual(cctv_req.status, CCTVRequest.Status.ITEM_FOUND)
        self.assertEqual(lost.status, LostReport.Status.FOUND_BY_CCTV)

        # User sees visible progress on lost report detail but never internal security notes
        self.client.force_login(self.user_a1)
        detail = self.client.get(reverse("reports:lost_detail", args=[lost.pk]))
        self.assertContains(detail, "Item held at NC Security Desk.")
        self.assertNotContains(detail, "CAM-B1-02")

        # Security officer from Campus B receives 403
        self.client.force_login(self.sec_officer_b)
        self.assertEqual(
            self.client.get(reverse("security_management:request_detail", args=[cctv_req.pk])).status_code,
            403,
        )

    def test_10_masked_messaging_and_notifications_flow(self):
        found = FoundReport.objects.create(
            finder=self.user_a2,
            campus=self.campus_a,
            category=self.category_elec,
            title="Silver USB Flash Drive",
            description="64GB metal flash drive.",
            found_date=timezone.localdate(),
            building="Library",
            specific_location="Lab 1",
            current_storage_location="Held by Finder",
        )
        self.client.force_login(self.user_a1)
        cr_resp = self.client.post(
            reverse("messaging:send_contact_request"),
            {"found_report_id": found.pk, "initial_message": "Does it have a red lanyard?"},
        )
        self.assertEqual(cr_resp.status_code, 302)
        cr = ContactRequest.objects.get(requester=self.user_a1, found_report=found)

        # Notification created for finder
        notif = Notification.objects.filter(recipient=self.user_a2).order_by("-created_at").first()
        self.assertIsNotNone(notif)

        self.client.force_login(self.user_a2)
        notif_open = self.client.get(reverse("notifications:open", args=[notif.pk]))
        self.assertEqual(notif_open.status_code, 302)
        notif.refresh_from_db()
        self.assertTrue(notif.is_read)

        # Finder accepts contact request -> Conversation created, masked reply works
        accept_resp = self.client.post(
            reverse("messaging:respond_contact_request", args=[cr.pk]),
            {"decision": ContactRequest.Status.ACCEPTED},
        )
        self.assertEqual(accept_resp.status_code, 302)
        conv = Conversation.objects.get(contact_request=cr)

        msg_resp = self.client.post(
            reverse("messaging:conversation_detail", args=[conv.pk]),
            {"body": "Yes, small red loop attached."},
        )
        self.assertEqual(msg_resp.status_code, 302)
        self.assertEqual(Message.objects.filter(conversation=conv).count(), 2)

        poll = self.client.get(reverse("messaging:poll_json", args=[conv.pk]))
        self.assertEqual(poll.status_code, 200)
        self.assertContains(poll, "Yes, small red loop attached.")

    def test_11_public_homepage_and_browse_discovery(self):
        FoundReport.objects.create(
            finder=self.user_a2,
            campus=self.campus_a,
            category=self.category_elec,
            title="Public Search Test Earphones",
            description="White wired earphones.",
            found_date=timezone.localdate(),
            building="Cafeteria",
            specific_location="Counter",
            current_storage_location="NC Block 1 AO",
        )
        LostReport.objects.create(
            reporter=self.user_a1,
            campus=self.campus_a,
            category=self.category_elec,
            title="Private Lost Report Never Public",
            description="Must never leak to anonymous browse.",
            lost_date=timezone.localdate(),
            building="Cafeteria",
            specific_location="Counter",
        )
        home = self.client.get(reverse("public:landing"))
        self.assertEqual(home.status_code, 200)
        browse = self.client.get(reverse("public:browse_found"), {"q": "Earphones"})
        self.assertEqual(browse.status_code, 200)
        self.assertContains(browse, "Public Search Test Earphones")
        self.assertNotContains(browse, "Private Lost Report Never Public")

    def test_12_cross_campus_isolation_and_admin_oversight(self):
        found_a = FoundReport.objects.create(
            finder=self.user_a2,
            campus=self.campus_a,
            category=self.category_docs,
            title="Campus A Restricted ID",
            description="Student card.",
            found_date=timezone.localdate(),
            building="Block 1",
            specific_location="Hall",
            current_storage_location="Held by Finder",
        )
        self.client.force_login(self.user_b1)
        self.assertEqual(
            self.client.get(reverse("reports:found_detail", args=[found_a.pk])).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(reverse("claims:submit_claim", args=[found_a.pk])).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(reverse("admin_portal:dashboard")).status_code,
            403,
        )

        self.client.force_login(self.admin_user)
        for route_name in ("admin_portal:dashboard", "admin_portal:operations", "admin_portal:audit_logs"):
            resp = self.client.get(reverse(route_name))
            self.assertEqual(resp.status_code, 200)
        csv_resp = self.client.get(reverse("admin_portal:export_csv"))
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn("text/csv", csv_resp["Content-Type"])

    def test_13_dashboard_my_found_reports_and_homepage_newest_first_ordering(self):
        # Create 6 older found items with today's date, then a newly submitted item with an earlier found_date
        today = timezone.localdate()
        for idx in range(6):
            FoundReport.objects.create(
                finder=self.user_a3,
                campus=self.campus_a,
                category=self.category_docs,
                title=f"Older Seeded Found {idx}",
                description="Seeded older item.",
                found_date=today,
                building="Block 1",
                specific_location="Hall",
                current_storage_location="Held by Finder",
            )

        self.client.force_login(self.user_a2)
        past_date = (today - timedelta(days=5)).isoformat()
        create_resp = self.client.post(
            reverse("reports:found_create"),
            {
                "title": "Newly Logged Past-Date Umbrella",
                "category": self.category_docs.pk,
                "description": "Compact navy umbrella left near seminar room.",
                "found_date": past_date,
                "building": "Academic Block A",
                "specific_location": "Room 101",
                "current_storage_location": "Held by Finder",
                "contact_privacy": FoundReport.ContactPrivacy.PLATFORM_ONLY,
            },
        )
        self.assertEqual(create_resp.status_code, 302)
        newly_logged = FoundReport.objects.get(title="Newly Logged Past-Date Umbrella")

        # User dashboard must render My Found Reports section with the newly created found item
        dash = self.client.get(reverse("reports:user_dashboard"))
        self.assertEqual(dash.status_code, 200)
        self.assertContains(dash, "My Found Reports")
        self.assertContains(dash, newly_logged.reference_code)
        self.assertContains(dash, newly_logged.title)

        # Public homepage must display newly created item immediately (ordered by -created_at)
        home = self.client.get(reverse("public:landing"))
        self.assertEqual(home.status_code, 200)
        self.assertContains(home, newly_logged.title)

    def test_14_reclaim_cta_after_withdrawal_claim_review_and_handover_validation_errors(self):
        found = FoundReport.objects.create(
            finder=self.user_a2,
            campus=self.campus_a,
            category=self.category_elec,
            title="Matte Silver Stylus",
            description="Stylus found in studio.",
            found_date=timezone.localdate(),
            building="Design Lab",
            specific_location="Table 2",
            current_storage_location="Held by Finder",
        )
        self.client.force_login(self.user_a1)
        self.client.post(
            reverse("claims:submit_claim", args=[found.pk]),
            {
                "ownership_explanation": "Dropped during CAD lab.",
                "private_evidence": "Initials RM etched near clip.",
                "distinctive_features": "Missing spare nib.",
            },
        )
        first_claim = OwnershipClaim.objects.get(found_report=found, claimant=self.user_a1)
        self.client.post(reverse("claims:withdraw_claim", args=[first_claim.pk]))

        # After withdrawal, found_detail must show Submit Ownership Claim CTA again
        found_detail = self.client.get(reverse("reports:found_detail", args=[found.pk]))
        self.assertEqual(found_detail.status_code, 200)
        self.assertContains(found_detail, "Submit Ownership Claim")
        self.assertContains(found_detail, first_claim.claim_reference)

        # Re-submit claim
        self.client.post(
            reverse("claims:submit_claim", args=[found.pk]),
            {
                "ownership_explanation": "Re-submitting after checking serial.",
                "private_evidence": "Serial ends 7781.",
                "distinctive_features": "Missing spare nib.",
            },
        )
        second_claim = OwnershipClaim.objects.filter(
            found_report=found, claimant=self.user_a1, status=OwnershipClaim.Status.PENDING
        ).latest("created_at")

        # Rejecting without note shows Bootstrap alert-danger + inline error and does NOT reject
        self.client.force_login(self.user_a2)
        bad_review = self.client.post(
            reverse("claims:claim_detail", args=[second_claim.pk]),
            {"new_status": OwnershipClaim.Status.REJECTED, "note": ""},
        )
        self.assertEqual(bad_review.status_code, 200)
        self.assertContains(bad_review, "A clear reason is required")
        self.assertContains(bad_review, "alert-danger")
        second_claim.refresh_from_db()
        self.assertEqual(second_claim.status, OwnershipClaim.Status.PENDING)

        # Approve claim -> Handover created
        self.client.post(
            reverse("claims:claim_detail", args=[second_claim.pk]),
            {
                "new_status": OwnershipClaim.Status.APPROVED,
                "note": "Serial verified.",
                "meeting_location": "Design Lab Desk",
            },
        )
        handover = Handover.objects.get(claim=second_claim)

        # Wrong handover code renders field-level invalid-feedback & alert-danger
        bad_handover = self.client.post(
            reverse("handovers:detail", args=[handover.pk]),
            {"action": "confirm", "handover_code": "WRONGCODE"},
        )
        self.assertEqual(bad_handover.status_code, 200)
        self.assertContains(bad_handover, "Invalid handover verification code.")
        self.assertContains(bad_handover, "invalid-feedback")
        self.assertContains(bad_handover, "alert-danger")

