"""
Clearing an AI brief that masking refused to send.

When something in a paper still looks like a person's name after masking, the
brief is refused and the message tells an administrator to go and add the name
under System configuration → AI Features. These cover doing it from the paper
itself: what the candidates are, who may add them, and that adding one actually
takes effect in the process that writes the brief.
"""
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from tracker.ai import privacy
from tracker.models import (
    Ministry, Profile, Role, Submission, SystemSetting, WorkflowStage,
)


class PossibleNamesTests(TestCase):
    """Layer 4 reports candidates an administrator can act on, one per field."""

    def setUp(self):
        privacy.clear_caches()
        self.addCleanup(privacy.clear_caches)

    def test_a_name_is_not_welded_to_the_labels_beside_it(self):
        # Document text arrives as flattened form fields: two or more spaces
        # separate a value from the next label, not one phrase from itself.
        text = "Norry Esau  Position Title Senior Gambling Officer  Post Number"
        found = privacy.possible_names(text)
        self.assertIn("Norry Esau", found)
        self.assertFalse(
            [n for n in found if n.startswith("Norry Esau ")],
            f"the name is still glued to the labels after it: {found}",
        )

    def test_the_same_candidate_is_not_listed_twice(self):
        found = privacy.possible_names("Norry Esau  spoke. Norry Esau  signed.")
        self.assertEqual(found.count("Norry Esau"), 1)

    def test_a_longer_name_is_kept_even_though_it_contains_a_shorter_one(self):
        """Tidying these away loses a surname: masking only the short form leaves
        the longer run with one capitalised word, too few to be flagged again."""
        found = privacy.possible_names("Norry Esau  and Norry Esau Kalsakau")
        self.assertIn("Norry Esau", found)
        self.assertIn("Norry Esau Kalsakau", found)

    def test_a_name_split_across_a_wide_gap_is_still_caught(self):
        """The split must not let a name through: the run is judged whole first."""
        found = privacy.possible_names("Norry   Esau")
        self.assertTrue(found, "a name separated by a wide gap was not reported at all")


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class AddExtraNamesTests(TestCase):
    def setUp(self):
        privacy.clear_caches()
        self.addCleanup(privacy.clear_caches)

    def test_names_are_appended_not_overwritten(self):
        SystemSetting.objects.update_or_create(
            key=privacy.KEY_EXTRA_NAMES, defaults={"value": "Kalo Bebe"},
        )
        added = privacy.add_extra_names(["Norry Esau"])
        self.assertEqual(added, ["Norry Esau"])
        self.assertEqual(privacy.extra_names(), ["Kalo Bebe", "Norry Esau"])

    def test_a_name_already_listed_is_not_added_again(self):
        privacy.add_extra_names(["Norry Esau"])
        self.assertEqual(privacy.add_extra_names(["norry esau"]), [])
        self.assertEqual(privacy.extra_names(), ["Norry Esau"])

    def test_added_names_are_masked_from_then_on(self):
        self.assertIn("Norry Esau", privacy.Masker(enabled=True).mask("Norry Esau applied."))
        privacy.add_extra_names(["Norry Esau"])
        self.assertNotIn("Norry Esau", privacy.Masker(enabled=True).mask("Norry Esau applied."))


