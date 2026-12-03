"""Send a one-off test email through the configured SMTP relay.

Usage: python manage.py send_test_email someone@example.com
"""

from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError

from tracker.email_backend import email_config_diagnostics, format_smtp_error
from tracker.email_templates import get_from_email


class Command(BaseCommand):
    help = "Send a test email through the configured SMTP relay (Admin settings or SMTP_* env)."

    def add_arguments(self, parser):
        parser.add_argument("to", help="Recipient email address")

    def handle(self, *args, **options):
        diag = email_config_diagnostics()
        if diag.get("mail_goes_nowhere"):
            raise CommandError(
                f"SMTP host {diag.get('host')!r} only catches mail and delivers nothing. "
                "Set the relay under Administration → System config first (docs/email-brevo.md)."
            )

        to = options["to"].strip()
        from_email = get_from_email()
        try:
            send_mail(
                "Commission Decision App — email test",
                "This is a test email from SCDMS.",
                from_email,
                [to],
                fail_silently=False,
            )
        except Exception as exc:
            raise CommandError(format_smtp_error(exc)) from exc

        self.stdout.write(self.style.SUCCESS(
            f"Sent test email to {to} (from {from_email} via {diag.get('host')}:{diag.get('port')})"
        ))
