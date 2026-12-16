"""The emailed copy of a circulated agenda must not go missing in silence.

On the evening of 16 Dec 2026 the Chairperson endorsed MTG-2026-003. All nine
Commission members got their in-app notice and nine circulation receipts were
written, but not one email left the building: outbound connections from this
host are cut from about 5pm until the morning, every send sat on the SMTP
timeout, and the failures were swallowed by ``fail_silently=True``. The Agenda
page reported nine members notified, so nobody knew until a Commissioner said
their inbox was empty.

So: the send reports what actually happened, the receipt records it, a failed
copy is retried past the block, and the Secretary can send it again by hand.
"""

from datetime import date
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from tracker import tasks
from tracker.email_notify import notify_agenda_circulated, send_agenda_circulated_email
from tracker.models import (
    AgendaCirculationReceipt, AgendaStatus, Meeting, Profile, Role,
)


def _member(username, email="", role=Role.PSC_COMMISSIONER):
    user = User.objects.create_user(username=username, email=email, password="x")
    Profile.objects.create(user=user, role=role)
    return user


class SendRecordsTheOutcomeTests(TestCase):
    def setUp(self):
        self.meeting = Meeting.objects.create(
            title="Circulation sitting", date=date(2026, 12, 18), time="09:00", venue="Boardroom",
            reference_number="MTG-2026-TEST", agenda_status=AgendaStatus.CIRCULATED,
        )
        self.member = _member("circ_member", "circ_member@psc.gov.vu")
        self.receipt = AgendaCirculationReceipt.objects.create(
            meeting=self.meeting, recipient=self.member,
        )

    def _send(self, delivered):
        with mock.patch("tracker.email_notify._render_agenda_pdf", return_value=b"%PDF-1.4"), \
             mock.patch("tracker.email_notify.send_templated_email", return_value=delivered):
            return send_agenda_circulated_email(self.meeting, self.member)

    def test_a_delivered_copy_is_stamped_on_the_receipt(self):
        self.assertTrue(self._send(True))
        self.receipt.refresh_from_db()
        self.assertIsNotNone(self.receipt.email_sent_at)
        self.assertEqual(self.receipt.email_attempts, 1)
        self.assertEqual(self.receipt.email_error, "")
        self.assertEqual(self.receipt.email_state, "sent")

    def test_a_failed_copy_is_recorded_as_failed_not_sent(self):
        self.assertFalse(self._send(False))
        self.receipt.refresh_from_db()
        self.assertIsNone(self.receipt.email_sent_at)
        self.assertEqual(self.receipt.email_attempts, 1)
        self.assertTrue(self.receipt.email_error)
        self.assertEqual(self.receipt.email_state, "failed")

    def test_a_member_with_no_address_is_recorded_rather_than_skipped(self):
        bare = _member("circ_no_email")
        receipt = AgendaCirculationReceipt.objects.create(meeting=self.meeting, recipient=bare)
        self.assertFalse(send_agenda_circulated_email(self.meeting, bare))
        receipt.refresh_from_db()
        self.assertEqual(receipt.email_state, "failed")
        self.assertIn("email address", receipt.email_error)

    def test_a_retried_send_counts_attempts(self):
        self._send(False)
        self._send(True)
        self.receipt.refresh_from_db()
        self.assertEqual(self.receipt.email_attempts, 2)
        self.assertEqual(self.receipt.email_state, "sent")
        self.assertEqual(self.receipt.email_error, "")


