"""Workflow emails carry the reference, stage and link only.

Email leaves the government server through an external provider (Brevo), so
submission titles, people's names and comments stay in SCDMS — both in the
built-in templates and, as a safeguard, when an admin-edited template still
references them."""

from django.core import mail
from django.test import TestCase

from ..email_template_defaults import DEFAULT_EMAIL_TEMPLATES
from ..email_templates import (
    CONFIDENTIAL_EMAIL_FIELDS,
    seed_default_email_templates,
    send_templated_email,
)
from ..models import EmailTemplate


class EmailConfidentialityTests(TestCase):
    def setUp(self):
        seed_default_email_templates()

    def test_built_in_templates_never_reference_confidential_fields(self):
        for tpl in DEFAULT_EMAIL_TEMPLATES:
            text = tpl["subject_template"] + tpl["body_text_template"] + tpl.get("body_html_template", "")
            for field in CONFIDENTIAL_EMAIL_FIELDS:
                self.assertNotIn("{{%s}}" % field, text, f"{tpl['slug']} uses {field}")

    def test_ready_for_review_email_has_reference_but_no_title_or_name(self):
        send_templated_email(
            slug="submission_ready_for_manager",
            to=["manager@example.test"],
            context={
                "firstname": "Herman",
                "submission_reference": "PSC-2026-0042",
                "submission_title": "Salary increase for Sam Tari, Internal Affairs",
                "submission_url": "https://app.example/submissions/1",
                "assignee_name": "Jane Principal",
                "work_stage": "checklist review",
            },
        )
        sent = mail.outbox[0]
        html_body, _ = sent.alternatives[0]
        for text in (sent.subject, sent.body, html_body):
            self.assertNotIn("Sam Tari", text)
            self.assertNotIn("Jane Principal", text)
        self.assertIn("PSC-2026-0042", sent.body)
        self.assertIn("awaiting your review", sent.body)

    def test_admin_edited_template_still_cannot_leak_the_title(self):
        EmailTemplate.objects.filter(slug="submission_submitted").update(
            body_text_template="New paper: {{submission_title}} ({{submission_reference}})",
            is_content_customized=True,
        )
        send_templated_email(
            slug="submission_submitted",
            to=["unit@example.test"],
            context={
                "submission_reference": "PSC-2026-0042",
                "submission_title": "Discipline of Sam Tari",
            },
        )
        self.assertNotIn("Sam Tari", mail.outbox[0].body)
        self.assertIn("PSC-2026-0042", mail.outbox[0].body)
