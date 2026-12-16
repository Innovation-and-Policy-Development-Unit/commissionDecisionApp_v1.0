"""`manage_agenda` is enforced now — stop telling admins it isn't.

The Role Definitions screen reads SystemPermission.is_enforced to decide
whether to show a "Not enforced" warning beside a permission. `manage_agenda`
has carried that flag since the audit (P1-09), and rightly: nothing read it,
so ticking it for a role changed nothing. Agenda editing was gated on a fixed
role set instead.

rbac_user_can_manage_agenda() is now that missing call site, so the flag is
wrong and the warning is misleading. Flip it on the existing row.

Granting the permission to a role is a deliberate admin action and is NOT done
here: this only corrects the label. A CSU Manager who should edit agendas still
has to be ticked in Role Definitions.
"""
from django.db import migrations


def enforce(apps, schema_editor):
    SystemPermission = apps.get_model("tracker", "SystemPermission")
    SystemPermission.objects.filter(code="manage_agenda").update(is_enforced=True)


def unenforce(apps, schema_editor):
    SystemPermission = apps.get_model("tracker", "SystemPermission")
    SystemPermission.objects.filter(code="manage_agenda").update(is_enforced=False)


class Migration(migrations.Migration):

    dependencies = [
        ("tracker", "0335_restore_lodge_signed_paper_permission"),
    ]

    operations = [
        migrations.RunPython(enforce, unenforce),
    ]
