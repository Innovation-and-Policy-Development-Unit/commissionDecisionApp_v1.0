"""The agenda list endpoint returns the whole sitting, not the first page.

The project's default page size is 50. While the agenda was capped at 30 items
nothing noticed; the cap went to 200 on 16 Dec 2026 and the next sitting had 67
items, so the Agenda page showed "Items: 50 / 200", the readiness count was
wrong, and the Sitting Pack would have hidden every item past the fiftieth —
while the PDF, rendered server-side from the full queryset, carried all 67.
"""

from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from tracker.models import (
    AgendaItem, Meeting, Ministry, Profile, Role, Submission, WorkflowStage,
)


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class AgendaItemListIsCompleteTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.ministry = Ministry.objects.create(code="ZZ_PAGE", name="Paging Ministry")
        self.secretary = User.objects.create_user("page_secretary", password="x")
        Profile.objects.create(user=self.secretary, role=Role.PSC_SECRETARY)
        self.meeting = Meeting.objects.create(
            title="Full sitting", date=date(2026, 12, 18), time="09:00", venue="Boardroom",
            reference_number="MTG-2026-PAGE",
        )
        for i in range(67):
            submission = Submission.objects.create(
                title=f"Paper {i}", received_at=timezone.now(), created_by=self.secretary,
                ministry=self.ministry, current_stage=WorkflowStage.FORWARDED_TO_COMMISSION,
            )
            AgendaItem.objects.create(
                meeting=self.meeting, submission=submission, category="other", sequence=i + 1,
            )

    def test_every_item_on_the_agenda_comes_back(self):
        self.client.force_authenticate(user=self.secretary)
        res = self.client.get(f"/api/agenda-items/?meeting={self.meeting.id}")
        self.assertEqual(res.status_code, 200)
        rows = res.data["results"] if isinstance(res.data, dict) else res.data
        self.assertEqual(len(rows), 67)
