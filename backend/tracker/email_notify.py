"""Helpers to send workflow, task, and auth emails from database templates."""

from __future__ import annotations

from typing import Iterable

from django.contrib.auth.models import User

from .email_template_defaults import SAMPLE_EMAIL_CONTEXTS
from .email_templates import get_frontend_base_url, send_templated_email
from .models import CommissionSubTask, CommissionTask, Submission, WorkflowStage


def stage_label(stage_code: str) -> str:
    try:
        return WorkflowStage(stage_code).label
    except (ValueError, TypeError):
        if not stage_code:
            return ""
        return str(stage_code).replace("_", " ").title()


def submission_email_context(submission: Submission) -> dict[str, str]:
    base = get_frontend_base_url()
    code = submission.applicant_tracking_code or ""
    return {
        "submission_reference": submission.reference_number or str(submission.pk),
        "submission_title": submission.title or "",
        "submission_url": f"{base}/submissions/{submission.pk}",
        "tracking_code": code,
        "tracking_url": f"{base}/track?code={code}",
    }


def task_email_context(task: CommissionTask) -> dict[str, str]:
    base = get_frontend_base_url()
    sub_ref = ""
    if task.submission_id:
        sub_ref = task.submission.reference_number or str(task.submission_id)
    return {
        "task_title": task.title,
        "task_url": f"{base}/secretariat/tasks",
        "submission_reference": sub_ref,
        "due_date": str(task.due_date) if task.due_date else "—",
    }


def subtask_email_context(sub: CommissionSubTask) -> dict[str, str]:
    base = get_frontend_base_url()
    return {
        "task_title": sub.title,
        "parent_task_title": sub.task.title,
        "task_url": f"{base}/secretariat/tasks",
        "due_date": str(sub.due_date) if sub.due_date else "—",
    }


def recipient_name(user: User) -> str:
    return (user.get_full_name() or "").strip() or user.username


def _resolve_firstname(user: User) -> str:
    """First name for salutations — from User.first_name, else first token of full name, else username."""
    first = (user.first_name or "").strip()
    if first:
        return first
    full = (user.get_full_name() or "").strip()
    if full:
        return full.split()[0]
    username = (user.username or "").strip()
    if username:
        return username
    return "Colleague"


def user_recipient_context(user: User | None) -> dict[str, str]:
    """
    Personalization fields for every recipient-specific email.
    Use in templates as {{firstname}} or {firstname}; greeting is e.g. "Dear Herman,".
    """
    if user is None:
        return {
            "firstname": "Colleague",
            "lastname": "",
            "full_name": "Colleague",
            "recipient_name": "Colleague",
            "username": "",
            "email": "",
            "greeting": "Dear Colleague,",
        }
    firstname = _resolve_firstname(user)
    lastname = (user.last_name or "").strip()
    full_name = recipient_name(user)
    return {
        "firstname": firstname,
        "lastname": lastname,
        "full_name": full_name,
        "recipient_name": full_name,
        "username": user.username or "",
        "email": (user.email or "").strip(),
        "greeting": f"Dear {firstname},",
    }


def merge_recipient_context(user: User, **extra: str) -> dict[str, str]:
    """Recipient personalization merged with event-specific placeholder values."""
    return {**user_recipient_context(user), **extra}


def notify_external_submission_confirmation(
    submission: Submission, internal_users: Iterable[User]
) -> None:
    """Confirm PSC receipt to the submission's DG/HR contacts and any ad-hoc
    notify_emails — every recipient gets the public tracking link, no login
    needed. Separate from send_transition_emails: these recipients may have
    no User account at all (raw notify_emails strings)."""
    base_ctx = submission_email_context(submission)
    seen: set[str] = set()

    for user in internal_users:
        email = (getattr(user, "email", None) or "").strip().lower()
        if not email or email in seen:
            continue
        seen.add(email)
        ctx = merge_recipient_context(user, **base_ctx)
        send_templated_email(slug="submission_received_confirmation", to=[email], context=ctx)

    for raw_email in submission.notify_emails or []:
        email = (raw_email or "").strip().lower()
        if not email or email in seen:
            continue
        seen.add(email)
        ctx = merge_recipient_context(None, **base_ctx)
        send_templated_email(slug="submission_received_confirmation", to=[email], context=ctx)


def notify_dg_paper_submitted(submission: Submission, dg_users: Iterable[User], submitted_by: str) -> None:
    """Read-only heads-up to the ministry DG that a paper went to PSC under their
    (paper) approval. The DG approves outside SCDMS, so this is what lets them
    flag a paper they never approved."""
    base_ctx = {
        **submission_email_context(submission),
        "submitted_by": submitted_by,
        "approval_name": submission.dg_approval_name or "—",
        "approval_date": f"{submission.dg_approval_date:%d %b %Y}" if submission.dg_approval_date else "—",
    }
    seen: set[str] = set()
    for user in dg_users:
        email = (getattr(user, "email", None) or "").strip().lower()
        if not email or email in seen:
            continue
        seen.add(email)
        send_templated_email(
            slug="submission_dg_paper_notice", to=[email],
            context=merge_recipient_context(user, **base_ctx),
        )

    # Ministries with no DG account/email on file: the address an admin set on the ministry.
    fallback = (getattr(getattr(submission, "ministry", None), "dg_contact_email", "") or "").strip().lower()
    if fallback and fallback not in seen:
        send_templated_email(
            slug="submission_dg_paper_notice", to=[fallback],
            context=merge_recipient_context(None, **base_ctx),
        )


def notify_applicant_tracking_code(submission: Submission) -> bool:
    """Email the employee/public servant the submission is about (not the
    ministry HR/DG who lodged it — they already have a logged-in account)
    their private tracking code, so they can check status via reference
    number + code without an SCDMS account. Returns whether the send
    succeeded, so the caller can gate applicant_tracking_code_sent_at on it."""
    email = (submission.applicant_email or "").strip().lower()
    if not email:
        return False
    ctx = merge_recipient_context(None, **submission_email_context(submission))
    return send_templated_email(slug="submission_tracking_code", to=[email], context=ctx)


def get_transition_email_slug(prev: str, target: str) -> str | None:
    if (
        prev == WorkflowStage.DRAFT
        and target == WorkflowStage.PENDING_DG_ENDORSEMENT
    ):
        return "submission_pending_dg_endorsement"
    if (
        prev == WorkflowStage.PENDING_DG_ENDORSEMENT
        and target == WorkflowStage.DRAFT
    ):
        return "submission_returned_to_hr"
    if (
        prev in (WorkflowStage.DRAFT, WorkflowStage.PENDING_DG_ENDORSEMENT)
        and target == WorkflowStage.SUBMITTED
    ):
        return "submission_submitted"
    if target == WorkflowStage.RETURNED_FOR_CLARIFICATION:
        return "submission_returned_clarification"
    if (
        prev == WorkflowStage.RETURNED_FOR_CLARIFICATION
        and target == WorkflowStage.SUBMITTED
    ):
        return "submission_resubmitted"
    if target == WorkflowStage.FORWARDED_TO_COMMISSION:
        return "submission_forwarded_commission"
    if target == WorkflowStage.DEFERRED_BACK_TO_HR:
        return "submission_deferred_back_hr"
    if target == WorkflowStage.APPROVED:
        return "submission_approved"
    if target == WorkflowStage.REJECTED:
        return "submission_rejected"
    if prev != target:
        return "submission_stage_changed"
    return None


