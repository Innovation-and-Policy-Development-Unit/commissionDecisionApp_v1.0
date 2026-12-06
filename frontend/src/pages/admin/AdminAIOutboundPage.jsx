import { Fragment, useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ChevronDown, ChevronRight, Eye, RefreshCw, ShieldAlert, ShieldCheck } from 'lucide-react'
import BaseButton from '../../components/shared/BaseButton'
import api from '../../api/client'
import { useAuth } from '../../context/AuthContext'
import { userCanManageRoles } from '../../utils/adminAccess'

const TOKEN_RE = /(\[(?:PERSON|EMAIL|PHONE|ID|DOB|ACCOUNT|ADDRESS)_\d+\])/g

const EXAMPLE = `Submission for acting appointment — Ministry of Health

Mr Kalo Bebe (kalo.bebe@health.gov.vu, +678 776 1234), Senior Policy Officer, is recommended to act as Director while the Director is on leave.
DOB: 14/03/1985. VNPF No 123456. Employee No: E-2231.
Address: Freswota 5, Port Vila. He comes from Lamap village.
Recommended by: Jean-Pierre Molisa. Signed by J.K. Taue.

The Ministry asks the Commission to approve the acting appointment from 1 January 2027 for three months.`

const STATUS_STYLE = {
  sent: 'bg-sky-100 text-sky-800 dark:bg-sky-900/40 dark:text-sky-200',
  dry_run: 'bg-violet-100 text-violet-800 dark:bg-violet-900/40 dark:text-violet-200',
  blocked: 'bg-rose-100 text-rose-800 dark:bg-rose-900/40 dark:text-rose-200',
  failed: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200',
}
const STATUS_LABEL = {
  sent: 'Sent',
  dry_run: 'Dry run — not sent',
  blocked: 'Blocked — not sent',
  failed: 'Sent — provider error',
}

