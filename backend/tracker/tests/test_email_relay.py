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
