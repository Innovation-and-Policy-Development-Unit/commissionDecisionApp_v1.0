"""Carry-over list logic.

A submission that becomes commission-ready *after* a sitting's effective cutoff is
"late" for that sitting — it sits on the **carry-over list** and is automatically
routed to the next eligible sitting (continuous), with a reconcile pass when a
sitting closes so any on-time-but-unscheduled items also roll forward.

The Chairman may still admit a carry-over item into the agenda during endorsement
(see ``MeetingViewSet.admit_reserve``). A signed paper package lodged by CSU is the
other, standing exception — see ``respects_cutoff``.
"""

from __future__ import annotations

from django.utils import timezone


def respects_cutoff(submission) -> bool:
    """Whether a sitting's submission cutoff applies to this paper.

    The cutoff reserves the Secretariat's lead time: intake, routing, the
    responsible unit's checklist review, the assessment and the Secretary's
    approval gate. A signed paper package has already been through every one of
    those, on paper — which is why the lodge endpoint creates it straight at
    Forwarded to Commission rather than walking it up the stages. Holding it to a
    deadline that exists for work already done only pushes a finished, signed
    paper to the sitting after next, which is what the Secretariat hit in
    December 2026: a package lodged on the Tuesday could not reach the Thursday
    sitting because the default cutoff falls three days before (Meeting.
    CUTOFF_DAYS_BEFORE).
    """
    return not getattr(submission, "lodged_from_paper", False)


def _sitting_after(meeting):
    from .models import Meeting, MeetingStatus

    return (
        Meeting.objects.filter(status=MeetingStatus.SCHEDULED, date__gt=meeting.date)
        .order_by("date")
        .first()
    )


def compute_scheduled_meeting(submission, exclude_meeting=None):
    """The sitting a commission-ready submission should be queued for.

    Picks the next upcoming sitting; if its effective cutoff has already passed,
    rolls to the sitting after it. ``exclude_meeting`` skips a just-closed sitting
    during reconcile.

    A cutoff-exempt paper (``respects_cutoff``) takes the next sitting whatever the
    deadline — unless that agenda has already been circulated to the Commissioners,
    in which case it rolls on rather than landing on a pack they have already been
    sent.
    """
    from .models import AgendaStatus, Meeting, MeetingStatus

    now = timezone.now()
    qs = Meeting.objects.filter(
        status__in=(MeetingStatus.SCHEDULED, MeetingStatus.IN_PROGRESS),
        date__gte=now.date(),
    )
    if exclude_meeting is not None:
        qs = qs.exclude(pk=exclude_meeting.pk)
    nxt = qs.order_by("date").first()
    if not nxt:
        return None
    if respects_cutoff(submission):
        if now > nxt.effective_cutoff:
            return _sitting_after(nxt) or nxt
        return nxt
    if nxt.agenda_status == AgendaStatus.CIRCULATED:
        return _sitting_after(nxt) or nxt
    return nxt


def is_carryover(submission, meeting):
    """True if a commission-ready submission is *late* for this sitting.

    Never true for a cutoff-exempt paper: it is not late for a deadline it is not
    held to, and saying otherwise would contradict the agenda it is sitting on.
    """
    if not respects_cutoff(submission):
        return False
    return bool(
        submission.received_at
        and submission.received_at > meeting.effective_cutoff
    )


def _meeting_brief(meeting):
    if not meeting:
        return None
    return {
        "id": meeting.id,
        "ref": meeting.reference_number,
        "title": meeting.title,
        "date": meeting.date.isoformat(),
        "due_date": meeting.effective_cutoff.isoformat(),
    }


def carryover_status(submission):
    """Late/queued status for a commission-bound submission — used to tell HR and
    unit managers, in plain terms, that a submission missed a sitting's due date
    and where it is queued.

    Returns ``None`` when there is no upcoming sitting or no receipt timestamp.
    Otherwise a small dict: whether it is late for the nearest sitting, whether it
    has been carried to a later one, and briefs (ref/date/due_date) for both.
    """
    from .models import Meeting, MeetingStatus

    now = timezone.now()
    # Before PSC receipt, received_at is null — fall back to "now" so the late
    # signal is available at submit time too.
    ref_time = submission.received_at or now
    nearest = (
        Meeting.objects.filter(
            status__in=(MeetingStatus.SCHEDULED, MeetingStatus.IN_PROGRESS),
            date__gte=now.date(),
        )
        .order_by("date")
        .first()
    )
    if not nearest:
        return None
    target = compute_scheduled_meeting(submission)
    is_late = respects_cutoff(submission) and ref_time > nearest.effective_cutoff
    carried_over = bool(target and target.id != nearest.id)
    return {
        "is_late": is_late,
        "carried_over": carried_over,
        "nearest_meeting": _meeting_brief(nearest),
        "target_meeting": _meeting_brief(target),
    }


def reconcile_carryover(meeting):
    """Roll any commission-ready submissions left on a closed sitting (not placed
    on its agenda) forward to the next eligible sitting. Idempotent."""
    from .models import Submission, WorkflowStage

    leftover = (
        Submission.objects.filter(
            scheduled_meeting=meeting,
            current_stage=WorkflowStage.FORWARDED_TO_COMMISSION,
        )
        .exclude(agenda_placements__meeting=meeting)
    )
    moved = 0
    for sub in leftover:
        target = compute_scheduled_meeting(sub, exclude_meeting=meeting)
        if target and target.id != meeting.id:
            Submission.objects.filter(pk=sub.pk).update(scheduled_meeting=target)
            moved += 1
    return moved
