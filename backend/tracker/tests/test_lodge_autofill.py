"""Reading a scanned package to fill the lodge form.

The suggesting is pure text work, so most of this tests the functions directly
rather than through OCR: a scanner's output is just a string by the time these
see it.
"""

from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from tracker.ai import lodge_autofill as la
from tracker.models import (
    AgendaSection, Ministry, Profile, Role, RoleDefinition, SystemPermission,
)


class SignedDateTests(TestCase):
    def test_a_date_beside_a_signature_wins(self):
        text = (
            "The officer was appointed on 3 March 2024 and the matter arose on "
            "1 June 2025.\n\nSigned by the Secretary on 14 December 2026."
        )
        self.assertEqual(
            la.suggest_signed_on(text, today=date(2026, 12, 16)), date(2026, 12, 14),
        )

    def test_a_future_date_is_never_suggested(self):
        """A package names the sitting it is bound for, which is still to come."""
        text = "Signed on 14 December 2026. For the sitting of 20 January 2027."
        self.assertEqual(
            la.suggest_signed_on(text, today=date(2026, 12, 16)), date(2026, 12, 14),
        )

    def test_day_comes_first_in_a_numeric_date(self):
        """Vanuatu government forms are DD/MM, so 12/11 is 12 November."""
        text = "Dated 12/11/2026"
        self.assertEqual(
            la.suggest_signed_on(text, today=date(2026, 12, 16)), date(2026, 11, 12),
        )

    def test_no_date_suggests_nothing(self):
        self.assertIsNone(la.suggest_signed_on("No dates here at all."))

    def test_a_date_with_no_signing_word_is_not_offered(self):
        """Real papers (December 2026) front-load dates that are not the
        signature: the sitting that first considered the matter, the day the
        ministry submitted. An empty box beats the March sitting date."""
        text = (
            "The Commission, at its Meeting No. 06 held on 10 March 2026 and "
            "continued on 13 March 2026, considered the placement.\n"
            "Date Submitted to PSC by Ministry: 27 November 2026"
        )
        self.assertIsNone(la.suggest_signed_on(text, today=date(2026, 12, 16)))


class MinistryMatchTests(TestCase):
    def setUp(self):
        # Codes are seeded by migrations, so these use a ZZ_ prefix of their own.
        self.health = Ministry.objects.create(code="ZZ_LA1", name="Ministry of Lagoon Affairs")
        self.health_full = Ministry.objects.create(
            code="ZZ_LA2", name="Ministry of Lagoon Affairs and Marine Services",
        )

    def test_the_longest_matching_name_wins(self):
        found = la.suggest_ministry("From the Ministry of Lagoon Affairs and Marine Services.")
        self.assertEqual(found, self.health_full)

    def test_a_code_matches_when_no_name_does(self):
        found = la.suggest_ministry("Letterhead: ZZ_LA1\nRef 12/2026")
        self.assertEqual(found, self.health)

    def test_an_ampersand_in_the_scan_still_matches(self):
        """Scans print "Lands & Natural Resources" where the register holds
        "Lands and Natural Resources"."""
        found = la.suggest_ministry(
            "Department of Water Resources — Ministry of Lagoon Affairs & Marine Services."
        )
        self.assertEqual(found, self.health_full)

    def test_an_unknown_ministry_suggests_nothing(self):
        self.assertIsNone(la.suggest_ministry("From the Ministry of Atlantis."))


class AgendaSectionTests(TestCase):
    def setUp(self):
        self.section, _ = AgendaSection.objects.update_or_create(
            code="zz_lagoon",
            defaults={"label": "9. Lagoon Dredging", "display_order": 90,
                      "is_active": True, "is_special": False},
        )
        self.special, _ = AgendaSection.objects.update_or_create(
            code="zz_special",
            defaults={"label": "0. Lagoon Preliminaries", "display_order": 0,
                      "is_active": True, "is_special": True},
        )

    def test_a_section_is_suggested_from_its_own_words(self):
        self.assertEqual(
            la.suggest_agenda_section("Request for lagoon dredging at the wharf."),
            "zz_lagoon",
        )

    def test_a_special_section_is_never_suggested(self):
        """Special sections are meeting-only structure. Matters Arising in
        particular is a judgement about an earlier sitting that a scanner
        cannot make."""
        self.assertNotEqual(
            la.suggest_agenda_section("Lagoon preliminaries before the sitting."),
            "zz_special",
        )


class TitleTests(TestCase):
    def test_a_labelled_subject_is_taken(self):
        text = "REPUBLIC OF VANUATU\nPUBLIC SERVICE COMMISSION\nSubject: Appointment of a Senior Officer\n"
        self.assertEqual(la.suggest_title(text), "Appointment of a Senior Officer")

    def test_a_subject_matter_re_label_is_taken(self):
        """A real PSC submission paper writes it "Subject matter RE:"."""
        text = (
            "PUBLIC SERVICE COMMISSION\nSUBMISSION PAPER\n"
            "Subject matter RE: Request Approval for Acting Appointment.\n"
        )
        self.assertEqual(
            la.suggest_title(text),
            "Request Approval for Acting Appointment",
        )

    def test_a_subject_wrapped_onto_two_lines_is_joined(self):
        text = (
            "Subject: Outcome of the 3-Month Plan — Area Administrator\n"
            "South Erromango — Mr. Joe Mete\n"
            "BACKGROUND:\n"
        )
        self.assertEqual(
            la.suggest_title(text),
            "Outcome of the 3-Month Plan — Area Administrator South Erromango — Mr. Joe Mete",
        )

    def test_an_unlabelled_package_suggests_no_title(self):
        """Guessing from the first bold line gives the letterhead far more
        often than the subject, and a wrong title is worse than an empty box."""
        self.assertEqual(la.suggest_title("REPUBLIC OF VANUATU\nSome prose.\n"), "")


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class ReadEndpointTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        perm, _ = SystemPermission.objects.get_or_create(
            code="lodge_signed_paper",
            defaults={"label": "Lodge Signed Paper Submission", "category": "secretariat"},
        )
        rd, _ = RoleDefinition.objects.get_or_create(role=Role.CSU_MANAGER)
        rd.permissions.add(perm)
        User = get_user_model()
        self.officer = self._user("zz_csu1", Role.CSU_MANAGER)
        self.outsider = self._user("zz_hr1", Role.MINISTRY_HR)

    def _user(self, name, role):
        User = get_user_model()
        user = User.objects.create_user(username=name, password="pass")
        Profile.objects.create(user=user, role=role)
        return user

    def test_an_officer_without_the_permission_is_refused(self):
        self.client.force_authenticate(self.outsider)
        resp = self.client.post("/api/submissions/read-signed-paper/", {}, format="multipart")
        self.assertIn(resp.status_code, (400, 403))

    def test_no_file_is_a_validation_error(self):
        self.client.force_authenticate(self.officer)
        resp = self.client.post("/api/submissions/read-signed-paper/", {}, format="multipart")
        self.assertEqual(resp.status_code, 400)
