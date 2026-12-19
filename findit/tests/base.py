from django.test import TestCase
from apps.accounts.models import CustomUser
from apps.ao_management.models import AOOffice, AOOfficerProfile
from apps.campuses.models import Campus
from apps.categories.models import Category
from apps.security_management.models import SecurityOffice, SecurityOfficerProfile


class FindItBaseTestCase(TestCase):
    TEST_PASSWORD = "TestPass#2026!Secure"

    @classmethod
    def setUpTestData(cls):
        cls.campus_a = Campus.objects.create(
            name="North Campus",
            code="NC",
            address="1 North Ave",
            city="Metro",
            contact_email="nc@test.local",
        )
        cls.campus_b = Campus.objects.create(
            name="South Campus",
            code="SC",
            address="2 South Ave",
            city="Metro",
            contact_email="sc@test.local",
        )

        cls.category_elec = Category.objects.create(name="Electronics", sort_order=1)
        cls.category_docs = Category.objects.create(name="ID Cards", sort_order=2)

        cls.ao_a1 = AOOffice.objects.create(
            campus=cls.campus_a,
            name="NC Block 1 AO",
            code="NC-AO-1",
            building="Block 1",
            email="ao1@nc.local",
        )
        cls.ao_a2 = AOOffice.objects.create(
            campus=cls.campus_a,
            name="NC Library AO",
            code="NC-AO-2",
            building="Library",
            email="ao2@nc.local",
        )
        cls.ao_b1 = AOOffice.objects.create(
            campus=cls.campus_b,
            name="SC Main AO",
            code="SC-AO-1",
            building="Main",
            email="ao1@sc.local",
        )

        cls.sec_a = SecurityOffice.objects.create(
            campus=cls.campus_a,
            name="NC Security Desk",
            code="NC-SEC-1",
            location_details="Main Gate",
            email="sec@nc.local",
        )
        cls.sec_b = SecurityOffice.objects.create(
            campus=cls.campus_b,
            name="SC Security Desk",
            code="SC-SEC-1",
            location_details="East Gate",
            email="sec@sc.local",
        )

        cls.user_a1 = CustomUser.objects.create_user(
            username="user_a1",
            email="user_a1@nc.local",
            password=cls.TEST_PASSWORD,
            role=CustomUser.Role.USER,
            campus=cls.campus_a,
            is_campus_verified=True,
        )
        cls.user_a2 = CustomUser.objects.create_user(
            username="user_a2",
            email="user_a2@nc.local",
            password=cls.TEST_PASSWORD,
            role=CustomUser.Role.USER,
            campus=cls.campus_a,
            is_campus_verified=True,
        )
        cls.user_b1 = CustomUser.objects.create_user(
            username="user_b1",
            email="user_b1@sc.local",
            password=cls.TEST_PASSWORD,
            role=CustomUser.Role.USER,
            campus=cls.campus_b,
            is_campus_verified=True,
        )

        cls.ao_officer_1 = CustomUser.objects.create_user(
            username="ao_off_1",
            email="ao_off_1@nc.local",
            password=cls.TEST_PASSWORD,
            role=CustomUser.Role.AO_OFFICER,
            campus=cls.campus_a,
            is_campus_verified=True,
        )
        AOOfficerProfile.objects.create(
            user=cls.ao_officer_1, ao_office=cls.ao_a1, employee_id="EMP-A1"
        )

        cls.ao_officer_2 = CustomUser.objects.create_user(
            username="ao_off_2",
            email="ao_off_2@nc.local",
            password=cls.TEST_PASSWORD,
            role=CustomUser.Role.AO_OFFICER,
            campus=cls.campus_a,
            is_campus_verified=True,
        )
        AOOfficerProfile.objects.create(
            user=cls.ao_officer_2, ao_office=cls.ao_a2, employee_id="EMP-A2"
        )

        cls.sec_officer_a = CustomUser.objects.create_user(
            username="sec_off_a",
            email="sec_off_a@nc.local",
            password=cls.TEST_PASSWORD,
            role=CustomUser.Role.SECURITY_OFFICER,
            campus=cls.campus_a,
            is_campus_verified=True,
        )
        SecurityOfficerProfile.objects.create(
            user=cls.sec_officer_a, security_office=cls.sec_a, badge_number="BDG-A1"
        )

        cls.sec_officer_b = CustomUser.objects.create_user(
            username="sec_off_b",
            email="sec_off_b@sc.local",
            password=cls.TEST_PASSWORD,
            role=CustomUser.Role.SECURITY_OFFICER,
            campus=cls.campus_b,
            is_campus_verified=True,
        )
        SecurityOfficerProfile.objects.create(
            user=cls.sec_officer_b, security_office=cls.sec_b, badge_number="BDG-B1"
        )

        cls.admin_user = CustomUser.objects.create_user(
            username="sys_admin",
            email="admin@test.local",
            password=cls.TEST_PASSWORD,
            role=CustomUser.Role.ADMIN,
            campus=cls.campus_a,
            is_staff=True,
            is_superuser=True,
            is_campus_verified=True,
        )
