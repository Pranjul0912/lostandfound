import getpass
import os
import secrets
import sys
from datetime import timedelta
from pathlib import Path
from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from apps.accounts.models import CampusMembership, CustomUser
from apps.ao_management.models import AOAssignment, AOOffice, AOOfficerProfile
from apps.ao_management.services import distribute_lost_report, submit_ao_response
from apps.campuses.models import Campus
from apps.categories.models import Category
from apps.claims.models import OwnershipClaim
from apps.claims.services import review_ownership_claim, submit_ownership_claim
from apps.handovers.models import Handover
from apps.handovers.services import confirm_handover
from apps.locations.models import CampusLocation
from apps.reports.models import FoundReport, LostReport
from apps.security_management.models import CCTVRequest, SecurityOffice, SecurityOfficerProfile
from apps.security_management.services import (
    add_investigation_progress,
    create_cctv_request,
    review_cctv_request,
)


class Command(BaseCommand):
    help = "Seed idempotent demo campuses, offices, categories, locations, users, and multi-stage reports."

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            type=str,
            default="",
            help="Password for development accounts (falls back to FINDIT_DEMO_PASSWORD env var or interactive prompt).",
        )

    def _resolve_password(self, cli_password: str) -> tuple[str, bool]:
        if cli_password:
            return cli_password, False
        env_pw = os.environ.get("FINDIT_DEMO_PASSWORD", "").strip()
        if env_pw:
            return env_pw, False
        if sys.stdin.isatty():
            pw = getpass.getpass("Enter password for seeded development accounts: ").strip()
            if pw:
                return pw, False
        return secrets.token_urlsafe(12), True

    def handle(self, *args, **options):
        dev_password, generated = self._resolve_password(options["password"])
        today = timezone.localdate()
        now = timezone.now()

        with transaction.atomic():
            # 1. Campuses (create if missing; backfill empty operational metadata non-destructively)
            nec, _ = Campus.objects.get_or_create(
                code="NEC",
                defaults={
                    "name": "North Engineering Campus",
                    "institution_label": "University Campus Services",
                    "departments_summary": "Computer Science, Robotics, Central Library, Academic Block A, Hostel & Dining Zones",
                    "service_hours": "Mon-Sat 08:30-18:00 · Security Desk 24/7",
                    "address": "100 Innovation Parkway",
                    "city": "Phagwara",
                    "state": "Punjab",
                    "contact_email": "nec-helpdesk@findit-campus.local",
                    "contact_phone": "+91-1824-400-110",
                    "support_notice": "Carry your campus ID when verifying or collecting custody items at an Administrative Office.",
                    "description": "Primary engineering, robotics, and central computing campus.",
                },
            )
            nec_dirty = []
            if not nec.departments_summary:
                nec.departments_summary = "Computer Science, Robotics, Central Library, Academic Block A, Hostel & Dining Zones"
                nec_dirty.append("departments_summary")
            if not nec.service_hours:
                nec.service_hours = "Mon-Sat 08:30-18:00 · Security Desk 24/7"
                nec_dirty.append("service_hours")
            if not nec.support_notice:
                nec.support_notice = "Carry your campus ID when verifying or collecting custody items at an Administrative Office."
                nec_dirty.append("support_notice")
            if nec_dirty:
                nec.save(update_fields=[*nec_dirty, "updated_at"])

            cas, _ = Campus.objects.get_or_create(
                code="CAS",
                defaults={
                    "name": "Central Arts & Sciences Campus",
                    "institution_label": "University Campus Services",
                    "departments_summary": "Humanities Hall, Design Studios, Commerce Wing, Student Union",
                    "service_hours": "Mon-Sat 09:00-17:30 · Security Desk 24/7",
                    "address": "42 University Avenue",
                    "city": "Phagwara",
                    "state": "Punjab",
                    "contact_email": "cas-helpdesk@findit-campus.local",
                    "contact_phone": "+91-1824-400-220",
                    "support_notice": "Visit Humanities Administrative Office or Student Union AO Desk for custody inquiries.",
                    "description": "Humanities, design, commerce, and residential quad campus.",
                },
            )
            cas_dirty = []
            if not cas.departments_summary:
                cas.departments_summary = "Humanities Hall, Design Studios, Commerce Wing, Student Union"
                cas_dirty.append("departments_summary")
            if not cas.service_hours:
                cas.service_hours = "Mon-Sat 09:00-17:30 · Security Desk 24/7"
                cas_dirty.append("service_hours")
            if not cas.support_notice:
                cas.support_notice = "Visit Humanities Administrative Office or Student Union AO Desk for custody inquiries."
                cas_dirty.append("support_notice")
            if cas_dirty:
                cas.save(update_fields=[*cas_dirty, "updated_at"])

            # 2. Categories
            category_specs = [
                ("Electronics", "bi-laptop", 1),
                ("ID Cards & Wallets", "bi-credit-card", 2),
                ("Keys & Access Badges", "bi-key", 3),
                ("Books & Notebooks", "bi-book", 4),
                ("Bags & Apparel", "bi-backpack", 5),
                ("Lab & Sports Gear", "bi-tools", 6),
            ]
            cats = {}
            for name, icon, order in category_specs:
                cat, _ = Category.objects.get_or_create(
                    name=name,
                    defaults={"icon_name": icon, "sort_order": order},
                )
                cats[name] = cat

            # 3. Campus Locations
            loc_specs = [
                (nec, "Academic Block A", "2nd Floor", "Lecture Hall 204", "North Academic Zone", CampusLocation.LocationType.ACADEMIC),
                (nec, "Central Library", "Ground Floor", "Reading Atrium", "Central Knowledge Zone", CampusLocation.LocationType.LIBRARY),
                (nec, "Tech Cafeteria", "1st Floor", "East Dining Court", "Central Plaza", CampusLocation.LocationType.CAFETERIA),
                (nec, "Hostel Block H4", "Ground Floor", "Lobby & Parcel Desk", "Residential Zone", CampusLocation.LocationType.HOSTEL),
                (nec, "Innovation Sports Complex", "Ground Floor", "Indoor Court Gate", "Athletics Zone", CampusLocation.LocationType.SPORTS),
                (cas, "Humanities Hall", "1st Floor", "Seminar Room 108", "South Academic Zone", CampusLocation.LocationType.ACADEMIC),
                (cas, "Student Union", "Ground Floor", "Main Lounge", "Union Courtyard", CampusLocation.LocationType.OTHER),
                (cas, "Design Studio Wing", "2nd Floor", "Studio 205", "Creative Block", CampusLocation.LocationType.ACADEMIC),
            ]
            locs = {}
            for camp, bld, flr, rm, zone, ltype in loc_specs:
                loc, _ = CampusLocation.objects.get_or_create(
                    campus=camp,
                    building_name=bld,
                    floor_label=flr,
                    room_or_area=rm,
                    defaults={"location_type": ltype, "zone_name": zone},
                )
                if not loc.zone_name:
                    loc.zone_name = zone
                    loc.save(update_fields=["zone_name", "updated_at"])
                locs[f"{camp.code}:{bld}"] = loc

            # 4. AO Offices (Multiple per campus)
            ao_specs = [
                (nec, "NEC-AO-A", "Block A Administrative Office", "Academic Block A", "Ground Floor", "Room A-102", "ao-blocka@nec.findit.local", "+91-1824-400-112", "Mon-Sat 08:30-17:30"),
                (nec, "NEC-AO-LIB", "Central Library AO Desk", "Central Library", "Ground Floor", "Desk L-01", "ao-library@nec.findit.local", "+91-1824-400-115", "Mon-Sun 08:00-20:00"),
                (cas, "CAS-AO-HUM", "Humanities Administrative Office", "Humanities Hall", "Ground Floor", "Room H-101", "ao-humanities@cas.findit.local", "+91-1824-400-212", "Mon-Sat 09:00-17:30"),
                (cas, "CAS-AO-SU", "Student Union AO Desk", "Student Union", "Ground Floor", "Desk SU-04", "ao-union@cas.findit.local", "+91-1824-400-215", "Mon-Sat 09:00-18:00"),
            ]
            ao_map = {}
            for camp, code, name, bld, flr, rm, email, phone, hours in ao_specs:
                office, _ = AOOffice.objects.get_or_create(
                    campus=camp,
                    code=code,
                    defaults={
                        "name": name,
                        "building": bld,
                        "floor": flr,
                        "office_room": rm,
                        "email": email,
                        "phone": phone,
                        "operating_hours": hours,
                    },
                )
                dirty = []
                if not office.phone:
                    office.phone = phone
                    dirty.append("phone")
                if not office.operating_hours:
                    office.operating_hours = hours
                    dirty.append("operating_hours")
                if dirty:
                    office.save(update_fields=[*dirty, "updated_at"])
                ao_map[code] = office

            nec_ao1 = ao_map["NEC-AO-A"]
            nec_ao2 = ao_map["NEC-AO-LIB"]
            cas_ao1 = ao_map["CAS-AO-HUM"]

            # 5. Security Offices
            sec_specs = [
                (nec, "NEC-SEC-01", "NEC Campus Security Control", "Main Gate Security Annex", "security@nec.findit.local", "+91-1824-400-199", "24/7 Campus Patrol & CCTV Desk"),
                (cas, "CAS-SEC-01", "CAS Campus Security Desk", "North Quad Patrol Office", "security@cas.findit.local", "+91-1824-400-299", "24/7 Campus Patrol & CCTV Desk"),
            ]
            sec_map = {}
            for camp, code, name, loc_det, email, phone, hours in sec_specs:
                sec, _ = SecurityOffice.objects.get_or_create(
                    campus=camp,
                    code=code,
                    defaults={
                        "name": name,
                        "location_details": loc_det,
                        "email": email,
                        "phone": phone,
                        "operating_hours": hours,
                    },
                )
                dirty = []
                if not sec.phone:
                    sec.phone = phone
                    dirty.append("phone")
                if not sec.operating_hours:
                    sec.operating_hours = hours
                    dirty.append("operating_hours")
                if dirty:
                    sec.save(update_fields=[*dirty, "updated_at"])
                sec_map[code] = sec

            nec_sec = sec_map["NEC-SEC-01"]
            cas_sec = sec_map["CAS-SEC-01"]

            # 6. Users
            def ensure_user(username, email, first, last, role, campus, member_type=CustomUser.MemberType.STAFF, univ_id=""):
                user, created = CustomUser.objects.get_or_create(
                    username=username,
                    defaults={
                        "email": email,
                        "first_name": first,
                        "last_name": last,
                        "role": role,
                        "campus": campus,
                        "member_type": member_type,
                        "university_id": univ_id,
                        "is_campus_verified": True,
                        "is_staff": role == CustomUser.Role.ADMIN,
                        "is_superuser": role == CustomUser.Role.ADMIN,
                    },
                )
                if created:
                    user.set_password(dev_password)
                    user.save()
                if campus:
                    CampusMembership.objects.get_or_create(
                        user=user,
                        campus=campus,
                        defaults={
                            "member_type": member_type,
                            "identification_number": univ_id or username.upper(),
                            "verification_status": CampusMembership.VerificationStatus.VERIFIED,
                        },
                    )
                return user

            ensure_user(
                "campus_admin", "admin@findit.local", "Ananya", "Rao",
                CustomUser.Role.ADMIN, nec, CustomUser.MemberType.STAFF, "ADM-001"
            )
            student_nec = ensure_user(
                "student_nec", "aarav.sharma@nec.findit.local", "Aarav", "Sharma",
                CustomUser.Role.USER, nec, CustomUser.MemberType.STUDENT, "NEC2026CS014"
            )
            finder_nec = ensure_user(
                "faculty_nec", "meera.iyer@nec.findit.local", "Meera", "Iyer",
                CustomUser.Role.USER, nec, CustomUser.MemberType.FACULTY, "FAC-NEC-09"
            )
            student_cas = ensure_user(
                "student_cas", "rohan.verma@cas.findit.local", "Rohan", "Verma",
                CustomUser.Role.USER, cas, CustomUser.MemberType.STUDENT, "CAS2026BA021"
            )
            ao_user_1 = ensure_user(
                "ao_nec_blocka", "ao.blocka@nec.findit.local", "Vikram", "Nair",
                CustomUser.Role.AO_OFFICER, nec, CustomUser.MemberType.STAFF, "AO-NEC-101"
            )
            ao_user_2 = ensure_user(
                "ao_nec_library", "ao.library@nec.findit.local", "Priya", "Menon",
                CustomUser.Role.AO_OFFICER, nec, CustomUser.MemberType.STAFF, "AO-NEC-102"
            )
            ao_user_cas = ensure_user(
                "ao_cas_hum", "ao.hum@cas.findit.local", "Kavita", "Desai",
                CustomUser.Role.AO_OFFICER, cas, CustomUser.MemberType.STAFF, "AO-CAS-201"
            )
            sec_user_nec = ensure_user(
                "security_nec", "sec.nec@nec.findit.local", "Rajesh", "Kulkarni",
                CustomUser.Role.SECURITY_OFFICER, nec, CustomUser.MemberType.STAFF, "SEC-NEC-01"
            )
            sec_user_cas = ensure_user(
                "security_cas", "sec.cas@cas.findit.local", "Suresh", "Patel",
                CustomUser.Role.SECURITY_OFFICER, cas, CustomUser.MemberType.STAFF, "SEC-CAS-01"
            )

            AOOfficerProfile.objects.get_or_create(
                user=ao_user_1, defaults={"ao_office": nec_ao1, "employee_id": "EMP-AO-101"}
            )
            AOOfficerProfile.objects.get_or_create(
                user=ao_user_2, defaults={"ao_office": nec_ao2, "employee_id": "EMP-AO-102"}
            )
            AOOfficerProfile.objects.get_or_create(
                user=ao_user_cas, defaults={"ao_office": cas_ao1, "employee_id": "EMP-AO-201"}
            )
            SecurityOfficerProfile.objects.get_or_create(
                user=sec_user_nec, defaults={"security_office": nec_sec, "badge_number": "BADGE-NEC-01"}
            )
            SecurityOfficerProfile.objects.get_or_create(
                user=sec_user_cas, defaults={"security_office": cas_sec, "badge_number": "BADGE-CAS-01"}
            )

            # Mark any previously seeded DEMO records as is_demo=True
            LostReport.objects.filter(reference_code__startswith="LST-2026-DEMO", is_demo=False).update(is_demo=True)
            FoundReport.objects.filter(reference_code__startswith="FND-2026-DEMO", is_demo=False).update(is_demo=True)

            # 7. Demo Lost Reports (all 8 item types + varied lifecycle states, idempotent by reference_code)
            # 7a. Laptop charger (PENDING AO checks)
            if not LostReport.objects.filter(reference_code="LST-2026-DEMO01").exists():
                lr1 = LostReport.objects.create(
                    reference_code="LST-2026-DEMO01",
                    reporter=student_nec,
                    campus=nec,
                    category=cats["Electronics"],
                    location=locs.get("NEC:Central Library"),
                    title="Silver MacBook Pro 14 Charger & Sleeve",
                    description="Left my charcoal laptop sleeve containing a 67W Apple USB-C adapter near the library window table.",
                    lost_date=today - timedelta(days=1),
                    building="Central Library",
                    floor="Ground Floor",
                    specific_location="Reading Atrium Desk 12",
                    color="Charcoal Gray",
                    brand="Apple",
                    identifying_features="Small blue robotics club sticker inside sleeve flap.",
                    is_demo=True,
                )
                distribute_lost_report(lr1, actor=student_nec)

            # 7b. Student ID card (AO_EXPIRED, eligible for CCTV request)
            if not LostReport.objects.filter(reference_code="LST-2026-DEMO02").exists():
                lr2 = LostReport.objects.create(
                    reference_code="LST-2026-DEMO02",
                    reporter=student_nec,
                    campus=nec,
                    category=cats["ID Cards & Wallets"],
                    location=locs.get("NEC:Academic Block A"),
                    title="Student ID Card & Navy Leather Cardholder",
                    description="Campus Student ID card inside a slim navy leather cardholder dropped between Lecture Hall 204 and Tech Cafeteria.",
                    lost_date=today - timedelta(days=3),
                    building="Academic Block A",
                    floor="2nd Floor",
                    specific_location="Outside Lecture Hall 204",
                    color="Navy Blue",
                    brand="Fossil",
                    identifying_features="Embossed initials A.S. on bottom corner with blue library barcode sticker.",
                    is_demo=True,
                )
                assignments = distribute_lost_report(lr2, actor=student_nec)
                expired_time = now - timedelta(hours=2)
                for a in assignments:
                    a.deadline_at = expired_time
                    a.status = AOAssignment.Status.EXPIRED
                    a.save(update_fields=["deadline_at", "status", "updated_at"])
                lr2.status = LostReport.Status.AO_EXPIRED
                lr2.save(update_fields=["status", "updated_at"])

            # 7c. CAS Textbook / Notebook
            if not LostReport.objects.filter(reference_code="LST-2026-DEMO03").exists():
                lr3 = LostReport.objects.create(
                    reference_code="LST-2026-DEMO03",
                    reporter=student_cas,
                    campus=cas,
                    category=cats["Books & Notebooks"],
                    location=locs.get("CAS:Humanities Hall"),
                    title="Hardcover Microeconomics Textbook & Lecture Notebook",
                    description="Green hardcover textbook with sticky tabs and spiral notes inside Seminar Room 108.",
                    lost_date=today - timedelta(days=1),
                    building="Humanities Hall",
                    floor="1st Floor",
                    specific_location="Seminar Room 108",
                    color="Green",
                    brand="Pearson",
                    is_demo=True,
                )
                distribute_lost_report(lr3, actor=student_cas)

            # 7d. Backpack (FOUND_BY_AO via Block A AO + NOT_FOUND via Library AO)
            if not LostReport.objects.filter(reference_code="LST-2026-DEMO04").exists():
                lr4 = LostReport.objects.create(
                    reference_code="LST-2026-DEMO04",
                    reporter=student_nec,
                    campus=nec,
                    category=cats["Bags & Apparel"],
                    location=locs.get("NEC:Academic Block A"),
                    title="Charcoal Canvas Backpack with Lab Folder",
                    description="Medium charcoal canvas backpack containing circuit lab sheets and a stainless ruler.",
                    lost_date=today - timedelta(days=2),
                    building="Academic Block A",
                    floor="2nd Floor",
                    specific_location="Lecture Hall 204 Front Row",
                    color="Charcoal",
                    brand="Wildcraft",
                    identifying_features="Orange paracord zipper pull on front pocket.",
                    is_demo=True,
                )
                assignments4 = distribute_lost_report(lr4, actor=student_nec)
                for a in assignments4:
                    if a.ao_office_id == nec_ao1.id:
                        submit_ao_response(
                            assignment=a,
                            officer_user=ao_user_1,
                            status=AOAssignment.Status.FOUND,
                            remarks="Backpack handed in by classroom attendant after afternoon lecture.",
                            storage_note="Block A AO Custody Shelf 3 (Tag #BA-44)",
                        )
                    elif a.ao_office_id == nec_ao2.id:
                        submit_ao_response(
                            assignment=a,
                            officer_user=ao_user_2,
                            status=AOAssignment.Status.NOT_FOUND,
                            remarks="Checked Central Library baggage rack; no matching charcoal Wildcraft bag logged.",
                        )

            # 7e. Water bottle (MORE_INFO requested by Library AO)
            if not LostReport.objects.filter(reference_code="LST-2026-DEMO05").exists():
                lr5 = LostReport.objects.create(
                    reference_code="LST-2026-DEMO05",
                    reporter=student_nec,
                    campus=nec,
                    category=cats["Lab & Sports Gear"],
                    location=locs.get("NEC:Central Library"),
                    title="Matte Teal Insulated Steel Water Bottle",
                    description="750ml insulated stainless steel water bottle left near the library charging counter.",
                    lost_date=today - timedelta(days=1),
                    building="Central Library",
                    floor="Ground Floor",
                    specific_location="Reading Atrium Charging Counter",
                    color="Teal",
                    brand="Milton",
                    identifying_features="Matte finish with minor dent near base.",
                    is_demo=True,
                )
                assignments5 = distribute_lost_report(lr5, actor=student_nec)
                for a in assignments5:
                    if a.ao_office_id == nec_ao2.id:
                        submit_ao_response(
                            assignment=a,
                            officer_user=ao_user_2,
                            status=AOAssignment.Status.MORE_INFO,
                            remarks="We have two teal bottles in custody. Confirm cap style and any sticker on the lower rim.",
                        )

            # 7f. Earbuds (Expired AO -> Active CCTV investigation with FOOTAGE_REVIEWED updates)
            if not LostReport.objects.filter(reference_code="LST-2026-DEMO06").exists():
                lr6 = LostReport.objects.create(
                    reference_code="LST-2026-DEMO06",
                    reporter=student_nec,
                    campus=nec,
                    category=cats["Electronics"],
                    location=locs.get("NEC:Tech Cafeteria"),
                    title="White Wireless Earbuds Charging Case",
                    description="Compact white wireless earbuds case dropped near the east dining tray return counter.",
                    lost_date=today - timedelta(days=4),
                    building="Tech Cafeteria",
                    floor="1st Floor",
                    specific_location="East Dining Tray Counter",
                    color="White",
                    brand="Nothing",
                    identifying_features="Transparent upper lid with faint scratch beside hinge.",
                    is_demo=True,
                )
                assignments6 = distribute_lost_report(lr6, actor=student_nec)
                expired_time6 = now - timedelta(hours=10)
                for a in assignments6:
                    a.deadline_at = expired_time6
                    a.status = AOAssignment.Status.EXPIRED
                    a.save(update_fields=["deadline_at", "status", "updated_at"])
                lr6.status = LostReport.Status.AO_EXPIRED
                lr6.save(update_fields=["status", "updated_at"])

                cctv1 = create_cctv_request(
                    lost_report=lr6,
                    requester=student_nec,
                    security_office=nec_sec,
                    cctv_location="Tech Cafeteria East Dining Corridor (Cam TC-04)",
                    time_range_start=now - timedelta(days=4, hours=3),
                    time_range_end=now - timedelta(days=4, hours=1),
                    explanation="Sat at corner table near tray counter between 13:00 and 15:00 before heading to Block A.",
                )
                review_cctv_request(cctv_req=cctv1, officer_user=sec_user_nec, decision="ACCEPTED")
                add_investigation_progress(
                    cctv_req=cctv1,
                    officer_user=sec_user_nec,
                    new_status=CCTVRequest.Status.FOOTAGE_REVIEWED,
                    message="Reviewed Camera TC-04 feed from 13:15 to 14:45. Staff cleared the corner table at 14:22 and carried an item toward the East Security Post.",
                    findings_summary="Cafeteria staff retrieved a small white case from Table E-04 at 14:22; verifying logbook handoff.",
                    internal_security_notes="Clip archived under NEC-CLIP-2026-061. Follow up with Cafeteria Supervisor Shift B.",
                    is_visible_to_user=True,
                )

            # 7g. Notebook (Expired AO -> Pending Review CCTV request)
            if not LostReport.objects.filter(reference_code="LST-2026-DEMO07").exists():
                lr7 = LostReport.objects.create(
                    reference_code="LST-2026-DEMO07",
                    reporter=student_nec,
                    campus=nec,
                    category=cats["Books & Notebooks"],
                    location=locs.get("NEC:Academic Block A"),
                    title="Spiral-Bound Engineering Physics Lab Notebook",
                    description="A4 spiral notebook with handwritten lab circuit graphs and name label on inside cover.",
                    lost_date=today - timedelta(days=5),
                    building="Academic Block A",
                    floor="2nd Floor",
                    specific_location="Corridor Bench outside Lab 208",
                    color="Dark Blue",
                    brand="Classmate",
                    identifying_features="Blue sticky tabs marking experiments 1 through 6.",
                    is_demo=True,
                )
                assignments7 = distribute_lost_report(lr7, actor=student_nec)
                expired_time7 = now - timedelta(hours=6)
                for a in assignments7:
                    a.deadline_at = expired_time7
                    a.status = AOAssignment.Status.EXPIRED
                    a.save(update_fields=["deadline_at", "status", "updated_at"])
                lr7.status = LostReport.Status.AO_EXPIRED
                lr7.save(update_fields=["status", "updated_at"])

                create_cctv_request(
                    lost_report=lr7,
                    requester=student_nec,
                    security_office=nec_sec,
                    cctv_location="Academic Block A 2nd Floor West Hallway",
                    time_range_start=now - timedelta(days=5, hours=2),
                    time_range_end=now - timedelta(days=5),
                    explanation="Left notebook on hallway bench while waiting for lab viva sign-off.",
                )

            # 8. Found Reports (including Wallet Recovery, Keys Pending Handover, Student ID, Water Bottle, Laptop Charger)
            if not FoundReport.objects.filter(reference_code="FND-2026-DEMO01").exists():
                FoundReport.objects.create(
                    reference_code="FND-2026-DEMO01",
                    finder=finder_nec,
                    campus=nec,
                    category=cats["Electronics"],
                    location=locs.get("NEC:Central Library"),
                    title="Charcoal Laptop Sleeve with USB-C Charger",
                    description="Found a charcoal laptop sleeve and white Apple USB-C power adapter on reading desk.",
                    found_date=today - timedelta(days=1),
                    building="Central Library",
                    floor="Ground Floor",
                    specific_location="Reading Atrium Desk 12",
                    color="Charcoal Gray",
                    brand="Apple",
                    identifying_features="Has a small club sticker inside the inner pocket.",
                    current_storage_location="Central Library AO Desk (NEC-AO-LIB · Shelf B2)",
                    is_demo=True,
                )

            if not FoundReport.objects.filter(reference_code="FND-2026-DEMO02").exists():
                FoundReport.objects.create(
                    reference_code="FND-2026-DEMO02",
                    finder=finder_nec,
                    campus=nec,
                    category=cats["Keys & Access Badges"],
                    location=locs.get("NEC:Tech Cafeteria"),
                    title="Keychain with Brass Locker Key & Lab Fob",
                    description="Set of two keys with a teal campus lanyard found near the cafeteria steps.",
                    found_date=today,
                    building="Tech Cafeteria",
                    floor="1st Floor",
                    specific_location="East Entrance Steps",
                    color="Teal",
                    brand="Yale",
                    identifying_features="Stamped locker number tag covered for verification.",
                    current_storage_location="Block A Administrative Office (NEC-AO-A)",
                    is_demo=True,
                )

            if not FoundReport.objects.filter(reference_code="FND-2026-DEMO03").exists():
                FoundReport.objects.create(
                    reference_code="FND-2026-DEMO03",
                    finder=finder_nec,
                    campus=nec,
                    category=cats["ID Cards & Wallets"],
                    location=locs.get("NEC:Academic Block A"),
                    title="Navy Cardholder Sleeve with Student ID",
                    description="Found a navy leather cardholder sleeve outside Lecture Hall 204 containing a university smart ID card.",
                    found_date=today - timedelta(days=2),
                    building="Academic Block A",
                    floor="2nd Floor",
                    specific_location="Outside Lecture Hall 204",
                    color="Navy Blue",
                    brand="Fossil",
                    identifying_features="Embossed initials on corner; registration number withheld for verification.",
                    current_storage_location="Block A Administrative Office (NEC-AO-A)",
                    is_demo=True,
                )

            if not FoundReport.objects.filter(reference_code="FND-2026-DEMO04").exists():
                FoundReport.objects.create(
                    reference_code="FND-2026-DEMO04",
                    finder=finder_nec,
                    campus=nec,
                    category=cats["Lab & Sports Gear"],
                    location=locs.get("NEC:Central Library"),
                    title="Insulated Teal Water Bottle (750ml)",
                    description="Matte teal insulated stainless steel bottle found next to library charging counter.",
                    found_date=today - timedelta(days=1),
                    building="Central Library",
                    floor="Ground Floor",
                    specific_location="Reading Atrium Charging Counter",
                    color="Teal",
                    brand="Milton",
                    identifying_features="Small dent on bottom rim; cap type withheld.",
                    current_storage_location="Central Library AO Desk (NEC-AO-LIB)",
                    is_demo=True,
                )

            # 8e. Wallet (Full Claim Approved + Handover Completed -> RECOVERED)
            if not LostReport.objects.filter(reference_code="LST-2026-DEMO08").exists():
                lr8 = LostReport.objects.create(
                    reference_code="LST-2026-DEMO08",
                    reporter=student_nec,
                    campus=nec,
                    category=cats["ID Cards & Wallets"],
                    location=locs.get("NEC:Tech Cafeteria"),
                    title="Tan Bifold Wallet with Campus Transit Pass",
                    description="Tan bifold leather wallet misplaced after lunch near the East Dining Court.",
                    lost_date=today - timedelta(days=6),
                    building="Tech Cafeteria",
                    floor="1st Floor",
                    specific_location="East Dining Court Table 7",
                    color="Tan",
                    brand="Woodland",
                    identifying_features="Includes metro smartcard ending in 419 and red folded receipt.",
                    is_demo=True,
                )
                assignments8 = distribute_lost_report(lr8, actor=student_nec)
                for a in assignments8:
                    if a.ao_office_id == nec_ao1.id:
                        submit_ao_response(
                            assignment=a,
                            officer_user=ao_user_1,
                            status=AOAssignment.Status.NOT_FOUND,
                            remarks="Checked afternoon deposits at Block A; not turned in here.",
                        )
                    elif a.ao_office_id == nec_ao2.id:
                        submit_ao_response(
                            assignment=a,
                            officer_user=ao_user_2,
                            status=AOAssignment.Status.NOT_FOUND,
                            remarks="Not logged at Library desk.",
                        )

                fnd5, _ = FoundReport.objects.get_or_create(
                    reference_code="FND-2026-DEMO05",
                    defaults={
                        "finder": finder_nec,
                        "campus": nec,
                        "category": cats["ID Cards & Wallets"],
                        "location": locs.get("NEC:Tech Cafeteria"),
                        "title": "Tan Leather Bifold Wallet Found Near Dining Court",
                        "description": "Found a tan Woodland bifold wallet with transit pass on Table 7.",
                        "found_date": today - timedelta(days=6),
                        "building": "Tech Cafeteria",
                        "floor": "1st Floor",
                        "specific_location": "East Dining Court Table 7",
                        "color": "Tan",
                        "brand": "Woodland",
                        "identifying_features": "Contains transit pass and store receipt.",
                        "current_storage_location": "Block A Administrative Office (NEC-AO-A)",
                        "is_demo": True,
                    },
                )
                claim1 = submit_ownership_claim(
                    found_report=fnd5,
                    claimant=student_nec,
                    lost_report=lr8,
                    ownership_explanation="Dropped after lunch at Table 7 before 14:00 lab.",
                    private_evidence="Transit card last 3 digits 419 plus folded bookstore receipt inside inner sleeve.",
                    distinctive_features="Slight ink mark on left inner pocket seam.",
                )
                review_ownership_claim(
                    claim=claim1,
                    reviewer=finder_nec,
                    new_status=OwnershipClaim.Status.APPROVED,
                    note="Verified transit pass digits and bookstore receipt.",
                    meeting_location="Block A Administrative Office (Room A-102)",
                )
                handover1 = Handover.objects.get(claim=claim1)
                confirm_handover(handover=handover1, user=finder_nec, submitted_code=handover1.handover_code)
                confirm_handover(handover=handover1, user=student_nec, submitted_code=handover1.handover_code)

            # 8f. Keys (Approved claim with PENDING_CONFIRMATION Handover)
            if not LostReport.objects.filter(reference_code="LST-2026-DEMO09").exists():
                lr9 = LostReport.objects.create(
                    reference_code="LST-2026-DEMO09",
                    reporter=student_nec,
                    campus=nec,
                    category=cats["Keys & Access Badges"],
                    location=locs.get("NEC:Hostel Block H4"),
                    title="Hostel Room Key & Silver RFID Tag",
                    description="Silver RFID hostel access fob attached to a stainless key ring near Hostel H4 parcel desk.",
                    lost_date=today - timedelta(days=2),
                    building="Hostel Block H4",
                    floor="Ground Floor",
                    specific_location="Lobby & Parcel Desk",
                    color="Silver",
                    brand="Dormakaba",
                    identifying_features="Engraved room tag H4-218 on back of silver key ring.",
                    is_demo=True,
                )
                assignments9 = distribute_lost_report(lr9, actor=student_nec)
                for a in assignments9:
                    if a.ao_office_id == nec_ao2.id:
                        submit_ao_response(
                            assignment=a,
                            officer_user=ao_user_2,
                            status=AOAssignment.Status.NOT_FOUND,
                            remarks="No hostel RFID tags logged at Central Library.",
                        )

                fnd6, _ = FoundReport.objects.get_or_create(
                    reference_code="FND-2026-DEMO06",
                    defaults={
                        "finder": finder_nec,
                        "campus": nec,
                        "category": cats["Keys & Access Badges"],
                        "location": locs.get("NEC:Hostel Block H4"),
                        "title": "Silver RFID Access Tag & Locker Key Ring",
                        "description": "Found a silver hostel RFID fob and metal key near Hostel H4 parcel desk.",
                        "found_date": today - timedelta(days=2),
                        "building": "Hostel Block H4",
                        "floor": "Ground Floor",
                        "specific_location": "Lobby & Parcel Desk",
                        "color": "Silver",
                        "brand": "Dormakaba",
                        "identifying_features": "Room number tag covered until owner verifies.",
                        "current_storage_location": "Block A Administrative Office (NEC-AO-A)",
                        "is_demo": True,
                    },
                )
                claim2 = submit_ownership_claim(
                    found_report=fnd6,
                    claimant=student_nec,
                    lost_report=lr9,
                    ownership_explanation="Slipped out of jacket pocket while signing for a parcel at H4 lobby.",
                    private_evidence="Back of key tag is engraved H4-218 and the RFID fob has a tiny red dot marker.",
                    distinctive_features="Two-ring carabiner clip with H4-218 engraving.",
                )
                review_ownership_claim(
                    claim=claim2,
                    reviewer=finder_nec,
                    new_status=OwnershipClaim.Status.APPROVED,
                    note="Tag engraving H4-218 matches custody record.",
                    meeting_location="Block A Administrative Office (Room A-102)",
                )

            # 8g. CAS Found item
            if not FoundReport.objects.filter(reference_code="FND-2026-CAS01").exists():
                FoundReport.objects.create(
                    reference_code="FND-2026-CAS01",
                    finder=student_cas,
                    campus=cas,
                    category=cats["Bags & Apparel"],
                    location=locs.get("CAS:Student Union"),
                    title="Navy Canvas Tote Bag with Sketchpad",
                    description="Found a navy canvas tote bag containing an A4 drawing pad near the Student Union lounge.",
                    found_date=today - timedelta(days=1),
                    building="Student Union",
                    floor="Ground Floor",
                    specific_location="Main Lounge Sofa",
                    color="Navy Blue",
                    brand="Muji",
                    identifying_features="Embroidered flower patch on strap.",
                    current_storage_location="Student Union AO Desk (CAS-AO-SU)",
                    is_demo=True,
                )

            demo_image_map = {
                "FND-2026-DEMO01": "found_laptop_sleeve.jpg",
                "FND-2026-DEMO02": "found_keychain_fob.jpg",
                "FND-2026-DEMO04": "found_teal_bottle.jpg",
                "FND-2026-DEMO05": "found_tan_wallet.jpg",
                "FND-2026-CAS01": "found_canvas_tote.jpg",
            }
            demo_img_dir = Path(settings.BASE_DIR) / "static" / "images" / "demo_items"
            for ref_code, img_name in demo_image_map.items():
                img_path = demo_img_dir / img_name
                if not img_path.is_file():
                    continue
                found_obj = FoundReport.objects.filter(reference_code=ref_code, is_demo=True).first()
                if found_obj and not found_obj.image:
                    with open(img_path, "rb") as fh:
                        found_obj.image.save(img_name, File(fh), save=True)

        self.stdout.write(self.style.SUCCESS("Seeded FindIt multi-campus demo data successfully."))
        self.stdout.write(
            "Accounts verified: campus_admin, student_nec, faculty_nec, student_cas, "
            "ao_nec_blocka, ao_nec_library, ao_cas_hum, security_nec, security_cas"
        )
        if generated:
            self.stdout.write(f"Generated development password (one-time output): {dev_password}")
