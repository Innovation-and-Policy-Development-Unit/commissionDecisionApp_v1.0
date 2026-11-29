import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Sparkles, RefreshCw, AlertCircle, CheckCircle2, Pencil, FileText } from 'lucide-react'
import AiProcessingIndicator from '../shared/AiProcessingIndicator'
import api from '../../api/client'
import { isTabVisible } from '../../hooks/useVisibilityAwareInterval'
import { useToast } from '../../context/ToastContext'

const POLL_MS = 3000
const POLL_MAX = 40

// Stages at which an OPSC-authored paper is still the drafter's to send, and the brief
// is theirs to generate and confirm. Mirrors brief_review.author_draft_stages().
const AUTHOR_DRAFT_STAGES = new Set(['draft', 'returned_for_clarification'])

export default function SecretariatBriefCard({ submission, submissionId, onUpdated, canRegenerate = false }) {
  const { t } = useTranslation()
  const toast = useToast()
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const [confirming, setConfirming] = useState(false)
  const [regenerating, setRegenerating] = useState(false)
  const [requested, setRequested] = useState(false)
  const [pollTimedOut, setPollTimedOut] = useState(false)

  // The drafter's sign-off applies while the paper is still theirs; after that the
  // responsible unit's sign-off is the one the card asks for.
  const stillDrafting = AUTHOR_DRAFT_STAGES.has(submission?.current_stage)
  const reviewStage = stillDrafting && submission?.ai_brief_author_can_review ? 'author' : 'unit'
  const canReview = reviewStage === 'author'
    ? submission?.ai_brief_author_can_review === true
    : submission?.ai_brief_can_review === true
  const reviewedAtRaw = reviewStage === 'author'
    ? submission?.ai_brief_author_reviewed_at
    : submission?.ai_brief_reviewed_at
  const reviewedByName = reviewStage === 'author'
    ? submission?.ai_brief_author_reviewed_by_name
    : submission?.ai_brief_reviewed_by_name
  const wasEdited = reviewStage === 'author'
    ? submission?.ai_brief_author_edited
    : submission?.ai_brief_edited

  // Server-authoritative: brief_review.can_generate_brief. Falls back to the
  // Secretariat permission flag for callers that have not been updated.
  const canGenerate = submission?.ai_brief_can_generate === true || canRegenerate

  // Nothing has ever been generated and nobody has asked for one — show the button
  // rather than a spinner for a brief that is not coming.
  const awaitingRequest = useMemo(
    () => (
      !submission?.ai_brief_processed
      && !submission?.ai_brief_generated_at
      && !requested
      && stillDrafting
    ),
    [submission?.ai_brief_processed, submission?.ai_brief_generated_at, requested, stillDrafting],
  )

  useEffect(() => {
    setPollTimedOut(false)
    setRequested(false)
  }, [submissionId])

  useEffect(() => {
    setPollTimedOut(false)
  }, [submission?.ai_brief_processed])

  useEffect(() => {
    if (!submissionId || submission?.ai_brief_processed || awaitingRequest) return undefined

    let attempts = 0
    const interval = setInterval(async () => {
      if (!isTabVisible()) return
      attempts += 1
      if (attempts > POLL_MAX) {
        clearInterval(interval)
        setPollTimedOut(true)
        return
      }
      try {
        const res = await api.get(`/submissions/${submissionId}/`)
        onUpdated?.(res.data)
        if (res.data.ai_brief_processed) {
          clearInterval(interval)
          setPollTimedOut(false)
        }
      } catch {
        /* ignore poll errors */
      }
    }, POLL_MS)

    return () => clearInterval(interval)
  }, [submissionId, submission?.ai_brief_processed, awaitingRequest, onUpdated])

  const handleGenerate = async () => {
    if (!canGenerate) return
    setRegenerating(true)
    setRequested(true)
    setPollTimedOut(false)
    onUpdated?.({ ...submission, ai_brief_processed: false, ai_brief_summary: '' })
    try {
      const res = await api.post(`/submissions/${submissionId}/generate-brief/`)
      onUpdated?.(res.data)
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Could not start the AI brief.')
      setRequested(false)
    } finally {
      setRegenerating(false)
    }
  }

  const fmt = (value) => (value
    ? new Date(value).toLocaleString('en-VU', {
      day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit',
    })
    : null)

  const reviewedAt = fmt(reviewedAtRaw)
  const generatedAt = fmt(submission?.ai_brief_generated_at)

  const startEdit = () => {
    setDraft(submission.ai_brief_summary || '')
    setEditing(true)
  }

  const confirmBrief = async () => {
    setConfirming(true)
    try {
      const body = { stage: reviewStage }
      if (editing) body.summary = draft
      const res = await api.post(`/submissions/${submissionId}/review-brief/`, body)
      onUpdated?.(res.data)
      setEditing(false)
      toast.success(reviewStage === 'author'
        ? 'AI brief confirmed — this paper can now be submitted for review.'
        : 'AI brief confirmed.')
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Could not confirm the brief.')
    } finally {
      setConfirming(false)
    }
  }

  const isLoading = !submission?.ai_brief_processed && !awaitingRequest && !pollTimedOut
  const showBrief = submission?.ai_brief_processed && submission?.ai_brief_summary
  const showError =
    pollTimedOut ||
    (submission?.ai_brief_processed && !submission?.ai_brief_summary)

  return (
    <div className="card p-5 mb-4 border-l-4 border-l-indigo-500 bg-gradient-to-br from-indigo-50/80 to-white dark:from-indigo-950/30 dark:to-slate-900">
      <p className="text-[10px] font-semibold uppercase tracking-wide text-amber-700 dark:text-amber-300 mb-2">
        AI draft — verify before Commission routing
      </p>

      <div className="flex items-start justify-between gap-3 mb-3">
        <div className="flex items-center gap-2">
          <div className="w-9 h-9 rounded-lg bg-indigo-100 dark:bg-indigo-900/40 flex items-center justify-center text-indigo-600 dark:text-indigo-300">
            <Sparkles size={18} />
          </div>
          <div>
            <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
              {t('submission.ai_brief_title')}
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {t('submission.ai_brief_subtitle')}
            </p>
          </div>
        </div>
        {canGenerate && !awaitingRequest && (
          <button
            type="button"
            onClick={handleGenerate}
            disabled={regenerating || isLoading}
            className="btn-outline btn-sm shrink-0 disabled:opacity-50"
          >
            {regenerating ? (
              <span className="inline-block w-3.5 h-3.5 rounded-full border-2 border-current border-t-transparent animate-spin" aria-hidden />
            ) : (
              <RefreshCw size={14} />
            )}
            {t('submission.ai_brief_regenerate')}
          </button>
        )}
      </div>

      {awaitingRequest ? (
        <div className="rounded-xl border border-dashed border-indigo-200 dark:border-indigo-800 bg-white/60 dark:bg-slate-800/40 px-4 py-4">
          <div className="flex items-start gap-2.5">
            <FileText size={16} className="shrink-0 mt-0.5 text-indigo-500 dark:text-indigo-300" />
            <div className="min-w-0">
              <p className="text-sm font-semibold text-slate-800 dark:text-slate-100">
                No AI brief yet
              </p>
              <p className="text-xs text-slate-600 dark:text-slate-400 mt-1 leading-relaxed">
                {canGenerate
                  ? 'Assemble the package first — attach the documents and fill in the form — then generate the brief, read it, and confirm it. Whoever reviews this paper, and the Commission after them, reads that same brief.'
                  : 'The officer drafting this paper generates the brief and confirms it before submitting it for review.'}
              </p>
              {canGenerate && (
                <button
                  type="button"
                  onClick={handleGenerate}
                  disabled={regenerating}
                  className="btn-primary btn-sm mt-3 disabled:opacity-50"
                >
                  {regenerating ? (
                    <span className="inline-block w-3.5 h-3.5 rounded-full border-2 border-current border-t-transparent animate-spin" aria-hidden />
                  ) : (
                    <Sparkles size={14} />
                  )}
                  Generate AI brief
                </button>
              )}
            </div>
          </div>
        </div>
      ) : isLoading ? (
        <div className="space-y-3 py-2">
          <div className="text-sm text-slate-600 dark:text-slate-300 rounded-lg border border-indigo-100 dark:border-indigo-900/50 px-3 py-2 bg-white/50 dark:bg-slate-800/30">
            <p className="font-semibold text-slate-800 dark:text-slate-100">{submission.title}</p>
            <p className="text-xs mt-1 text-slate-500">
              {submission.reference_number}
              {submission.ministry?.name ? ` · ${submission.ministry.name}` : ''}
              {' · '}{submission.current_stage?.replace(/_/g, ' ')}
            </p>
            <p className="text-[10px] text-indigo-600 dark:text-indigo-400 mt-2">AI executive brief loading…</p>
          </div>
          <AiProcessingIndicator
            label={t('submission.ai_brief_generating', { defaultValue: 'AI is thinking…' })}
            size="lg"
            variant="indigo"
          />
        </div>
      ) : showBrief && editing ? (
        <textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          rows={14}
          className="w-full text-sm leading-relaxed rounded-xl px-4 py-3 border border-indigo-200 dark:border-indigo-800 bg-white dark:bg-slate-900"
          aria-label="AI brief text"
        />
      ) : showBrief ? (
        <div className="text-sm text-slate-700 dark:text-slate-300 whitespace-pre-wrap leading-relaxed bg-white/60 dark:bg-slate-800/40 rounded-xl px-4 py-3 border border-indigo-100 dark:border-indigo-900/50">
          {submission.ai_brief_summary}
        </div>
      ) : showError ? (
        <div className="flex items-start gap-2 text-sm text-amber-800 dark:text-amber-200 bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 rounded-xl px-4 py-3">
          <AlertCircle size={16} className="shrink-0 mt-0.5" />
          <p>
            {pollTimedOut
              ? t('submission.ai_brief_timeout')
              : submission?.ai_brief_summary || t('submission.ai_brief_empty')}
          </p>
        </div>
      ) : null}

      {showBrief && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {reviewedAt ? (
            <p className="flex items-center gap-1.5 text-xs text-emerald-700 dark:text-emerald-300">
              <CheckCircle2 size={14} />
              {reviewStage === 'author' ? 'Confirmed by ' : 'Reviewed by '}
              {reviewedByName || (reviewStage === 'author' ? 'the drafter' : 'the responsible unit')}
              {' on '}{reviewedAt}
              {wasEdited ? ' (edited)' : ''}
            </p>
          ) : (
            <p className="text-xs text-amber-700 dark:text-amber-300">
              {reviewStage === 'author'
                ? 'Not yet confirmed. This paper cannot be submitted for review until you confirm the brief.'
                : 'Not yet reviewed by the responsible unit. The Commission reads this same brief.'}
            </p>
          )}
          {canReview && !editing && (
            <>
              <button type="button" onClick={startEdit} className="btn-outline btn-sm">
                <Pencil size={14} /> Edit
              </button>
              {!reviewedAt && (
                <button type="button" onClick={confirmBrief} disabled={confirming} className="btn-primary btn-sm disabled:opacity-50">
                  <CheckCircle2 size={14} /> Confirm brief
                </button>
              )}
            </>
          )}
          {canReview && editing && (
            <>
              <button type="button" onClick={confirmBrief} disabled={confirming || !draft.trim()} className="btn-primary btn-sm disabled:opacity-50">
                <CheckCircle2 size={14} /> Save and confirm
              </button>
              <button type="button" onClick={() => setEditing(false)} className="btn-outline btn-sm">Cancel</button>
            </>
          )}
        </div>
      )}

      {generatedAt && submission?.ai_brief_processed && showBrief && (
        <p className="text-[10px] text-slate-400 mt-2 uppercase tracking-widest">
          {t('submission.ai_brief_generated', { time: generatedAt })}
        </p>
      )}
    </div>
  )
}
