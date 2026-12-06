from django.db import migrations


def reseed_templates(apps, schema_editor):
    """Bring the built-in email templates up to the stripped wording: reference,
    stage and link only, no submission titles, names or comments (email leaves
    the government server through Brevo). Templates an admin has edited by hand
    keep their wording; send_templated_email blanks those fields regardless."""
    from tracker.email_templates import seed_default_email_templates

    seed_default_email_templates()


class Migration(migrations.Migration):

    dependencies = [
        ("tracker", "0331_public_holidays_in_lieu"),
    ]

    operations = [
        migrations.RunPython(reseed_templates, migrations.RunPython.noop),
    ]
