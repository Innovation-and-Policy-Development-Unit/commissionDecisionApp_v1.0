import { useCallback, useEffect, useState } from 'react'
import { ShieldAlert, Loader2 } from 'lucide-react'
import api from '../../api/client'
import { useToast } from '../../context/ToastContext'

/**
 * The AI brief was refused because masking could not hide something that looks
 * like a person's name. The refusal already names the candidates and then sends
 * an administrator off to System configuration → AI Features to retype them by
 * hand; this offers the same change where the problem is.
 *
 * Candidates are ticked one by one on purpose. A candidate is often a name
 * welded to the form labels that followed it ("Norry Esau  Position Title Senior
 * Gambling Officer"), and masking that whole phrase would both mangle every
 * future brief and, because every word of a listed name is dropped from the
 * ordinary-word vocabulary, make the detector fire on far more papers. Short
 * candidates that look like a person are pre-ticked; long ones are not.
 */
const looksLikeAName = (candidate) => {
  const words = candidate.trim().split(/\s+/)
  return words.length >= 2 && words.length <= 4
}

export default function BriefMaskBlockers({ submissionId, onRegenerating }) {
  const toast = useToast()
  const [state, setState] = useState(null)
  const [chosen, setChosen] = useState(() => new Set())
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)

  const apply = useCallback((data) => {
    setState(data)
    setChosen(new Set((data.candidates || []).filter(looksLikeAName)))
  }, [])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    api.get(`/submissions/${submissionId}/ai-brief-blockers/`)
      .then((res) => { if (!cancelled) apply(res.data) })
      .catch(() => { if (!cancelled) setState(null) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [submissionId, apply])

  const toggle = (name) => setChosen((prev) => {
    const next = new Set(prev)
    if (next.has(name)) next.delete(name)
    else next.add(name)
    return next
  })

  const save = async () => {
    setSaving(true)
    try {
      const res = await api.post(`/submissions/${submissionId}/ai-brief-blockers/`, {
        names: [...chosen],
      })
      apply(res.data)
      const added = res.data.added?.length || 0
      if (res.data.regenerating) {
        toast.success(`${added} name${added === 1 ? '' : 's'} masked. Writing the brief again…`)
        onRegenerating?.()
      } else if (res.data.candidates?.length) {
        toast.info?.('Masked. Some names are still in the way — tick those too.')
      } else {
        toast.success('Masked.')
      }
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Could not add the names to the mask list.')
    } finally {
      setSaving(false)
    }
  }

  if (loading) {
    return (
      <p className="mt-3 flex items-center gap-2 text-xs text-slate-500">
        <Loader2 size={13} className="animate-spin" /> Checking what is blocking the brief…
      </p>
    )
  }
  if (!state?.candidates?.length) return null

  return (
    <div className="mt-3 rounded-xl border border-amber-200 dark:border-amber-800 bg-white/60 dark:bg-slate-800/40 px-4 py-3">
      <p className="flex items-center gap-2 text-sm font-medium text-slate-800 dark:text-slate-100">
        <ShieldAlert size={15} className="text-amber-600 shrink-0" />
        Names SCDMS could not hide
      </p>
      <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
        {state.can_add_names
          ? 'Tick the ones that are really people’s names and SCDMS will hide them from now on. Leave anything that is a form label — masking those would spoil every later brief.'
          : 'An administrator has to add these to the mask list before the brief can be written. Nothing has been sent to the AI service.'}
      </p>

      <ul className="mt-2.5 space-y-1.5">
        {state.candidates.map((name) => (
          <li key={name}>
            <label className="flex items-start gap-2 text-sm text-slate-700 dark:text-slate-200">
              <input
                type="checkbox"
                className="mt-1"
                checked={chosen.has(name)}
                disabled={!state.can_add_names || saving}
                onChange={() => toggle(name)}
              />
              <span className="font-mono text-xs leading-5 break-words">{name}</span>
              {!looksLikeAName(name) && (
                <span className="shrink-0 text-[11px] text-slate-400 mt-0.5">likely a label</span>
              )}
            </label>
          </li>
        ))}
      </ul>

      {state.can_add_names && (
        <button
          type="button"
          onClick={save}
          disabled={saving || chosen.size === 0}
          className="btn-primary btn-sm mt-3 disabled:opacity-50"
        >
          {saving && <Loader2 size={14} className="animate-spin" />}
          Mask {chosen.size || 'selected'} and write the brief again
        </button>
      )}
    </div>
  )
}
