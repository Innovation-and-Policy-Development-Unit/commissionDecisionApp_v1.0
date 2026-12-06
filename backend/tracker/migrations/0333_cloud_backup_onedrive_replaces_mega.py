from django.db import migrations, models


def forget_mega(apps, schema_editor):
    """MEGA is no longer a backup destination: drop its stored (encrypted)
    login rather than leave a credential nothing uses."""
    CloudBackupConnection = apps.get_model("tracker", "CloudBackupConnection")
    CloudBackupConnection.objects.filter(provider="mega").delete()


class Migration(migrations.Migration):

    dependencies = [
        ("tracker", "0332_strip_confidential_from_email_templates"),
    ]

    operations = [
        migrations.RunPython(forget_mega, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="cloudbackupconnection",
            name="provider",
            field=models.CharField(
                choices=[("google_drive", "Google Drive"), ("onedrive", "Microsoft 365 OneDrive")],
                help_text="One connection per provider — connecting again replaces the previous admin's connection for that provider.",
                max_length=20, unique=True,
            ),
        ),
        migrations.AlterField(
            model_name="cloudbackupconnection",
            name="connected_email",
            field=models.EmailField(
                help_text="The connected account's email, shown in the admin UI so it's obvious whose account backups are currently pushed to.",
                max_length=254,
            ),
        ),
    ]
