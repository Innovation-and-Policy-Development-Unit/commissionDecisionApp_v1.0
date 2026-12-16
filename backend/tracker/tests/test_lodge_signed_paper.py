"""
CSU staff / Receptionist scan and upload the package the Secretary signed on paper.
It lands at Forwarded to Commission and on the same agenda as submissions that came
through SCDMS online, marked as lodged from paper.
"""
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from tracker.models import (
    AgendaItem, AgendaSection, Meeting, MeetingStatus, Ministry, Profile,
    Role, RoleDefinition, Submission, SystemPermission, WorkflowEvent, WorkflowStage,
)

PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
URL = "/api/submissions/lodge-signed-paper/"


class _LodgeBase(TestCase):
    """Shared fixture: a ministry, an agenda section, a sitting a month out, and
    the two accounts that may lodge."""

    def setUp(self):
        self.client = APIClient()
        self.ministry = Ministry.objects.create(code="ZZ_LSP", name="Paper Ministry")
        # "appointment" is already seeded by migrations; make sure it is usable.
        self.section, _ = AgendaSection.objects.update_or_create(
            code="appointment",
            defaults={"label": "Appointment", "display_order": 5, "is_active": True, "is_special": False},
        )
        self.meeting = Meeting.objects.create(
            title="Sitting", date=timezone.now().date() + timedelta(days=30),
            time="09:00", venue="Boardroom", status=MeetingStatus.SCHEDULED,
            min_items=2, max_items=30,
        )
        perm, _ = SystemPermission.objects.get_or_create(
            code="lodge_signed_paper",
            defaults={"label": "Lodge Signed Paper Submission", "category": "secretariat"},
        )
        for role in (Role.CSU_MANAGER, Role.RECEPTIONIST):
            rd, _ = RoleDefinition.objects.get_or_create(role=role)
            rd.permissions.add(perm)

        self.csu = self._user("lsp_csu", Role.CSU_MANAGER)
        self.officer = self._user("lsp_officer", Role.PSC_OFFICER)

    def _user(self, name, role):
        user = User.objects.create_user(username=name, password="pass")
        Profile.objects.create(user=user, role=role)
        return user

    def _payload(self, **over):
        data = {
            "ministry": self.ministry.id,
            "title": "Appointment of A. Person",
            "agenda_category": "appointment",
            "paper_signed_on": (timezone.localdate() - timedelta(days=1)).isoformat(),
            "files": [SimpleUploadedFile("package.pdf", PDF, content_type="application/pdf")],
        }
        data.update(over)
        return data


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class LodgeSignedPaperTests(_LodgeBase):
    def test_csu_lodges_and_item_lands_on_agenda(self):
        self.client.force_authenticate(user=self.csu)
        res = self.client.post(URL, self._payload(), format="multipart")
        self.assertEqual(res.status_code, 201, res.content)

        sub = Submission.objects.get(pk=res.data["id"])
        self.assertTrue(sub.lodged_from_paper)
        self.assertEqual(sub.paper_lodged_by, self.csu)
        self.assertEqual(sub.current_stage, WorkflowStage.FORWARDED_TO_COMMISSION)
        self.assertEqual(sub.documents.count(), 1)
        self.assertTrue(WorkflowEvent.objects.filter(
            submission=sub, new_stage=WorkflowStage.FORWARDED_TO_COMMISSION,
        ).exists())

        item = AgendaItem.objects.get(submission=sub)
        self.assertEqual(item.meeting_id, self.meeting.id)
        self.assertEqual(item.category, "appointment")
        self.assertTrue(res.data["placed_on_agenda"])

    def test_user_without_permission_is_refused(self):
        self.client.force_authenticate(user=self.officer)
        res = self.client.post(URL, self._payload(), format="multipart")
        self.assertEqual(res.status_code, 403)
        self.assertFalse(Submission.objects.filter(lodged_from_paper=True).exists())

    def test_requires_file(self):
        self.client.force_authenticate(user=self.csu)
        res = self.client.post(URL, self._payload(files=[]), format="multipart")
        self.assertEqual(res.status_code, 400)

    def test_rejects_future_signing_date(self):
        self.client.force_authenticate(user=self.csu)
        future = (timezone.localdate() + timedelta(days=2)).isoformat()
        res = self.client.post(URL, self._payload(paper_signed_on=future), format="multipart")
        self.assertEqual(res.status_code, 400)

    def test_rejects_unknown_agenda_section(self):
        self.client.force_authenticate(user=self.csu)
        res = self.client.post(URL, self._payload(agenda_category="nope"), format="multipart")
        self.assertEqual(res.status_code, 400)

    def test_test_flag_keeps_submission_off_the_agenda(self):
        self.client.force_authenticate(user=self.csu)
        res = self.client.post(URL, self._payload(is_test="true"), format="multipart")
        self.assertEqual(res.status_code, 201, res.content)
        sub = Submission.objects.get(pk=res.data["id"])
        self.assertTrue(sub.is_test)
        self.assertTrue(sub.lodged_from_paper)
        self.assertFalse(AgendaItem.objects.filter(submission=sub).exists())
        self.assertFalse(res.data["placed_on_agenda"])

    def test_lodge_queues_ai_brief(self):
        self.client.force_authenticate(user=self.csu)
        with mock.patch("tracker.tasks.queue_submission_brief") as brief:
            res = self.client.post(URL, self._payload(), format="multipart")
        self.assertEqual(res.status_code, 201, res.content)
        brief.assert_called_once_with(res.data["id"])

    def test_test_flag_skips_ai_brief(self):
        self.client.force_authenticate(user=self.csu)
        with mock.patch("tracker.tasks.queue_submission_brief") as brief:
            res = self.client.post(URL, self._payload(is_test="true"), format="multipart")
        self.assertEqual(res.status_code, 201, res.content)
        brief.assert_not_called()

    def test_csu_manager_sees_paper_lodgement_in_submission_list(self):
        self.client.force_authenticate(user=self.csu)
        res = self.client.post(URL, self._payload(), format="multipart")
        self.assertEqual(res.status_code, 201, res.content)
        listing = self.client.get("/api/submissions/")
        self.assertEqual(listing.status_code, 200)
        rows = listing.data["results"] if isinstance(listing.data, dict) else listing.data
        self.assertIn(res.data["id"], [r["id"] for r in rows])


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class LodgeSignedPaperDocumentsTests(_LodgeBase):
    """The package is rarely one file: submission, attachments, checklist and
    assessment are usually separate scans."""

    def test_every_uploaded_scan_is_stored(self):
        self.client.force_authenticate(user=self.csu)
        res = self.client.post(URL, self._payload(files=[
            SimpleUploadedFile("package.pdf", PDF, content_type="application/pdf"),
            SimpleUploadedFile("checklist.pdf", PDF, content_type="application/pdf"),
            SimpleUploadedFile("assessment.pdf", PDF, content_type="application/pdf"),
        ]), format="multipart")
        self.assertEqual(res.status_code, 201, res.content)

        sub = Submission.objects.get(pk=res.data["id"])
        docs = list(sub.documents.order_by("id"))
        self.assertEqual([d.original_name for d in docs],
                         ["package.pdf", "checklist.pdf", "assessment.pdf"])
        # The first upload is the package itself; the rest are its attachments.
        self.assertEqual(docs[0].description, "Signed paper package")
        self.assertEqual({d.description for d in docs[1:]}, {"Scanned attachment"})


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class LodgeSignedPaperCutoffTests(_LodgeBase):
    """The sitting's submission cutoff buys the Secretariat time to take a paper
    through intake, checklist and assessment. A lodged package has already been
    through all of it on paper, so the deadline does not apply to it — see
    agenda_carryover.respects_cutoff."""

    def setUp(self):
        super().setUp()
        # Two days out: inside the 3-day default cutoff, so the deadline has passed.
        self.soon = Meeting.objects.create(
            title="Thursday sitting", date=timezone.now().date() + timedelta(days=2),
            time="08:00", venue="Boardroom", status=MeetingStatus.SCHEDULED,
            min_items=2, max_items=30,
        )
        # self.meeting (+30 days) from the parent setUp is the sitting after it.

    def _lodge(self, **over):
        self.client.force_authenticate(user=self.csu)
        res = self.client.post(URL, self._payload(**over), format="multipart")
        self.assertEqual(res.status_code, 201, res.content)
        return res

    def test_lodged_paper_makes_the_next_sitting_despite_the_passed_cutoff(self):
        res = self._lodge()
        item = AgendaItem.objects.get(submission_id=res.data["id"])
        self.assertEqual(item.meeting_id, self.soon.id)
        self.assertTrue(res.data["placed_on_agenda"])

    def test_an_ordinary_submission_still_rolls_past_the_passed_cutoff(self):
        """The control: nothing changes for a paper that came up through the stages."""
        from tracker.agenda_carryover import compute_scheduled_meeting

        ordinary = Submission.objects.create(
            title="Came up through SCDMS", ministry=self.ministry,
            current_stage=WorkflowStage.FORWARDED_TO_COMMISSION,
            received_at=timezone.now(), created_by=self.officer,
        )
        self.assertEqual(compute_scheduled_meeting(ordinary).id, self.meeting.id)

    def test_a_circulated_agenda_is_not_disturbed(self):
        """Commissioners already hold that pack, so it rolls to the sitting after."""
        from tracker.models import AgendaStatus

        self.soon.agenda_status = AgendaStatus.CIRCULATED
        self.soon.save(update_fields=["agenda_status"])
        res = self._lodge()
        item = AgendaItem.objects.get(submission_id=res.data["id"])
        self.assertEqual(item.meeting_id, self.meeting.id)

    def test_a_full_sitting_is_not_overloaded(self):
        """admit_reserve refuses to go past max_items; auto-placement now agrees."""
        filler = Submission.objects.create(
            title="Already on the agenda", ministry=self.ministry,
            current_stage=WorkflowStage.FORWARDED_TO_COMMISSION,
            received_at=timezone.now(), created_by=self.officer,
        )
        AgendaItem.objects.create(
            meeting=self.soon, submission=filler, category="appointment", sequence=1,
        )
        self.soon.max_items = 1
        self.soon.save(update_fields=["max_items"])

        res = self._lodge()
        self.assertFalse(res.data["placed_on_agenda"])
        self.assertEqual(res.data["not_placed_reason"], "sitting_full")
        self.assertFalse(AgendaItem.objects.filter(submission_id=res.data["id"]).exists())

    def test_a_lodged_paper_is_never_reported_as_late(self):
        from tracker.agenda_carryover import carryover_status, is_carryover

        res = self._lodge()
        sub = Submission.objects.get(pk=res.data["id"])
        self.assertFalse(is_carryover(sub, self.soon))
        self.assertFalse(carryover_status(sub)["is_late"])

    def test_the_workflow_event_records_why_the_cutoff_was_passed_over(self):
        res = self._lodge()
        event = WorkflowEvent.objects.get(
            submission_id=res.data["id"], new_stage=WorkflowStage.FORWARDED_TO_COMMISSION,
        )
        self.assertIn("regardless of its submission cutoff", event.remarks)


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class LodgeUnderMattersArisingTests(_LodgeBase):
    """Matters Arising is a special section — meeting-only structure, hidden from
    the lodge form and refused by the API. One exception: a signed package that
    answers an item the Commission deferred belongs there, and the Secretary had
    no way to lodge it.
    """

    def setUp(self):
        super().setUp()
        self.arising, _ = AgendaSection.objects.update_or_create(
            code="matters_arising",
            defaults={"label": "2. Matters Arising", "display_order": 2,
                      "is_active": True, "is_special": True},
        )
        self.prelim, _ = AgendaSection.objects.update_or_create(
            code="preliminaries",
            defaults={"label": "1. Preliminaries & Endorsements", "display_order": 1,
                      "is_active": True, "is_special": True},
        )
        self.client.force_authenticate(user=self.csu)

    def test_a_paper_can_be_lodged_under_matters_arising(self):
        res = self.client.post(
            URL, self._payload(agenda_category="matters_arising"), format="multipart",
        )
        self.assertEqual(res.status_code, 201, res.content)
        submission = Submission.objects.get(pk=res.data["id"])
        self.assertEqual(submission.agenda_category, "matters_arising")
        item = AgendaItem.objects.get(submission=submission)
        self.assertEqual(item.category, "matters_arising")

    def test_lodging_there_records_no_deferral(self):
        """An AgendaDeferral means the Commission deferred this at a sitting.
        That did not happen, so inventing one would put a deferral in the
        register that never took place."""
        from tracker.models import AgendaDeferral

        before = AgendaDeferral.objects.count()
        res = self.client.post(
            URL, self._payload(agenda_category="matters_arising"), format="multipart",
        )
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(AgendaDeferral.objects.count(), before)

    def test_the_other_special_sections_are_still_refused(self):
        """The exception is Matters Arising alone, not special sections at large."""
        res = self.client.post(
            URL, self._payload(agenda_category="preliminaries"), format="multipart",
        )
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("agenda_category", res.data)

