"""Telling a form label apart from a person, in bulk.

Layer 4 of the outbound check refuses anything that still reads like a name
after masking. On scanned PSC forms most of what it catches is not a person:
"Highest Qualification", "Messenger Driver", "Accrued Leave Payouts". Those
were being added to 'Names to mask' one refused brief at a time, which made
things worse — a listed name's words used to be struck out of the
ordinary-word vocabulary, so each wrongly listed label made the detector fire
on more papers. By 16 Dec 2026 that had blocked the brief for 30 of 44 papers.
"""

from django.test import TestCase

from tracker.ai import privacy
from tracker.models import SystemSetting


class VocabularySurvivesTheNamesListTests(TestCase):
    def test_listing_a_name_no_longer_shrinks_the_vocabulary(self):
        before = privacy._vocabulary()
        self.assertIn("qualification", before)
        self.assertIn("department", before)
        privacy.add_extra_names(["Academic Qualifications Highest Qualification", "Department Department"])
        after = privacy._vocabulary()
        self.assertIn("qualification", after)
        self.assertIn("department", after)

    def test_a_listed_name_is_still_masked(self):
        # The protection that matters is unchanged: the name is replaced before
        # anything is sent, which is also why it can never be a leftover.
        privacy.add_extra_names(["Rosalie Tabi"])
        masked = privacy.Masker(enabled=True).mask("Rosalie Tabi applied for the post.")
        self.assertNotIn("Rosalie", masked)
        self.assertNotIn("Tabi", masked)

    def test_the_form_vocabulary_is_not_taken_for_names(self):
        for phrase in (
            "Highest Qualification", "Messenger Driver", "Accrued Severance Entitlement",
            "Salary Grade", "Unserved Bond Amount", "Position Title",
        ):
            self.assertEqual(privacy.possible_names(phrase), [], phrase)

    def test_a_real_name_is_still_caught(self):
        self.assertEqual(
            privacy.possible_names("Prepared by Wilson Napakaurana for the Commission."),
            ["Wilson Napakaurana"],
        )


class NameBoundaryTests(TestCase):
    """A listed name is masked whatever is welded to it."""

    def setUp(self):
        privacy.add_extra_names(["Jack Lowane"])

    def test_a_name_inside_a_file_name_is_masked(self):
        # "Request for Leave Payout for Jack Lowane_MTC.pdf" went out with the
        # name in it: an underscore is a word character, so \b found no
        # boundary after "Lowane" and the mask list was ignored.
        masked = privacy.Masker(enabled=True).mask(
            "Document: Request for Leave Payout for Jack Lowane_MTC.pdf"
        )
        self.assertNotIn("Lowane", masked)

    def test_a_plain_mention_is_still_masked(self):
        masked = privacy.Masker(enabled=True).mask("Jack Lowane applied for a payout.")
        self.assertNotIn("Lowane", masked)

    def test_a_longer_word_is_not_mistaken_for_the_name(self):
        masked = privacy.Masker(enabled=True).mask("The Lowanes of Tanna are unrelated.")
        self.assertIn("Lowanes", masked)


class ExtraVocabularyTests(TestCase):
    def test_a_listed_phrase_stops_being_a_candidate(self):
        self.assertTrue(privacy.possible_names("Vacaney Nate Structure"))
        privacy.add_extra_vocabulary(["Vacaney Nate Structure"])
        self.assertEqual(privacy.possible_names("Vacaney Nate Structure"), [])

    def test_adding_is_cumulative_and_skips_duplicates(self):
        privacy.add_extra_vocabulary(["Tally Clerk"])
        added = privacy.add_extra_vocabulary(["Tally Clerk", "Border Control Officer"])
        self.assertEqual(added, ["Border Control Officer"])
        self.assertEqual(
            SystemSetting.get_val(privacy.KEY_EXTRA_VOCABULARY).split("\n"),
            ["Tally Clerk", "Border Control Officer"],
        )

    def test_a_phrase_already_listed_as_a_name_is_not_contradicted(self):
        privacy.add_extra_names(["Mariah Toa"])
        self.assertEqual(privacy.add_extra_vocabulary(["Mariah Toa"]), [])


class ClassifyCandidatesTests(TestCase):
    CORPUS = [
        "Position Title Tally Clerk Highest Qualification Salary Grade",
        "Position Title Messenger Driver Highest Qualification Salary Grade",
        "Position Title Border Control Officer Highest Qualification Salary Grade",
        "Applicant Mariah Toa of the ministry applied for the post.",
    ]

    def _split(self, candidates):
        return privacy.classify_candidates(candidates, corpus=self.CORPUS, min_papers=3)

    def test_a_label_that_recurs_across_papers_is_not_a_name(self):
        names, not_names = self._split(["Tally Clerk Highest Qualification"])
        self.assertEqual(names, [])
        self.assertEqual(not_names, ["Tally Clerk Highest Qualification"])

    def test_a_person_is_a_name(self):
        names, not_names = self._split(["Mariah Toa"])
        self.assertEqual(names, ["Mariah Toa"])
        self.assertEqual(not_names, [])

    def test_the_labels_welded_to_a_name_are_trimmed_off(self):
        # Masking "Chris Hari Minist Date Received" whole would drop "date" and
        # "received" from the ordinary-word vocabulary for every other paper.
        names, _ = self._split(["Position Title Chris Hari Date Received"])
        self.assertEqual(names, ["Chris Hari"])

    def test_words_inside_a_name_are_kept(self):
        names, _ = self._split(["Anjoy Aru Ben Fred"])
        self.assertEqual(names, ["Anjoy Aru Ben Fred"])

    def test_the_doubtful_case_is_masked(self):
        # One word nobody can account for is enough to treat the phrase as a
        # person: a brief with a token too many is recoverable, a name sent to
        # the provider is not.
        names, not_names = self._split(["Kierren Donnan"])
        self.assertEqual(names, ["Kierren Donnan"])
        self.assertEqual(not_names, [])


class TidyExtraNamesTests(TestCase):
    CORPUS = ClassifyCandidatesTests.CORPUS

    def test_labels_are_moved_out_and_people_are_kept(self):
        privacy.add_extra_names(["Mariah Toa", "Department Department", "Salary Grade"])
        plan = privacy.tidy_extra_names(corpus=self.CORPUS, min_papers=3)
        self.assertIn("Mariah Toa", plan["keep"])
        self.assertIn("Department Department", plan["move_to_vocabulary"])
        self.assertIn("Salary Grade", plan["move_to_vocabulary"])

    def test_nothing_changes_until_the_caller_applies_it(self):
        privacy.add_extra_names(["Department Department"])
        privacy.tidy_extra_names(corpus=self.CORPUS, min_papers=3)
        self.assertIn("Department Department", privacy.extra_names())

    def test_applying_the_plan_rewrites_the_list(self):
        privacy.add_extra_names(["Mariah Toa", "Department Department"])
        plan = privacy.tidy_extra_names(corpus=self.CORPUS, min_papers=3)
        privacy.replace_extra_names(plan["keep"])
        privacy.add_extra_vocabulary(plan["move_to_vocabulary"])
        self.assertEqual(privacy.extra_names(), ["Mariah Toa"])
        self.assertIn("Department Department", privacy.extra_vocabulary())