function escapeRegExp(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/** Text with the tokens SCDMS put in highlighted. */
function SentText({ text }) {
  if (!text) return <span className="text-slate-400 italic">(empty)</span>
  // split() with a capture group puts the tokens at the odd positions.
  return text.split(TOKEN_RE).map((part, i) =>
    i % 2 === 1
      ? <mark key={i} className="rounded px-0.5 bg-emerald-100 text-emerald-900 dark:bg-emerald-900/50 dark:text-emerald-100 font-semibold">{part}</mark>
      : <Fragment key={i}>{part}</Fragment>,
  )
}

/** Original text with the parts that never leave SCDMS highlighted. */
function OriginalText({ text, tokens, leftovers }) {
  const hidden = (tokens || []).map(t => t.original).filter(Boolean)
  const flagged = leftovers || []
  const all = [...hidden, ...flagged].sort((a, b) => b.length - a.length)
  if (!all.length) return <>{text}</>
  const re = new RegExp(`(${all.map(escapeRegExp).join('|')})`, 'gi')
  return text.split(re).map((part, i) => {
    const lower = part.toLowerCase()
    if (flagged.some(f => f.toLowerCase() === lower)) {
      return <mark key={i} className="rounded px-0.5 bg-rose-200 text-rose-900 dark:bg-rose-900/60 dark:text-rose-100 font-semibold">{part}</mark>
    }
    if (hidden.some(h => h.toLowerCase() === lower)) {
      return <mark key={i} className="rounded px-0.5 bg-amber-100 text-amber-900 dark:bg-amber-900/50 dark:text-amber-100">{part}</mark>
    }
    return <Fragment key={i}>{part}</Fragment>
  })
}

function Pill({ on, label }) {
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium ${on ? 'bg-emerald-50 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-200' : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'}`}>
      {on ? <ShieldCheck size={12} /> : <ShieldAlert size={12} />} {label}: {on ? 'on' : 'off'}
    </span>
  )
}

function CountChips({ counts }) {
  const entries = Object.entries(counts || {})
  if (!entries.length) return <span className="text-slate-400">—</span>
  return (
    <span className="flex flex-wrap gap-1">
      {entries.map(([k, v]) => (
        <span key={k} className="rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 text-[11px] font-mono">{k.toLowerCase()} × {v}</span>
      ))}
    </span>
  )
}

function Preview() {
  const [text, setText] = useState(EXAMPLE)
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const run = async () => {
    setBusy(true)
    setError('')
    try {
      const res = await api.post('/ai-outbound/preview/', { text })
      setResult(res.data)
    } catch (e) {
      setError(e?.response?.data?.detail || 'Could not build the preview.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="rounded-2xl border bg-white dark:bg-slate-800/40 p-5 space-y-4">
      <div>
        <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-100">Try it: what would leave SCDMS?</h2>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Paste any text from a case. SCDMS shows exactly what it would send to the AI service, using the same rules as every
          AI feature. Nothing is sent or stored.
        </p>
      </div>
      <textarea
        className="input w-full font-mono text-sm"
        rows={8}
        value={text}
        onChange={e => setText(e.target.value)}
        aria-label="Text to preview"
      />
      <div className="flex flex-wrap gap-2">
        <BaseButton onClick={run} disabled={busy || !text.trim()} icon={<Eye size={15} />}>
          {busy ? 'Checking…' : 'Show what would be sent'}
        </BaseButton>
        <BaseButton variant="outline" onClick={() => { setText(EXAMPLE); setResult(null) }}>Load example</BaseButton>
      </div>
      {error && <p className="text-sm text-rose-600">{error}</p>}

      {result && (
        <div className="space-y-3">
          {result.blocked ? (
            <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800 dark:border-rose-800/50 dark:bg-rose-900/20 dark:text-rose-200">
              <ShieldAlert size={16} className="mt-0.5 shrink-0" />
              <span><strong>This would not be sent.</strong> {result.reason}</span>
            </div>
          ) : (
            <div className="flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800 dark:border-emerald-800/50 dark:bg-emerald-900/20 dark:text-emerald-200">
              <ShieldCheck size={16} className="mt-0.5 shrink-0" />
              <span>{result.tokens.length} personal detail{result.tokens.length === 1 ? '' : 's'} replaced before sending. The real values stay on this server and are put back only in the reply shown to the officer.</span>
            </div>
          )}
          <div className="grid gap-3 lg:grid-cols-2">
            <div className="rounded-xl border p-3">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-2">Stays on the government server</p>
              <pre className="whitespace-pre-wrap break-words text-sm font-sans leading-relaxed">
                <OriginalText text={result.original} tokens={result.tokens} leftovers={result.possible_names} />
              </pre>
            </div>
            <div className="rounded-xl border p-3">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-2">
                {result.blocked ? 'Would be sent (but is refused)' : 'Sent to the AI service'}
              </p>
              <pre className="whitespace-pre-wrap break-words text-sm font-sans leading-relaxed">
                <SentText text={result.masked} />
              </pre>
            </div>
          </div>
          {result.tokens.length > 0 && (
            <details className="text-sm">
              <summary className="cursor-pointer text-slate-600 dark:text-slate-300">What each token stands for (kept on this server only)</summary>
              <table className="mt-2 text-sm">
                <tbody>
                  {result.tokens.map(t => (
                    <tr key={t.token}>
                      <td className="pr-4 font-mono text-emerald-700 dark:text-emerald-300">{t.token}</td>
                      <td>{t.original}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          )}
        </div>
      )}
    </section>
  )
}

function LogRow({ row }) {
  const [open, setOpen] = useState(false)
  const [detail, setDetail] = useState(null)

  const toggle = async () => {
    const next = !open
    setOpen(next)
    if (next && !detail) {
      try {
        const res = await api.get(`/ai-outbound/${row.id}/`)
        setDetail(res.data)
      } catch {
        setDetail({ error: true })
      }
    }
  }

  return (
    <>
      <tr className="border-t hover:bg-slate-50 dark:hover:bg-slate-800/40 cursor-pointer" onClick={toggle}>
        <td className="py-2 pl-3 pr-2 align-top">{open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</td>
        <td className="py-2 pr-3 align-top whitespace-nowrap">{new Date(row.created_at).toLocaleString()}</td>
        <td className="py-2 pr-3 align-top font-mono text-xs">{row.feature || '—'}</td>
        <td className="py-2 pr-3 align-top">
          <span className={`rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap ${STATUS_STYLE[row.status] || ''}`}>{STATUS_LABEL[row.status] || row.status}</span>
        </td>
        <td className="py-2 pr-3 align-top"><CountChips counts={row.masked_counts} /></td>
      </tr>
      {open && (
        <tr className="bg-slate-50/60 dark:bg-slate-900/30">
          <td />
          <td colSpan={4} className="py-3 pr-3 space-y-3 text-sm">
            {row.reason && <p className="text-rose-700 dark:text-rose-300">{row.reason}</p>}
            {!detail && <p className="text-slate-400">Loading…</p>}
            {detail?.error && <p className="text-rose-600">Could not load this record.</p>}
            {detail && !detail.error && (
              <>
                {detail.images_count > 0 && <p className="text-amber-700">{detail.images_count} document image(s) were attached.</p>}
                {[['Instructions sent', detail.system_text], ['Content sent', detail.user_text], ['Reply received (before names were put back)', detail.reply_text]]
                  .filter(([, v]) => v)
                  .map(([label, value]) => (
                    <div key={label}>
                      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1">{label}</p>
                      <pre className="whitespace-pre-wrap break-words rounded-lg border bg-white dark:bg-slate-900 p-3 font-sans leading-relaxed max-h-96 overflow-auto">
                        <SentText text={value} />
                      </pre>
                    </div>
                  ))}
                {!detail.system_text && !detail.user_text && !row.reason && <p className="text-slate-400">Nothing was recorded for this request.</p>}
              </>
            )}
          </td>
        </tr>
      )}
    </>
  )
}

export default function AdminAIOutboundPage() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [statusFilter, setStatusFilter] = useState('')

  const fetchLog = useCallback(async () => {
    setLoading(true)
    try {
      const res = await api.get('/ai-outbound/', { params: statusFilter ? { status: statusFilter } : {} })
      setData(res.data)
    } catch {
      setData({ results: [], count: 0, settings: null })
    } finally {
      setLoading(false)
    }
  }, [statusFilter])

  useEffect(() => { fetchLog() }, [fetchLog])

  useEffect(() => {
    if (user && !userCanManageRoles(user)) navigate('/', { replace: true })
  }, [user, navigate])

  const s = data?.settings
  const rows = useMemo(() => data?.results || [], [data])

  if (!user || !userCanManageRoles(user)) return null

  return (
    <div className="p-6 space-y-6 max-w-7xl mx-auto">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 dark:text-slate-100">AI outbound log</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5 max-w-3xl">
            Every request SCDMS makes to the external AI service, exactly as it left the server: names and personal
            details already replaced with tokens. Requests that were refused are listed too, with the reason.
          </p>
        </div>
        <BaseButton variant="outline" size="icon" iconOnly onClick={fetchLog} disabled={loading} aria-label="Refresh" icon={<RefreshCw size={15} className={loading ? 'animate-spin' : ''} />} />
      </div>

      {s && (
        <div className="flex flex-wrap gap-2">
          <Pill on={s.masking} label="Mask personal details" />
          <Pill on={s.block_unmasked_names} label="Block names that can't be hidden" />
          <Pill on={s.block_sensitive_cases} label="Keep discipline / health / medical cases out" />
          <Pill on={!s.send_images} label="Keep document images out" />
          {s.dry_run && (
            <span className="inline-flex items-center rounded-full px-2.5 py-1 text-xs font-medium bg-violet-100 text-violet-800 dark:bg-violet-900/40 dark:text-violet-200">
              Dry run: AI features run, nothing is sent
            </span>
          )}
        </div>
      )}

      <Preview />

      <section className="rounded-2xl border bg-white dark:bg-slate-800/40">
        <div className="flex flex-wrap items-center justify-between gap-3 p-4">
          <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-100">Requests ({data?.count ?? 0})</h2>
          <select className="input text-sm w-full sm:w-56" value={statusFilter} onChange={e => setStatusFilter(e.target.value)} aria-label="Filter by status">
            <option value="">All requests</option>
            <option value="sent">Sent</option>
            <option value="dry_run">Dry run</option>
            <option value="blocked">Blocked</option>
            <option value="failed">Provider error</option>
          </select>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="py-2 pl-3 w-6" />
                <th className="py-2 pr-3">When</th>
                <th className="py-2 pr-3">Feature</th>
                <th className="py-2 pr-3">Result</th>
                <th className="py-2 pr-3">Hidden</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(row => <LogRow key={row.id} row={row} />)}
              {!loading && rows.length === 0 && (
                <tr><td colSpan={5} className="py-8 text-center text-slate-400">No AI requests recorded yet.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
