"""Secretary hold on a decision, and the responsible unit's sign-off of the AI brief."""

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from datetime import timedelta
from unittest import mock

from .. import brief_review
from ..models import (
    FormCategory, Ministry, PSCFormType, Profile, Role, Submission,
    SystemSetting, WorkflowStage,
)
from ..minutes_review import commissioner_review_days


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class DecisionHoldTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.ministry = Ministry.objects.create(code="TST-H", name="Test Ministry H")
        cat = FormCategory.objects.get_or_create(code="psc_3_6", defaults={"name": "PSC 3.6"})[0]
        self.secretary = User.objects.create_user("sec", password="x")
        Profile.objects.create(user=self.secretary, role=Role.PSC_SECRETARY)
        self.admin = User.objects.create_user("adm", password="x")
        Profile.objects.create(user=self.admin, role=Role.PSC_ADMIN)
        self.hr = User.objects.create_user("hr", password="x")
        Profile.objects.create(user=self.hr, role=Role.MINISTRY_HR, ministry=self.ministry)
        self.sub = Submission.objects.create(
            title="Held paper", form_category=cat, form_type_code="PSC 3.6",
            ministry=self.ministry, received_at=timezone.now(), created_by=self.hr,
            current_stage=WorkflowStage.APPROVED,
            ai_letter_subject="s", ai_letter_content="body",
        )

    def _post(self, user, action, data=None):
        self.client.force_authenticate(user=user)
        return self.client.post(
            f"/api/submissions/{self.sub.id}/{action}/", data or {}, format="json")

    def test_only_secretary_can_hold_and_release(self):
        self.assertEqual(self._post(self.admin, "hold-decision", {"reason": "x"}).status_code, 403)
        self.assertEqual(self._post(self.hr, "hold-decision", {"reason": "x"}).status_code, 403)
        self.assertEqual(self._post(self.secretary, "hold-decision", {"reason": "Legal"}).status_code, 200)
        self.assertEqual(self._post(self.admin, "release-decision").status_code, 403)
        self.assertEqual(self._post(self.secretary, "release-decision").status_code, 200)

    def test_hold_needs_a_reason(self):
        self.assertEqual(self._post(self.secretary, "hold-decision", {"reason": "  "}).status_code, 400)

    def test_held_decision_cannot_be_served(self):
        self._post(self.secretary, "hold-decision", {"reason": "Awaiting legal advice"})
        resp = self._post(self.secretary, "serve-decision",
                          {"letter_subject": "s", "letter_body": "b"})
        self.assertEqual(resp.status_code, 400)
        self.assertTrue(resp.json().get("on_hold"))

    def test_release_restarts_the_chase_window_and_clears_the_mark(self):
        self._post(self.secretary, "hold-decision", {"reason": "r"})
        self._post(self.secretary, "release-decision")
        self.sub.refresh_from_db()
        self.assertFalse(self.sub.decision_hold_active)
        self.assertIsNotNone(self.sub.decision_hold_released_at)

    def test_ministry_does_not_see_the_hold(self):
        self._post(self.secretary, "hold-decision", {"reason": "Sensitive"})
        self.client.force_authenticate(user=self.hr)
        resp = self.client.get(f"/api/submissions/{self.sub.id}/decision-service/")
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.json()["hold"])
        self.assertNotIn("Sensitive", resp.content.decode())

    def test_held_decision_is_not_chased(self):
        from ..tasks import remind_unserved_decisions

        self._post(self.secretary, "hold-decision", {"reason": "r"})
        remind_unserved_decisions()
        self.sub.refresh_from_db()
        self.assertIsNone(self.sub.decision_service_reminded_at)


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class BriefReviewTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.ministry = Ministry.objects.create(code="TST-B", name="Test Ministry B")
        cat = FormCategory.objects.get_or_create(code="psc_3_6", defaults={"name": "PSC 3.6"})[0]
        self.officer = User.objects.create_user("off", password="x")
        Profile.objects.create(user=self.officer, role=Role.HR_UNIT_SENIOR)
        self.other = User.objects.create_user("oth", password="x")
        Profile.objects.create(user=self.other, role=Role.HR_UNIT_SENIOR)
        self.manager = User.objects.create_user("mgr", password="x")
        Profile.objects.create(user=self.manager, role=Role.HR_UNIT_MANAGER)
        self.odu_mgr = User.objects.create_user("odu", password="x")
        Profile.objects.create(user=self.odu_mgr, role=Role.ODU_MANAGER)
        self.sub = Submission.objects.create(
            title="Briefed paper", form_category=cat, form_type_code="PSC 3.6",
            ministry=self.ministry, received_at=timezone.now(), created_by=self.officer,
            current_stage=WorkflowStage.UNDER_ASSESSMENT, routed_unit="hr",
            assigned_to=self.officer, ready_for_manager_at=timezone.now(),
            ai_brief_summary="Original AI text.", ai_brief_processed=True,
        )

    def _review(self, user, data=None):
        self.client.force_authenticate(user=user)
        return self.client.post(
            f"/api/submissions/{self.sub.id}/review-brief/", data or {}, format="json")

    def test_who_may_review(self):
        self.assertTrue(brief_review.can_review_brief(self.officer, self.sub))
        self.assertTrue(brief_review.can_review_brief(self.manager, self.sub))
        self.assertFalse(brief_review.can_review_brief(self.other, self.sub))
        self.assertFalse(brief_review.can_review_brief(self.odu_mgr, self.sub))
        self.assertIn(self._review(self.other).status_code, (403, 404))

    def test_confirm_as_written(self):
        self.assertTrue(brief_review.brief_review_pending(self.sub))
        self.assertEqual(self._review(self.officer).status_code, 200)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.ai_brief_reviewed_by, self.officer)
        self.assertFalse(self.sub.ai_brief_edited)
        self.assertEqual(self.sub.ai_brief_summary, "Original AI text.")

    def test_confirm_with_correction_replaces_text(self):
        self._review(self.officer, {"summary": "Corrected text."})
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.ai_brief_summary, "Corrected text.")
        self.assertTrue(self.sub.ai_brief_edited)

    def test_no_brief_means_nothing_to_review_and_no_block(self):
        self.sub.ai_brief_summary = "AI brief could not be generated: no key"
        self.sub.save()
        self.assertEqual(brief_review.blocker(self.sub), "")
        self.assertEqual(self._review(self.officer).status_code, 400)

    def test_unreviewed_brief_blocks_hand_off_to_secretary(self):
        self.client.force_authenticate(user=self.manager)
        resp = self.client.post(
            f"/api/submissions/{self.sub.id}/transition/",
            {"new_stage": WorkflowStage.PENDING_SECRETARY_APPROVAL}, format="json")
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertTrue(resp.json().get("brief_review_required"), resp.content)

    def _submit_to_manager(self, user=None):
        self.client.force_authenticate(user=user or self.officer)
        return self.client.post(
            f"/api/submissions/{self.sub.id}/submit-to-manager/",
            {"assessment_html": "<p>Assessed.</p>"}, format="json")

    def test_unreviewed_brief_blocks_hand_back_at_assessment(self):
        resp = self._submit_to_manager()
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertTrue(resp.json().get("brief_review_required"), resp.content)

    def test_unreviewed_brief_blocks_hand_back_at_checklist_review(self):
        self.sub.current_stage = WorkflowStage.MANAGER_CHECKLIST_REVIEW
        self.sub.ready_for_manager_at = None
        self.sub.save(update_fields=["current_stage", "ready_for_manager_at"])
        resp = self._submit_to_manager()
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertTrue(resp.json().get("brief_review_required"), resp.content)
        self.sub.refresh_from_db()
        self.assertIsNone(self.sub.ready_for_manager_at)  # nothing was half-applied

    def test_reviewed_brief_lets_checklist_review_hand_back(self):
        self.sub.current_stage = WorkflowStage.MANAGER_CHECKLIST_REVIEW
        self.sub.ready_for_manager_at = None
        self.sub.save(update_fields=["current_stage", "ready_for_manager_at"])
        self.assertEqual(self._review(self.officer).status_code, 200)
        resp = self._submit_to_manager()
        self.assertFalse(resp.json().get("brief_review_required"), resp.content)
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_a_brief_nobody_asked_for_is_not_pending(self):
        """An unfinished brief nobody requested is not "being written"."""
        self.sub.ai_brief_processed = False
        self.sub.ai_brief_summary = ""
        self.sub.ai_brief_requested_at = None
        self.sub.save(update_fields=["ai_brief_processed", "ai_brief_summary",
                                     "ai_brief_requested_at"])
        with mock.patch("tracker.ai.claude_client.ai_enabled", return_value=True):
            self.assertFalse(brief_review.brief_generation_pending(self.sub))
            self.assertEqual(brief_review.blocker(self.sub), "")

    def test_manager_approval_hand_off_needs_the_unit_sign_off(self):
        """An internal paper reaching the Secretary via its Manager is gated too."""
        self.sub.current_stage = WorkflowStage.PENDING_MANAGER_APPROVAL
        self.sub.is_internal = True
        self.sub.save(update_fields=["current_stage", "is_internal"])
        self.client.force_authenticate(user=self.manager)
        resp = self.client.post(
            f"/api/submissions/{self.sub.id}/transition/",
            {"new_stage": WorkflowStage.PENDING_SECRETARY_APPROVAL}, format="json")
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertTrue(resp.json().get("brief_review_required"), resp.content)

    def test_no_brief_does_not_block_checklist_review_hand_back(self):
        self.sub.current_stage = WorkflowStage.MANAGER_CHECKLIST_REVIEW
        self.sub.ready_for_manager_at = None
        self.sub.ai_brief_processed = False
        self.sub.ai_brief_summary = ""
        self.sub.save(update_fields=["current_stage", "ready_for_manager_at",
                                     "ai_brief_processed", "ai_brief_summary"])
        resp = self._submit_to_manager()
        self.assertFalse(resp.json().get("brief_review_required"), resp.content)

    # ── a brief that is still being written ──────────────────────────────────
    def _brief_generating(self):
        self.sub.ai_brief_processed = False
        self.sub.ai_brief_summary = ""
        self.sub.ai_brief_requested_at = timezone.now()
        self.sub.save(update_fields=["ai_brief_processed", "ai_brief_summary",
                                     "ai_brief_requested_at"])

    def test_brief_still_generating_blocks_hand_back(self):
        self._brief_generating()
        with mock.patch("tracker.ai.claude_client.ai_enabled", return_value=True):
            resp = self._submit_to_manager()
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertTrue(resp.json().get("brief_review_required"), resp.content)
        self.assertIn("still being prepared", resp.json()["detail"])

    def test_brief_still_generating_blocks_manager_forwarding(self):
        self._brief_generating()
        self.client.force_authenticate(user=self.manager)
        with mock.patch("tracker.ai.claude_client.ai_enabled", return_value=True):
            resp = self.client.post(
                f"/api/submissions/{self.sub.id}/transition/",
                {"new_stage": WorkflowStage.PENDING_SECRETARY_APPROVAL}, format="json")
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn("still being prepared", resp.json()["detail"])

    def test_generating_brief_released_after_grace_period(self):
        self._brief_generating()
        Submission.objects.filter(pk=self.sub.pk).update(
            ai_brief_requested_at=timezone.now() - brief_review.GENERATION_GRACE
            - timedelta(minutes=1))
        self.sub.refresh_from_db()
        with mock.patch("tracker.ai.claude_client.ai_enabled", return_value=True):
            self.assertFalse(brief_review.brief_generation_pending(self.sub))
            self.assertEqual(brief_review.blocker(self.sub), "")

    def test_nothing_pending_when_ai_is_off(self):
        self._brief_generating()
        with mock.patch("tracker.ai.claude_client.ai_enabled", return_value=False):
            self.assertFalse(brief_review.brief_generation_pending(self.sub))
            self.assertEqual(brief_review.blocker(self.sub), "")

    def test_finished_brief_is_not_pending_generation(self):
        with mock.patch("tracker.ai.claude_client.ai_enabled", return_value=True):
            self.assertFalse(brief_review.brief_generation_pending(self.sub))

    def test_regenerating_clears_the_sign_off(self):
        self._review(self.officer)
        self.sub.refresh_from_db()
        self.sub.save(update_fields=brief_review.clear_review(self.sub))
        self.sub.refresh_from_db()
        self.assertIsNone(self.sub.ai_brief_reviewed_at)
        self.assertIsNone(self.sub.ai_brief_author_reviewed_at)


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class AuthorBriefReviewTests(TestCase):
    """The drafter of an OPSC-internal paper signs off the brief before submitting it."""

    def setUp(self):
        self.client = APIClient()
        cat = FormCategory.objects.get_or_create(code="psc_3_6", defaults={"name": "PSC 3.6"})[0]
        self.cat = cat
        self.ministry = Ministry.objects.create(code="TST-A", name="Test Ministry A")
        self.senior = User.objects.create_user("vsen", password="x")
        Profile.objects.create(user=self.senior, role=Role.VIPAM_SENIOR)
        self.principal = User.objects.create_user("vpri", password="x")
        Profile.objects.create(user=self.principal, role=Role.VIPAM_PRINCIPAL)
        self.manager = User.objects.create_user("vmgr", password="x")
        Profile.objects.create(user=self.manager, role=Role.VIPAM_MANAGER)
        self.outsider = User.objects.create_user("osen", password="x")
        Profile.objects.create(user=self.outsider, role=Role.ODU_SENIOR)
        self.hr = User.objects.create_user("mhr", password="x")
        Profile.objects.create(user=self.hr, role=Role.MINISTRY_HR, ministry=self.ministry)
        self.sub = self._paper()

    def _paper(self, **kw):
        fields = dict(
            title="Internal paper", form_category=self.cat, form_type_code="PSC 3.6",
            ministry=self.ministry,
            received_at=timezone.now(), created_by=self.senior,
            current_stage=WorkflowStage.DRAFT, is_internal=True,
            ai_brief_summary="Draft AI text.", ai_brief_processed=True,
        )
        fields.update(kw)
        return Submission.objects.create(**fields)

    def _transition(self, user, target, sub=None):
        self.client.force_authenticate(user=user)
        return self.client.post(
            f"/api/submissions/{(sub or self.sub).id}/transition/",
            {"new_stage": target}, format="json")

    def _review(self, user, data=None, sub=None):
        self.client.force_authenticate(user=user)
        return self.client.post(
            f"/api/submissions/{(sub or self.sub).id}/review-brief/",
            data or {"stage": "author"}, format="json")

    # ── who the gate applies to ──────────────────────────────────────────────
    def test_gate_applies_to_internal_papers_only(self):
        self.assertTrue(brief_review.author_gate_applies(self.sub))
        self.assertFalse(brief_review.author_gate_applies(
            self._paper(is_internal=False, created_by=self.hr)))
        self.assertFalse(brief_review.author_gate_applies(self._paper(is_test=True)))

    def test_ministry_draft_is_not_gated_on_a_brief_it_cannot_see(self):
        paper = self._paper(is_internal=False, created_by=self.hr)
        self.assertEqual(brief_review.blocker(paper, brief_review.AUTHOR), "")

    # ── who may confirm ──────────────────────────────────────────────────────
    def test_the_drafter_may_confirm_their_own_brief(self):
        self.assertTrue(brief_review.can_review_brief(self.senior, self.sub, brief_review.AUTHOR))
        self.assertEqual(self._review(self.senior).status_code, 200)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.ai_brief_author_reviewed_by, self.senior)
        self.assertIsNone(self.sub.ai_brief_reviewed_at)  # the unit's own sign-off is untouched

    def test_the_drafter_may_not_stand_in_for_the_unit_sign_off(self):
        """Two readers is the point: the author's confirmation is not the unit's."""
        self.assertFalse(brief_review.can_review_brief(self.senior, self.sub, brief_review.UNIT))

    def test_the_units_manager_and_principal_may_confirm(self):
        self.assertTrue(brief_review.can_review_brief(self.manager, self.sub, brief_review.AUTHOR))
        self.assertTrue(brief_review.can_review_brief(self.principal, self.sub, brief_review.AUTHOR))

    def test_another_unit_may_not_confirm(self):
        self.assertFalse(brief_review.can_review_brief(self.outsider, self.sub, brief_review.AUTHOR))
        self.assertIn(self._review(self.outsider).status_code, (403, 404))

    def test_an_unknown_stage_is_refused(self):
        resp = self._review(self.senior, {"stage": "whatever"})
        self.assertEqual(resp.status_code, 400, resp.content)

    def test_confirming_with_a_correction_replaces_the_text_everyone_reads(self):
        self._review(self.senior, {"stage": "author", "summary": "Corrected by the drafter."})
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.ai_brief_summary, "Corrected by the drafter.")
        self.assertTrue(self.sub.ai_brief_author_edited)
        self.assertFalse(self.sub.ai_brief_edited)

    # ── what the gate stops ──────────────────────────────────────────────────
    def test_unconfirmed_brief_blocks_submission_for_review(self):
        resp = self._transition(self.senior, WorkflowStage.PENDING_PRINCIPAL_REVIEW)
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertTrue(resp.json().get("brief_review_required"), resp.content)
        self.assertEqual(resp.json().get("brief_review_stage"), "author")

    def test_confirmed_brief_lets_the_paper_go(self):
        self.assertEqual(self._review(self.senior).status_code, 200)
        resp = self._transition(self.senior, WorkflowStage.PENDING_PRINCIPAL_REVIEW)
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_a_paper_with_no_brief_at_all_cannot_be_submitted(self):
        paper = self._paper(ai_brief_processed=False, ai_brief_summary="")
        with mock.patch("tracker.ai.claude_client.ai_enabled", return_value=True):
            msg = brief_review.blocker(paper, brief_review.AUTHOR)
        self.assertIn("Generate the AI brief", msg)

    def test_a_failed_brief_never_strands_the_paper(self):
        paper = self._paper(
            ai_brief_summary="AI brief could not be generated: no key",
            ai_brief_processed=True)
        with mock.patch("tracker.ai.claude_client.ai_enabled", return_value=True):
            self.assertEqual(brief_review.blocker(paper, brief_review.AUTHOR), "")

    def test_ai_switched_off_never_strands_the_paper(self):
        paper = self._paper(ai_brief_processed=False, ai_brief_summary="")
        with mock.patch("tracker.ai.claude_client.ai_enabled", return_value=False):
            self.assertEqual(brief_review.blocker(paper, brief_review.AUTHOR), "")

    def test_a_demo_paper_is_never_gated(self):
        paper = self._paper(is_test=True, ai_brief_processed=False, ai_brief_summary="")
        with mock.patch("tracker.ai.claude_client.ai_enabled", return_value=True):
            self.assertEqual(brief_review.blocker(paper, brief_review.AUTHOR), "")

    # ── generating it ────────────────────────────────────────────────────────
    def test_the_drafter_may_generate_without_the_secretariat_permission(self):
        self.assertTrue(brief_review.can_generate_brief(self.senior, self.sub))
        with mock.patch("tracker.tasks.generate_submission_brief.delay") as delay:
            self.client.force_authenticate(user=self.senior)
            resp = self.client.post(f"/api/submissions/{self.sub.id}/generate-brief/")
        self.assertEqual(resp.status_code, 200, resp.content)
        delay.assert_called_once()
        self.sub.refresh_from_db()
        self.assertIsNotNone(self.sub.ai_brief_requested_at)

    def test_generating_clears_an_earlier_confirmation(self):
        self._review(self.senior)
        with mock.patch("tracker.tasks.generate_submission_brief.delay"):
            self.client.force_authenticate(user=self.senior)
            self.client.post(f"/api/submissions/{self.sub.id}/generate-brief/")
        self.sub.refresh_from_db()
        self.assertIsNone(self.sub.ai_brief_author_reviewed_at)

    def test_an_outsider_may_not_generate(self):
        self.assertFalse(brief_review.can_generate_brief(self.outsider, self.sub))
        self.client.force_authenticate(user=self.outsider)
        resp = self.client.post(f"/api/submissions/{self.sub.id}/generate-brief/")
        self.assertIn(resp.status_code, (403, 404))

    def test_an_unreachable_worker_is_recorded_so_the_paper_is_not_stuck(self):
        from ..tasks import queue_submission_brief

        self.sub.ai_brief_processed = False
        self.sub.ai_brief_summary = ""
        self.sub.save(update_fields=["ai_brief_processed", "ai_brief_summary"])
        with mock.patch("tracker.tasks.generate_submission_brief.delay",
                        side_effect=OSError("broker down")):
            queue_submission_brief(self.sub.id, force=True, mark_failed_if_unavailable=True)
        self.sub.refresh_from_db()
        self.assertTrue(self.sub.ai_brief_processed)
        with mock.patch("tracker.ai.claude_client.ai_enabled", return_value=True):
            self.assertEqual(brief_review.blocker(self.sub, brief_review.AUTHOR), "")

    # ── the Submit button and the server agree ───────────────────────────────
    def test_submit_blockers_name_the_missing_sign_off(self):
        from ..submit_gate import BRIEF_NOT_CONFIRMED, submit_blockers

        codes = [b["code"] for b in submit_blockers(self.sub, Role.VIPAM_SENIOR)]
        self.assertIn(BRIEF_NOT_CONFIRMED, codes)
        self._review(self.senior)
        self.sub.refresh_from_db()
        self.assertEqual(submit_blockers(self.sub, Role.VIPAM_SENIOR), [])


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class BriefContextKeyTests(TestCase):
    """A stage move is not a change to the paper, so it must not stale the brief."""

    def test_moving_stage_does_not_make_the_brief_stale(self):
        from ..tasks import compute_submission_ai_context_key, submission_brief_needs_refresh

        cat = FormCategory.objects.get_or_create(code="psc_3_6", defaults={"name": "PSC 3.6"})[0]
        ministry = Ministry.objects.create(code="TST-K", name="Test Ministry K")
        author = User.objects.create_user("ckey", password="x")
        Profile.objects.create(user=author, role=Role.VIPAM_SENIOR)
        sub = Submission.objects.create(
            title="Keyed paper", form_category=cat, form_type_code="PSC 3.6",
            ministry=ministry,
            received_at=timezone.now(), created_by=author, is_internal=True,
            current_stage=WorkflowStage.DRAFT,
            ai_brief_summary="Text.", ai_brief_processed=True,
        )
        sub.ai_brief_context_key = compute_submission_ai_context_key(sub)
        sub.save(update_fields=["ai_brief_context_key"])
        self.assertFalse(submission_brief_needs_refresh(sub))

        sub.current_stage = WorkflowStage.PENDING_PRINCIPAL_REVIEW
        sub.save(update_fields=["current_stage"])
        self.assertFalse(submission_brief_needs_refresh(sub))


class SeededDefaultsTests(TestCase):
    def test_commissioner_review_is_three_days(self):
        self.assertEqual(commissioner_review_days(), 3)

    def test_seo_report_type_routes_to_hr(self):
        ft = PSCFormType.objects.get(code="SEO-PA-REPORT")
        self.assertEqual(ft.routed_unit, "hr")
        self.assertTrue(ft.is_active)

    def test_seo_report_form_is_digitised_with_required_report_document(self):
        from ..models import PSCFormField, RequiredDocument

        ft = PSCFormType.objects.get(code="SEO-PA-REPORT")
        self.assertTrue(ft.is_digitized)
        fields = PSCFormField.objects.filter(form_type=ft)
        keys = set(fields.values_list("field_key", flat=True))
        self.assertEqual(len(keys), fields.count())  # no duplicate keys
        for needed in ("purpose", "issue", "compliance_rate", "recommendation", "result_by_ministry"):
            self.assertIn(needed, keys)
        self.assertTrue(fields.filter(field_type="section_header", start_new_page=True).exists())
        self.assertTrue(RequiredDocument.objects.filter(form_type=ft).exists())
