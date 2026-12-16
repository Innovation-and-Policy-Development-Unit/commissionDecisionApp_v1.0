"""Ministries, job titles and post numbers are as identifying as a name.

A brief reading "the Senior Gambling Officer at the Ministry of Internal
Affairs" names one person whether or not the name itself survived masking.
Added December 2026, when discipline / health / medical cases were allowed to
reach the AI service at all.
"""

import re

from django.test import TestCase

from tracker.ai import privacy
from tracker.models import Department, Ministry, Unit


class _MaskBase(TestCase):
    def setUp(self):
        privacy.clear_caches()
        self.addCleanup(privacy.clear_caches)
        self.ministry = Ministry.objects.create(
            code="MIAX", name="Ministry of Internal Affairs",
        )
        self.department = Department.objects.create(
            ministry=self.ministry, name="Department of Gambling Control",
        )

    def mask(self, text):
        return privacy.Masker(enabled=True).mask(text)


class OrganisationMaskingTests(_MaskBase):
    def test_a_ministry_name_is_masked(self):
        out = self.mask("The paper comes from the Ministry of Internal Affairs.")
        self.assertNotIn("Ministry of Internal Affairs", out)
        self.assertIn("[ORG_", out)

    def test_a_department_name_is_masked(self):
        out = self.mask("Referred to the Department of Gambling Control for comment.")
        self.assertNotIn("Department of Gambling Control", out)
        self.assertIn("[ORG_", out)

    def test_the_same_organisation_gets_the_same_token(self):
        out = self.mask(
            "Ministry of Internal Affairs wrote to Ministry of Internal Affairs."
        )
        tokens = set(re.findall(r"\[ORG_\d+\]", out))
        self.assertEqual(len(tokens), 1, out)

    def test_a_unit_named_after_an_ordinary_word_is_left_alone(self):
        """Masking a unit called "Compliance" everywhere would chew through
        sentences that have nothing to do with that unit."""
        Unit.objects.create(department=self.department, name="Compliance")
        privacy.clear_caches()
        out = self.mask("The officer was found in compliance with the regulation.")
        self.assertIn("compliance", out.lower())
        self.assertNotIn("[ORG_", out)


class PositionMaskingTests(_MaskBase):
    def test_a_labelled_position_is_masked(self):
        out = self.mask("Position Title: Senior Gambling Officer")
        self.assertNotIn("Senior Gambling Officer", out)
        self.assertIn("[POSITION_", out)

    def test_a_post_number_is_masked(self):
        out = self.mask("Post Number: 1234/A")
        self.assertNotIn("1234/A", out)
        self.assertIn("[POSTNO_", out)

    def test_a_position_in_a_form_answer_is_masked(self):
        out = self.mask("  - position_title: Senior Gambling Officer\n")
        self.assertNotIn("Senior Gambling Officer", out)
        self.assertIn("[POSITION_", out)

    def test_a_post_number_form_answer_is_masked(self):
        out = self.mask("  - post_number: 1234\n")
        self.assertNotIn("1234", out)
        self.assertIn("[POSTNO_", out)

    def test_ordinary_prose_is_not_mangled(self):
        """The position patterns are label-driven on purpose: nothing should be
        taken out of a sentence that carries no label."""
        text = "The Commission considered the matter and deferred it."
        self.assertEqual(self.mask(text), text)


class SensitiveCaseSettingTests(TestCase):
    def test_the_block_is_on_by_default(self):
        privacy.clear_caches()
        self.addCleanup(privacy.clear_caches)
        self.assertTrue(privacy.block_sensitive_enabled())
