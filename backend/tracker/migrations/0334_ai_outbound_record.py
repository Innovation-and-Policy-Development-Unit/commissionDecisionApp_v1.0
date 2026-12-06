from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("tracker", "0333_cloud_backup_onedrive_replaces_mega"),
    ]

    operations = [
        migrations.CreateModel(
            name="AIOutboundRecord",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("feature", models.CharField(blank=True, help_text="AI module that made the request.", max_length=96)),
                ("model_id", models.CharField(blank=True, max_length=96)),
                ("status", models.CharField(choices=[("sent", "Sent"), ("dry_run", "Dry run (not sent)"), ("blocked", "Blocked (not sent)"), ("failed", "Sent, provider error")], db_index=True, max_length=12)),
                ("reason", models.TextField(blank=True, help_text="Why it was blocked, or the provider error.")),
                ("system_text", models.TextField(blank=True, help_text="Instructions as sent (masked).")),
                ("user_text", models.TextField(blank=True, help_text="Content as sent (masked). Chat turns are joined.")),
                ("images_count", models.PositiveSmallIntegerField(default=0)),
                ("reply_text", models.TextField(blank=True, help_text="Provider's reply as received, before names were restored.")),
                ("masked_counts", models.JSONField(blank=True, default=dict, help_text="Tokens used per kind, e.g. {'PERSON': 3}.")),
            ],
            options={"ordering": ["-created_at"]},
        ),
    ]
