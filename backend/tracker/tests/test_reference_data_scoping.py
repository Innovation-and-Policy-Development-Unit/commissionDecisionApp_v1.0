"""
Who sees which ministries/departments/units in the reference lists the forms
pick from.

Manager CSU lodges the Secretary-signed paper package on a ministry's behalf,
for any ministry — but the ministry dropdown on that page is just GET
/api/ministries/, and that endpoint used to key off a hand-kept allowlist of
"PSC roles" that never grew as roles were added. csu_manager (and csu_senior,
ipdu_manager, secretary_opsc and the unit principal/senior tier) were missing
from it, so those accounts fell through to the ministry-side branch and were
offered only their own profile ministry — Ministry of the Prime Minister, since
OPSC sits under OPM. The split is MINISTRY_SIDE_ROLES now.
"""
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from tracker.models import Department, Ministry, Profile, Role, Unit


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"], CACHE_ENABLED=False)
class ReferenceDataScopingTests(TestCase):
    def setUp(self):
        self.opm = Ministry.objects.create(code="ZZ_OPM", name="Ministry of the Prime Minister")
        self.health = Ministry.objects.create(code="ZZ_MOH", name="Ministry of Health")
        self.opsc = Department.objects.create(
            ministry=self.opm, code="ZZ_OPSC", name="Office of the Public Service Commission",
        )
        self.moh_dept = Department.objects.create(
            ministry=self.health, code="ZZ_MOH_CORP", name="Corporate Services",
        )
        Unit.objects.create(department=self.opsc, code="ZZ_CSU", name="CSU")
        Unit.objects.create(department=self.moh_dept, code="ZZ_MOH_HR", name="Health HR")

    def _client(self, username, role, ministry=None, department=None):
        user = User.objects.create_user(username, password="x")
        Profile.objects.create(user=user, role=role, ministry=ministry, department=department)
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    def _names(self, client, path):
        resp = client.get(path)
        self.assertEqual(resp.status_code, 200, resp.data)
        rows = resp.data["results"] if isinstance(resp.data, dict) and "results" in resp.data else resp.data
        return {row["name"] for row in rows}

    def test_csu_manager_sees_every_ministry(self):
        """The case from the field: Manager CSU could only lodge for OPM."""
        client = self._client("csu_mgr", Role.CSU_MANAGER, ministry=self.opm, department=self.opsc)
        names = self._names(client, "/api/ministries/")
        self.assertIn("Ministry of Health", names)
        self.assertIn("Ministry of the Prime Minister", names)

    def test_csu_manager_sees_every_departments_and_units(self):
        client = self._client("csu_mgr2", Role.CSU_MANAGER, ministry=self.opm, department=self.opsc)
        self.assertIn("Corporate Services", self._names(client, "/api/departments/"))
        self.assertIn("Health HR", self._names(client, "/api/units/"))

    def test_other_opsc_roles_missed_by_the_old_allowlist_see_every_ministry(self):
        for idx, role in enumerate((
            Role.CSU_SENIOR, Role.IPDU_MANAGER, Role.SECRETARY_OPSC,
            Role.HR_UNIT_PRINCIPAL, Role.ODU_SENIOR, Role.COMPLIANCE_SENIOR,
        )):
            with self.subTest(role=role):
                client = self._client(f"opsc_{idx}", role, ministry=self.opm, department=self.opsc)
                self.assertIn("Ministry of Health", self._names(client, "/api/ministries/"))

    def test_ministry_side_accounts_still_see_only_their_own(self):
        client = self._client("moh_hr", Role.MINISTRY_HR, ministry=self.health, department=self.moh_dept)
        self.assertEqual(self._names(client, "/api/ministries/"), {"Ministry of Health"})
        self.assertEqual(self._names(client, "/api/departments/"), {"Corporate Services"})
        self.assertEqual(self._names(client, "/api/units/"), {"Health HR"})

    def test_ministry_side_account_with_no_ministry_sees_nothing(self):
        client = self._client("stray_hr", Role.MINISTRY_HR)
        self.assertEqual(self._names(client, "/api/ministries/"), set())
        self.assertEqual(self._names(client, "/api/departments/"), set())
        self.assertEqual(self._names(client, "/api/units/"), set())