@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class AgendaItemManualAddCutoffTests(_LodgeBase):
    """Adding a paper to a sitting by hand goes through AgendaItemViewSet, which
    carries its own cutoff check — a second gate, separate from the one
    compute_scheduled_meeting() consults. Exempting only the automatic path left
    the Secretary unable to put a lodged package onto the sitting it had just
    been lodged for.
    """

    def setUp(self):
        super().setUp()
        # Two days out, so the default 3-day cutoff is already behind us.
        self.soon = Meeting.objects.create(
            title="Thursday sitting", date=timezone.now().date() + timedelta(days=2),
            time="08:00", venue="Boardroom", status=MeetingStatus.SCHEDULED,
            min_items=2, max_items=30,
        )
        self.secretary = self._user("lsp_secretary", Role.PSC_SECRETARY)
        self.client.force_authenticate(user=self.secretary)

    def _submission(self, *, lodged):
        return Submission.objects.create(
            title="Resignation of A. Person", ministry=self.ministry,
            current_stage=WorkflowStage.FORWARDED_TO_COMMISSION,
            received_at=timezone.now(), created_by=self.officer,
            lodged_from_paper=lodged,
        )

    def _add(self, submission):
        return self.client.post(
            "/api/agenda-items/",
            {"meeting": self.soon.id, "submission": submission.id, "category": "appointment"},
            format="json",
        )

    def test_a_lodged_paper_can_be_hand_added_after_the_cutoff(self):
        res = self._add(self._submission(lodged=True))
        self.assertEqual(res.status_code, 201, res.content)
        self.assertTrue(AgendaItem.objects.filter(meeting=self.soon).exists())

    def test_an_ordinary_submission_is_still_refused_after_the_cutoff(self):
        """The control: the exemption is for lodged packages, nothing wider. A
        late ordinary paper still goes through the Chairman's admit_reserve."""
        res = self._add(self._submission(lodged=False))
        self.assertEqual(res.status_code, 403, res.content)
        self.assertIn("cutoff", res.content.decode().lower())
        self.assertFalse(AgendaItem.objects.filter(meeting=self.soon).exists())
