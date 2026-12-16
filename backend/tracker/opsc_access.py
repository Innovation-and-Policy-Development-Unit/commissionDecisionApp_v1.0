"""OPSC unit roles and Commission Decision (minutes / tasks) access helpers."""

from __future__ import annotations

from django.contrib.auth.models import User

from .models import AgendaStatus, CommissionTask, Profile, Role
from .rbac import rbac_user_has_permission

# ── Unit roles (each OPSC unit has its own manager + principal) ───────────────

OPSC_UNIT_MANAGER_ROLES: frozenset[str] = frozenset({
    Role.VIPAM_MANAGER,
    Role.HR_UNIT_MANAGER,
    Role.ODU_MANAGER,
    Role.COMPLIANCE_MANAGER,
    Role.CSU_MANAGER,
    Role.IPDU_MANAGER,
})

OPSC_UNIT_PRINCIPAL_ROLES: frozenset[str] = frozenset({
    Role.VIPAM_PRINCIPAL,
    Role.HR_UNIT_PRINCIPAL,
    Role.ODU_PRINCIPAL,
    Role.COMPLIANCE_PRINCIPAL,
    # compliance_senior: senior analyst assigned by compliance_manager;
    # can review/assess submissions but cannot approve checklists (manager-only).
    Role.COMPLIANCE_SENIOR,
    # Unit senior officers: same standing as that unit's Principal (review/
    # assess submissions assigned to them, cannot approve checklists).
    Role.VIPAM_SENIOR,
    Role.HR_UNIT_SENIOR,
    Role.ODU_SENIOR,
})

OPSC_POST_DECISION_ROLES: frozenset[str] = frozenset({
    Role.PSC_MANAGER,
    Role.PRINCIPAL_OFFICER,
    Role.SENIOR_OFFICER,
    # CSU has no submission-review tier of its own (see MANAGER_ROLE_TO_ALLOWED_STAFF_ROLES
    # / OPSC_UNIT_PRINCIPAL_ROLES) — csu_senior only executes post-decision tasks.
    Role.CSU_SENIOR,
})

# Managers + principals + legacy post-decision execution roles
COMMISSION_DECISION_VIEW_ROLES: frozenset[str] = (
    OPSC_UNIT_MANAGER_ROLES | OPSC_UNIT_PRINCIPAL_ROLES | OPSC_POST_DECISION_ROLES
)

MANAGER_ROLE_TO_ROUTED_UNIT: dict[str, str] = {
    Role.ODU_MANAGER: "odu",
    Role.VIPAM_MANAGER: "vipam",
    Role.HR_UNIT_MANAGER: "hr",
    Role.COMPLIANCE_MANAGER: "compliance",
    Role.CSU_MANAGER: "csu",
    Role.IPDU_MANAGER: "ipdu",
}

# A unit Principal oversees their unit's Seniors, so they are scoped to the
# same `routed_unit` queryset their Manager gets — not just the submissions
# assigned to them personally. Compliance is deliberately absent: its staff
# are scoped by form category instead (see _submission_queryset_for).
PRINCIPAL_ROLE_TO_ROUTED_UNIT: dict[str, str] = {
    Role.ODU_PRINCIPAL: "odu",
    Role.VIPAM_PRINCIPAL: "vipam",
    Role.HR_UNIT_PRINCIPAL: "hr",
}

# Every OPSC unit role, for answering "whose unit does this staff member
# belong to" — used to find an OPSC-internal paper a unit's own staff drafted
# before `routed_unit` is derived on submit (it is blank until then).
UNIT_STAFF_ROLE_TO_ROUTED_UNIT: dict[str, str] = {
    Role.ODU_MANAGER: "odu",
    Role.ODU_PRINCIPAL: "odu",
    Role.ODU_SENIOR: "odu",
    Role.HR_UNIT_MANAGER: "hr",
    Role.HR_UNIT_PRINCIPAL: "hr",
    Role.HR_UNIT_SENIOR: "hr",
    Role.VIPAM_MANAGER: "vipam",
    Role.VIPAM_PRINCIPAL: "vipam",
    Role.VIPAM_SENIOR: "vipam",
    Role.COMPLIANCE_MANAGER: "compliance",
    Role.COMPLIANCE_PRINCIPAL: "compliance",
    Role.COMPLIANCE_SENIOR: "compliance",
    Role.CSU_MANAGER: "csu",
    Role.CSU_SENIOR: "csu",
    Role.IPDU_MANAGER: "ipdu",
}

MANAGER_ROLE_TO_PRINCIPAL_ROLE: dict[str, str] = {
    Role.ODU_MANAGER: Role.ODU_PRINCIPAL,
    Role.VIPAM_MANAGER: Role.VIPAM_PRINCIPAL,
    Role.HR_UNIT_MANAGER: Role.HR_UNIT_PRINCIPAL,
    Role.COMPLIANCE_MANAGER: Role.COMPLIANCE_PRINCIPAL,
}

MANAGER_ROLE_TO_ALLOWED_STAFF_ROLES: dict[str, set[str]] = {
    Role.ODU_MANAGER: {Role.ODU_PRINCIPAL, Role.ODU_SENIOR},
    Role.VIPAM_MANAGER: {Role.VIPAM_PRINCIPAL, Role.VIPAM_SENIOR},
    Role.HR_UNIT_MANAGER: {Role.HR_UNIT_PRINCIPAL, Role.HR_UNIT_SENIOR},
    Role.COMPLIANCE_MANAGER: {Role.COMPLIANCE_PRINCIPAL, Role.COMPLIANCE_SENIOR},
    Role.CSU_MANAGER: {Role.CSU_SENIOR},
    # IPDU has no principal/senior tier — Manager IPDU handles checklist
    # review and assessment personally. Listed explicitly as an empty set
    # rather than left out: manager_allowed_staff_roles() below falls back
    # to the broad default (every unit's principals/seniors) for any role
    # missing from this dict, which would otherwise let Manager IPDU assign
    # an IPDU submission to another unit's staff.
    Role.IPDU_MANAGER: set(),
}

