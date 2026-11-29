import { useState } from 'react'
import {
  Send, CheckCircle2, RotateCcw, ClipboardCheck, ClipboardList,
  ArrowRight, Clock, XCircle, Users, AlertCircle,
} from 'lucide-react'
import { useTranslation } from 'react-i18next'
import BaseButton from '../shared/BaseButton'
import BaseMessageBar from '../shared/BaseMessageBar'
import RichNoteModal from '../shared/RichNoteModal'
import DgApprovalDialog from './DgApprovalDialog'

/**
 * Stage-based action buttons that replace the generic "Move to Next Stage" dropdown.
 *
 * Buttons are determined solely by submission.current_stage so that
 * admin/superuser see the same actions as the role responsible at that stage.
 * Permission enforcement happens server-side; the `allowed` list and `canEndorse`
 * flag from the bootstrap payload gate which buttons actually appear.
 */

// ── Stage → action definitions ───────────────────────────────────────────────
// transitionTo: target stage code sent to the standard /transition/ endpoint
// transitionToAny: candidate target stages, in preference order — the first one
//   the backend lists as allowed is used (for actions whose destination stage
//   depends on the submission's route)
// endpoint: custom API path (e.g. 'endorse') — uses POST /submissions/{id}/{endpoint}/
// requiresNote: opens an inline textarea before executing
// variant: BaseButton variant
const STAGE_ACTIONS = {
  draft: [
    // The DG signs the endorsement letter on paper, outside SCDMS — HR uploads the
    // scan with the package and submits to PSC.
    {
      id: 'submit_to_psc_ministry',
      label: 'Submit to PSC',
      description: 'Your Director-General has signed the endorsement letter and the scan is uploaded',
      icon: Send,
      variant: 'primary',
      transitionTo: 'submitted',
      requiresNote: false,
      ministryOnly: true,
      requiresDgAttestation: true,
    },
    // Internal (OPSC-unit) drafts that route through a manager-approval step
    // before the Secretary — e.g. Compliance Principal, VIPAM Principal.
    {
      id: 'submit_for_manager_approval',
      label: 'Submit for Manager Approval',
      description: 'Send to your unit manager for review before it goes to the Secretary',
      icon: Send,
      variant: 'primary',
      transitionTo: 'pending_manager_approval',
      requiresNote: false,
    },
    // A Compliance Senior's draft must clear Principal review before it can
    // reach the Manager — see pending_principal_review below.
    {
      id: 'submit_to_principal',
      label: 'Submit to Principal',
      description: 'Send to your Principal for review (comments only) before the next step',
      icon: Send,
      variant: 'primary',
      transitionTo: 'pending_principal_review',
      requiresNote: false,
    },
    // VIPAM only: a Principal or Manager may also ask a Senior Officer to review their
    // draft. The Senior only sends it back with comments.
    {
      id: 'submit_to_senior',
      label: 'Ask a Senior to review',
      description: 'Send to a VIPAM Senior Officer for review (comments only) before the next step',
      icon: Send,
      variant: 'outline',
      transitionTo: 'pending_senior_review',
      requiresNote: false,
    },
    // A unit Manager's own draft goes to the Secretary Approval Gate — the Manager is
    // the approver, so there is no one above them in the unit to sign it off. They may
    // first send it down to the Principal for comments (Submit to Principal above).
    {
      id: 'submit_to_secretary',
      label: 'Submit to Secretary',
      description: 'Send to the Secretary for approval before it goes to the Commission',
      icon: Send,
      variant: 'primary',
      transitionTo: 'pending_secretary_approval',
      requiresNote: false,
      internalOnly: true,
    },
    // Internal (OPSC-unit) drafts that route straight to the Secretary —
    // e.g. Compliance Manager's own draft, secretary-only travel forms.
    {
      id: 'submit_internal',
      label: 'Submit',
      description: 'Send directly to the Secretary for review',
      icon: Send,
      variant: 'primary',
      transitionTo: 'submitted',
      requiresNote: false,
      internalOnly: true,
    },
  ],

  // OPSC-internal submissions that follow the normal PSC route (e.g. CSU/ODU
  // appointing OPSC staff) have no Director-General in their workflow — a
  // draft goes straight to Submitted, same as a receptionist-lodged paper.
  draft_internal: [
    {
      id: 'submit',
      label: 'Submit',
      description: 'Submit for registration and routing to the responsible unit',
      icon: Send,
      variant: 'primary',
      transitionTo: 'submitted',
      requiresNote: false,
    },
  ],

  // Manager-approval gate for internal (OPSC-unit) submissions — e.g.
  // Compliance Manager reviewing a Principal/Senior-created submission.
  pending_manager_approval: [
    {
      id: 'approve_to_secretary',
      label: 'Approve & Send to Secretary',
      description: 'Approve and forward to the Secretary for review',
      icon: CheckCircle2,
      variant: 'primary',
      // Which stage "send to the Secretary" means depends on the route, so take
      // whichever one the backend allows: a Compliance Manager's approval goes
      // to the Secretary Approval Gate (_COMPLIANCE_MANAGER_APPROVAL_ALLOWED in
      // transitions.py), while the last step of an agenda-section approval chain
      // goes to Submitted (_chain_targets_for_role in views.py). Hardcoding
      // 'submitted' meant this button never passed the `allowed` filter below
      // for Compliance, so that Manager only ever saw "Return for Changes".
      transitionToAny: ['pending_secretary_approval', 'submitted'],
      requiresNote: false,
    },
    {
      id: 'return_for_changes',
      label: 'Return for Changes',
      description: 'Send back to the drafter for changes',
      icon: RotateCcw,
      variant: 'outline',
      // A paper that has been submitted is not a draft again: it comes back as
      // "Returned for clarification". Attachments (PSC 2-2 etc.) were never
      // submitted to PSC and still go back to Draft.
      transitionToAny: ['returned_for_clarification', 'draft'],
      requiresNote: true,
      notePlaceholder: 'Describe what changes are needed…',
      noteLabel: 'Feedback',
    },
  ],

  // Principal-review gate for a Compliance Senior's draft. The Principal's
  // only action here is to send it back with comments — they never forward
  // it to the Manager themselves; the Senior decides whether to revise and
  // resubmit (unbounded loop) or submit it on to the Manager (see
  // returned_for_clarification below).
  pending_principal_review: [
    {
      id: 'return_to_senior',
      label: 'Return to Senior',
      description: 'Send back to the drafter with your comments — note whether it needs '
        + 'changes or is ready for the Manager',
      icon: RotateCcw,
      variant: 'primary',
      transitionTo: 'returned_for_clarification',
      requiresNote: true,
      notePlaceholder: 'Your comments — e.g. changes needed, or "ready to submit to Manager"…',
      noteLabel: 'Feedback',
    },
  ],

  // VIPAM: a Senior Officer asked to review a Principal's or Manager's paper. Like the
  // Principal's review above, the only action is to send it back with comments.
  pending_senior_review: [
    {
      id: 'return_to_author',
      label: 'Return to author',
      description: 'Send back to the drafter with your comments, noting whether it needs '
        + 'changes or is ready to go on',
      icon: RotateCcw,
      variant: 'primary',
      transitionTo: 'returned_for_clarification',
      requiresNote: true,
      notePlaceholder: 'Your comments, e.g. changes needed, or "ready to submit"…',
      noteLabel: 'Feedback',
    },
  ],

  // The DG approves by emailed link, or by signing in and using Endorse here.
  pending_dg_endorsement: [
    {
      id: 'endorse',
      label: 'Endorse',
      description: 'Approve and forward directly to PSC',
      icon: CheckCircle2,
      variant: 'primary',
      endpoint: 'endorse',
      requiresNote: false,
    },
    {
      id: 'resend_dg_link',
      label: 'Resend link to DG',
      description: 'Email the Director-General a fresh approval link (the old one stops working)',
      icon: Send,
      variant: 'outline',
      endpoint: 'resend-dg-link',
      requiresNote: false,
    },
    {
      id: 'return_to_hr',
      label: 'Return to HR',
      description: 'Request revisions from HR',
      icon: RotateCcw,
      variant: 'outline',
      transitionTo: 'draft',
      requiresNote: true,
      notePlaceholder: 'Describe what changes are needed before you can endorse this submission…',
      noteLabel: 'Feedback for HR',
    },
  ],

  dg_approved: [
    {
      id: 'submit_to_psc',
      label: 'Submit to PSC',
      description: 'Forward the endorsed submission to PSC for processing',
      icon: Send,
      variant: 'primary',
      transitionTo: 'submitted',
      requiresNote: false,
    },
  ],

  returned_for_clarification: [
    {
      id: 'resubmit',
      label: 'Resubmit',
      description: 'Re-send to PSC after addressing the clarification',
      icon: Send,
      variant: 'primary',
      transitionTo: 'submitted',
      requiresNote: false,
    },
    // Compliance Senior, sent back by their Principal. Either resubmit for
    // another round of review (the loop is unbounded), or — once the
    // Principal's comments say it's ready — submit it on to the Manager
    // directly; the Principal never forwards it themselves.
    {
      id: 'resubmit_to_secretary',
      label: 'Submit to Secretary',
      description: 'Send to the Secretary for approval before it goes to the Commission',
      icon: Send,
      variant: 'primary',
      transitionTo: 'pending_secretary_approval',
      requiresNote: false,
      internalOnly: true,
    },
    {
      id: 'resubmit_to_senior',
      label: 'Resubmit to a Senior',
      description: 'Re-send to a VIPAM Senior Officer for review after addressing their comments',
      icon: Send,
      variant: 'outline',
      transitionTo: 'pending_senior_review',
      requiresNote: false,
    },
    {
      id: 'resubmit_to_principal',
      label: 'Resubmit to Principal',
      description: 'Re-send to your Principal for review after addressing their comments',
      icon: Send,
      variant: 'primary',
      transitionTo: 'pending_principal_review',
      requiresNote: false,
    },
    {
      id: 'submit_to_manager_after_review',
      label: 'Submit to Manager',
      description: 'Your Principal has reviewed this — send it on to your unit Manager for approval',
      icon: Send,
      variant: 'outline',
      transitionTo: 'pending_manager_approval',
      requiresNote: false,
    },
  ],

  // Routing unit is auto-derived from the submission's form type the moment
  // it enters Manager Checklist Review (see intake_routing.py) — there's no
  // judgement call left to make, so this is a single action straight there.
  // received_by_psc / registered_routed are no longer reachable stages.
  submitted: [
    // Ministry: the recall window — take the paper back before OPSC sees it.
    {
      id: 'recall',
      label: 'Recall submission',
      description: 'Take this paper back so you can correct it. Possible until the recall window closes.',
      icon: RotateCcw,
      variant: 'outline',
      transitionTo: 'recalled',
      requiresNote: true,
      ministryOnly: true,
    },
    {
      id: 'route_to_manager',
      label: 'Route to Manager',
      description: 'Route the submission to the responsible unit manager for checklist review',
      icon: ClipboardList,
      variant: 'primary',
      transitionTo: 'manager_checklist_review',
      requiresNote: false,
    },
  ],

  // A ministry paper is received by the Secretary first. The Secretary forwards it
  // to the responsible unit Manager (who reviews it and recommends), or sends it back.
  received_by_psc: [
    {
      id: 'forward_to_unit_manager',
      label: 'Forward to unit Manager',
      description: 'Send this paper to the responsible OPSC unit Manager for checklist review and recommendation',
      icon: Send,
      variant: 'primary',
      transitionTo: 'manager_checklist_review',
      requiresNote: false,
      unitPicker: true,
    },
    {
      id: 'return_to_ministry',
      label: 'Return to ministry',
      description: 'Send this paper back to the ministry for clarification, with a comment',
      icon: RotateCcw,
      variant: 'outline',
      transitionTo: 'returned_for_clarification',
      requiresNote: true,
    },
  ],

  // A recalled paper: reopen it as a draft to correct and submit again.
  recalled: [
    {
      id: 'reopen_recalled',
      label: 'Reopen as draft',
      description: 'Make this paper editable again, then submit it when ready',
      icon: RotateCcw,
      variant: 'primary',
      transitionTo: 'draft',
      requiresNote: false,
      ministryOnly: true,
    },
  ],

  manager_checklist_review: [
    {
      // Business Plans, Corporate Plans and Annual Reports: ODU only acknowledges receipt, and it ends there.
      id: 'acknowledge_receipt',
      label: 'Acknowledge receipt',
      description: 'Record that ODU has received this — no review, no Secretary step',
      icon: ClipboardCheck,
      variant: 'primary',
      transitionTo: 'noted',
      requiresNote: false,
      acknowledgeOnly: true,
    },
    {
      id: 'submit_to_secretary',
      label: 'Submit to Secretary',
      description: 'Checklist is satisfactory — forward to the Secretary',
      icon: Send,
      variant: 'primary',
      transitionTo: 'pending_secretary_approval',
      requiresNote: false,
      requiresChecklistComplete: true,
    },
    {
      id: 'return_checklist',
      label: 'Return for Clarification',
      description: 'Send back to ministry with a clarification request',
      icon: RotateCcw,
      variant: 'outline',
      transitionTo: 'returned_for_clarification',
      requiresNote: true,
      notePlaceholder: 'Describe what clarification is needed from the ministry…',
      noteLabel: 'Clarification request',
    },
  ],

  under_assessment: [
    {
      id: 'submit_to_secretary',
      label: 'Submit to Secretary',
      description: 'Assessment complete — submit to PSC Secretary for approval',
      icon: ArrowRight,
      variant: 'primary',
      transitionTo: 'pending_secretary_approval',
      requiresNote: false,
    },
    {
      id: 'defer',
      label: 'Defer',
      description: 'Hold pending further information or decision',
      icon: Clock,
      variant: 'outline',
      transitionTo: 'deferred',
      requiresNote: true,
      notePlaceholder: 'Reason for deferral…',
      noteLabel: 'Deferral reason',
    },
    {
      id: 'return_clarification_assess',
      label: 'Return for Clarification',
      description: 'Request additional information from the ministry',
      icon: RotateCcw,
      variant: 'outline',
      transitionTo: 'returned_for_clarification',
      requiresNote: true,
      notePlaceholder: 'Describe what clarification is needed…',
      noteLabel: 'Clarification request',
    },
  ],

  // Secretary reviews completed assessment before forwarding to Commission.
  // Only psc_secretary / psc_admin will have 'forwarded_to_commission' in their allowed list.
  pending_secretary_approval: [
    {
      id: 'forward_commission',
      label: 'Forward to Commission',
      description: 'Approve assessment — forward to Commission queue',
      icon: ArrowRight,
      variant: 'primary',
      transitionTo: 'forwarded_to_commission',
      requiresNote: false,
    },
    {
      id: 'return_to_assessment',
      label: 'Return to Assessment',
      description: 'Send back to OPSC unit for further review',
      icon: RotateCcw,
      variant: 'outline',
      transitionTo: 'under_assessment',
      requiresNote: true,
      notePlaceholder: 'Describe what needs to be addressed before forwarding…',
      noteLabel: 'Return reason',
    },
    {
      id: 'defer_sec',
      label: 'Defer',
      description: 'Hold pending further information or decision',
      icon: Clock,
      variant: 'outline',
      transitionTo: 'deferred',
      requiresNote: true,
      notePlaceholder: 'Reason for deferral…',
      noteLabel: 'Deferral reason',
    },
  ],

  forwarded_to_commission: [
    {
      id: 'commission_sitting',
      label: 'Mark as Sitting for Commission Decision',
      description: 'Requires this submission to already be scheduled on a meeting’s agenda via Sitting Workspace',
      icon: Users,
      variant: 'primary',
      transitionTo: 'commission_sitting',
      requiresNote: false,
      requiresAgendaPlacement: true,
    },
  ],

  commission_sitting: [
    {
      id: 'approve',
      label: 'Approve',
      description: 'Commission resolves to approve this submission',
      icon: CheckCircle2,
      variant: 'primary',
      transitionTo: 'approved',
      requiresNote: false,
    },
    {
      id: 'noted',
      label: 'Noted',
      description: 'Commission notes the matter — recorded, no further action',
      icon: ClipboardCheck,
      variant: 'outline',
      transitionTo: 'noted',
      requiresNote: false,
    },
    {
      id: 'not_approved',
      label: 'Not Approved',
      description: 'Commission declines the request (not a formal rejection)',
      icon: XCircle,
      variant: 'outline',
      transitionTo: 'not_approved',
      requiresNote: true,
      notePlaceholder: 'Record the Commission reason for not approving…',
      noteLabel: 'Reason',
    },
    {
      id: 'reject',
      label: 'Reject',
      description: 'Commission resolves to reject this submission',
      icon: XCircle,
      variant: 'danger',
      transitionTo: 'rejected',
      requiresNote: true,
      notePlaceholder: 'Record the Commission reason for rejection…',
      noteLabel: 'Rejection reason',
    },
    {
      id: 'defer_back_to_unit',
      label: 'Deferred Back to Unit',
      description: 'Send back to the responsible OPSC unit for further work',
      icon: RotateCcw,
      variant: 'outline',
      transitionTo: 'deferred_back_to_unit',
      requiresNote: true,
      notePlaceholder: 'Describe what the unit needs to address…',
      noteLabel: 'Instruction to unit',
    },
    {
      id: 'defer_next_meeting',
      label: 'Defer to Next Meeting',
      description: 'Carry to the next sitting — appears under Matters Arising',
      icon: Clock,
      variant: 'outline',
      transitionTo: 'matters_arising',
      requiresNote: true,
      notePlaceholder: 'Reason for deferring to the next meeting…',
      noteLabel: 'Deferral reason',
    },
    {
      id: 'return_ministry',
      label: 'Return to Ministry',
      description: 'Return with feedback for the submitting ministry',
      icon: RotateCcw,
      variant: 'outline',
      transitionTo: 'returned',
      requiresNote: true,
      notePlaceholder: 'Record the Commission reason for returning this matter…',
      noteLabel: 'Return reason',
    },
  ],
}

