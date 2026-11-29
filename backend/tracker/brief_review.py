"""Who reads the AI brief before it travels, and what stops a paper that nobody has.

The Commission reads the same brief the Secretariat does, so a brief nobody has read
must not travel with the paper. There are two readers, recorded separately:

* **The drafter** (``AUTHOR``) — the officer who wrote an OPSC-internal paper confirms
  the brief before submitting it for review. They generate it themselves when the
  package is assembled; nothing is produced behind their back while they are still
  drafting. This covers the units that author their own papers — VIPAM, CSU,
  Compliance, the HR Unit and ODU — whose ladder never passes through the assessment
  stage the unit sign-off hangs off.
* **The responsible unit** (``UNIT``) — the officer the Manager allocated the paper to
  (and any co-analyst) signs off before the paper leaves the unit for the Secretary.
  The unit Manager, a unit Principal and PSC Admin may also confirm it.

Either reviewer can correct the text — the corrected text is what everyone downstream
reads — and confirming records who, when, and whether it was edited. The two sign-offs
are independent: a drafter's confirmation never satisfies the unit's gate, because the
point is that a second person read it.

The author gate is only for papers OPSC itself authored (``is_internal``). A ministry
HR drafter never sees the brief at all — ``serializers._strip_ai_brief_if_ministry``
withholds the text from ministry-side viewers — so demanding they confirm it would
block them behind something they cannot read.

Nothing is demanded when there is no brief because AI is switched off or generation
failed: the gate would otherwise strand papers behind an AI outage. The one exception
is a brief that is being written right now: the paper is held back for a short grace
period so it cannot slip past the review before the brief exists.
"""

from __future__ import annotations

from datetime import timedelta

# How long after the paper last changed we still treat an unfinished brief as "being
# written". The generation task retries for about 4 minutes; past this window an
# unfinished brief means it was never queued or the worker is down.
GENERATION_GRACE = timedelta(minutes=10)

# Failure messages written into ai_brief_summary by tasks._mark_submission_brief_failed.
_FAILURE_PREFIXES = ("AI brief could not be generated",)

# The two sign-offs.
AUTHOR = "author"
UNIT = "unit"

# stage -> (reviewer field, timestamp field, edited flag)
_FIELDS: dict[str, tuple[str, str, str]] = {
    AUTHOR: (
        "ai_brief_author_reviewed_by",
        "ai_brief_author_reviewed_at",
        "ai_brief_author_edited",
    ),
    UNIT: ("ai_brief_reviewed_by", "ai_brief_reviewed_at", "ai_brief_edited"),
}


def _fields(stage: str) -> tuple[str, str, str]:
    try:
        return _FIELDS[stage]
    except KeyError:
        raise ValueError(f"unknown brief review stage: {stage!r}") from None


def has_reviewable_brief(submission) -> bool:
    text = (submission.ai_brief_summary or "").strip()
    return bool(
        submission.ai_brief_processed
        and text
        and not text.startswith(_FAILURE_PREFIXES)
    )


def brief_generation_failed(submission) -> bool:
    """True when generation ran and recorded a failure rather than a brief."""
    text = (submission.ai_brief_summary or "").strip()
    return bool(submission.ai_brief_processed and text.startswith(_FAILURE_PREFIXES))


def brief_generation_pending(submission) -> bool:
    """True while an AI brief is expected within minutes but has not been written yet.

    A brief is only "being written" if one was actually asked for. A paper nobody
    requested a brief for is not waiting on anything — on the drafter's side that means
    "press Generate", not "wait a minute" — and a draft is edited constantly, so timing
    this from ``updated_at`` would hold such a paper back for ever.
    """
    from django.utils import timezone

    from .ai.claude_client import ai_enabled

    if submission.ai_brief_processed:
        return False
    if not ai_enabled():
        return False  # the task would only record a failure; nothing is coming
    requested_at = submission.ai_brief_requested_at
    if requested_at is None:
        return False
    return timezone.now() - requested_at < GENERATION_GRACE


def reviewed_at(submission, stage: str = UNIT):
    return getattr(submission, _fields(stage)[1])


def brief_review_pending(submission, stage: str = UNIT) -> bool:
    return has_reviewable_brief(submission) and reviewed_at(submission, stage) is None


def author_gate_applies(submission) -> bool:
    """True for a paper OPSC itself authored, where the drafter can read the brief.

    A ministry-lodged paper is excluded: its drafter is never shown the brief. A
    demo/walkthrough paper is excluded so a training run is never stuck behind AI.
    """
    return bool(submission.is_internal) and not submission.is_test


