"""The drafter signs off the AI brief before the paper leaves their desk.

Adds the author-side sign-off fields, alongside the responsible unit's sign-off
from migration 0294. An OPSC-internal paper now carries two records: the officer
who wrote it confirmed the brief before submitting it, and the unit that assessed
it confirmed again before the Commission sees it.

Adds ``ai_brief_requested_at`` too: the gate has to tell a brief that is being
written from a paper nobody ever asked for one on. A draft is edited constantly, so
the old "unfinished and recently updated means still generating" rule would have held
every draft back for ever.

Also restamps ``ai_brief_context_key`` on briefs that are already generated. The
key no longer includes the workflow stage (see tasks.compute_submission_ai_context_key),
because a stage move is not a change to the paper and must not make a brief look
stale — regenerating would wipe a sign-off that is still valid. Without this
restamp every existing brief would read as stale on the next view and be rebuilt.
"""
import hashlib

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import Count, Max


def _context_key(submission, Document, ChecklistItem) -> str:
    """Mirror of tasks.compute_submission_ai_context_key, on historical models."""
    docs = Document.objects.filter(submission=submission).aggregate(
        n=Count("id"), latest=Max("uploaded_at"),
    )
    items = ChecklistItem.objects.filter(submission=submission)
    parts = [
        str(docs["n"] or 0),
        docs["latest"].isoformat() if docs["latest"] else "",
        "%s/%s" % (items.filter(is_present=True).count(), items.count()),
        submission.form_type_code or "",
        str(submission.ai_package_ready),
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]


def restamp_context_keys(apps, schema_editor):
    Submission = apps.get_model("tracker", "Submission")
    Document = apps.get_model("tracker", "SubmissionDocument")
    ChecklistItem = apps.get_model("tracker", "SubmissionChecklistItem")
    for sub in Submission.objects.filter(ai_brief_processed=True).iterator():
        key = _context_key(sub, Document, ChecklistItem)
        if key != (sub.ai_brief_context_key or ""):
            Submission.objects.filter(pk=sub.pk).update(ai_brief_context_key=key)


def noop(apps, schema_editor):
    """Stage is back in the key on the way down; the next view regenerates."""


class Migration(migrations.Migration):

    dependencies = [
        ("tracker", "0331_public_holidays_in_lieu"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            "submission", "ai_brief_author_reviewed_by",
            models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="ai_briefs_author_reviewed", to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            "submission", "ai_brief_author_reviewed_at",
            models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            "submission", "ai_brief_requested_at",
            models.DateTimeField(
                blank=True, null=True,
                help_text="When a brief was last queued for this paper. Null means none "
                          "was ever asked for, which is not the same as one still being "
                          "written.",
            ),
        ),
        migrations.AddField(
            "submission", "ai_brief_author_edited",
            models.BooleanField(
                default=False,
                help_text="True when the drafter changed the AI text before confirming it.",
            ),
        ),
        migrations.RunPython(restamp_context_keys, noop),
    ]