// ── Status strip tone → color classes (used above the action buttons) ──────
const STATUS_TONE_CLASSES = {
  waiting: 'bg-amber-50 text-amber-700 dark:bg-amber-900/20 dark:text-amber-300',
  ready: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-900/20 dark:text-emerald-300',
  pending: 'bg-slate-50 text-slate-600 dark:bg-slate-800/50 dark:text-slate-300',
}

// Travel submissions (secretary_only) skip the Secretary Approval Gate and go
// straight from Manager Checklist Review into Secretary Review — where
// TravelEndorsementPanel handles the actual sign-off — instead of the normal
// workflow's pending_secretary_approval. Same buttons, different target stage.
const SECRETARY_ONLY_MANAGER_CHECKLIST_ACTIONS = STAGE_ACTIONS.manager_checklist_review.map(
  action => action.id === 'submit_to_secretary'
    ? { ...action, transitionTo: 'secretary_review' }
    : action
)

/** The stage this action actually targets for this submission: its fixed
 *  `transitionTo`, or the first of its `transitionToAny` the backend allows. */
const resolveTarget = (action, allowed) => (
  action.transitionToAny
    ? action.transitionToAny.find(stage => allowed.includes(stage))
    : (allowed.includes(action.transitionTo) ? action.transitionTo : undefined)
)

