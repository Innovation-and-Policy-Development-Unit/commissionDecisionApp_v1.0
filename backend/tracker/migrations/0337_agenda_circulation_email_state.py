"""Track whether each circulated agenda email actually left the building.

A receipt used to say only that a member had been notified — it was written
before the email was attempted, and the send itself reported success whether
or not the relay was reachable. On the evening of 16 Dec 2026 every copy of
MTG-2026-003's agenda timed out on the way to Brevo and no Commissioner was
emailed, while the Agenda page showed nine members notified.

`email_sent_at` is set only once the relay accepts the message; `email_attempts`
and `email_error` carry what happened when it does not, so the Secretary can
see which copies are still outstanding and send them again.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("tracker", "0336_agenda_capacity_200"),
    ]

    operations = [
        migrations.AddField(
            model_name="agendacirculationreceipt",
            name="email_sent_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="agendacirculationreceipt",
            name="email_attempts",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="agendacirculationreceipt",
            name="email_error",
            field=models.CharField(blank=True, default="", max_length=300),
        ),
    ]