class CirculationQueuesOneEmailPerMemberTests(TestCase):
    """Endorsing must not sit through nine SMTP timeouts inside the request."""

    def setUp(self):
        self.meeting = Meeting.objects.create(
            title="Queued sitting", date=date(2026, 12, 18), time="09:00", venue="Boardroom",
            reference_number="MTG-2026-QUEUE", agenda_status=AgendaStatus.CIRCULATED,
        )
        self.with_email = _member("queue_member", "queue_member@psc.gov.vu")
        self.without_email = _member("queue_bare")

    def test_each_member_with_an_address_gets_one_queued_email(self):
        with mock.patch("tracker.tasks.queue_agenda_circulation_email") as queue:
            notify_agenda_circulated(self.meeting)
        self.assertEqual(
            [call.args for call in queue.call_args_list],
            [(self.meeting.id, self.with_email.id)],
        )

    def test_receipts_are_opened_for_everyone_including_the_unaddressed(self):
        with mock.patch("tracker.tasks.queue_agenda_circulation_email"):
            notify_agenda_circulated(self.meeting)
        self.assertEqual(
            set(
                AgendaCirculationReceipt.objects
                .filter(meeting=self.meeting).values_list("recipient_id", flat=True)
            ),
            {self.with_email.id, self.without_email.id},
        )

    def test_nothing_is_sent_inline_while_the_agenda_is_endorsed(self):
        with mock.patch("tracker.tasks.queue_agenda_circulation_email"), \
             mock.patch("tracker.email_notify.send_templated_email") as send:
            notify_agenda_circulated(self.meeting)
        send.assert_not_called()


class RetryWindowTests(TestCase):
    def test_the_wait_grows_then_settles_at_an_hour(self):
        waits = [tasks._agenda_email_countdown(i) for i in range(6)]
        self.assertEqual(waits[:4], [60, 180, 540, 1620])
        self.assertEqual(waits[4:], [3600, 3600])

    def test_the_retries_outlast_the_evening_block(self):
        # Outbound connections are cut from about 5pm to 8am. A circulation at
        # 5pm whose retries run out at 4am reaches nobody, so the whole run has
        # to cover the block with room to spare.
        total = sum(tasks._agenda_email_countdown(i) for i in range(tasks.AGENDA_EMAIL_MAX_RETRIES))
        self.assertGreater(total, 16 * 3600)


class ShouldRetryTests(TestCase):
    class _Request:
        def __init__(self, retries=0, called_directly=False):
            self.retries = retries
            self.called_directly = called_directly

    class _Task:
        def __init__(self, request):
            self.request = request

    def _task(self, **kwargs):
        return self._Task(self._Request(**kwargs))

    def test_a_queued_failure_is_retried(self):
        self.assertTrue(tasks._should_retry_agenda_email(self._task()))

    def test_an_inline_send_is_not_retried(self):
        # queue_agenda_circulation_email runs the task inline when the broker
        # is down: there is no queue to retry on, and raising would land in the
        # endorsement request.
        self.assertFalse(tasks._should_retry_agenda_email(self._task(called_directly=True)))

    def test_retries_stop_once_they_are_spent(self):
        limit = tasks.AGENDA_EMAIL_MAX_RETRIES
        self.assertTrue(tasks._should_retry_agenda_email(self._task(retries=limit - 1)))
        self.assertFalse(tasks._should_retry_agenda_email(self._task(retries=limit)))

    def test_a_task_with_no_request_is_not_retried(self):
        class _Bare:
            request = None

        self.assertFalse(tasks._should_retry_agenda_email(_Bare()))


