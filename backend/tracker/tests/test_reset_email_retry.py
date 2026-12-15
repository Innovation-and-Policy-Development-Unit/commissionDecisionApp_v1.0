"""A reset email must survive a flaky network.

These tasks were one-shot: a single failed SMTP connection lost the email for
good, while the requester was told a link had been sent either way. On
15 Dec 2026 that cost one user both of her reset emails inside half an hour.
"""

from unittest import mock

from django.contrib.auth.models import User
from django.core.mail import get_connection
from django.test import TestCase, override_settings

from tracker import tasks
from tracker.models import AuditLog, PasswordResetToken


class _StubRequest:
    def __init__(self, retries=0, called_directly=False):
        self.retries = retries
        self.called_directly = called_directly


class _StubRetry(Exception):
    pass


class _StubTask:
    """Stands in for the bound task, so the retry decision can be read off
    without a broker."""

    def __init__(self, retries=0, called_directly=False):
        self.request = _StubRequest(retries, called_directly)
        self.countdowns = []

    def retry(self, countdown=None):
        self.countdowns.append(countdown)
        return _StubRetry()


class ShouldRetryTests(TestCase):
    def test_a_queued_failure_is_retried(self):
        self.assertTrue(tasks._should_retry_reset_email(_StubTask()))

    def test_an_inline_send_is_not_retried(self):
        # queue_*_reset_email falls back to running the task inline when the
        # broker is down. There is no queue to retry on, and raising would
        # reach the requester — who must see the same reply whether or not the
        # address is registered.
        self.assertFalse(
            tasks._should_retry_reset_email(_StubTask(called_directly=True))
        )

    def test_retries_stop_once_they_are_used_up(self):
        limit = tasks.RESET_EMAIL_MAX_RETRIES
        self.assertTrue(tasks._should_retry_reset_email(_StubTask(retries=limit - 1)))
        self.assertFalse(tasks._should_retry_reset_email(_StubTask(retries=limit)))

    def test_a_task_with_no_request_is_not_retried(self):
        class _Bare:
            request = None

        self.assertFalse(tasks._should_retry_reset_email(_Bare()))


class BackoffTests(TestCase):
    def test_the_wait_grows_between_attempts(self):
        backoff = tasks.RESET_EMAIL_BACKOFF
        self.assertEqual(list(backoff), sorted(backoff))
        self.assertGreater(backoff[-1], backoff[0])

    def test_every_attempt_lands_inside_the_token_hour(self):
        # A link the retries outlive is no use to anyone: PasswordResetToken
        # and PinResetToken both expire an hour after they are generated.
        self.assertLess(sum(tasks.RESET_EMAIL_BACKOFF), 3600)


class RetryOrAuditTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "retry_user", email="retry_user@psc.gov.vu", password="x"
        )

    def _entries(self):
        return list(
            AuditLog.objects.filter(resource_type="PasswordResetEmail").values_list(
                "description", flat=True
            )
        )

    def test_a_successful_send_is_recorded_and_not_retried(self):
        task = _StubTask()
        tasks._retry_or_audit_reset_email(
            task, "PasswordResetEmail", self.user, "Password reset", True
        )
        self.assertEqual(task.countdowns, [])
        self.assertEqual(len(self._entries()), 1)
        self.assertIn("sent", self._entries()[0])

    def test_a_failure_is_retried_with_the_backoff_for_that_attempt(self):
        for attempt, expected in enumerate(tasks.RESET_EMAIL_BACKOFF):
            task = _StubTask(retries=attempt)
            with self.assertRaises(_StubRetry):
                tasks._retry_or_audit_reset_email(
                    task, "PasswordResetEmail", self.user, "Password reset", False
                )
            self.assertEqual(task.countdowns, [expected])
        # Nothing is written while attempts remain: one request should not read
        # back as five separate failures.
        self.assertEqual(self._entries(), [])

    def test_the_failure_is_recorded_once_the_retries_are_spent(self):
        task = _StubTask(retries=tasks.RESET_EMAIL_MAX_RETRIES)
        tasks._retry_or_audit_reset_email(
            task, "PasswordResetEmail", self.user, "Password reset", False
        )
        self.assertEqual(task.countdowns, [])
        self.assertEqual(len(self._entries()), 1)
        self.assertIn("failed", self._entries()[0])


class TaskBehaviourTests(TestCase):
    """The task itself, run inline the way the broker-down fallback runs it."""

    def setUp(self):
        self.user = User.objects.create_user(
            "inline_user", email="inline_user@psc.gov.vu", password="x"
        )
        self.token = PasswordResetToken.generate_for(self.user)

    def _run(self, sent):
        with mock.patch(
            "tracker.email_notify.send_password_reset_email", return_value=sent
        ):
            return tasks.send_password_reset_email_task(
                self.token.id, "https://scdms.example", self.user.email
            )

    def test_an_inline_failure_is_recorded_without_raising(self):
        # The view calls this on the fallback path and then returns the same
        # reply as always; an exception here would both break that reply and
        # reveal that the address is registered.
        self.assertFalse(self._run(False))
        entry = AuditLog.objects.filter(resource_type="PasswordResetEmail").first()
        self.assertIsNotNone(entry)
        self.assertIn("failed", entry.description)

    def test_an_inline_success_is_recorded(self):
        self.assertTrue(self._run(True))
        entry = AuditLog.objects.filter(resource_type="PasswordResetEmail").first()
        self.assertIn("sent", entry.description)

    def test_a_missing_token_is_not_an_error(self):
        self.token.delete()
        self.assertFalse(self._run(True))

    def test_both_reset_tasks_are_retryable(self):
        for task in (
            tasks.send_password_reset_email_task,
            tasks.send_pin_reset_email_task,
        ):
            self.assertEqual(task.max_retries, tasks.RESET_EMAIL_MAX_RETRIES)


class SmtpTimeoutTests(TestCase):
    def test_the_backend_connects_with_a_bounded_timeout(self):
        # Without this, a connection to a blackholed address hangs on the OS
        # default and holds a worker: one send sat in connect() for seventeen
        # minutes on 15 Dec 2026.
        conn = get_connection("tracker.email_backend.DynamicEmailBackend")
        self.assertIsNotNone(conn.timeout)
        self.assertGreater(conn.timeout, 0)
        self.assertLessEqual(conn.timeout, 60)

    @override_settings(EMAIL_TIMEOUT=7)
    def test_the_smtp_test_sender_uses_the_same_setting(self):
        # The "send a test email" button in admin settings goes down its own
        # path; it needs the same bound as the real one.
        from tracker import email_backend

        with mock.patch("smtplib.SMTP") as smtp:
            smtp.return_value.send_message.return_value = {}
            email_backend.send_smtp_message(
                cfg={
                    "host": "relay.example", "port": 587, "username": "u",
                    "password": "p", "use_tls": True, "use_ssl": False,
                },
                from_email="a@b.c", recipients=["d@e.f"], subject="s", body="b",
            )
        self.assertEqual(smtp.call_args.kwargs.get("timeout"), 7)
