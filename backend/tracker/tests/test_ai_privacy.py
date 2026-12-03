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