class InlineTaskTests(TestCase):
    """The task as the broker-down fallback runs it: no retry, no raising."""

    def setUp(self):
        self.meeting = Meeting.objects.create(
            title="Retry sitting", date=date(2026, 12, 18), time="09:00", venue="Boardroom",
            reference_number="MTG-2026-RETRY", agenda_status=AgendaStatus.CIRCULATED,
        )
        self.member = _member("retry_member", "retry_member@psc.gov.vu")
        self.receipt = AgendaCirculationReceipt.objects.create(
            meeting=self.meeting, recipient=self.member,
        )

    def _run(self, sent):
        with mock.patch("tracker.email_notify.send_agenda_circulated_email", return_value=sent):
            return tasks.send_agenda_circulation_email_task(self.meeting.id, self.member.id)

    def test_a_delivered_copy_reports_true(self):
        self.assertTrue(self._run(True))

    def test_an_inline_failure_is_reported_without_raising(self):
        self.assertFalse(self._run(False))

    def test_a_meeting_that_has_gone_away_is_dropped(self):
        self.assertFalse(tasks.send_agenda_circulation_email_task(999999, self.member.id))

    def test_a_real_inline_failure_leaves_the_receipt_marked_failed(self):
        with mock.patch("tracker.email_notify._render_agenda_pdf", return_value=b"%PDF-1.4"), \
             mock.patch("tracker.email_notify.send_templated_email", return_value=False):
            self.assertFalse(
                tasks.send_agenda_circulation_email_task(self.meeting.id, self.member.id)
            )
        self.receipt.refresh_from_db()
        self.assertEqual(self.receipt.email_state, "failed")


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class ResendEndpointTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.meeting = Meeting.objects.create(
            title="Resend sitting", date=date(2026, 12, 18), time="09:00", venue="Boardroom",
            reference_number="MTG-2026-RESEND", agenda_status=AgendaStatus.CIRCULATED,
        )
        self.secretary = _member("resend_secretary", "sec@psc.gov.vu", Role.PSC_SECRETARY)
        self.officer = _member("resend_officer", "off@psc.gov.vu", Role.PSC_OFFICER)
        self.delivered = _member("resend_got_it", "got_it@psc.gov.vu")
        self.missed = _member("resend_missed", "missed@psc.gov.vu")
        AgendaCirculationReceipt.objects.create(
            meeting=self.meeting, recipient=self.delivered, email_sent_at=timezone.now(),
        )
        AgendaCirculationReceipt.objects.create(
            meeting=self.meeting, recipient=self.missed, email_attempts=3,
            email_error="The mail relay could not be reached",
        )

    def _post(self, user, **data):
        self.client.force_authenticate(user=user)
        with mock.patch("tracker.tasks.queue_agenda_circulation_email") as queue:
            res = self.client.post(
                f"/api/meetings/{self.meeting.id}/resend-circulation-email/", data,
            )
        return res, queue

    def test_only_the_members_still_missing_a_copy_are_queued(self):
        res, queue = self._post(self.secretary)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["queued"], 1)
        self.assertEqual(
            [call.args for call in queue.call_args_list],
            [(self.meeting.id, self.missed.id)],
        )

    def test_all_true_sends_to_everyone_again(self):
        res, queue = self._post(self.secretary, all="true")
        self.assertEqual(res.data["queued"], 2)
        self.assertEqual(
            {call.args[1] for call in queue.call_args_list},
            {self.delivered.id, self.missed.id},
        )

    def test_an_officer_cannot_resend(self):
        res, queue = self._post(self.officer)
        self.assertEqual(res.status_code, 403)
        queue.assert_not_called()

    def test_an_uncirculated_agenda_has_nothing_to_resend(self):
        self.meeting.agenda_status = AgendaStatus.DRAFT
        self.meeting.save(update_fields=["agenda_status"])
        res, queue = self._post(self.secretary)
        self.assertEqual(res.status_code, 400)
        queue.assert_not_called()


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["*"])
class CirculationStatusShowsDeliveryTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.meeting = Meeting.objects.create(
            title="Status sitting", date=date(2026, 12, 18), time="09:00", venue="Boardroom",
            reference_number="MTG-2026-STATUS", agenda_status=AgendaStatus.CIRCULATED,
        )
        self.secretary = _member("status_secretary", "status_sec@psc.gov.vu", Role.PSC_SECRETARY)
        self.delivered = _member("status_got_it", "status_got_it@psc.gov.vu")
        self.missed = _member("status_missed", "status_missed@psc.gov.vu")
        self.waiting = _member("status_waiting", "status_waiting@psc.gov.vu")
        AgendaCirculationReceipt.objects.create(
            meeting=self.meeting, recipient=self.delivered, email_sent_at=timezone.now(),
        )
        AgendaCirculationReceipt.objects.create(
            meeting=self.meeting, recipient=self.missed, email_attempts=2, email_error="relay down",
        )
        AgendaCirculationReceipt.objects.create(meeting=self.meeting, recipient=self.waiting)

    def test_the_secretary_sees_which_copies_actually_went_out(self):
        self.client.force_authenticate(user=self.secretary)
        res = self.client.get(f"/api/meetings/{self.meeting.id}/circulation-status/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["email_sent_count"], 1)
        self.assertEqual(res.data["email_failed_count"], 1)
        self.assertEqual(res.data["email_pending_count"], 1)
        states = {row["id"]: row["email_state"] for row in res.data["recipients"]}
        self.assertEqual(states[self.delivered.id], "sent")
        self.assertEqual(states[self.missed.id], "failed")
        self.assertEqual(states[self.waiting.id], "pending")
