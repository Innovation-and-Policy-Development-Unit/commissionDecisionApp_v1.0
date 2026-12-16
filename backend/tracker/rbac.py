"""Role / permission checks for API authorization (no Django auth Group)."""
from django.contrib.auth.models import User

from .models import Profile, Role, RoleDefinition


def rbac_user_can_manage_users(user: User) -> bool:
    if not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    try:
        prof = user.psc_profile
    except Profile.DoesNotExist:
        return False
    if prof.role == Role.PSC_ADMIN:
        return True
    rd = RoleDefinition.objects.filter(role=prof.role).prefetch_related("permissions").first()
    return bool(rd and rd.permissions.filter(code="manage_users").exists())


def rbac_user_can_manage_roles(user: User) -> bool:
    if not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    try:
        prof = user.psc_profile
    except Profile.DoesNotExist:
        return False
    if prof.role == Role.PSC_ADMIN:
        return True
    rd = RoleDefinition.objects.filter(role=prof.role).prefetch_related("permissions").first()
    return bool(rd and rd.permissions.filter(code="manage_roles").exists())


def rbac_can_access_admin_panel(user: User) -> bool:
    return rbac_user_can_manage_users(user) or rbac_user_can_manage_roles(user)


def rbac_can_mutate_ministry_department(user: User) -> bool:
    """Create/update/delete ministries or departments."""
    return rbac_user_can_manage_users(user) or rbac_user_can_manage_roles(user)


def rbac_user_has_permission(user: User, perm_code: str) -> bool:
    """True if staff/superuser, PSC Admin role, or the user's RoleDefinition includes ``perm_code``."""
    if not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    try:
        prof = user.psc_profile
    except Profile.DoesNotExist:
        return False
    if prof.role == Role.PSC_ADMIN:
        return True
    rd = RoleDefinition.objects.filter(role=prof.role).prefetch_related("permissions").first()
    return bool(rd and rd.permissions.filter(code=perm_code).exists())


def rbac_user_can_manage_translations(user: User) -> bool:
    return rbac_user_has_permission(user, "manage_ui_translations")


def rbac_user_can_regenerate_ai_brief(user: User) -> bool:
    return rbac_user_has_permission(user, "regenerate_ai_brief")


def rbac_user_can_lodge_signed_paper(user: User) -> bool:
    return rbac_user_has_permission(user, "lodge_signed_paper")


# Secretariat roles that have always been able to build a sitting's agenda.
# The Deputy Secretary is deliberately absent: they may send the draft to the
# Chairman but not edit it (see Agenda.jsx and submit_agenda_to_chairman).
AGENDA_EDITOR_ROLES = frozenset({
    Role.PSC_SECRETARY, Role.SENIOR_ADMIN_OFFICER, Role.PSC_ADMIN,
})


def rbac_user_can_manage_agenda(user: User) -> bool:
    """True if this user may build and edit a sitting's draft agenda.

    The roles above keep it unconditionally. Anyone else gets it from the
    `manage_agenda` permission in Role Definitions.

    That permission has existed and been toggleable since the permission
    matrix was built, but nothing ever read it — it was seeded into
    _UNENFORCED_PERMISSION_CODES and shown as "Not enforced" in the admin
    UI. Ticking it for a CSU Manager therefore did nothing. This is the call
    site that makes it real.

    Editing is NOT submitting. draft -> with_chairman stays with the
    Secretary and Deputy Secretary in submit_agenda_to_chairman(), which
    does not consult this function.
    """
    if not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    try:
        prof = user.psc_profile
    except Profile.DoesNotExist:
        return False
    if prof.role in AGENDA_EDITOR_ROLES:
        return True
    return rbac_user_has_permission(user, "manage_agenda")


def rbac_user_can_view_audit_log(user: User) -> bool:
    """True if admin/staff/superuser or has the view_audit_trail permission."""
    if not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    try:
        prof = user.psc_profile
    except Profile.DoesNotExist:
        return False
    if prof.role == Role.PSC_ADMIN:
        return True
    rd = RoleDefinition.objects.filter(role=prof.role).prefetch_related("permissions").first()
    return bool(rd and rd.permissions.filter(code="view_audit_trail").exists())
