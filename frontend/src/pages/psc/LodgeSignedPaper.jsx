import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { X } from 'lucide-react'
import PageHeader from '../../components/shared/PageHeader'
import api from '../../api/client'
import { useToast } from '../../context/ToastContext'
import { useAgendaSections } from '../../hooks/useAgendaSections'
import BaseButton from '../../components/shared/BaseButton'
import BaseInput from '../../components/shared/BaseInput'
import BaseSelect from '../../components/shared/BaseSelect'
import BaseTextarea from '../../components/shared/BaseTextarea'
import BaseMessageBar from '../../components/shared/BaseMessageBar'

const today = () => new Date().toISOString().slice(0, 10)

// A field SCDMS filled from the scan says so on its own label: the officer can
// then see at a glance which values are the machine's guess and which are
// their own.
const fromScan = (suggested, key, label) =>
  suggested[key] ? `${label} (from the scan \u2014 check it)` : label

// Scans arrive from the scanner in batches, so the picker adds to what is
// already chosen instead of replacing it. Identity is name + size + mtime:
// the same scan picked twice is the same file, two scans that happen to share
// a name are not.
const fileKey = (f) => `${f.name}:${f.size}:${f.lastModified}`

const formatSize = (bytes) => {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

const BACKLOG_REASONS = {
  no_sitting: 'No upcoming sitting is scheduled, so it is waiting in the Sitting Workspace backlog for the Secretary to place.',
  sitting_full: 'The next sitting is already at its agenda capacity, so it is waiting in the Sitting Workspace backlog for the Secretary to place.',
  not_placed: 'It is waiting in the Sitting Workspace backlog for the Secretary to place.',
}

/**
 * CSU staff (Receptionist as back-up) scan the complete package the Secretary signed
 * on paper and upload it here. The submission is created at "Forwarded to Commission"
 * and placed on the next sitting's agenda — the submission cutoff does not apply, since
 * the package was assessed and signed on paper before it ever reached SCDMS.
 * Backend: POST /submissions/lodge-signed-paper/
 */
export default function LodgeSignedPaper() {
  const navigate = useNavigate()
  const toast = useToast()
  const { sections } = useAgendaSections({ lodgeOnly: true })
  const [ministries, setMinistries] = useState([])
  const [form, setForm] = useState({
    ministry: '', agenda_category: '', title: '', paper_signed_on: today(), notes: '', is_test: false,
  })
  const [files, setFiles] = useState([])
  const [errors, setErrors] = useState({})
  const [saving, setSaving] = useState(false)
  // Reading the scan: what came back is a suggestion, so the fields it filled
  // are marked and stay editable. Nothing is filled over something typed.
  const [reading, setReading] = useState(false)
  const [readNote, setReadNote] = useState(null)
  const [suggested, setSuggested] = useState({})
  const [result, setResult] = useState(null)
  const fileInput = useRef(null)

  useEffect(() => {
    api.get('/ministries/').then(r => setMinistries(r.data)).catch(() => {})
  }, [])

  const set = (key) => (e, value) =>
    setForm(f => ({ ...f, [key]: value !== undefined ? value : e.target.value }))

  // The scan is read on the server (local OCR, nothing sent to an AI service)
  // and the empty fields are filled from it. Only the first file is read: it
  // is the main package, the rest are attachments.
  const readPackage = async (file) => {
    setReading(true)
    setReadNote(null)
    try {
      const body = new FormData()
      body.append('files', file)
      const { data } = await api.post('/submissions/read-signed-paper/', body, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      const s = data?.suggestions || {}
      const filled = {}
      setForm(prev => {
        const next = { ...prev }
        for (const key of ['ministry', 'agenda_category', 'title']) {
          if (s[key] && !String(prev[key] || '').trim()) {
            next[key] = String(s[key])
            filled[key] = true
          }
        }
        // The date defaults to today, so there is nothing to preserve.
        if (s.paper_signed_on) {
          next.paper_signed_on = s.paper_signed_on
          filled.paper_signed_on = true
        }
        return next
      })
      setSuggested(prev => ({ ...prev, ...filled }))
      const count = Object.keys(filled).length
      if (data?.error) setReadNote({ tone: 'warning', text: data.error })
      else if (count) setReadNote({ tone: 'info', text: `Filled ${count} field${count === 1 ? '' : 's'} from the scan. Check each one before lodging.` })
      else setReadNote({ tone: 'warning', text: 'The scan was read but none of the fields could be matched. Fill them in by hand.' })
    } catch {
      setReadNote({ tone: 'warning', text: 'Could not read the scan. Fill the fields in by hand.' })
    } finally {
      setReading(false)
    }
  }

  const addFiles = (e) => {
    const picked = Array.from(e.target.files || [])
    let isFirst = false
    setFiles(prev => {
      const seen = new Set(prev.map(fileKey))
      const added = picked.filter(f => !seen.has(fileKey(f)))
      isFirst = prev.length === 0 && added.length > 0
      if (isFirst) readPackage(added[0])
      return [...prev, ...added]
    })
    // Clear the input so removing a file and picking it again still fires onChange.
    if (fileInput.current) fileInput.current.value = ''
  }

  const removeFile = (key) => setFiles(prev => prev.filter(f => fileKey(f) !== key))

  const makeMain = (key) => setFiles((prev) => {
    const picked = prev.find(f => fileKey(f) === key)
    return picked ? [picked, ...prev.filter(f => fileKey(f) !== key)] : prev
  })

  const totalSize = files.reduce((n, f) => n + f.size, 0)

  const submit = async (e) => {
    e.preventDefault()
    setErrors({})
    setSaving(true)
    try {
      const body = new FormData()
      Object.entries(form).forEach(([k, v]) => body.append(k, typeof v === 'boolean' ? String(v) : v))
      files.forEach(f => body.append('files', f))
      const { data } = await api.post('/submissions/lodge-signed-paper/', body, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      setResult(data)
      toast.success(`Lodged ${data.reference_number}`)
    } catch (err) {
      const data = err.response?.data
      if (data && typeof data === 'object') {
        setErrors(Object.fromEntries(
          Object.entries(data).map(([k, v]) => [k, Array.isArray(v) ? v.join(' ') : String(v)]),
        ))
      }
      toast.error(data?.detail || 'Could not lodge the signed package.')
    } finally {
      setSaving(false)
    }
  }

  const reset = () => {
    setResult(null)
    setFiles([])
    setSuggested({})
    setReadNote(null)
    setForm(f => ({ ...f, title: '', notes: '', paper_signed_on: today() }))
  }

  if (result) {
    return (
      <div className="max-w-2xl space-y-4">
        <PageHeader title="Signed paper lodged" />
        <BaseMessageBar intent="success">
          {result.reference_number} is lodged.{' '}
          {result.is_test
            ? 'It is marked as a test and was NOT placed on any agenda.'
            : result.placed_on_agenda
            ? `It was placed on the agenda for ${result.meeting}.`
            : BACKLOG_REASONS[result.not_placed_reason] || BACKLOG_REASONS.not_placed}
        </BaseMessageBar>
        <div className="flex gap-2">
          <BaseButton onClick={reset}>Lodge another</BaseButton>
          <BaseButton variant="secondary" onClick={() => navigate(`/submissions/${result.id}`)}>View submission</BaseButton>
        </div>
      </div>
    )
  }

  return (
    <form onSubmit={submit} className="max-w-2xl space-y-4">
      <PageHeader title="Lodge signed paper submission" />
      <p className="text-sm text-slate-600 dark:text-slate-400">
        Scan the complete package after the Secretary has signed it on paper (submission, attachments,
        checklist and assessment) and upload it here. It goes straight onto the next sitting's agenda,
        whether or not that sitting's submission deadline has passed.
      </p>
      <p className="text-sm text-slate-600 dark:text-slate-400">
        Upload the scan first and SCDMS will read it and fill in what it can. The scan is read on the
        server &mdash; no part of the package is sent to an AI service. Every field it fills stays
        yours to correct.
      </p>

      {reading && (
        <BaseMessageBar intent="info">Reading the scan&hellip;</BaseMessageBar>
      )}
      {!reading && readNote && (
        <BaseMessageBar intent={readNote.tone === 'warning' ? 'warning' : 'info'}>
          {readNote.text}
        </BaseMessageBar>
      )}

      <BaseSelect
        label={fromScan(suggested, 'ministry', 'Ministry')}
        required
        placeholder="— Select ministry —"
        value={form.ministry}
        options={ministries.map(m => ({ value: m.id, label: m.name }))}
        onChange={set('ministry')}
        error={errors.ministry}
      />
      <BaseSelect
        label={fromScan(suggested, 'agenda_category', 'Agenda section')}
        required
        placeholder="— Select agenda section —"
        value={form.agenda_category}
        options={sections
          .filter(s => !s.isSpecial || s.value === 'matters_arising')
          .map(s => ({ value: s.value, label: s.label.replace(/^\d+\.\s*/, '') }))}
        onChange={set('agenda_category')}
        error={errors.agenda_category}
      />
      <BaseInput label={fromScan(suggested, 'title', 'Title')} required value={form.title} onChange={set('title')} error={errors.title} />
      <BaseInput
        label={fromScan(suggested, 'paper_signed_on', 'Date the Secretary signed')}
        type="date"
        required
        max={today()}
        value={form.paper_signed_on}
        onChange={set('paper_signed_on')}
        error={errors.paper_signed_on}
      />

      <div>
        <label htmlFor="signed-files" className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
          Scanned signed package (PDF) <span className="text-red-600">*</span>
        </label>
        <input
          id="signed-files"
          ref={fileInput}
          type="file"
          multiple
          accept=".pdf,image/*"
          onChange={addFiles}
          className="block w-full text-sm"
        />
        <p className="mt-1 text-xs text-slate-500">
          Add as many documents as the package has — choose them together or a few at a time, they add up.
          The first is the main package; the rest are stored as scanned attachments.
        </p>

        {files.length > 0 && (
          <ul className="mt-3 space-y-1.5">
            {files.map((f, idx) => {
              const key = fileKey(f)
              return (
                <li
                  key={key}
                  className="flex items-center gap-2 rounded border border-slate-200 dark:border-slate-700 px-2.5 py-1.5 text-sm"
                >
                  <span className="flex-1 truncate" title={f.name}>{f.name}</span>
                  <span className="shrink-0 text-xs text-slate-500">{formatSize(f.size)}</span>
                  {idx === 0 ? (
                    <span className="shrink-0 rounded bg-slate-100 dark:bg-slate-700 px-1.5 py-0.5 text-xs">
                      Main package
                    </span>
                  ) : (
                    <button
                      type="button"
                      onClick={() => makeMain(key)}
                      className="shrink-0 text-xs text-blue-600 hover:underline"
                    >
                      Make main
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => removeFile(key)}
                    aria-label={`Remove ${f.name}`}
                    className="shrink-0 text-slate-400 hover:text-red-600"
                  >
                    <X size={15} />
                  </button>
                </li>
              )
            })}
          </ul>
        )}
        {files.length > 0 && (
          <p className="mt-1.5 text-xs text-slate-500">
            {files.length} {files.length === 1 ? 'document' : 'documents'} attached · {formatSize(totalSize)} total
          </p>
        )}
        {errors.files && <p className="mt-1 text-xs text-red-600">{errors.files}</p>}
      </div>

      <label className="flex items-start gap-2 text-sm text-slate-700 dark:text-slate-200">
        <input
          type="checkbox"
          className="mt-0.5"
          checked={form.is_test}
          onChange={e => setForm(f => ({ ...f, is_test: e.target.checked }))}
        />
        <span>
          <strong>Test / training submission.</strong> It is kept off every agenda, so it can never reach the Commission.
        </span>
      </label>

      <BaseTextarea label="Notes (optional)" value={form.notes} onChange={set('notes')} rows={3} />

      <BaseButton type="submit" disabled={saving || files.length === 0}>
        {saving ? 'Lodging…' : 'Lodge and send to agenda'}
      </BaseButton>
    </form>
  )
}
