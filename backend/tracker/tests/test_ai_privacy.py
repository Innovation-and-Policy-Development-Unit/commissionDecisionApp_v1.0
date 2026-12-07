"""Outbound-data controls for AI calls (see tracker/ai/privacy.py).

Gemini is mocked: these tests assert on what WOULD be sent, and nothing leaves
the machine.
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from tracker.ai import claude_client, privacy
from tracker.models import Ministry, PSCForm37Data, Submission, SystemSetting


class FakeResponse:
    def __init__(self, text):
        self.text = text


class FakeModels:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def generate_content(self, *, model, contents, config):
        self.calls.append({"contents": contents, "system": config.system_instruction})
        return FakeResponse(self.reply)


class FakeClient:
    def __init__(self, reply):
        self.models = FakeModels(reply)


def sent_text(call):
    contents = call["contents"]
    if isinstance(contents, str):
        body = contents
    else:
        body = " ".join(p.text for c in contents for p in c.parts)
    return f"{call['system']} || {body}"


class PrivacyTestBase(TestCase):
    def setUp(self):
        privacy.clear_caches()
        self.addCleanup(privacy.clear_caches)
        self.ministry = Ministry.objects.create(code="ZZ_PRIV", name="Privacy Ministry")
        self.officer = User.objects.create_user(
            username="mkalsakau", password="pass", first_name="Marie", last_name="Kalsakau",
        )

    def make_submission(self, ref, **kw):
        return Submission.objects.create(
            title="Matter", reference_number=ref, received_at=timezone.now(),
            created_by=self.officer, ministry=self.ministry, **kw,
        )

    def patched_client(self, reply="ok"):
        client = FakeClient(reply)
        p = mock.patch.object(claude_client, "get_gemini_client", return_value=client)
        p.start()
        self.addCleanup(p.stop)
        return client


class MaskerTests(PrivacyTestBase):
    def test_masks_known_names_emails_phones_and_ids(self):
        sub = self.make_submission("PSC-PRIV-1")
        PSCForm37Data.objects.create(submission=sub, proposed_employee_name="Joseph Tamata")
        privacy.clear_caches()
        m = privacy.Masker()
        text = (
            "Joseph Tamata (joseph.t@gov.vu, +678 776 1234) applied. "
            "Passport no. VU123456. Reviewed by Marie Kalsakau."
        )
        out = m.mask(text)
        for secret in ("Joseph", "Tamata", "joseph.t@gov.vu", "776 1234", "VU123456", "Kalsakau"):
            self.assertNotIn(secret, out)
        self.assertEqual(m.unmask(out), text)

    def test_same_person_gets_same_token_and_tokens_dont_leak_between_calls(self):
        a = privacy.Masker()
        out = a.mask("Marie Kalsakau met Marie Kalsakau")
        self.assertEqual(out.count("[PERSON_1]"), 2)
        b = privacy.Masker()
        self.assertEqual(b.unmask(out), out)  # b knows nothing of a's tokens

    def test_leaves_amounts_dates_and_references_alone(self):
        text = "Salary 1500000 VT, due 2026-10-22, ref PSC-2026-0012, post 7712345."
        self.assertEqual(privacy.Masker().mask(text), text)

    def test_stopwords_and_common_usernames_are_not_masked(self):
        User.objects.get_or_create(username="admin")
        privacy.clear_caches()
        text = "The admin and the Secretary reviewed it."
        self.assertEqual(privacy.Masker().mask(text), text)

    def test_json_unmask_escapes_quotes(self):
        m = privacy.Masker()
        m._by_token["[PERSON_1]"] = 'Pa"ul'
        self.assertEqual(m.unmask('{"a": "[PERSON_1]"}', json_safe=True), '{"a": "Pa\\"ul"}')

    def test_disabled_masker_is_a_no_op(self):
        text = "Marie Kalsakau marie@x.vu"
        self.assertEqual(privacy.Masker(enabled=False).mask(text), text)


class ClientEgressTests(PrivacyTestBase):
    def test_text_call_sends_masked_and_returns_restored(self):
        client = self.patched_client(reply="Summary for [PERSON_1].")
        text, err = claude_client.complete_text_with_error(
            system="You brief the Secretary.", user="Applicant Marie Kalsakau, marie@x.vu",
        )
        self.assertIsNone(err)
        sent = sent_text(client.models.calls[0])
        self.assertNotIn("Kalsakau", sent)
        self.assertNotIn("marie@x.vu", sent)
        self.assertEqual(text, "Summary for Marie Kalsakau.")

    def test_json_call_restores_inside_json(self):
        self.patched_client(reply='{"who": "[PERSON_1]"}')
        data, err = claude_client.complete_json_with_error(
            system="s", user="Marie Kalsakau",
        )
        self.assertIsNone(err)
        self.assertEqual(data, {"who": "Marie Kalsakau"})

    def test_chat_call_is_masked_both_ways(self):
        client = self.patched_client(reply="Ask [PERSON_1].")
        text, err = claude_client.complete_chat_with_error(
            system="s", messages=[{"role": "user", "content": "Who is Marie Kalsakau?"}],
        )
        self.assertIsNone(err)
        self.assertNotIn("Kalsakau", sent_text(client.models.calls[0]))
        self.assertEqual(text, "Ask Marie Kalsakau.")

    def test_masking_can_be_turned_off(self):
        SystemSetting.objects.create(key=privacy.KEY_MASK, value="false")
        client = self.patched_client()
        claude_client.complete_text_with_error(system="s", user="Marie Kalsakau")
        self.assertIn("Kalsakau", sent_text(client.models.calls[0]))

    def test_sensitive_case_reference_blocks_the_call(self):
        self.make_submission("PSC-DISC-9", routed_unit="compliance")
        privacy.clear_caches()
        client = self.patched_client()
        text, err = claude_client.complete_text_with_error(
            system="s", user="Paper PSC-DISC-9 alleges misconduct",
        )
        self.assertIsNone(text)
        self.assertEqual(err, privacy.SENSITIVE_MESSAGE)
        self.assertEqual(client.models.calls, [])

    def test_discipline_agenda_category_also_blocks(self):
        self.make_submission("PSC-DISC-8", agenda_category="discipline_compliance")
        privacy.clear_caches()
        client = self.patched_client()
        _t, err = claude_client.complete_chat_with_error(
            system="s", messages=[{"role": "user", "content": "about PSC-DISC-8"}],
        )
        self.assertEqual(err, privacy.SENSITIVE_MESSAGE)
        self.assertEqual(client.models.calls, [])

    def test_ordinary_case_is_not_blocked(self):
        self.make_submission("PSC-OK-1")
        privacy.clear_caches()
        client = self.patched_client()
        text, err = claude_client.complete_text_with_error(system="s", user="Paper PSC-OK-1")
        self.assertIsNone(err)
        self.assertEqual(len(client.models.calls), 1)

    def test_sensitive_block_can_be_turned_off(self):
        self.make_submission("PSC-DISC-7", routed_unit="compliance")
        SystemSetting.objects.create(key=privacy.KEY_BLOCK_SENSITIVE, value="false")
        privacy.clear_caches()
        client = self.patched_client()
        _t, err = claude_client.complete_text_with_error(system="s", user="PSC-DISC-7")
        self.assertIsNone(err)
        self.assertEqual(len(client.models.calls), 1)

    def test_images_are_refused_by_default_and_nothing_is_sent(self):
        client = self.patched_client()
        data, err = claude_client.complete_json_with_images(
            system="s", user_text="read", images=[("image/png", "AAAA")],
        )
        self.assertIsNone(data)
        self.assertEqual(err, privacy.IMAGES_MESSAGE)
        self.assertEqual(client.models.calls, [])

    def test_images_go_out_once_an_admin_allows_them(self):
        SystemSetting.objects.create(key=privacy.KEY_IMAGES, value="true")
        client = self.patched_client(reply="{}")
        data, err = claude_client.complete_json_with_images(
            system="s", user_text="read Marie Kalsakau", images=[("image/png", "AAAA")],
        )
        self.assertIsNone(err)
        self.assertEqual(len(client.models.calls), 1)
        self.assertNotIn("Kalsakau", sent_text({
            "system": client.models.calls[0]["system"],
            "contents": [type("C", (), {"parts": [p for p in client.models.calls[0]["contents"]
                                                    if getattr(p, "text", None)]})()],
        }))

    def test_master_switch_stops_everything_and_ai_enabled_follows(self):
        SystemSetting.objects.create(key=privacy.KEY_ENABLED, value="false")
        client = self.patched_client()
        with mock.patch.object(claude_client, "resolve_gemini_api_key", return_value="k"):
            self.assertFalse(claude_client.ai_enabled())
        _t, err = claude_client.complete_text_with_error(system="s", user="u")
        self.assertEqual(err, privacy.DISABLED_MESSAGE)
        self.assertEqual(client.models.calls, [])


class GateTests(PrivacyTestBase):
    def test_gate_reasons(self):
        ordinary = self.make_submission("PSC-G-1")
        sensitive = self.make_submission("PSC-G-2", routed_unit="compliance")
        self.assertIsNone(privacy.gate("submission_executive_brief", ordinary))
        self.assertEqual(privacy.gate("submission_executive_brief", sensitive), privacy.SENSITIVE_MESSAGE)

    def test_feature_toggle(self):
        sub = self.make_submission("PSC-G-3")
        SystemSetting.objects.create(key=privacy.KEY_DISABLED_FEATURES, value="dg_approval_brief, D3_case_assistant")
        self.assertIn("switched off", privacy.gate("dg_approval_brief", sub))
        self.assertIn("switched off", privacy.gate("D3_case_assistant", sub))
        self.assertIsNone(privacy.gate("submission_executive_brief", sub))

    def test_master_switch_gates_everything(self):
        SystemSetting.objects.create(key=privacy.KEY_ENABLED, value="false")
        self.assertEqual(privacy.gate("anything"), privacy.DISABLED_MESSAGE)

    def test_case_chat_refuses_sensitive_case_without_calling_the_model(self):
        from tracker.ai.case_chat import generate_case_chat_reply

        sensitive = self.make_submission("PSC-G-4", routed_unit="compliance")
        client = self.patched_client()
        reply, err = generate_case_chat_reply(submission=sensitive, history=[], question="summarise")
        self.assertIsNone(reply)
        self.assertEqual(err, privacy.SENSITIVE_MESSAGE)
        self.assertEqual(client.models.calls, [])


class HealthAndMedicalTests(PrivacyTestBase):
    """4. Health Commission and 12. Medical Claim are kept out like discipline cases."""

    def _meeting(self):
        from datetime import timedelta

        from tracker.models import Meeting, MeetingStatus

        return Meeting.objects.create(
            title="Privacy Sitting", date=timezone.now().date() + timedelta(days=30),
            time="09:00", venue="Boardroom", status=MeetingStatus.SCHEDULED,
        )

    def assert_reference_blocked(self, ref):
        privacy.clear_caches()
        client = self.patched_client()
        _t, err = claude_client.complete_text_with_error(system="s", user=f"Paper {ref}")
        self.assertEqual(err, privacy.SENSITIVE_MESSAGE)
        self.assertEqual(client.models.calls, [])

    def test_lodge_time_categories_block(self):
        for ref, cat in (("PSC-HC-1", "health_commission"), ("PSC-MC-1", "medical_claim")):
            with self.subTest(cat=cat):
                sub = self.make_submission(ref, agenda_category=cat)
                self.assertEqual(privacy.gate("submission_executive_brief", sub), privacy.SENSITIVE_MESSAGE)
                self.assert_reference_blocked(ref)

    def test_form_type_category_blocks_when_none_chosen_at_lodge(self):
        from tracker.models import PSCFormType

        PSCFormType.objects.create(code="PSC 9-MED", name="Medical Claim", agenda_category="medical_claim")
        sub = self.make_submission("PSC-MC-2", form_type_code="psc 9-med")
        self.assertEqual(privacy.gate("D3_case_assistant", sub), privacy.SENSITIVE_MESSAGE)
        self.assert_reference_blocked("PSC-MC-2")

    def test_lodge_time_choice_wins_over_form_type(self):
        from tracker.models import PSCFormType

        PSCFormType.objects.create(code="PSC 9-MED2", name="Medical Claim", agenda_category="medical_claim")
        sub = self.make_submission("PSC-OK-9", form_type_code="PSC 9-MED2", agenda_category="contract")
        self.assertIsNone(privacy.gate("submission_executive_brief", sub))

    def test_placement_in_health_section_blocks(self):
        from tracker.models import AgendaItem

        sub = self.make_submission("PSC-HC-3", agenda_category="other")
        self.assertIsNone(privacy.gate("submission_executive_brief", sub))
        AgendaItem.objects.create(meeting=self._meeting(), submission=sub, category="health_commission", sequence=1)
        self.assertEqual(privacy.gate("submission_executive_brief", sub), privacy.SENSITIVE_MESSAGE)
        self.assert_reference_blocked("PSC-HC-3")

    def test_other_categories_still_go_through(self):
        sub = self.make_submission("PSC-OK-8", agenda_category="appointment")
        self.assertIsNone(privacy.gate("submission_executive_brief", sub))
        privacy.clear_caches()
        client = self.patched_client()
        _t, err = claude_client.complete_text_with_error(system="s", user="Paper PSC-OK-8")
        self.assertIsNone(err)
        self.assertEqual(len(client.models.calls), 1)


class MaskingLayerTests(PrivacyTestBase):
    """The four rule-based layers added for names SCDMS has no record of."""

    def mask(self, text):
        m = privacy.Masker(enabled=True)
        return m, m.mask(text)

    # Layer 1 — more name sources
    def test_names_from_dynamic_form_answers_are_masked(self):
        from tracker.models import PSCFormResponse, PSCFormType

        sub = self.make_submission("PSC-PRIV-L1")
        ft = PSCFormType.objects.create(code="zz_priv_form", name="Privacy form")
        PSCFormResponse.objects.create(
            submission=sub, form_type=ft,
            data={"officer_name": "Lisa Bulekone", "department_name": "Corporate Services Unit"},
        )
        privacy.clear_caches()
        m, out = self.mask("Lisa Bulekone of Corporate Services Unit")
        self.assertNotIn("Bulekone", out)
        self.assertIn("Corporate Services Unit", out)  # an organisation, not a person
        self.assertEqual(m.unmask(out), "Lisa Bulekone of Corporate Services Unit")

    def test_admin_name_list_is_masked(self):
        SystemSetting.objects.create(key=privacy.KEY_EXTRA_NAMES, value="Kalo Bebe\nNatuman, Rosalie Tabi")
        privacy.clear_caches()
        _m, out = self.mask("Kalo Bebe met Rosalie Tabi and Natuman.")
        for name in ("Kalo", "Bebe", "Rosalie", "Tabi", "Natuman"):
            self.assertNotIn(name, out)

    # Layer 2 — context
    def test_titles_labels_and_initials(self):
        text = (
            "Mr Kalo Bebe applied. Dear Mrs Tamata, Recommended by: Jean-Pierre Molisa. "
            "Witness: Sarah Natapei. Signed by J.K. Taue. Chief Willie Bongmatur attended."
        )
        m, out = self.mask(text)
        for name in ("Kalo", "Tamata", "Jean-Pierre", "Molisa", "Sarah", "Natapei", "Taue", "Bongmatur"):
            self.assertNotIn(name, out)
        self.assertIn("Mr [PERSON_", out)
        self.assertIn("Dear Mrs [PERSON_", out)  # the title itself is kept
        self.assertEqual(m.unmask(out), text)

    def test_context_rules_leave_posts_and_bodies_alone(self):
        text = "Dear Director General, Officer: Senior Policy Officer. Dear Sir/Madam"
        self.assertEqual(self.mask(text)[1], text)

    # Layer 3 — other identifiers
    def test_dob_vnpf_bank_employee_numbers_and_addresses(self):
        text = (
            "DOB: 14/03/1985. Born on 2 March 1990. VNPF No 123456. Bank account no: 0123 456 789. "
            "Employee No: E-2231. Address: Freswota 5, Port Vila; she lives in Lakatoro and comes from Lamap village."
        )
        m, out = self.mask(text)
        for secret in ("14/03/1985", "2 March 1990", "123456", "0123 456 789", "E-2231", "Freswota", "Lakatoro", "Lamap"):
            self.assertNotIn(secret, out)
        self.assertIn("DOB: [DOB_1]", out)
        self.assertIn("[ACCOUNT_1]", out)
        self.assertEqual(m.unmask(out), text)

    def test_ordinary_dates_and_amounts_are_kept(self):
        text = "Effective 3 November 2026, salary 1500000 VT, section 21 of the Public Service Act."
        self.assertEqual(self.mask(text)[1], text)

    # Layer 4 — leftover check
    def test_unknown_names_in_free_text_are_found(self):
        m, out = self.mask("The Ministry of Health requests approval for Rosalie Tabi to act.")
        self.assertEqual(m.leftovers(out), ["Rosalie Tabi"])

    def test_ordinary_government_text_has_no_leftovers(self):
        text = (
            "Approval of the Public Service Commission for the Ministry of Education and Training. "
            "The officer was transferred to Luganville under the Public Service Act."
        )
        m, out = self.mask(text)
        self.assertEqual(m.leftovers(out), [])

    def test_call_is_refused_and_nothing_sent_when_names_are_left(self):
        client = self.patched_client()
        text, err = claude_client.complete_text_with_error(
            system="Summarise.", user="Approval sought for Rosalie Tabi to act as Director.",
        )
        self.assertIsNone(text)
        self.assertIn("Rosalie Tabi", err)
        self.assertEqual(client.models.calls, [])

    def test_chat_call_is_refused_too(self):
        client = self.patched_client()
        _t, err = claude_client.complete_chat_with_error(
            system="s", messages=[{"role": "user", "content": "What about Rosalie Tabi?"}],
        )
        self.assertIn("Rosalie Tabi", err)
        self.assertEqual(client.models.calls, [])

    def test_leftover_check_can_be_switched_off(self):
        SystemSetting.objects.create(key=privacy.KEY_BLOCK_UNMASKED, value="false")
        client = self.patched_client()
        _t, err = claude_client.complete_text_with_error(system="s", user="Approval for Rosalie Tabi.")
        self.assertIsNone(err)
        self.assertEqual(len(client.models.calls), 1)

    def test_no_ai_prompt_template_trips_the_leftover_check(self):
        """Every built-in prompt must be sendable: none may contain a name-like run."""
        import importlib
        import pkgutil

        import tracker.ai as aipkg

        offenders = []
        for mod in pkgutil.iter_modules(aipkg.__path__):
            try:
                module = importlib.import_module(f"tracker.ai.{mod.name}")
            except Exception:
                continue
            for name, value in vars(module).items():
                if name.startswith("__") or not isinstance(value, str) or len(value) < 150:
                    continue
                for hit in privacy.possible_names(value):
                    offenders.append(f"{mod.name}.{name}: {hit}")
        self.assertEqual(offenders, [])


class OutboundRecordTests(PrivacyTestBase):
    """What leaves SCDMS is recorded as sent (masked), and dry run sends nothing."""

    def records(self):
        from tracker.models import AIOutboundRecord

        return list(AIOutboundRecord.objects.order_by("id"))

    def test_sent_request_is_recorded_masked_with_the_raw_reply(self):
        self.patched_client(reply="About [PERSON_1].")
        text, err = claude_client.complete_text_with_error(system="Summarise.", user="Marie Kalsakau applied.")
        self.assertIsNone(err)
        self.assertEqual(text, "About Marie Kalsakau.")
        [rec] = self.records()
        self.assertEqual(rec.status, "sent")
        self.assertEqual(rec.user_text, "[PERSON_1] applied.")
        self.assertNotIn("Kalsakau", rec.user_text + rec.system_text + rec.reply_text)
        self.assertEqual(rec.reply_text, "About [PERSON_1].")
        self.assertEqual(rec.masked_counts, {"PERSON": 1})
        self.assertTrue(rec.feature)

    def test_dry_run_records_and_sends_nothing_even_without_a_key(self):
        SystemSetting.objects.create(key=privacy.KEY_DRY_RUN, value="true")
        with mock.patch.object(claude_client, "get_gemini_client", return_value=None) as get_client:
            text, err = claude_client.complete_chat_with_error(
                system="Answer.", messages=[{"role": "user", "content": "Ask Marie Kalsakau"}],
            )
        get_client.assert_not_called()
        self.assertIsNone(text)
        self.assertEqual(err, privacy.DRY_RUN_MESSAGE)
        [rec] = self.records()
        self.assertEqual(rec.status, "dry_run")
        self.assertIn("[user] Ask [PERSON_1]", rec.user_text)

    def test_dry_run_turns_ai_features_on_without_a_key(self):
        SystemSetting.objects.create(key=privacy.KEY_DRY_RUN, value="true")
        with mock.patch.object(claude_client, "resolve_gemini_api_key", return_value=""):
            self.assertTrue(claude_client.ai_enabled())

    def test_blocked_request_is_recorded_with_reason_and_no_text(self):
        client = self.patched_client()
        _t, err = claude_client.complete_text_with_error(system="s", user="Approval for Rosalie Tabi.")
        self.assertEqual(client.models.calls, [])
        [rec] = self.records()
        self.assertEqual(rec.status, "blocked")
        self.assertEqual(rec.reason, err)
        self.assertEqual(rec.user_text, "")

    def test_recording_can_be_switched_off(self):
        SystemSetting.objects.create(key=privacy.KEY_LOG_OUTBOUND, value="false")
        self.patched_client()
        claude_client.complete_text_with_error(system="s", user="Hello")
        self.assertEqual(self.records(), [])


class OutboundApiTests(PrivacyTestBase):
    def setUp(self):
        super().setUp()
        from rest_framework.test import APIClient

        self.api = APIClient()
        self.admin = User.objects.create_superuser(username="privadmin", password="pass", email="a@x.vu")

    def test_preview_shows_masked_text_and_tokens(self):
        self.api.force_authenticate(self.admin)
        res = self.api.post("/api/ai-outbound/preview/", {"text": "Mr Kalo Bebe, DOB: 14/03/1985."}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.data["blocked"])
        self.assertEqual(res.data["sent"], "Mr [PERSON_1], DOB: [DOB_1].")
        self.assertEqual({t["original"] for t in res.data["tokens"]}, {"Kalo Bebe", "14/03/1985"})

    def test_preview_reports_a_block(self):
        self.api.force_authenticate(self.admin)
        res = self.api.post("/api/ai-outbound/preview/", {"text": "Approval for Rosalie Tabi."}, format="json")
        self.assertTrue(res.data["blocked"])
        self.assertEqual(res.data["sent"], "")
        self.assertEqual(res.data["possible_names"], ["Rosalie Tabi"])

    def test_log_and_detail_list_records(self):
        self.patched_client(reply="ok")
        claude_client.complete_text_with_error(system="s", user="Marie Kalsakau applied.")
        self.api.force_authenticate(self.admin)
        res = self.api.get("/api/ai-outbound/")
        self.assertEqual(res.data["count"], 1)
        self.assertIn("dry_run", res.data["settings"])
        detail = self.api.get(f"/api/ai-outbound/{res.data['results'][0]['id']}/")
        self.assertEqual(detail.data["user_text"], "[PERSON_1] applied.")

    def test_non_admins_cannot_see_the_log(self):
        self.api.force_authenticate(self.officer)
        self.assertEqual(self.api.get("/api/ai-outbound/").status_code, 403)
        self.assertEqual(self.api.post("/api/ai-outbound/preview/", {"text": "x"}, format="json").status_code, 403)


class FormAnswerMaskingTests(PrivacyTestBase):
    """Form answers reach the AI as "  - key: value" lines with snake_case keys."""

    def test_snake_case_labels_are_masked(self):
        text = (
            "Form Details:\n"
            "  - date_of_birth: 1985-03-14\n"
            "  - vnpf_number: 123456\n"
            "  - bank_account_number: 0123 456 789\n"
            "  - employee_id: E-2231\n"
            "  - passport_number: VU123456\n"
            "  - home_address: Freswota 5, Port Vila\n"
            "  - phone_number: 5551234\n"
            "  - position_title: Director of Public Health\n"
        )
        m = privacy.Masker(enabled=True)
        out = m.mask(text)
        for secret in ("1985-03-14", "123456", "0123 456 789", "E-2231", "VU123456", "Freswota", "5551234"):
            self.assertNotIn(secret, out)
        self.assertIn("position_title: Director of Public Health", out)
        self.assertEqual(m.unmask(out), text)

    def test_person_form_answers_are_masked_before_the_name_list_refreshes(self):
        privacy._names_regex()  # name list cached before the new answer exists
        text = "  - officer_name: Kalo Bebe\n  - acting_officer: Rosalie Tabi\n  - department_name: Corporate Services Unit\n"
        m = privacy.Masker(enabled=True)
        out = m.mask(text)
        self.assertNotIn("Bebe", out)
        self.assertNotIn("Rosalie", out)
        self.assertIn("department_name: Corporate Services Unit", out)
        self.assertEqual(m.leftovers(out), [])
        self.assertEqual(m.unmask(out), text)


def _ask(*, submission=None, doc=None):
    """Stands in for an AI feature: a plain call with no reference number in it."""
    return claude_client.complete_text_with_error(system="s", user="Plain paper text, no reference here")


def _ask_json(*, submission=None):
    return claude_client.complete_json_with_error(system="s", user="Plain paper text")


class CallGateTests(PrivacyTestBase):
    """The switch and the sensitive-case rule hold for every path into the client."""

    def test_sensitive_case_up_the_stack_blocks_even_without_its_reference_in_the_text(self):
        sensitive = self.make_submission("PSC-CG-1", routed_unit="compliance")
        client = self.patched_client()
        text, err = _ask(submission=sensitive)
        self.assertIsNone(text)
        self.assertEqual(err, privacy.SENSITIVE_MESSAGE)
        self.assertEqual(client.models.calls, [])

    def test_blocks_json_and_chat_paths_too(self):
        sensitive = self.make_submission("PSC-CG-2", agenda_category="medical_claim")
        client = self.patched_client()
        data, err = _ask_json(submission=sensitive)
        self.assertEqual(err, privacy.SENSITIVE_MESSAGE)
        _t, err = claude_client.complete_chat_with_error(system="s", messages=[{"role": "user", "content": "hello"}])
        self.assertEqual(err, privacy.SENSITIVE_MESSAGE)
        self.assertEqual(client.models.calls, [])

    def test_document_holder_with_a_sensitive_submission_blocks(self):
        from types import SimpleNamespace

        sensitive = self.make_submission("PSC-CG-3", agenda_category="health_commission")
        doc = SimpleNamespace(submission=sensitive)
        client = self.patched_client()
        _t, err = _ask(doc=doc)
        self.assertEqual(err, privacy.SENSITIVE_MESSAGE)
        self.assertEqual(client.models.calls, [])

    def test_ordinary_case_goes_through(self):
        ordinary = self.make_submission("PSC-CG-4")
        client = self.patched_client("fine")
        text, err = _ask(submission=ordinary)
        self.assertEqual((text, err), ("fine", None))
        self.assertEqual(len(client.models.calls), 1)

    def test_sensitive_rule_can_be_switched_off(self):
        sensitive = self.make_submission("PSC-CG-5", routed_unit="compliance")
        SystemSetting.objects.create(key=privacy.KEY_BLOCK_SENSITIVE, value="false")
        client = self.patched_client("fine")
        text, err = _ask(submission=sensitive)
        self.assertEqual((text, err), ("fine", None))

    def test_blocked_call_is_recorded_with_its_reason(self):
        from tracker.models import AIOutboundRecord

        sensitive = self.make_submission("PSC-CG-6", routed_unit="compliance")
        self.patched_client()
        _ask(submission=sensitive)
        rec = AIOutboundRecord.objects.latest("id")
        self.assertEqual(rec.status, "blocked")
        self.assertIn("kept out of external AI", rec.reason)

    def test_feature_switch_applies_by_module_and_function_name(self):
        client = self.patched_client('{"ok": true}')
        SystemSetting.objects.create(key=privacy.KEY_DISABLED_FEATURES, value="test_ai_privacy._ask")
        text, err = _ask()
        self.assertIsNone(text)
        self.assertIn("switched off", err)
        self.assertEqual(client.models.calls, [])
        # another feature is unaffected
        data, err = _ask_json()
        self.assertEqual((data, err), ({"ok": True}, None))
        self.assertEqual(len(client.models.calls), 1)

    def test_unrelated_names_in_the_switch_list_block_nothing(self):
        client = self.patched_client("fine")
        SystemSetting.objects.create(key=privacy.KEY_DISABLED_FEATURES, value="case_chat, dg_approval_brief")
        text, err = _ask()
        self.assertEqual((text, err), ("fine", None))

    def test_registry_slugs_map_to_the_module_that_calls_the_client(self):
        keys = privacy._feature_keys([("submission_quality_score", "score_submission_from_context", {}),
                                      ("tasks", "run", {})])
        self.assertIn("A5_quality_score", keys)
        keys = privacy._feature_keys([("document_classification", "x", {}), ("tasks", "generate_dg_brief", {})])
        self.assertIn("A2_document_classification", keys)
        self.assertIn("dg_approval_brief", keys)  # the outer task counts too

    def test_every_alias_slug_is_a_real_registry_slug(self):
        from tracker.ai.feature_registry import FEATURE_MODEL_TIER

        for key, slug in privacy._FEATURE_ALIASES.items():
            self.assertIn(slug, FEATURE_MODEL_TIER, f"{key} -> {slug}")


class NoAudioPathTests(TestCase):
    def test_whisper_client_is_gone(self):
        import importlib.util

        self.assertIsNone(importlib.util.find_spec("tracker.ai.whisper_client"))

    def test_transcribe_endpoints_are_gone(self):
        from django.urls import get_resolver

        names = repr(get_resolver().url_patterns)
        self.assertNotIn("transcribe", names)
