"""
Bring back the ``lodge_signed_paper`` permission that migration 0286 deleted.

The Secretary signs the submission package on paper, CSU scans it and uploads it
here, and it goes straight onto the agenda. Re-creates the permission row and
grants it to the roles that had it, so Role Definitions shows it again without a
full reseed.
"""
from django.db import migrations

PERM_CODE = "lodge_signed_paper"
PERM_DEFAULTS = {
    "label": "Lodge Signed Paper Submission",
    "category": "secretariat",
    "description": (
        "Scan and upload the submission package the Secretary signed on paper; "
        "it goes straight to the agenda."
    ),
    "is_builtin": True,
    "is_enforced": True,
}
# Roles that held this permission before it was removed.
ROLES = ["psc_admin", "receptionist", "csu_manager", "csu_senior"]


def restore_permission(apps, schema_editor):
    SystemPermission = apps.get_model("tracker", "SystemPermission")
    RoleDefinition = apps.get_model("tracker", "RoleDefinition")

    perm, _ = SystemPermission.objects.update_or_create(
        code=PERM_CODE, defaults=PERM_DEFAULTS,
    )
    # add(), not set(): never disturb the other permissions an admin has configured.
    for rd in RoleDefinition.objects.filter(role__in=ROLES):
        rd.permissions.add(perm)


def remove_permission(apps, schema_editor):
    apps.get_model("tracker", "SystemPermission").objects.filter(code=PERM_CODE).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("tracker", "0334_ai_outbound_record"),
    ]

    operations = [
        migrations.RunPython(restore_permission, remove_permission),
    ]
