import io
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from apps.claims.services import submit_ownership_claim
from apps.reports.models import FoundReport, LostReport
from .base import FindItBaseTestCase


def _make_test_jpeg(name="item.jpg"):
    buf = io.BytesIO()
    Image.new("RGB", (120, 90), color=(37, 87, 214)).save(buf, format="JPEG")
    buf.seek(0)
    return SimpleUploadedFile(name, buf.read(), content_type="image/jpeg")


class PublicDiscoveryAndRedesignTests(FindItBaseTestCase):
    def test_homepage_with_zero_found_records_renders_clean_empty_state(self):
        FoundReport.objects.all().delete()
        resp = self.client.get(reverse("public:landing"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Lost something on campus?")
        self.assertContains(resp, "No found items listed right now")
        self.assertNotContains(resp, "FND-")

    def test_homepage_renders_multiple_db_records_image_and_no_image_fallback(self):
        today = timezone.localdate()
        with_img = FoundReport.objects.create(
            finder=self.user_a2,
            campus=self.campus_a,
            category=self.category_elec,
            title="Silver USB-C Laptop Charger",
            description="Found near reading table",
            found_date=today,
            building="Central Library",
            specific_location="Atrium Desk 3",
            image=_make_test_jpeg("charger.jpg"),
            current_storage_location="Library AO Desk",
        )
        no_img = FoundReport.objects.create(
            finder=self.user_a2,
            campus=self.campus_a,
            category=self.category_docs,
            title="Blue Leather Cardholder",
            description="Found near main stairs",
            found_date=today,
            building="Academic Block A",
            specific_location="2nd Floor Stairs",
            current_storage_location="Block A AO Desk",
        )
        recovered = FoundReport.objects.create(
            finder=self.user_a2,
            campus=self.campus_a,
            category=self.category_elec,
            title="Already Recovered Watch",
            description="Returned to owner",
            found_date=today,
            building="Sports Complex",
            specific_location="Gate",
            current_storage_location="AO Desk",
            status=FoundReport.Status.RECOVERED,
        )

        resp = self.client.get(reverse("public:landing"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, with_img.title)
        self.assertContains(resp, no_img.title)
        self.assertContains(resp, "No photo uploaded")
        self.assertContains(resp, reverse("protected_media", args=[with_img.image.name]))
        self.assertNotContains(resp, recovered.title)

        # Public image serves 200 for active found item, while lost media remains login-protected
        img_resp = self.client.get(reverse("protected_media", args=[with_img.image.name]))
        self.assertEqual(img_resp.status_code, 200)
        img_resp.close()

        lost = LostReport.objects.create(
            reporter=self.user_a1,
            campus=self.campus_a,
            category=self.category_elec,
            title="Lost Private Camera",
            description="Private lost report",
            lost_date=today,
            building="Block A",
            specific_location="Room 201",
            image=_make_test_jpeg("lost_private.jpg"),
        )
        lost_img_resp = self.client.get(reverse("protected_media", args=[lost.image.name]))
        self.assertEqual(lost_img_resp.status_code, 302)

        # Signed-in user from another campus also receives 200 for active public found photos,
        # while private cross-campus lost report images remain strictly 403 Forbidden.
        self.client.force_login(self.user_b1)
        cross_public_img = self.client.get(reverse("protected_media", args=[with_img.image.name]))
        self.assertEqual(cross_public_img.status_code, 200)
        cross_public_img.close()

        cross_lost_img = self.client.get(reverse("protected_media", args=[lost.image.name]))
        self.assertEqual(cross_lost_img.status_code, 403)

    def test_homepage_and_catalog_search_filters_and_empty_results(self):
        today = timezone.localdate()
        f1 = FoundReport.objects.create(
            finder=self.user_a2,
            campus=self.campus_a,
            category=self.category_elec,
            title="Black Mechanical Keyboard",
            description="Wireless compact keyboard",
            found_date=today,
            building="Robotics Lab",
            specific_location="Bench 4",
            color="Black",
            brand="Keychron",
            current_storage_location="Block A AO Desk",
        )
        f2 = FoundReport.objects.create(
            finder=self.user_a2,
            campus=self.campus_a,
            category=self.category_docs,
            title="Green Spiral Notebook",
            description="Calculus notes",
            found_date=today,
            building="Central Library",
            specific_location="Reading Desk",
            color="Green",
            current_storage_location="Library AO Desk",
        )

        # Search returning match
        hit = self.client.get(reverse("public:landing"), {"q": "Keychron"})
        self.assertEqual(hit.status_code, 200)
        self.assertContains(hit, f1.title)
        self.assertNotContains(hit, f2.title)

        # Search returning no results
        miss = self.client.get(reverse("public:landing"), {"q": "zzzznotfound999"})
        self.assertEqual(miss.status_code, 200)
        self.assertContains(miss, "No found items matched your search")
        self.assertNotContains(miss, f1.title)

        # Public browse catalog filters
        cat_resp = self.client.get(
            reverse("public:browse_found"),
            {"category": self.category_docs.pk, "sort": "title"},
        )
        self.assertEqual(cat_resp.status_code, 200)
        self.assertContains(cat_resp, f2.title)
        self.assertNotContains(cat_resp, f1.title)

    def test_public_found_detail_hides_private_claim_evidence_and_finder_contact(self):
        found = FoundReport.objects.create(
            finder=self.user_a2,
            campus=self.campus_a,
            category=self.category_elec,
            title="Silver Stylus Pen",
            description="Found near lab counter",
            found_date=timezone.localdate(),
            building="Block 1",
            specific_location="Counter 2",
            current_storage_location="Block 1 AO Desk",
        )
        submit_ownership_claim(
            found_report=found,
            claimant=self.user_a1,
            ownership_explanation="Dropped after lab.",
            private_evidence="SECRET-SERIAL-XYZ-991",
            distinctive_features="Engraved initials",
        )

        detail_resp = self.client.get(reverse("public:found_detail", args=[found.pk]))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, found.title)
        self.assertNotContains(detail_resp, "SECRET-SERIAL-XYZ-991")
        self.assertNotContains(detail_resp, self.user_a2.email)

        privacy_resp = self.client.get(reverse("public:privacy"))
        self.assertEqual(privacy_resp.status_code, 200)