class RefusalMarkerTests(TestCase):
    def test_the_refusal_is_recognised_from_the_text_it_leaves_behind(self):
        message = privacy.UNMASKED_MESSAGE.format(examples="Norry Esau")
        self.assertTrue(privacy.is_unmasked_name_refusal(message))
        self.assertFalse(privacy.is_unmasked_name_refusal("AI brief could not be generated: no key"))
        self.assertFalse(privacy.is_unmasked_name_refusal(""))


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class BriefBlockersEndpointTests(TestCase):
    def setUp(self):
        privacy.clear_caches()
        self.addCleanup(privacy.clear_caches)
        self.ministry = Ministry.objects.create(code="ZZ_MSK", name="Mask Ministry")
        self.admin = self._user("mask_admin", Role.PSC_ADMIN)
        # A PSC officer: sees every paper, but holds no manage_roles permission,
        # so this is the "looking at the refusal but cannot act on it" case.
        self.officer = self._user("mask_officer", Role.PSC_OFFICER)
        self.sub = Submission.objects.create(
            title="Resignation of Norry Esau",
            ministry=self.ministry, current_stage=WorkflowStage.FORWARDED_TO_COMMISSION,
            received_at=timezone.now(), created_by=self.officer,
            ai_brief_processed=True,
            ai_brief_summary=privacy.UNMASKED_MESSAGE.format(examples="Norry Esau"),
        )

    def _user(self, name, role):
        user = User.objects.create_user(username=name, password="pass")
        Profile.objects.create(user=user, role=role)
        return user

    def _client(self, user):
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    @property
    def url(self):
        return f"/api/submissions/{self.sub.id}/ai-brief-blockers/"

    def test_the_paper_says_this_failure_is_the_fixable_one(self):
        res = self._client(self.admin).get(f"/api/submissions/{self.sub.id}/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(res.data["ai_brief_blocked_by_names"])

    def test_candidates_are_listed_for_the_officer_looking_at_the_paper(self):
        res = self._client(self.officer).get(self.url)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIn("Norry Esau", res.data["candidates"])

    def test_the_mask_list_is_not_read_back_to_someone_who_cannot_edit_it(self):
        privacy.add_extra_names(["Kalo Bebe"])
        res = self._client(self.officer).get(self.url)
        self.assertFalse(res.data["can_add_names"])
        self.assertEqual(res.data["already_masked"], [])

        res = self._client(self.admin).get(self.url)
        self.assertTrue(res.data["can_add_names"])
        self.assertIn("Kalo Bebe", res.data["already_masked"])

    def test_only_an_administrator_may_add_names(self):
        res = self._client(self.officer).post(self.url, {"names": ["Norry Esau"]}, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(privacy.extra_names(), [])

    def test_adding_the_name_masks_it_and_rewrites_the_brief(self):
        with mock.patch("tracker.tasks.queue_submission_brief") as queued:
            res = self._client(self.admin).post(self.url, {"names": ["Norry Esau"]}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["added"], ["Norry Esau"])
        self.assertIn("Norry Esau", privacy.extra_names())
        self.assertNotIn("Norry Esau", res.data["candidates"])
        self.assertTrue(res.data["regenerating"], f"still blocked by: {res.data['candidates']}")
        queued.assert_called_once()

        self.sub.refresh_from_db()
        self.assertFalse(self.sub.ai_brief_processed)
        self.assertEqual(self.sub.ai_brief_summary, "")

    def test_an_empty_or_malformed_list_is_refused(self):
        client = self._client(self.admin)
        self.assertEqual(client.post(self.url, {"names": []}, format="json").status_code, 400)
        self.assertEqual(client.post(self.url, {"names": "Norry"}, format="json").status_code, 400)


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class MaskingCacheInvalidationTests(TestCase):
    """The brief is written in the Celery worker, not the process that saved the
    setting, so saving has to reach every process."""

    def setUp(self):
        privacy.clear_caches()
        self.addCleanup(privacy.clear_caches)
        self.admin = User.objects.create_user("cache_admin", password="pass", is_staff=True)
        Profile.objects.create(user=self.admin, role=Role.PSC_ADMIN)
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)

    def test_saving_the_mask_list_in_settings_bumps_every_process(self):
        with mock.patch("tracker.ai.privacy.bump_caches") as bump:
            res = self.client.post(
                "/api/settings/batch-update/", {"AI_EXTRA_NAMES": "Norry Esau"}, format="json",
            )
        self.assertEqual(res.status_code, 200, res.content)
        bump.assert_called_once()

    def test_an_unrelated_setting_does_not_bump(self):
        with mock.patch("tracker.ai.privacy.bump_caches") as bump:
            self.client.post("/api/settings/batch-update/", {"SMTP_HOST": "mail.example.org"}, format="json")
        bump.assert_not_called()

    def test_adding_a_name_rebuilds_this_process_cache_at_once(self):
        privacy._vocabulary()
        privacy._names_regex()
        privacy.add_extra_names(["Norry Esau"])
        # Not waiting for the five-minute TTL: the stamp was dropped.
        self.assertEqual(privacy._NAMES_CACHE["ver"], -1)
        self.assertEqual(privacy._VOCAB_CACHE["ver"], -1)