def _can_review_for_unit(user, submission, role) -> bool:
    from .opsc_access import (
        MANAGER_ROLE_TO_ROUTED_UNIT,
        PRINCIPAL_ROLE_TO_ROUTED_UNIT,
        UNIT_STAFF_ROLE_TO_ROUTED_UNIT,
    )

    unit = MANAGER_ROLE_TO_ROUTED_UNIT.get(role) or PRINCIPAL_ROLE_TO_ROUTED_UNIT.get(role)
    if not unit:
        return False
    if unit == submission.routed_unit:
        return True
    # `routed_unit` is blank on an internal paper until it is submitted, so fall back
    # to the drafter's own unit for a paper this manager's or principal's unit wrote.
    if not submission.routed_unit and submission.created_by_id:
        from .profile_utils import ensure_psc_profile

        author_role = ensure_psc_profile(submission.created_by).role
        return unit == UNIT_STAFF_ROLE_TO_ROUTED_UNIT.get(author_role)
    return False


def can_review_brief(user, submission, stage: str = UNIT) -> bool:
    from .models import Role
    from .profile_utils import ensure_psc_profile

    _fields(stage)  # reject an unknown stage before granting anything
    if user.is_staff or user.is_superuser:
        return True
    role = ensure_psc_profile(user).role
    if role == Role.PSC_ADMIN:
        return True
    # The drafter confirms their own brief — and only their own. They are deliberately
    # not accepted for the UNIT sign-off: that one exists so a second person reads it.
    if stage == AUTHOR and submission.created_by_id == user.id:
        return True
    if submission.assigned_to_id == user.id:
        return True
    if submission.co_assignments.filter(principal=user).exists():
        return True
    return _can_review_for_unit(user, submission, role)


def author_draft_stages() -> frozenset[str]:
    """Stages at which an internal paper is still the drafter's to generate and send."""
    from .models import WorkflowStage

    return frozenset({WorkflowStage.DRAFT, WorkflowStage.RETURNED_FOR_CLARIFICATION})


def can_generate_brief(user, submission) -> bool:
    """True when this user may ask for a brief on this paper.

    Holding the ``regenerate_ai_brief`` permission allows it anywhere. Beyond that, the
    drafter of an OPSC-internal paper may generate one for their own paper while it is
    still theirs to send — that button is the start of the author sign-off, so it cannot
    depend on a Secretariat permission they do not hold.
    """
    from .rbac import rbac_user_can_regenerate_ai_brief

    if rbac_user_can_regenerate_ai_brief(user):
        return True
    return (
        author_gate_applies(submission)
        and submission.current_stage in author_draft_stages()
        and can_review_brief(user, submission, AUTHOR)
    )


def blocker(submission, stage: str = UNIT) -> str:
    """Message to refuse a hand-off with, or '' when the brief is in order."""
    from .ai.claude_client import ai_enabled

    if brief_generation_pending(submission):
        return (
            "The AI brief for this paper is still being prepared. Wait a minute, then "
            "review it before sending the paper on."
        )
    if stage == AUTHOR:
        if not author_gate_applies(submission):
            return ""
        # A paper must not be submitted for review with no brief at all. Generation
        # that ran and failed, or AI switched off, is not the drafter's problem.
        if not has_reviewable_brief(submission):
            if brief_generation_failed(submission) or not ai_enabled():
                return ""
            return (
                "Generate the AI brief for this paper, review it, and confirm it "
                "before submitting it for review: whoever reviews this paper, and the "
                "Commission after them, reads that same brief."
            )
        if brief_review_pending(submission, AUTHOR):
            return (
                "Review the AI brief before submitting this paper: open the brief on "
                "the submission, correct it if needed, and confirm it."
            )
        return ""
    if brief_review_pending(submission, UNIT):
        return (
            "Review the AI brief before sending this paper on: the Commission reads the "
            "same brief. Open the brief on the submission, correct it if needed, and "
            "confirm it."
        )
    return ""


def confirm(submission, user, *, text: str | None = None, stage: str = UNIT) -> None:
    from django.utils import timezone

    by_field, at_field, edited_field = _fields(stage)
    update = [by_field, at_field, "updated_at"]
    cleaned = (text or "").strip()
    if cleaned and cleaned != (submission.ai_brief_summary or "").strip():
        submission.ai_brief_summary = cleaned
        setattr(submission, edited_field, True)
        update += ["ai_brief_summary", edited_field]
    setattr(submission, by_field, user)
    setattr(submission, at_field, timezone.now())
    submission.save(update_fields=update)


def clear_review(submission) -> list[str]:
    """Reset both sign-offs when the brief is regenerated; returns the fields to save.

    A new brief is new text, so neither reader has read it any more — including the
    drafter, whose confirmation was of the text they saw.
    """
    fields: list[str] = []
    for stage in (AUTHOR, UNIT):
        by_field, at_field, edited_field = _fields(stage)
        setattr(submission, by_field, None)
        setattr(submission, at_field, None)
        setattr(submission, edited_field, False)
        fields += [by_field, at_field, edited_field]
    return fields