// Units a ministry paper can be forwarded to (matches backend RoutedUnit).
const FORWARD_UNITS = [
  { value: 'odu', label: 'ODU' },
  { value: 'hr', label: 'Manager HR' },
  { value: 'vipam', label: 'VIPAM' },
  { value: 'compliance', label: 'Compliance' },
  { value: 'ipdu', label: 'IPDU' },
]

// ── Component ─────────────────────────────────────────────────────────────────
export default function WorkflowActionsPanel({
  submission,
  allowed = [],        // array of target stage strings from backend
  canEndorse = false,  // explicit flag from backend for the DG endorse action
  canResendDgLink = false, // HR: may send the DG a fresh approval link
  dgSend = null,       // { available, enabled, reason } — can this draft go to the DG?
  dgStatus = null,     // { dg_name, link_sent_at, link_expires_at, link_active } while with the DG
  onResendDgLink,      // async fn() — calls /submissions/{id}/resend-dg-link/
  checklist = [],       // current submission's checklist items — gates "Submit to Secretary"
  submitBlockers = [],  // [{code, message}] from the server — what stops this going to PSC
  onTransition,        // async fn(targetStage, remarks, acknowledgeGaps?, extra?)
  onEndorse,           // async fn() — calls /submissions/{id}/endorse/
  busy = false,
  error,
  setError,
}) {
  const { t } = useTranslation()
  const [activeAction, setActiveAction] = useState(null) // action requiring a note
  const [attestAction, setAttestAction] = useState(null) // action requiring the DG approval attestation
  const [localBusy, setLocalBusy] = useState(false)
  const [forwardUnit, setForwardUnit] = useState('') // Secretary's choice of unit ('' = the form type's unit)

  const stage = submission?.current_stage
  const isNormalRouteInternal = !!(submission?.is_internal && submission?.follows_normal_route)
  const stageActions = (stage === 'draft' && isNormalRouteInternal)
    ? STAGE_ACTIONS.draft_internal
    : (stage === 'manager_checklist_review' && submission?.secretary_only)
    ? SECRETARY_ONLY_MANAGER_CHECKLIST_ACTIONS
    : (STAGE_ACTIONS[stage] ?? [])

  // Every required checklist item (mandatory_for_stage set — i.e. not one of
  // the informational-only items) must be marked present before "Submit to
  // Secretary" is clickable. Matches the backend's own re-verification gate
  // for this transition (see the Manager Checklist Review gate in views.py).
  const checklistComplete = (checklist || [])
    .filter(item => !!item.mandatory_for_stage)
    .every(item => item.is_present)

  // If the manager has allocated this submission to a principal/senior
  // officer, the manager's own stage-advancing actions don't make sense until
  // that assignee has finished their work and handed it back via "Submit to
  // Manager" (sets ready_for_manager_at). Matches the backend gate in
  // views.py's transition() action.
  const acknowledgeOnly = ['BUSINESS-PLAN', 'CORPORATE-PLAN', 'ANNUAL-REPORT'].includes(submission?.form_type_code)
  const awaitingAssignedReview = (
    !acknowledgeOnly
    && (stage === 'manager_checklist_review' || stage === 'under_assessment')
    && !!submission?.assigned_to
    && !submission?.ready_for_manager_at
  )

  // ── At-a-glance status strip ────────────────────────────────────────────
  // Same "who's turn is it" + "how much is done" summary for every role —
  // General Manager, OPSC Unit Manager, Secretary, etc. — instead of making
  // each one infer status from a disabled button's tooltip.
  const assignedName = submission?.assigned_to_name || 'the assigned principal'
  const isHandoffStage = stage === 'manager_checklist_review' || stage === 'under_assessment'
  const mandatoryChecklistItems = (checklist || []).filter(item => !!item.mandatory_for_stage)
  const checklistDoneCount = mandatoryChecklistItems.filter(item => item.is_present).length
  const checklistTotalCount = mandatoryChecklistItems.length

  const statusItems = []
  if (isHandoffStage && submission?.assigned_to && !acknowledgeOnly) {
    if (!submission?.ready_for_manager_at) {
      statusItems.push({
        Icon: Clock,
        tone: 'waiting',
        text: `Waiting on ${assignedName} to complete their review`,
      })
    } else {
      const handedBackDate = new Date(submission.ready_for_manager_at).toLocaleDateString('en-VU', {
        day: '2-digit', month: 'short', year: 'numeric',
      })
      statusItems.push({
        Icon: CheckCircle2,
        tone: 'ready',
        text: `${assignedName} submitted this back on ${handedBackDate} — ready for your review`,
      })
    }
  }
  if (stage === 'pending_dg_endorsement' && dgStatus) {
    const who = dgStatus.dg_name || 'the Director-General'
    const fmt = d => (d ? new Date(d).toLocaleDateString(undefined, { day: 'numeric', month: 'short' }) : '')
    statusItems.push({
      Icon: Clock,
      tone: 'waiting',
      text: dgStatus.link_active
        ? `Waiting for ${who} — link sent ${fmt(dgStatus.link_sent_at)}, valid until ${fmt(dgStatus.link_expires_at)}`
        : `Waiting for ${who} — the link has expired or was used. Resend it, or the DG can sign in to approve.`,
    })
  }
  if (stage === 'draft' && dgSend?.enabled && !dgSend.available && dgSend.reason) {
    statusItems.push({ Icon: AlertCircle, tone: 'pending', text: `Cannot send to the DG yet: ${dgSend.reason}` })
  }
  if (checklistTotalCount > 0) {
    statusItems.push({
      Icon: ClipboardList,
      tone: checklistDoneCount === checklistTotalCount ? 'ready' : 'pending',
      text: `${checklistDoneCount} of ${checklistTotalCount} required documents complete`,
    })
  }
  // The server decides what stops a paper being submitted; list every reason here
  // rather than leaving the reader to guess from one disabled button.
  submitBlockers.forEach(blocker => {
    statusItems.push({ Icon: AlertCircle, tone: 'pending', text: blocker.message })
  })

  // The drafter's AI-brief sign-off stops every "submit for review" hand-off, not just
  // the ministry Submit button — an OPSC-authored paper is submitted up its own ladder.
  // Mirrors the gate in views.transition / submit_gate.brief_blocker.
  const briefBlocker = submitBlockers.find(b => b.code === 'brief_not_confirmed')
  const BRIEF_GATED_TARGETS = new Set([
    'submitted',
    'pending_senior_review',
    'pending_principal_review',
    'pending_manager_approval',
    'pending_secretary_approval',
  ])

  // Filter to only actions the current user is allowed to perform
  const visibleActions = stageActions
    .filter(action => {
      if (action.endpoint === 'endorse') return canEndorse
      if (action.endpoint === 'resend-dg-link') return canResendDgLink
      // One "Submit" per kind of draft: ministry papers go to PSC, OPSC-internal
      // ones to the Secretary.
      const ministryOrigin = !submission?.is_internal && !submission?.secretary_only
      if (action.acknowledgeOnly !== undefined && action.acknowledgeOnly !== acknowledgeOnly) return false
      if (action.ministryOnly && !ministryOrigin) return false
      if (action.internalOnly && ministryOrigin) return false
      return !!resolveTarget(action, allowed)
    })
    .map(action => {
      const resolvedTarget = resolveTarget(action, allowed) ?? action.transitionTo
      return {
      ...action,
      transitionTo: resolvedTarget,
      // With the DG-approval route open, the paper route is the fallback.
      Icon: action.icon,
      disabledReason: (action.id === 'submit_to_psc_ministry' && submitBlockers.length > 0)
        ? submitBlockers[0].message
        : (briefBlocker && BRIEF_GATED_TARGETS.has(resolvedTarget))
        ? briefBlocker.message
        : awaitingAssignedReview
        ? 'Waiting for the assigned principal to complete their review and submit it back to you.'
        : (action.requiresChecklistComplete && !checklistComplete)
        ? 'Complete the checklist — mark every required document present — before submitting to the Secretary.'
        : (action.requiresAgendaPlacement && !submission?.on_commission_agenda)
        ? 'Not yet scheduled — use Meetings → Sitting Workspace to place this submission on a meeting’s agenda first.'
        : null,
      }
    })

  if (visibleActions.length === 0) return null

  const executing = busy || localBusy

  // Ministry papers: HR names the DG who signed and when. A resubmission after a
  // clarification only needs it if none was recorded before.
  const ministryOrigin = !submission?.is_internal && !submission?.secretary_only
  const needsAttestation = (action) => ministryOrigin && (
    action.requiresDgAttestation
    || (action.id === 'resubmit' && !submission?.dg_approval_name)
  )

  const execute = async (action, remarksHtml = '', extra = {}) => {
    setLocalBusy(true)
    setError?.('')
    try {
      if (action.endpoint === 'endorse') {
        await onEndorse()
      } else if (action.endpoint === 'resend-dg-link') {
        await onResendDgLink()
      } else {
        const payload = (action.unitPicker && forwardUnit) ? { ...extra, routed_unit: forwardUnit } : extra
        await onTransition(action.transitionTo, remarksHtml, false, payload)
      }
      setActiveAction(null)
      setAttestAction(null)
    } catch (err) {
      // onTransition / onEndorse already set error via setError
    } finally {
      setLocalBusy(false)
    }
  }

  const handleClick = (action) => {
    if (needsAttestation(action)) {
      setAttestAction(action)
      setError?.('')
    } else if (action.requiresNote) {
      setActiveAction(action)
      setError?.('')
    } else {
      execute(action)
    }
  }

  return (
    <div className="card card-compact space-y-4">
      <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">
        {t('workflow.actions_title', { defaultValue: 'Actions' })}
      </h3>

      {statusItems.length > 0 && (
        <div className="flex flex-col gap-1.5">
          {statusItems.map((item, i) => (
            <div
              key={i}
              className={`flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium ${STATUS_TONE_CLASSES[item.tone]}`}
            >
              <item.Icon size={13} className="shrink-0" />
              {item.text}
            </div>
          ))}
        </div>
      )}

      {error && (
        <BaseMessageBar intent="error">{error}</BaseMessageBar>
      )}

      {visibleActions.some(a => a.unitPicker) && (
        <label className="flex flex-col gap-1 text-xs font-medium text-slate-600 dark:text-slate-300">
          Forward to
          <select
            className="input"
            value={forwardUnit}
            onChange={e => setForwardUnit(e.target.value)}
          >
            <option value="">The unit for this form type</option>
            {FORWARD_UNITS.map(u => <option key={u.value} value={u.value}>{u.label}</option>)}
          </select>
        </label>
      )}

      <div className="flex flex-col gap-2">
        {visibleActions.map(action => (
          <div key={action.id} title={action.disabledReason || undefined}>
            <BaseButton
              variant={action.variant}
              className="w-full justify-start"
              icon={<action.Icon size={15} />}
              onClick={() => handleClick(action)}
              disabled={executing || !!action.disabledReason}
              loading={executing && activeAction?.id === action.id}
              loadingLabel="Saving"
            >
              {action.label}
            </BaseButton>
            <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 ml-1">
              {action.disabledReason || action.description}
            </p>
          </div>
        ))}
      </div>

      <DgApprovalDialog
        open={!!attestAction}
        initialName={submission?.dg_approval_name || ''}
        busy={executing}
        error={error}
        onConfirm={(extra) => execute(attestAction, '', extra)}
        onCancel={() => { setAttestAction(null); setError?.('') }}
      />

      <RichNoteModal
        open={!!activeAction}
        submissionId={submission?.id}
        action={activeAction}
        busy={executing}
        error={error}
        onConfirm={(html) => execute(activeAction, html)}
        onCancel={() => { setActiveAction(null); setError?.('') }}
      />
    </div>
  )
}