# Ministry-side roles — external to OPSC; never see Commission minutes.
MINISTRY_SIDE_ROLES: frozenset[str] = frozenset({
    Role.HEAD_OF_AGENCY,
    Role.MINISTRY_HR,
    Role.DEPT_ADMIN,
    Role.TRAVELLER,
    Role.DG_DIRECTOR,
})

# Roles that may be assigned as commission-task managers (secretariat allocates)
COMMISSION_TASK_MANAGER_ROLES: frozenset[str] = OPSC_UNIT_MANAGER_ROLES | frozenset({Role.PSC_MANAGER})

# Roles that may be assigned as commission-task implementers
COMMISSION_TASK_STAFF_ROLES: frozenset[str] = (
    OPSC_UNIT_PRINCIPAL_ROLES | frozenset({Role.PRINCIPAL_OFFICER, Role.SENIOR_OFFICER})
)


def unit_staff_roles_for(routed_unit: str | None) -> set[str]:
    """Every OPSC role belonging to `routed_unit` (manager, principal, senior)."""
    if not routed_unit:
        return set()
    return {r for r, unit in UNIT_STAFF_ROLE_TO_ROUTED_UNIT.items() if unit == routed_unit}


def manager_allowed_staff_roles(manager_role: str | None) -> set[str]:
    if not manager_role:
        return set(COMMISSION_TASK_STAFF_ROLES)
    return set(MANAGER_ROLE_TO_ALLOWED_STAFF_ROLES.get(manager_role, set(COMMISSION_TASK_STAFF_ROLES)))


def profile_role(user: User) -> str | None:
    if not user.is_authenticated:
        return None
    try:
        return user.psc_profile.role
    except Profile.DoesNotExist:
        return None


AGENDA_MANAGER_ROLES: frozenset[str] = frozenset({
    Role.PSC_SECRETARY, Role.DEPUTY_SECRETARY,
    Role.SENIOR_ADMIN_OFFICER,
    Role.PSC_ADMIN,
})


def agenda_content_visible_to(user: User, agenda_status: str) -> bool:
    """Whether this user may see agenda item content (titles, ministries,
    blurbs) at the meeting's current Stage-B workflow stage — draft ->
    with_chairman -> circulated.

    Secretariat/admins always can, since they build it. The Chairperson can
    once it reaches them for endorsement (with_chairman) or after
    (circulated), but not while it's still draft. Everyone else — plain
    Commissioners, OPSC read-only viewers — only once it's circulated to
    members. Mirrors the Agenda page's isCommissionMember/endorsedOnlyViewer
    split on the frontend, which only ever hid this in the UI: /meetings/
    and /agenda-items/ served full draft agenda content to any authenticated
    user regardless of role before this existed (see AgendaItemViewSet and
    MeetingSerializer.get_agenda_items)."""
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    role = profile_role(user)
    if role in AGENDA_MANAGER_ROLES:
        return True
    # A role granted `manage_agenda` (a CSU Manager, typically) edits the
    # draft, so it must be able to read it too.
    from .rbac import rbac_user_has_permission
    if rbac_user_has_permission(user, "manage_agenda"):
        return True
    if role == Role.CHAIRPERSON:
        return agenda_status in (AgendaStatus.WITH_CHAIRMAN, AgendaStatus.CIRCULATED)
    return agenda_status == AgendaStatus.CIRCULATED


def is_opsc_internal(user: User) -> bool:
    """True for any OPSC/Commission-side user — the inverse of MINISTRY_SIDE_ROLES.
    Mirrors frontend/src/utils/opscAccess.js's userIsOpscInternal()."""
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    role = profile_role(user)
    return bool(role and role not in MINISTRY_SIDE_ROLES)


def user_has_commission_decision_view(role: str | None) -> bool:
    return bool(role and role in COMMISSION_DECISION_VIEW_ROLES)


def user_can_view_commission_minutes(user: User) -> bool:
    if user.is_superuser or user.is_staff:
        return True
    role = profile_role(user)
    if role == Role.PSC_ADMIN:
        return True
    if rbac_user_has_permission(user, "view_commission_minutes"):
        return True
    if user_has_commission_decision_view(role):
        return True
    return rbac_user_has_permission(user, "manage_meetings")


def user_can_view_all_commission_tasks(user: User) -> bool:
    """See the full task register (read-only except on allocated rows)."""
    if user.is_superuser or user.is_staff:
        return True
    role = profile_role(user)
    if role == Role.PSC_ADMIN:
        return True
    if rbac_user_has_permission(user, "allocate_decision"):
        return True
    if rbac_user_has_permission(user, "view_commission_tasks"):
        return True
    return user_has_commission_decision_view(role)


def user_can_work_commission_task(user: User, task: CommissionTask) -> bool:
    """Update task fields, subtasks, or status on this row."""
    if user.is_superuser or user.is_staff:
        return True
    if rbac_user_has_permission(user, "allocate_decision"):
        return True
    if task.assigned_manager_id == user.id and rbac_user_has_permission(user, "assign_task"):
        return True
    if task.assigned_staff_id == user.id and rbac_user_has_permission(user, "update_implementation"):
        return True
    if task.assigned_staff_m2m.filter(id=user.id).exists() and rbac_user_has_permission(
        user, "update_implementation"
    ):
        return True
    return False
