"""Raise the agenda capacity from 30 to 200 items.

A pilot sitting filled all 30 slots and the readiness banner started telling
the Secretariat to defer "lower-priority items to the next meeting". The
Commission's position is the opposite: a submission that is ready should be
heard, not held over because the agenda ran out of numbered slots.

Existing meetings still sitting on the old default are moved up too —
changing the field default alone would leave every scheduled sitting capped
at 30, including the one that prompted this.

A meeting deliberately capped at 30 is indistinguishable from one that simply
took the old default, so both move. max_items stays editable per sitting in
the Sitting Workspace, so a shorter agenda can be set back by hand.
"""
from django.db import migrations, models


def raise_cap(apps, schema_editor):
    Meeting = apps.get_model("tracker", "Meeting")
    moved = Meeting.objects.filter(max_items=30).update(max_items=200)
    if moved:
        print(f"  Meetings raised from the old 30-item cap to 200: {moved}")


def lower_cap(apps, schema_editor):
    Meeting = apps.get_model("tracker", "Meeting")
    Meeting.objects.filter(max_items=200).update(max_items=30)


class Migration(migrations.Migration):

    dependencies = [
        ("tracker", "0335_restore_lodge_signed_paper_permission"),
    ]

    operations = [
        migrations.AlterField(
            model_name="meeting",
            name="max_items",
            field=models.PositiveIntegerField(
                default=200,
                help_text=(
                    "Maximum number of agenda items this meeting can accommodate. "
                    "Items beyond this limit should be deferred to the next meeting. "
                    "Raised from 30 to 200 on 2026-12-16: a pilot sitting hit the cap "
                    "and the Commission does not want items deferred for want of a "
                    "slot. Editable per sitting in the Sitting Workspace."
                ),
            ),
        ),
        migrations.RunPython(raise_cap, lower_cap),
    ]