def _emails_for_users(users: Iterable[User]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for user in users:
        if not user or not getattr(user, "is_active", True):
            continue
        email = (getattr(user, "email", None) or "").strip()
        if not email or email.lower() in seen:
            continue
        seen.add(email.lower())
        out.append(email)
    return out


def send_transition_emails(
    submission: Submission,
    prev: str,
    target: str,
    users: Iterable[User],
    *,
    decision_label: str = "",
    remarks: str = "",
) -> None:
    slug = get_transition_email_slug(prev, target)
    if not slug:
        return
    base_ctx = submission_email_context(submission)
    for user in users:
        email = (getattr(user, "email", None) or "").strip()
        if not email:
            continue
        ctx = merge_recipient_context(
            user,
            previous_stage=stage_label(prev),
            new_stage=stage_label(target),
            **base_ctx,
        )
        if slug in ("submission_approved", "submission_rejected"):
            ctx["decision_label"] = decision_label or (
                "approved" if target == WorkflowStage.APPROVED else "rejected"
            )
        if slug == "submission_returned_to_hr":
            ctx["remarks"] = (remarks or "").strip() or "(No comment was provided.)"
        send_templated_email(slug=slug, to=[email], context=ctx)


def send_assignment_email(submission: Submission, assignee: User, *, manager_name: str = "") -> None:
    """Email an officer when a unit manager allocates a submission to them."""
    email = (getattr(assignee, "email", None) or "").strip()
    if not email:
        return
    ctx = merge_recipient_context(
        assignee,
        manager_name=manager_name or "Your unit manager",
        **submission_email_context(submission),
    )
    send_templated_email(slug="submission_assigned_officer", to=[email], context=ctx)


def notify_submission_ready_for_manager(submission: Submission, assignee: User, managers: Iterable[User]) -> None:
    """Email the unit manager(s) when a principal/senior officer hands their
    completed checklist review or assessment back for the manager to advance."""
    assignee_name = assignee.get_full_name() or assignee.username
    work_stage = (
        "checklist review" if submission.current_stage == WorkflowStage.MANAGER_CHECKLIST_REVIEW else "assessment"
    )
    base_ctx = submission_email_context(submission)
    for manager in managers:
        email = (getattr(manager, "email", None) or "").strip()
        if not email:
            continue
        ctx = merge_recipient_context(
            manager,
            assignee_name=assignee_name,
            work_stage=work_stage,
            **base_ctx,
        )
        send_templated_email(slug="submission_ready_for_manager", to=[email], context=ctx)


def notify_task_assigned(task: CommissionTask, users: Iterable[User]) -> None:
    base_ctx = task_email_context(task)
    for user in users:
        email = (getattr(user, "email", None) or "").strip()
        if not email:
            continue
        ctx = merge_recipient_context(user, **base_ctx)
        send_templated_email(slug="task_assigned", to=[email], context=ctx)


def task_assignees(task: CommissionTask) -> list[User]:
    users: list[User] = []
    if task.assigned_manager_id:
        users.append(task.assigned_manager)
    if task.assigned_staff_id:
        users.append(task.assigned_staff)
    users.extend(list(task.assigned_staff_m2m.all()))
    return users


def notify_task_due_soon(
    task: CommissionTask,
    user: User,
    *,
    days_remaining: int,
) -> None:
    email = (getattr(user, "email", None) or "").strip()
    if not email:
        return
    ctx = merge_recipient_context(
        user,
        days_remaining=str(days_remaining),
        **task_email_context(task),
    )
    send_templated_email(slug="task_due_soon", to=[email], context=ctx)


def notify_subtask_due_soon(
    sub: CommissionSubTask,
    user: User,
    *,
    days_remaining: int,
) -> None:
    email = (getattr(user, "email", None) or "").strip()
    if not email:
        return
    ctx = merge_recipient_context(
        user,
        days_remaining=str(days_remaining),
        **subtask_email_context(sub),
    )
    send_templated_email(slug="subtask_due_soon", to=[email], context=ctx)


def send_email_to_user(user: User, *, subject: str, body: str) -> bool:
    """
    Send a plain-text transactional email to a single user.
    Used by Celery tasks for escalation / SLA reminder emails that don't
    yet have a dedicated template in the database.
    Falls back gracefully when SMTP is not configured.
    """
    import logging
    from django.core.mail import send_mail
    from .email_templates import get_from_email

    log = logging.getLogger("scdms.app")
    email = (getattr(user, "email", None) or "").strip()
    if not email:
        log.debug("send_email_to_user | no email for user %s", user.username)
        return False
    try:
        send_mail(subject, body, get_from_email(), [email], fail_silently=True)
        log.info("EMAIL_SENT | to=%s | subject=%s", email, subject)
        return True
    except Exception as exc:
        log.warning("EMAIL_FAIL | to=%s | %s", email, exc)
        return False


def find_active_user_by_email(email: str) -> User | None:
    """Return an active user with a non-empty email matching `email` (case-insensitive)."""
    normalized = (email or "").strip().lower()
    if not normalized or "@" not in normalized:
        return None
    return (
        User.objects.filter(is_active=True, email__iexact=normalized)
        .exclude(email="")
        .first()
    )


def send_password_reset_email(*, user: User, reset_url: str, to_email: str) -> bool:
    """
    Send password-reset link to a registered user.
    Returns True when delivery succeeded, False otherwise.
    """
    import logging

    from django.conf import settings
    from django.core.mail import send_mail

    from .email_templates import get_from_email, send_templated_email

    log = logging.getLogger("scdms.security")
    ctx = merge_recipient_context(
        user,
        reset_url=reset_url,
        expiry_hours="1",
        login_url=f"{get_frontend_base_url()}/auth/login",
    )
    if send_templated_email(
        slug="password_reset",
        to=[to_email],
        context=ctx,
        fail_silently=False,
    ):
        log.info("PASSWORD_RESET_EMAIL_SENT | username=%s | to=%s", user.username, to_email)
        return True

    subject = "Reset your password — Commission Decision App"
    message = (
        f"Hello {user.username},\n\n"
        "You requested a password reset for your Commission Decision App account.\n"
        "Open this link to set a new password:\n\n"
        f"{reset_url}\n\n"
        "This link expires in 1 hour.\n\n"
        "If you did not request this, you can ignore this email."
    )
    try:
        send_mail(
            subject,
            message,
            get_from_email(),
            [to_email],
            fail_silently=False,
        )
        log.info("PASSWORD_RESET_EMAIL_SENT | username=%s | to=%s | fallback=plain", user.username, to_email)
        return True
    except Exception:
        log.exception("PASSWORD_RESET_EMAIL_FAILED | username=%s | to=%s", user.username, to_email)
        return False


def send_login_otp_email(*, user: User, code: str, to_email: str, minutes: int) -> bool:
    """
    Email the one-time sign-in code using the admin-editable ``login_otp``
    template (same branded layout as every other SCDMS email), falling back to
    plain text if the template is missing or inactive so sign-in never depends
    on it. Returns True when delivery succeeded, False otherwise.
    """
    import logging

    from django.core.mail import send_mail

    from .email_templates import get_from_email, send_templated_email

    log = logging.getLogger("scdms.security")
    # No login_url on purpose: the code email carries no links (see LINK_FREE_SLUGS), so
    # nothing in it needs scanning before it reaches the inbox.
    ctx = merge_recipient_context(
        user,
        otp_code=code,
        expiry_minutes=str(minutes),
    )
    if send_templated_email(
        slug="login_otp",
        to=[to_email],
        context=ctx,
        fail_silently=False,
    ):
        log.info("LOGIN_OTP_EMAIL_SENT | username=%s | to=%s", user.username, to_email)
        return True

    message = (
        f"Hello {user.get_full_name() or user.username},\n\n"
        f"Your SCDMS sign-in code is: {code}\n\n"
        f"It expires in {minutes} minutes and can be used once.\n\n"
        "If you did not just try to sign in, someone may know your password — "
        "please change it and tell your administrator."
    )
    try:
        send_mail("Your SCDMS sign-in code", message, get_from_email(), [to_email], fail_silently=False)
        log.info("LOGIN_OTP_EMAIL_SENT | username=%s | to=%s | fallback=plain", user.username, to_email)
        return True
    except Exception:
        log.exception("LOGIN_OTP_EMAIL_FAILED | username=%s | to=%s", user.username, to_email)
        return False


def send_pin_reset_email(*, user: User, reset_url: str, to_email: str) -> bool:
    """
    Send session-PIN reset link to a registered user. Never sends the PIN
    itself — it's stored hashed and can't be recovered, only replaced.
    Returns True when delivery succeeded, False otherwise.
    """
    import logging

    from django.core.mail import send_mail

    from .email_templates import get_from_email, send_templated_email

    log = logging.getLogger("scdms.security")
    ctx = merge_recipient_context(
        user,
        reset_url=reset_url,
        expiry_hours="1",
        login_url=f"{get_frontend_base_url()}/auth/login",
    )
    if send_templated_email(
        slug="pin_reset",
        to=[to_email],
        context=ctx,
        fail_silently=False,
    ):
        log.info("PIN_RESET_EMAIL_SENT | username=%s | to=%s", user.username, to_email)
        return True

    subject = "Reset your session PIN — SCDMS"
    message = (
        f"Hello {user.username},\n\n"
        "You requested a session PIN reset for your SCDMS account.\n"
        "Open this link to set a new PIN:\n\n"
        f"{reset_url}\n\n"
        "This link expires in 1 hour.\n\n"
        "If you did not request this, you can ignore this email."
    )
    try:
        send_mail(
            subject,
            message,
            get_from_email(),
            [to_email],
            fail_silently=False,
        )
        log.info("PIN_RESET_EMAIL_SENT | username=%s | to=%s | fallback=plain", user.username, to_email)
        return True
    except Exception:
        log.exception("PIN_RESET_EMAIL_FAILED | username=%s | to=%s", user.username, to_email)
        return False


def _superuser_emails() -> list[str]:
    """Active super administrators' email addresses (for security alerts)."""
    return list(
        User.objects.filter(is_superuser=True, is_active=True)
        .exclude(email="")
        .values_list("email", flat=True)
    )


def notify_account_locked(user: User, *, ip: str = "", hard: bool = False, minutes: int = 0) -> None:
    """
    Notify the affected user and all super administrators that an account was
    locked — temporarily (after the failure limit) or permanently (after a
    repeat lockout). Best-effort; never raises.
    """
    import logging
    from django.utils import timezone

    log = logging.getLogger("scdms.security")
    base = get_frontend_base_url()
    when = timezone.localtime(timezone.now()).strftime("%Y-%m-%d %H:%M %Z")

    if hard:
        lock_summary = (
            "Your account has been permanently locked after repeated failed "
            "sign-in attempts."
        )
        unlock_instructions = (
            "For your security, only a system administrator can unlock it. "
            "Please contact your SCDMS administrator."
        )
        admin_summary = "permanently locked (repeat failed attempts)"
    else:
        lock_summary = (
            f"Your account has been temporarily locked for {minutes} minutes "
            "after several failed sign-in attempts."
        )
        unlock_instructions = (
            f"You can try again after {minutes} minutes. If this was not you, "
            "or you need access sooner, contact your SCDMS administrator."
        )
        admin_summary = f"temporarily locked for {minutes} min"

    # 1) The affected user.
    user_email = (user.email or "").strip()
    if user_email:
        ctx = merge_recipient_context(
            user,
            lock_summary=lock_summary,
            unlock_instructions=unlock_instructions,
            ip_address=ip or "unknown",
            attempt_time=when,
            login_url=f"{base}/auth/login",
        )
        send_templated_email(slug="account_locked_user", to=[user_email], context=ctx)

    # 2) Super administrators.
    admin_emails = _superuser_emails()
    if admin_emails:
        admin_ctx = merge_recipient_context(
            None,
            target_username=user.username,
            target_email=user_email or "—",
            lock_summary=admin_summary,
            ip_address=ip or "unknown",
            attempt_time=when,
            admin_url=f"{base}/admin",
        )
        send_templated_email(slug="account_locked_admin", to=admin_emails, context=admin_ctx)

    log.info(
        "ACCOUNT_LOCK_NOTIFIED | username=%s | hard=%s | user_email=%s | admins=%d",
        user.username, hard, bool(user_email), len(admin_emails),
    )


def notify_account_unlocked(user: User) -> None:
    """
    Notify the affected user that a super administrator unlocked their
    account. Best-effort; never raises.
    """
    import logging
    from django.utils import timezone

    log = logging.getLogger("scdms.security")
    base = get_frontend_base_url()
    when = timezone.localtime(timezone.now()).strftime("%Y-%m-%d %H:%M %Z")

    user_email = (user.email or "").strip()
    if user_email:
        ctx = merge_recipient_context(
            user,
            unlocked_time=when,
            login_url=f"{base}/auth/login",
        )
        send_templated_email(slug="account_unlocked_user", to=[user_email], context=ctx)

    log.info("ACCOUNT_UNLOCK_NOTIFIED | username=%s | user_email=%s", user.username, bool(user_email))


def commission_members() -> list[User]:
    """Active Commission members + Chairperson — recipients of agenda/minutes notices."""
    from .models import Role

    return list(
        User.objects.filter(
            is_active=True,
            psc_profile__role__in=[Role.PSC_COMMISSIONER, Role.CHAIRPERSON],
        ).select_related("psc_profile")
    )


def hr_managers() -> list[User]:
    """Active HR managers — the OPSC HR Unit Manager and ministry HR officers.
    Recipients of the new-sitting notification."""
    from .models import Role

    return list(
        User.objects.filter(
            is_active=True,
            psc_profile__role__in=[Role.HR_UNIT_MANAGER, Role.MINISTRY_HR],
        )
        .exclude(email="")
        .select_related("psc_profile")
    )


def meeting_audience() -> list[User]:
    """Active users told about a new / moved sitting: all submitters (ministry
    HR, department admins) and all OPSC staff, one entry per person."""
    from .models import Role

    submitters = [Role.MINISTRY_HR, Role.DEPT_ADMIN]
    opsc_staff = [
        Role.PSC_ADMIN, Role.RECEPTIONIST, Role.PSC_OFFICER, Role.PSC_SECRETARY,
        Role.SENIOR_ADMIN_OFFICER, Role.PSC_MANAGER, Role.PRINCIPAL_OFFICER,
        Role.SENIOR_OFFICER, Role.SECRETARY_OPSC, Role.HRMIS_REVIEWER,
        Role.VIPAM_MANAGER, Role.HR_UNIT_MANAGER, Role.ODU_MANAGER,
        Role.COMPLIANCE_MANAGER, Role.COMPLIANCE_SENIOR, Role.CSU_MANAGER,
        Role.IPDU_MANAGER, Role.VIPAM_PRINCIPAL, Role.HR_UNIT_PRINCIPAL,
        Role.ODU_PRINCIPAL, Role.COMPLIANCE_PRINCIPAL, Role.VIPAM_SENIOR,
        Role.HR_UNIT_SENIOR, Role.ODU_SENIOR, Role.CSU_SENIOR,
    ]
    return list(
        User.objects.filter(
            is_active=True,
            psc_profile__role__in=submitters + opsc_staff,
        )
        .exclude(email="")
        .select_related("psc_profile")
        .distinct()
    )


# English fallback for the agenda PDF's own labels — used if the bundled
# locale JSON is missing/unreadable, or for a language with no override.
# Sourced from the same `agenda.doc_*` keys the on-screen Agenda page uses
# (frontend/src/i18n/locales/*.json), so the emailed/downloaded PDF and the
# screen the Secretariat curated it on stay in sync — one set of strings for
# both, not a parallel copy that can drift.
_AGENDA_PDF_DEFAULT_STRINGS = {
    "doc_heading": "AGENDA OF PSC MEETING NO. {{number}}",
    "doc_date_label": "Date:",
    "doc_location_label": "Location:",
    "doc_time_label": "Time:",
    "doc_section_preliminaries": "1. Preliminaries & Endorsements",
    "doc_adoption_of_agenda": "Adoption of Agenda:",
    "doc_adoption_of_agenda_detail": "PSC Meeting No. {{number}} of {{date}}.",
    "doc_confirmation_of_endorsement": "Confirmation of Endorsement:",
    "doc_secretary_report": "Secretary presentation report on previous commission decision actions progress",
    "doc_section_matters_arising": "2. MATTERS ARISING",
    "doc_no_matters_arising": "No Matters Arising items added yet.",
    "doc_previous_meetings": "Previous Meetings",
    "doc_other_type": "Other",
    "doc_no_items": "No agenda items.",
}


def _agenda_pdf_strings(lang: str) -> dict:
    """Labels for _render_agenda_pdf in the given language (en/fr/bi), sourced
    from the bundled locale JSON's `agenda.doc_*` keys — the same ones the
    on-screen Agenda page uses for its document header/section chrome."""
    from .i18n_utils import load_bundled_locale_files

    try:
        bundles = load_bundled_locale_files()
        strings = dict(_AGENDA_PDF_DEFAULT_STRINGS)
        agenda_ns = bundles.get(lang, {}).get("agenda") or {}
        strings.update({k: v for k, v in agenda_ns.items() if k in _AGENDA_PDF_DEFAULT_STRINGS and v})
        return strings
    except Exception:
        return dict(_AGENDA_PDF_DEFAULT_STRINGS)


def _meeting_no(meeting) -> str:
    """'MTG-2026-099' → '99', mirroring the on-screen meetingNo() helper."""
    import re

    ref = meeting.reference_number or ""
    m = re.search(r"(\d+)$", ref)
    return str(int(m.group(1))) if m else ref


def _sub_letter(idx: int) -> str:
    """0,1,2… → 'a','b','c'…, mirroring the on-screen subLetter() helper."""
    letters = "abcdefghijklmnopqrstuvwxyz"
    if idx < 26:
        return letters[idx]
    return letters[idx // 26 - 1] + letters[idx % 26]


def _format_meeting_date(meeting) -> str:
    """'WEDNESDAY 30 SEPTEMBER 2026', mirroring the on-screen formatMeetingDate()
    helper — which formats in English regardless of UI language, so this does
    too (not a new gap introduced here; matching existing behavior)."""
    if not meeting.date:
        return ""
    d = meeting.date
    return f"{d.strftime('%A').upper()} {d.day} {d.strftime('%B').upper()} {d.year}"


def _format_time(meeting) -> str:
    """'9.00 AM', mirroring the on-screen formatTime() helper."""
    if not meeting.time:
        return ""
    hour, minute = meeting.time.hour, meeting.time.minute
    ampm = "PM" if hour >= 12 else "AM"
    h12 = hour % 12 or 12
    return f"{h12}.{minute:02d} {ampm}"


def _render_agenda_pdf(meeting, lang: str = "en") -> bytes | None:
    """The agenda PDF, in the layout of the Commission's own agenda, from the same document the Agenda
    page shows (see agenda_document.py). The document is in English, as the Commission's agendas are, so
    `lang` no longer changes it; the argument is kept so existing callers still work."""
    import logging

    try:
        from .agenda_document import render_agenda_pdf

        return render_agenda_pdf(meeting)
    except Exception:
        logging.getLogger("scdms.app").warning(
            "Agenda PDF render failed for meeting %s", getattr(meeting, "id", None), exc_info=True
        )
        return None


def _localized_slug(base_slug: str, lang: str) -> str:
    """`base_slug` for English, `{base_slug}_{lang}` for fr/bi — but only if
    that variant actually exists and is active, so a language whose template
    hasn't been created/re-enabled yet falls back to English rather than the
    email silently failing to send."""
    from .models import EmailTemplate

    if lang and lang != "en":
        candidate = f"{base_slug}_{lang}"
        if EmailTemplate.objects.filter(slug=candidate, is_active=True).exists():
            return candidate
    return base_slug


def notify_agenda_circulated(meeting) -> None:
    """Tell every Commission member + the Chairperson that an approved agenda has
    been circulated. In-app + push notification right away, and one queued email
    each carrying the agenda PDF (the digital equivalent of the hand-delivered
    copy). Also opens an AgendaCirculationReceipt per member, which carries both
    who has opened the agenda and whether their emailed copy actually left the
    building — see send_agenda_circulated_email()."""
    import logging
    from django.utils import timezone

    from .models import AgendaCirculationReceipt, Notification

    members = commission_members()
    if not members:
        return

    when = (
        timezone.localtime(timezone.now()).strftime("%d %B %Y")
        if meeting.date is None
        else meeting.date.strftime("%d %B %Y")
    )

    for user in members:
        AgendaCirculationReceipt.objects.get_or_create(meeting=meeting, recipient=user)

        Notification.objects.create(
            recipient=user,
            channel=Notification.Channel.IN_APP,  # email sent separately (templated)
            push=True,
            title=f"Agenda circulated — {meeting.reference_number or ''}".strip(),
            body=(
                f"The Chairman has endorsed the agenda for the sitting on {when}. "
                "You can now view it in the Agenda menu."
            ),
            link="/secretariat/agenda",
        )
        if (user.email or "").strip():
            queue_agenda_circulated_email(meeting.id, user.id)

    logging.getLogger("scdms.app").info(
        "AGENDA_CIRCULATED_NOTIFIED | meeting=%s | members=%d",
        meeting.reference_number, len(members),
    )


def queue_agenda_circulated_email(meeting_id: int, user_id: int) -> None:
    """Hand one member's copy of the circulated agenda to the queue.

    Endorsing used to send all nine copies inline, inside the endorsement
    request: each send held the request for the full SMTP timeout, and a
    failure was swallowed, so an evening circulation could reach nobody while
    the Chairperson was told the agenda had gone out. The queue retries, and
    the receipt records what actually happened."""
    from .tasks import queue_agenda_circulation_email

    queue_agenda_circulation_email(meeting_id, user_id)


def send_agenda_circulated_email(meeting, user) -> bool:
    """Email one Commission member the endorsed agenda, PDF attached, and
    record the outcome on their circulation receipt. Returns True when the
    relay accepted it. Called from the queue (tasks.py), one member per task,
    so a slow or dead relay cannot hold up the endorsement request."""
    import logging

    from django.utils import timezone

    from .models import AgendaCirculationReceipt

    log = logging.getLogger("scdms.app")
    email = (user.email or "").strip()
    receipt = AgendaCirculationReceipt.objects.filter(meeting=meeting, recipient=user).first()

    def _record(sent: bool, error: str = "") -> bool:
        if receipt is None:
            return sent
        receipt.email_attempts = (receipt.email_attempts or 0) + 1
        receipt.email_error = "" if sent else (error or "Send failed")[:300]
        if sent:
            receipt.email_sent_at = timezone.now()
        receipt.save(update_fields=["email_attempts", "email_error", "email_sent_at"])
        return sent

    if not email:
        return _record(False, "No email address on the account")

    when = _format_meeting_date(meeting)
    lang = getattr(getattr(user, "psc_profile", None), "preferred_language", "en") or "en"
    pdf = _render_agenda_pdf(meeting, lang=lang)
    attachments = (
        [(f"agenda_{(meeting.reference_number or 'meeting')}.pdf", pdf, "application/pdf")]
        if pdf
        else None
    )
    ctx = merge_recipient_context(
        user,
        meeting_reference=meeting.reference_number or "",
        meeting_date=when,
        agenda_url=f"{get_frontend_base_url()}/secretariat/agenda",
    )
    sent = send_templated_email(
        slug=_localized_slug("agenda_circulated", lang),
        to=[email], context=ctx, attachments=attachments,
    )
    if sent:
        log.info(
            "AGENDA_CIRCULATED_EMAIL_SENT | meeting=%s | to=%s", meeting.reference_number, email,
        )
    else:
        log.warning(
            "AGENDA_CIRCULATED_EMAIL_FAILED | meeting=%s | to=%s", meeting.reference_number, email,
        )
    return _record(sent, "The mail relay could not be reached")


def notify_agenda_submitted_to_chairman(meeting) -> None:
    """Tell the Chairperson an agenda is waiting for endorsement. In-app + push
    plus a templated email in their preferred language. Best-effort."""
    from .models import Notification, Role

    base = get_frontend_base_url()
    when = _format_meeting_date(meeting)
    for user in _active_users_with_roles([Role.CHAIRPERSON]):
        Notification.objects.create(
            recipient=user, channel=Notification.Channel.IN_APP, push=True,
            title=f"Agenda awaiting your endorsement \u2014 {meeting.reference_number or ''}".strip(),
            body=f"The Secretary has submitted the agenda for the sitting on {when} for your endorsement.",
            link="/secretariat/agenda",
        )
        email = (user.email or "").strip()
        if email:
            ctx = merge_recipient_context(
                user, meeting_reference=meeting.reference_number or "",
                meeting_date=when, agenda_url=f"{base}/secretariat/agenda",
            )
            send_templated_email(slug="agenda_submitted_to_chairman", to=[email], context=ctx)


def notify_agenda_amended(meeting, other_matter) -> None:
    """Tell already-circulated Commission members that a new item was added
    under Other Matters after circulation but before the sitting begins
    — so nobody walks in with a stale copy of the agenda they were emailed.
    In-app + templated email; no PDF re-attachment, since the on-screen/
    downloadable agenda already reflects the change and this is just a
    heads-up that it did. Best-effort."""
    import logging
    from django.utils import timezone

    from .models import Notification

    members = commission_members()
    if not members:
        return

    base = get_frontend_base_url()
    when = (
        timezone.localtime(timezone.now()).strftime("%d %B %Y")
        if meeting.date is None
        else meeting.date.strftime("%d %B %Y")
    )

    for user in members:
        Notification.objects.create(
            recipient=user,
            channel=Notification.Channel.IN_APP,
            push=True,
            title=f"Agenda amended — {meeting.reference_number or ''}".strip(),
            body=(
                f"A new item, \"{other_matter.title}\", was added under Other Matters "
                f"for the sitting on {when} after the agenda was circulated."
            ),
            link="/secretariat/agenda",
        )
        email = (user.email or "").strip()
        if not email:
            continue
        lang = getattr(getattr(user, "psc_profile", None), "preferred_language", "en") or "en"
        ctx = merge_recipient_context(
            user,
            meeting_reference=meeting.reference_number or "",
            meeting_date=when,
            item_title=other_matter.title,
            agenda_url=f"{base}/secretariat/agenda",
        )
        send_templated_email(slug=_localized_slug("agenda_amended", lang), to=[email], context=ctx)

    logging.getLogger("scdms.app").info(
        "AGENDA_AMENDED_NOTIFIED | meeting=%s | members=%d",
        meeting.reference_number, len(members),
    )


def notify_meeting_scheduled(meeting) -> None:
    """Tell every HR manager (OPSC HR Unit Manager + ministry HR officers) that a
    new Commission sitting has been scheduled, with the meeting date and the
    submission deadline (due date) — and separately tell Commission members +
    Chairperson, with save-the-date copy (no submission-deadline framing, since
    that's not their concern). In-app + push + templated email. Best-effort."""
    import logging
    from django.utils import timezone

    from .models import Notification

    recipients = meeting_audience()
    members = commission_members()
    if not recipients and not members:
        return

    base = get_frontend_base_url()
    meeting_date = meeting.date.strftime("%d %B %Y") if meeting.date else "—"
    meeting_time = meeting.time.strftime("%H:%M") if meeting.time else "—"
    cutoff = getattr(meeting, "effective_cutoff", None)
    submission_deadline = (
        timezone.localtime(cutoff).strftime("%d %B %Y") if cutoff else "—"
    )
    meeting_url = f"{base}/secretariat/agenda"

    for user in recipients:
        Notification.objects.create(
            recipient=user,
            channel=Notification.Channel.IN_APP,  # email sent separately (templated)
            push=True,
            title=f"New sitting scheduled — {meeting.reference_number or ''}".strip(),
            body=(
                f"A Commission sitting is set for {meeting_date}. "
                f"Submission deadline: {submission_deadline}."
            ),
            link="/secretariat/agenda",
        )
        email = (user.email or "").strip()
        if email:
            ctx = merge_recipient_context(
                user,
                meeting_reference=meeting.reference_number or "",
                meeting_title=meeting.title or "",
                meeting_date=meeting_date,
                meeting_time=meeting_time,
                meeting_venue=meeting.venue or "—",
                submission_deadline=submission_deadline,
                meeting_url=meeting_url,
            )
            send_templated_email(slug="meeting_scheduled", to=[email], context=ctx)

    for user in members:
        Notification.objects.create(
            recipient=user,
            channel=Notification.Channel.IN_APP,  # email sent separately (templated)
            push=True,
            title=f"Sitting scheduled — {meeting.reference_number or ''}".strip(),
            body=f"A Commission sitting is set for {meeting_date} at {meeting_time}.",
            link="/secretariat/agenda",
        )
        email = (user.email or "").strip()
        if email:
            ctx = merge_recipient_context(
                user,
                meeting_reference=meeting.reference_number or "",
                meeting_title=meeting.title or "",
                meeting_date=meeting_date,
                meeting_time=meeting_time,
                meeting_venue=meeting.venue or "—",
                meeting_url=meeting_url,
            )
            send_templated_email(slug="meeting_scheduled_commissioner", to=[email], context=ctx)

    logging.getLogger("scdms.app").info(
        "MEETING_SCHEDULED_NOTIFIED | meeting=%s | hr_managers=%d | commission_members=%d",
        meeting.reference_number, len(recipients), len(members),
    )


def notify_meeting_postponed(meeting, old_date, old_time, old_cutoff) -> None:
    """Tell every HR manager that a Commission sitting's date/time changed —
    this also moves the submission deadline, earlier or later — and separately
    tell Commission members + Chairperson, with old/new date-time only (no
    submission-deadline framing, since that's not their concern). In-app +
    push + templated email. Best-effort."""
    import logging
    from django.utils import timezone

    from .models import Notification

    recipients = meeting_audience()
    members = commission_members()
    if not recipients and not members:
        return

    base = get_frontend_base_url()
    old_meeting_date = old_date.strftime("%d %B %Y") if old_date else "—"
    old_meeting_time = old_time.strftime("%H:%M") if old_time else "—"
    new_meeting_date = meeting.date.strftime("%d %B %Y") if meeting.date else "—"
    new_meeting_time = meeting.time.strftime("%H:%M") if meeting.time else "—"
    old_submission_deadline = (
        timezone.localtime(old_cutoff).strftime("%d %B %Y") if old_cutoff else "—"
    )
    new_cutoff = getattr(meeting, "effective_cutoff", None)
    new_submission_deadline = (
        timezone.localtime(new_cutoff).strftime("%d %B %Y") if new_cutoff else "—"
    )

    if old_cutoff and new_cutoff:
        if new_cutoff > old_cutoff:
            deadline_change_note = (
                "The submission deadline has moved later — you now have more time "
                "to lodge submissions for this sitting."
            )
        elif new_cutoff < old_cutoff:
            deadline_change_note = (
                "The submission deadline has moved earlier — please lodge any "
                "outstanding submissions for this sitting as soon as possible."
            )
        else:
            deadline_change_note = "The submission deadline is unchanged."
    else:
        deadline_change_note = ""

    meeting_url = f"{base}/secretariat/agenda"

    for user in recipients:
        Notification.objects.create(
            recipient=user,
            channel=Notification.Channel.IN_APP,  # email sent separately (templated)
            push=True,
            title=f"Sitting postponed — {meeting.reference_number or ''}".strip(),
            body=(
                f"{meeting.reference_number or 'A Commission sitting'} moved from "
                f"{old_meeting_date} to {new_meeting_date}. "
                f"New submission deadline: {new_submission_deadline}."
            ),
            link="/secretariat/agenda",
        )
        email = (user.email or "").strip()
        if email:
            ctx = merge_recipient_context(
                user,
                meeting_reference=meeting.reference_number or "",
                meeting_title=meeting.title or "",
                old_meeting_date=old_meeting_date,
                old_meeting_time=old_meeting_time,
                new_meeting_date=new_meeting_date,
                new_meeting_time=new_meeting_time,
                meeting_venue=meeting.venue or "—",
                old_submission_deadline=old_submission_deadline,
                new_submission_deadline=new_submission_deadline,
                deadline_change_note=deadline_change_note,
                meeting_url=meeting_url,
            )
            send_templated_email(slug="meeting_postponed", to=[email], context=ctx)

    for user in members:
        Notification.objects.create(
            recipient=user,
            channel=Notification.Channel.IN_APP,  # email sent separately (templated)
            push=True,
            title=f"Sitting rescheduled — {meeting.reference_number or ''}".strip(),
            body=(
                f"{meeting.reference_number or 'A Commission sitting'} moved from "
                f"{old_meeting_date} to {new_meeting_date}."
            ),
            link="/secretariat/agenda",
        )
        email = (user.email or "").strip()
        if email:
            ctx = merge_recipient_context(
                user,
                meeting_reference=meeting.reference_number or "",
                meeting_title=meeting.title or "",
                old_meeting_date=old_meeting_date,
                old_meeting_time=old_meeting_time,
                new_meeting_date=new_meeting_date,
                new_meeting_time=new_meeting_time,
                meeting_venue=meeting.venue or "—",
                meeting_url=meeting_url,
            )
            send_templated_email(slug="meeting_postponed_commissioner", to=[email], context=ctx)

    logging.getLogger("scdms.app").info(
        "MEETING_POSTPONED_NOTIFIED | meeting=%s | hr_managers=%d | commission_members=%d",
        meeting.reference_number, len(recipients), len(members),
    )


def notify_minutes_signed(minutes) -> None:
    """Tell every Commission member + the Chairperson that the signed minutes are
    now the official record and available to view. In-app + push + templated email.
    Best-effort."""
    import logging

    from .models import Notification

    members = commission_members()
    if not members:
        return

    meeting = minutes.meeting
    base = get_frontend_base_url()
    when = meeting.date.strftime("%d %B %Y") if meeting and meeting.date else ""
    ref = (meeting.reference_number or "") if meeting else ""

    for user in members:
        Notification.objects.create(
            recipient=user,
            channel=Notification.Channel.IN_APP,
            push=True,
            title=f"Signed minutes on record — {ref}".strip(),
            body=(
                f"The signed minutes for the sitting of {when or ref} have been uploaded "
                "and are now the official record. You can view them in the Minutes menu."
            ),
            link="/secretariat/minutes",
        )
        email = (user.email or "").strip()
        if email:
            ctx = merge_recipient_context(
                user,
                meeting_reference=ref,
                meeting_date=when,
                minutes_url=f"{base}/secretariat/minutes",
            )
            send_templated_email(slug="minutes_signed", to=[email], context=ctx)

    logging.getLogger("scdms.app").info(
        "MINUTES_SIGNED_NOTIFIED | meeting=%s | members=%d", ref, len(members),
    )


def notify_decision_unserved(submission, days: int) -> None:
    """Chase the unit that owes a ministry its decision letter.

    Since the letter became the only thing that tells a ministry its outcome, a
    decision nobody serves leaves them with no way to tell "not yet decided" from
    "decided and not sent".
    """
    from .models import Role
    from .notification_meta import is_practice_submission

    if is_practice_submission(submission):
        return
    unit_role = {
        "odu": Role.ODU_MANAGER,
        "hr": Role.HR_UNIT_MANAGER,
        "vipam": Role.VIPAM_MANAGER,
        "compliance": Role.COMPLIANCE_MANAGER,
        "ipdu": Role.IPDU_MANAGER,
    }.get(submission.routed_unit, Role.PSC_OFFICER)
    recipients = list(
        User.objects.filter(
            is_active=True,
            psc_profile__role__in=[unit_role, Role.PSC_MANAGER, Role.PSC_SECRETARY],
        ).select_related("psc_profile")
    )
    if not recipients:
        return
    ministry = submission.ministry.name if submission.ministry_id else "the ministry"
    _notify_users(
        recipients,
        title=f"Decision letter not served: {submission.reference_number}",
        body=(
            f"The Commission decided '{submission.title}' {days} working day(s) ago and the "
            f"letter has not been served on {ministry}. Until it is, they are told nothing "
            f"about the outcome."
        ),
        link=f"/submissions/{submission.id}",
        chaser=True,
    )


def _notify_users(users, *, title: str, body: str, link: str = "/secretariat/minutes",
                  chaser: bool = False) -> None:
    """In-app + push notice to each user. ``chaser=True`` marks an automated "you are late"
    reminder: it is not repeated to the same person for the same title within a few days."""
    from .models import Notification
    from .notification_meta import sent_recently

    for user in users:
        if chaser and sent_recently(user, title):
            continue
        Notification.objects.create(
            recipient=user, channel=Notification.Channel.IN_APP, push=True,
            title=title, body=body, link=link,
        )


# ── Flying agenda (extra matters raised during a sitting) ────────────────────
# In-app plus web push, no email: the people who need these are in or near the
# boardroom with minutes to spare, and a push reaches a phone where an email
# sitting in an inbox would not.

def _active_users_with_roles(roles) -> list[User]:
    return list(User.objects.filter(psc_profile__role__in=list(roles), is_active=True))


def _flying_item_context(item) -> tuple[str, str, str]:
    """(agenda label, meeting label, submission link) for a flying agenda item."""
    from .agenda_sections import agenda_section_label

    meeting = item.meeting
    agenda_label = f"{agenda_section_label(item.category)} — Item {item.sequence}"
    from .agenda_document import meeting_label as agenda_meeting_label

    try:
        meeting_label = agenda_meeting_label(meeting)
    except Exception:
        meeting_label = f"{meeting.reference_number} on {_format_meeting_date(meeting)}"
    return agenda_label, meeting_label, f"/submissions/{item.submission_id}"


def notify_flying_item_added(item) -> None:
    """Tell the responsible unit's Manager that a commissioner raised a matter
    for them and the Commission is already sitting."""
    from .flying_agenda import unit_manager_role

    role = unit_manager_role(item.submission.routed_unit)
    if not role:
        return
    agenda_label, meeting_label, link = _flying_item_context(item)
    raised = f" raised by {item.raised_by_label}" if item.raised_by_label else ""
    managers = _active_users_with_roles([role])
    _notify_users(
        managers,
        title=f"Flying agenda item for your unit: {item.submission.title}",
        body=(
            f"A matter{raised} was added to the endorsed agenda of {meeting_label} as "
            f"{agenda_label}. File the brief — subject, background, recommendation — "
            "before the Commission works down the agenda to it."
        ),
        link=link,
    )
    # Email as well: the Manager may not be logged in when a matter is raised.
    base = get_frontend_base_url()
    for user in managers:
        email = (user.email or "").strip()
        if not email:
            continue
        ctx = merge_recipient_context(
            user, item_title=item.submission.title, meeting_label=meeting_label,
            agenda_label=agenda_label, raised_by=raised, submission_url=f"{base}{link}",
        )
        send_templated_email(slug="flying_agenda_item_added", to=[email], context=ctx)


def notify_flying_item_approaching(item, items_ahead: int) -> None:
    """Warn the responsible unit's Manager that the Commission is nearly there."""
    from .flying_agenda import unit_manager_role

    role = unit_manager_role(item.submission.routed_unit)
    if not role:
        return
    agenda_label, meeting_label, link = _flying_item_context(item)
    how_close = (
        "The Commission is on it now" if items_ahead == 0
        else f"{items_ahead} item{'s' if items_ahead != 1 else ''} to go"
    )
    _notify_users(
        _active_users_with_roles([role]),
        title=f"{how_close} — brief still outstanding: {item.submission.title}",
        body=(
            f"{agenda_label} of {meeting_label} has no completed brief yet. "
            "Finish it now or the Commission takes the matter without one."
        ),
        link=link,
    )


def notify_flying_item_incomplete(item) -> None:
    """Tell the Secretary and Manager CSU that an item came up with no brief."""
    from .models import Role

    agenda_label, meeting_label, link = _flying_item_context(item)
    unit = (item.submission.routed_unit or "the responsible unit").upper()
    _notify_users(
        _active_users_with_roles([Role.PSC_SECRETARY, Role.CSU_MANAGER]),
        title=f"No brief filed: {item.submission.title}",
        body=(
            f"{agenda_label} of {meeting_label} was reached with no brief from {unit}. "
            "The minute will have to record the matter without one."
        ),
        link=link,
    )


def notify_minutes_submitted_for_review(minutes) -> None:
    """Tell everyone who has to approve these minutes that they are waiting.

    That is the Secretary and the Chairperson, plus the Compliance Manager
    when the sitting took compliance business. Best-effort, in-app only.
    """
    from . import minutes_review as mr

    ref = minutes.meeting.reference_number if minutes.meeting else ""
    days = mr.secretariat_review_days()
    reviewers = list(
        User.objects.filter(
            is_active=True, psc_profile__role__in=mr.pending_reviewers(minutes),
        ).select_related("psc_profile")
    )
    _notify_users(
        reviewers,
        title=f"Minutes awaiting your review — {ref}".strip(),
        body=(
            "Draft minutes have been submitted and need your review and approval "
            f"within {days} working day{'s' if days != 1 else ''}."
        ),
    )


def notify_minutes_draft_review_due(minutes, *, overdue: bool) -> None:
    """Chase the minute taker over their own read-back of the draft."""
    from . import minutes_review as mr
    from .notification_meta import is_practice_reference

    ref = minutes.meeting.reference_number if minutes.meeting else ""
    if is_practice_reference(ref):
        return  # practice sitting: no chasers
    # Whoever drafted these minutes owns the read-back; fall back to the role
    # when that account is gone or deactivated.
    if minutes.created_by_id and minutes.created_by.is_active:
        takers = [minutes.created_by]
    else:
        takers = list(
            User.objects.filter(is_active=True, psc_profile__role__in=list(mr.MINUTE_TAKER_ROLES))
            .select_related("psc_profile")
        )
    _notify_users(
        takers,
        title=(
            f"Draft minutes overdue — {ref}".strip() if overdue
            else f"Draft minutes to read back — {ref}".strip()
        ),
        body=(
            "The draft minutes are past the time allowed to read them back and "
            "submit them to the Secretary and Chairman."
            if overdue else
            "The draft minutes are built. Read them back and submit them for review."
        ),
        link=f"/secretariat/meetings/{minutes.meeting_id}/minutes",
        chaser=True,
    )


def notify_minutes_review_overdue(minutes) -> None:
    """Tell the outstanding reviewers, and the Secretary, that they are late."""
    from . import minutes_review as mr
    from .models import Role
    from .notification_meta import is_practice_reference

    ref = minutes.meeting.reference_number if minutes.meeting else ""
    if is_practice_reference(ref):
        return
    waiting = mr.pending_reviewers(minutes)
    if not waiting:
        return
    recipients = list(
        User.objects.filter(
            is_active=True, psc_profile__role__in=list(set(waiting) | {Role.PSC_SECRETARY}),
        ).select_related("psc_profile")
    )
    _notify_users(
        recipients,
        title=f"Minutes review overdue — {ref}".strip(),
        body="These minutes are past their review window and still need approval.",
        chaser=True,
    )


def notify_minutes_secretariat_approved(minutes) -> None:
    """Tell the minute-taker that both Secretary and Chairman have approved."""
    ref = minutes.meeting.reference_number if minutes.meeting else ""
    if minutes.submitted_for_review_by:
        _notify_users(
            [minutes.submitted_for_review_by],
            title=f"Minutes approved by Secretary & Chairman — {ref}".strip(),
            body="Both the Secretary and Chairperson have approved the minutes. You can now circulate them to Commissioners.",
        )


def notify_minutes_circulated_to_commissioners(minutes) -> None:
    """Tell every Commissioner the minutes are out for their 2-day review."""
    from .models import Role

    ref = minutes.meeting.reference_number if minutes.meeting else ""
    commissioners = list(
        User.objects.filter(
            is_active=True, psc_profile__role=Role.PSC_COMMISSIONER,
        ).select_related("psc_profile")
    )
    _notify_users(
        commissioners,
        title=f"Minutes ready for your review — {ref}".strip(),
        body="Draft minutes are ready for your review and comment ahead of the next sitting. Please respond within 2 working days.",
    )


def notify_commissioners_minutes_reminder(minutes, users, *, overdue: bool = False) -> None:
    """Chase Commissioners who have not yet read the circulated minutes.

    In-app with web push and an email, because a Commissioner who has not
    opened the minutes is by definition not looking at the app."""
    from .models import Notification
    from .notification_meta import is_practice_reference, sent_recently

    ref = minutes.meeting.reference_number if minutes.meeting else ""
    if is_practice_reference(ref):
        return
    if overdue:
        title = f"Overdue: please review the draft minutes — {ref}".strip()
        body = ("The time to review the draft minutes has passed and we have no response from you yet. "
                "Please open them and either comment or confirm you have read them with no comments.")
    else:
        title = f"Reminder: please review the draft minutes — {ref}".strip()
        body = ("The draft minutes are waiting for your review. Please open them and either comment "
                "or confirm you have read them with no comments.")
    for user in users:
        if sent_recently(user, title):
            continue
        Notification.objects.create(
            recipient=user, channel=Notification.Channel.BOTH, push=True,
            title=title, body=body, link="/secretariat/minutes",
        )


def notify_secretary_commissioners_overdue(minutes, names: list[str]) -> None:
    """Tell the Secretary and Chairperson who is still outstanding after the deadline."""
    from .models import Role
    from .notification_meta import is_practice_reference

    ref = minutes.meeting.reference_number if minutes.meeting else ""
    if is_practice_reference(ref):
        return
    recipients = list(
        User.objects.filter(
            is_active=True, psc_profile__role__in=[Role.PSC_SECRETARY, Role.CHAIRPERSON],
        ).select_related("psc_profile")
    )
    _notify_users(
        recipients,
        title=f"Minutes review overdue — {ref}".strip(),
        body="The Commissioners' review period has ended. No response yet from: " + ", ".join(names) + ".",
        chaser=True,
    )


def notify_minutes_returned(minutes) -> None:
    """Tell the Secretary that Commissioner review is done and minutes are
    back with the Secretariat."""
    from .models import Role

    ref = minutes.meeting.reference_number if minutes.meeting else ""
    secretaries = list(
        User.objects.filter(
            is_active=True, psc_profile__role=Role.PSC_SECRETARY,
        ).select_related("psc_profile")
    )
    _notify_users(
        secretaries,
        title=f"Minutes back from Commissioners — {ref}".strip(),
        body="Commissioner review is complete and the minutes are back with the Secretariat, ready to be printed for signature.",
    )


def sample_context_for_slug(slug: str) -> dict[str, str]:
    from .email_template_defaults import SAMPLE_RECIPIENT

    ctx = dict(SAMPLE_RECIPIENT)
    if slug in SAMPLE_EMAIL_CONTEXTS:
        ctx.update(SAMPLE_EMAIL_CONTEXTS[slug])
    else:
        ctx.update({
            "submission_reference": "PSC-2026-0001",
            "submission_title": "Sample submission",
            "submission_url": f"{get_frontend_base_url()}/submissions/1",
            "new_stage": "Under Assessment",
            "previous_stage": "Submitted to PSC",
        })
    # Sample URLs in SAMPLE_EMAIL_CONTEXTS are authored against a placeholder
    # localhost origin; swap in the real configured frontend origin so admin
    # template previews reflect the actual deployed domain.
    base = get_frontend_base_url()
    placeholder = "http://localhost:8080"
    for key, value in ctx.items():
        if isinstance(value, str) and value.startswith(placeholder):
            ctx[key] = base + value[len(placeholder):]
    from urllib.parse import urlparse
    ctx.setdefault("portal_domain", urlparse(base).netloc or base)
    return ctx
