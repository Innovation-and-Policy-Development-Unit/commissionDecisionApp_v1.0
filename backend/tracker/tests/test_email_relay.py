"""SMTP-only email configuration: catcher detection and the test command."""

from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from tracker import email_backend
from tracker.models import SystemSetting


class CatcherHostTests(SimpleTestCase):
    def test_known_catchers(self):
        for host in ("mailpit", "localhost", "127.0.0.1", "", None, " MailPit "):
            self.assertTrue(email_backend.is_catcher_host(host), host)

    def test_real_relay_is_not_a_catcher(self):
        self.assertFalse(email_backend.is_catcher_host("smtp-relay.brevo.com"))


class DiagnosticsTests(TestCase):
    def test_provider_is_smtp_and_flags_a_catcher(self):
        with mock.patch.dict("os.environ", {"SMTP_HOST": "mailpit", "SMTP_PORT": "1025"}):
            diag = email_backend.email_config_diagnostics()
        self.assertEqual(diag["provider"], "smtp")
        self.assertTrue(diag["mail_goes_nowhere"])

    def test_brevo_settings_saved_in_admin_win_and_are_not_flagged(self):
        for key, value in {
            "SMTP_HOST": "smtp-relay.brevo.com", "SMTP_PORT": "587", "SMTP_USER": "a@smtp-brevo.com",
            "SMTP_PASSWORD": "xkeysib-abc", "SMTP_TLS": "true",
        }.items():
            SystemSetting.objects.create(key=key, value=value)
        with mock.patch.dict("os.environ", {"SMTP_HOST": "mailpit", "SMTP_PORT": "1025"}):
            diag = email_backend.email_config_diagnostics()
            cfg = email_backend.resolve_smtp_config()
        self.assertEqual(cfg["host"], "smtp-relay.brevo.com")
        self.assertEqual(cfg["port"], 587)
        self.assertTrue(cfg["use_tls"])
        self.assertEqual(diag["source"], "admin_settings")
        self.assertFalse(diag["mail_goes_nowhere"])


class BackendWarningTests(TestCase):
    @override_settings(DEBUG=False)
    def test_logs_an_error_when_production_mail_is_aimed_at_a_catcher(self):
        with self.assertLogs("scdms.app", level="ERROR") as logs:
            email_backend.DynamicEmailBackend._warn_if_catcher({"host": "mailpit"})
        self.assertIn("EMAIL_GOES_NOWHERE", logs.output[0])

    @override_settings(DEBUG=True)
    def test_quiet_in_development(self):
        with self.assertNoLogs("scdms.app", level="ERROR"):
            email_backend.DynamicEmailBackend._warn_if_catcher({"host": "mailpit"})

    @override_settings(DEBUG=False)
    def test_quiet_for_a_real_relay(self):
        with self.assertNoLogs("scdms.app", level="ERROR"):
            email_backend.DynamicEmailBackend._warn_if_catcher({"host": "smtp-relay.brevo.com"})


class SendTestEmailCommandTests(TestCase):
    def test_refuses_to_pretend_when_mail_goes_to_a_catcher(self):
        with mock.patch.dict("os.environ", {"SMTP_HOST": "mailpit", "SMTP_PORT": "1025"}):
            with self.assertRaises(CommandError) as ctx:
                call_command("send_test_email", "x@example.com", stdout=StringIO())
        self.assertIn("only catches mail", str(ctx.exception))

    def test_sends_through_the_configured_relay(self):
        SystemSetting.objects.create(key="SMTP_HOST", value="smtp-relay.brevo.com")
        SystemSetting.objects.create(key="SMTP_PASSWORD", value="k")
        out = StringIO()
        with override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            call_command("send_test_email", "x@example.com", stdout=out)
            from django.core import mail
            self.assertEqual(mail.outbox[0].to, ["x@example.com"])
        self.assertIn("smtp-relay.brevo.com", out.getvalue())


class SendResultIsTruthfulTests(TestCase):
    """A send that never left must not come back as a success.

    send_templated_email used to hand its `fail_silently` straight to Django's
    SMTP backend and then return True regardless. With the default
    (fail_silently=True) a refused, timed-out or unreachable relay was
    swallowed inside Django and reported to the caller as delivered — which is
    how an evening agenda circulation reached nobody while the Agenda page
    showed nine members notified.
    """

    def setUp(self):
        from tracker.email_templates import seed_default_email_templates

        seed_default_email_templates()

    def _send(self, **kwargs):
        from tracker.email_templates import send_templated_email

        return send_templated_email(
            slug="agenda_circulated",
            to=["member@psc.gov.vu"],
            context={"greeting": "Hello", "meeting_reference": "MTG-1", "meeting_date": "1 Jan"},
            **kwargs,
        )

    def test_a_delivered_message_reports_true(self):
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", return_value=1):
            self.assertTrue(self._send())

    def test_an_unreachable_relay_reports_false(self):
        with mock.patch(
            "django.core.mail.EmailMultiAlternatives.send", side_effect=TimeoutError("timed out"),
        ):
            self.assertFalse(self._send())

    def test_a_message_the_relay_never_accepted_reports_false(self):
        # Django's SMTP backend returns 0 when it swallowed the failure itself.
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", return_value=0):
            self.assertFalse(self._send())

    def test_the_send_is_never_made_fail_silently(self):
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", return_value=1) as send:
            self._send(fail_silently=True)
        self.assertEqual(send.call_args.kwargs.get("fail_silently"), False)

    def test_a_failure_is_reported_rather_than_raised(self):
        # Callers passing fail_silently=False still read the outcome off the
        # return value; raising would break the queued senders that retry.
        with mock.patch(
            "django.core.mail.EmailMultiAlternatives.send", side_effect=OSError("no route"),
        ):
            self.assertFalse(self._send(fail_silently=False))
