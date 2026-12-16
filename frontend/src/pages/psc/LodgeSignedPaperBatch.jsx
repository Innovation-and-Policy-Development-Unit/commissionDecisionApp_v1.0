import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { X, UploadCloud, CheckCircle2, AlertCircle } from 'lucide-react'
import PageHeader from '../../components/shared/PageHeader'
import api from '../../api/client'
import { useToast } from '../../context/ToastContext'
import { useAgendaSections } from '../../hooks/useAgendaSections'
import BaseButton from '../../components/shared/BaseButton'
import BaseMessageBar from '../../components/shared/BaseMessageBar'

const today = () => new Date().toISOString().slice(0, 10)
const fileKey = (f) => `${f.name}:${f.size}:${f.lastModified}`

// Read two scans at a time. One at a time is needlessly slow over a stack of
// twenty; all at once puts twenty Tesseract runs on a box that is also serving
// the site, and the antivirus on this host makes each one dearer than it looks.
const READ_CONCURRENCY = 2

const BLANK = { ministry: '', agenda_category: '', title: '', paper_signed_on: today() }

/**
 * Lodge a stack of signed paper packages in one pass.
 *
 * One PDF is one submission. The scans are read on the server (local OCR, see
 * ai/lodge_autofill), each fills its own row, the officer corrects what the
 * scan got wrong, and the whole stack lodges one paper at a time.
 *
 * Lodging reuses POST /submissions/lodge-signed-paper/ unchanged, once per
 * row, so a batch is only ever a sequence of ordinary lodgements: one paper
 * failing leaves the others lodged and keeps its own row for another try,
 * rather than rolling back work the Secretary has already done on paper.
 */
export default function LodgeSignedPaperBatch() {
  const toast = useToast()
  const { sections } = useAgendaSections({ lodgeOnly: true })
  const [ministries, setMinistries] = useState([])
  const [rows, setRows] = useState([])
  const [isTest, setIsTest] = useState(false)
  const [lodging, setLodging] = useState(false)
  const [dragging, setDragging] = useState(false)
  const fileInput = useRef(null)
  const reading = useRef(0)

  useEffect(() => {
    api.get('/ministries/').then(r => setMinistries(r.data)).catch(() => {})
  }, [])

  const patch = useCallback((key, changes) => {
    setRows(prev => prev.map(r => (r.key === key ? { ...r, ...changes } : r)))
  }, [])

  const setField = (key, field, value) => {
    setRows(prev => prev.map(r => (
      r.key === key ? { ...r, fields: { ...r.fields, [field]: value } } : r
    )))
  }

  // ── Reading ───────────────────────────────────────────────────────────────
  const readRow = useCallback(async (row) => {
    patch(row.key, { status: 'reading', pct: 0 })
    try {
      const body = new FormData()
      body.append('files', row.file)
      const { data } = await api.post('/submissions/read-signed-paper/', body, {
        headers: { 'Content-Type': 'multipart/form-data' },
        onUploadProgress: (e) => {
          if (e.total) patch(row.key, { pct: Math.round((e.loaded / e.total) * 100) })
        },
      })
      const s = data?.suggestions || {}
      const fields = { ...BLANK }
      const suggested = {}
      for (const key of ['ministry', 'agenda_category', 'title']) {
        if (s[key]) { fields[key] = String(s[key]); suggested[key] = true }
      }
      if (s.paper_signed_on) { fields.paper_signed_on = s.paper_signed_on; suggested.paper_signed_on = true }
      patch(row.key, { status: 'ready', pct: 100, fields, suggested, note: data?.error || null })
    } catch {
      // A scan that cannot be read is not a failed row: the officer can still
      // type the four fields and lodge it.
      patch(row.key, {
        status: 'ready', pct: 100, fields: { ...BLANK }, suggested: {},
        note: 'Could not read this scan. Fill the fields in by hand.',
      })
    }
  }, [patch])

  // Pull queued rows through the reader, never more than READ_CONCURRENCY at once.
  useEffect(() => {
    const queued = rows.filter(r => r.status === 'queued')
    if (!queued.length) return
    const free = READ_CONCURRENCY - reading.current
    if (free <= 0) return
    queued.slice(0, free).forEach((row) => {
      reading.current += 1
      patch(row.key, { status: 'reading' })
      readRow(row).finally(() => { reading.current -= 1 })
    })
  }, [rows, readRow, patch])

  // ── Picking files ─────────────────────────────────────────────────────────
  const addFiles = (picked) => {
    if (!picked.length) return
    setRows((prev) => {
      const seen = new Set(prev.map(r => r.key))
      const added = picked
        .filter(f => !seen.has(fileKey(f)))
        .map(f => ({
          key: fileKey(f), file: f, status: 'queued', pct: 0,
          fields: { ...BLANK }, suggested: {}, note: null,
          reference: null, error: null,
        }))
      return [...prev, ...added]
    })
  }

  const onPick = (e) => {
    addFiles(Array.from(e.target.files || []))
    if (fileInput.current) fileInput.current.value = ''
  }

  const onDrop = (e) => {
    e.preventDefault()
    setDragging(false)
    addFiles(Array.from(e.dataTransfer?.files || []))
  }

  const removeRow = (key) => setRows(prev => prev.filter(r => r.key !== key))

  // ── Lodging ───────────────────────────────────────────────────────────────
  const isComplete = (r) => (
    r.fields.ministry && r.fields.agenda_category
    && String(r.fields.title || '').trim() && r.fields.paper_signed_on
  )

  const pending = rows.filter(r => r.status === 'ready' || r.status === 'error')
  const ready = pending.filter(isComplete)
  const incomplete = pending.filter(r => !isComplete(r))
  const lodged = rows.filter(r => r.status === 'done')
  const stillReading = rows.some(r => r.status === 'queued' || r.status === 'reading')

  const lodgeAll = async () => {
    setLodging(true)
    let ok = 0
    let failed = 0
    // One at a time: each lodgement places an item on an agenda, and a stack
    // landing in a predictable order is worth more than finishing sooner.
    for (const row of ready) {
      patch(row.key, { status: 'lodging', pct: 0, error: null })
      try {
        const body = new FormData()
        Object.entries(row.fields).forEach(([k, v]) => body.append(k, v))
        body.append('is_test', String(isTest))
        body.append('files', row.file)
        const { data } = await api.post('/submissions/lodge-signed-paper/', body, {
          headers: { 'Content-Type': 'multipart/form-data' },
          onUploadProgress: (e) => {
            if (e.total) patch(row.key, { pct: Math.round((e.loaded / e.total) * 100) })
          },
        })
        patch(row.key, { status: 'done', pct: 100, reference: data?.reference_number || '—' })
        ok += 1
      } catch (err) {
        const data = err.response?.data
        const msg = data && typeof data === 'object'
          ? Object.entries(data).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(' ') : v}`).join('; ')
          : (data?.detail || 'Could not lodge this package.')
        patch(row.key, { status: 'error', error: msg })
        failed += 1
      }
    }
    setLodging(false)
    if (ok) toast.success(`Lodged ${ok} package${ok === 1 ? '' : 's'}`)
    if (failed) toast.error(`${failed} could not be lodged — see the rows marked in red.`)
  }

  const sectionOptions = sections
    .filter(s => !s.isSpecial || s.value === 'matters_arising')
    .map(s => ({ value: s.value, label: s.label.replace(/^\d+\.\s*/, '') }))

  const cell = 'w-full rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-2 py-1.5 text-sm'

  return (
    <div className="max-w-6xl space-y-4">
      <PageHeader title="Lodge signed papers (batch)" />
      <p className="text-sm text-slate-600 dark:text-slate-400">
        Drop a stack of scanned, Secretary-signed packages here. Each PDF is read on the server and
        becomes one submission &mdash; no part of a package is sent to an AI service. Check what the
        scans filled in, correct anything wrong, then lodge the lot.
        {' '}For a package made of several separate files, use the{' '}
        <Link to="/submissions/lodge-paper" className="text-primary-600 underline">single lodge form</Link>.
      </p>

      <div
        onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`rounded-xl border-2 border-dashed p-8 text-center transition-colors ${
          dragging
            ? 'border-primary-500 bg-primary-50 dark:bg-primary-900/20'
            : 'border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800/40'
        }`}
      >
        <UploadCloud className="mx-auto mb-2 text-slate-400" size={32} />
        <p className="text-sm text-slate-600 dark:text-slate-300">
          Drag scanned packages here, or{' '}
          <button
            type="button"
            onClick={() => fileInput.current?.click()}
            className="text-primary-600 underline"
          >
            choose files
          </button>
          .
        </p>
        <p className="mt-1 text-xs text-slate-500">One PDF per signed package.</p>
        <input
          ref={fileInput}
          type="file"
          multiple
          accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff,.webp"
          onChange={onPick}
          className="hidden"
        />
      </div>

      {rows.length > 0 && (
        <>
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <span className="text-slate-600 dark:text-slate-300">
              {rows.length} package{rows.length === 1 ? '' : 's'}
              {stillReading && ' — reading…'}
              {lodged.length > 0 && ` — ${lodged.length} lodged`}
            </span>
            <label className="flex items-center gap-2 text-slate-600 dark:text-slate-300">
              <input type="checkbox" checked={isTest} onChange={e => setIsTest(e.target.checked)} />
              Test / training &mdash; kept off every agenda
            </label>
          </div>

          {incomplete.length > 0 && (
            <BaseMessageBar intent="warning">
              {incomplete.length} package{incomplete.length === 1 ? ' is' : 's are'} missing a required
              field. Fill them in, or remove them, before lodging.
            </BaseMessageBar>
          )}

          <div className="overflow-x-auto rounded-xl border bg-white dark:bg-slate-800/40">
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase text-slate-500 border-b">
                <tr>
                  <th className="p-2 w-56">File</th>
                  <th className="p-2 w-48">Ministry</th>
                  <th className="p-2 w-48">Agenda section</th>
                  <th className="p-2">Title</th>
                  <th className="p-2 w-36">Signed</th>
                  <th className="p-2 w-10"></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.key} className={`border-b last:border-0 align-top ${
                    r.status === 'error' ? 'bg-red-50 dark:bg-red-900/10' : ''
                  }`}>
                    <td className="p-2">
                      <div className="truncate font-medium" title={r.file.name}>{r.file.name}</div>
                      {(r.status === 'reading' || r.status === 'lodging') && (
                        <div className="mt-1">
                          <div className="h-1.5 w-full rounded bg-slate-200 dark:bg-slate-700">
                            <div
                              className="h-1.5 rounded bg-primary-500 transition-all"
                              style={{ width: `${r.pct}%` }}
                            />
                          </div>
                          <span className="text-xs text-slate-500">
                            {r.status === 'reading' ? 'Reading' : 'Lodging'} {r.pct}%
                          </span>
                        </div>
                      )}
                      {r.status === 'queued' && <span className="text-xs text-slate-500">Queued</span>}
                      {r.status === 'done' && (
                        <span className="flex items-center gap-1 text-xs text-green-700 dark:text-green-400">
                          <CheckCircle2 size={14} /> {r.reference}
                        </span>
                      )}
                      {r.note && <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">{r.note}</p>}
                      {r.error && (
                        <p className="mt-1 flex items-start gap-1 text-xs text-red-700 dark:text-red-400">
                          <AlertCircle size={14} className="mt-px shrink-0" /> {r.error}
                        </p>
                      )}
                    </td>
                    <td className="p-2">
                      <select
                        className={cell}
                        value={r.fields.ministry}
                        disabled={r.status === 'done'}
                        onChange={e => setField(r.key, 'ministry', e.target.value)}
                      >
                        <option value="">— Select —</option>
                        {ministries.map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
                      </select>
                      {r.suggested.ministry && <span className="text-xs text-slate-500">from the scan</span>}
                    </td>
                    <td className="p-2">
                      <select
                        className={cell}
                        value={r.fields.agenda_category}
                        disabled={r.status === 'done'}
                        onChange={e => setField(r.key, 'agenda_category', e.target.value)}
                      >
                        <option value="">— Select —</option>
                        {sectionOptions.map(s => <option key={s.value} value={s.value}>{s.label}</option>)}
                      </select>
                      {r.suggested.agenda_category && <span className="text-xs text-slate-500">from the scan</span>}
                    </td>
                    <td className="p-2">
                      <input
                        className={cell}
                        value={r.fields.title}
                        disabled={r.status === 'done'}
                        placeholder="Title of the submission"
                        onChange={e => setField(r.key, 'title', e.target.value)}
                      />
                      {r.suggested.title && <span className="text-xs text-slate-500">from the scan</span>}
                    </td>
                    <td className="p-2">
                      <input
                        type="date"
                        className={cell}
                        value={r.fields.paper_signed_on}
                        disabled={r.status === 'done'}
                        onChange={e => setField(r.key, 'paper_signed_on', e.target.value)}
                      />
                      {r.suggested.paper_signed_on && <span className="text-xs text-slate-500">from the scan</span>}
                    </td>
                    <td className="p-2">
                      {r.status !== 'done' && (
                        <button
                          type="button"
                          onClick={() => removeRow(r.key)}
                          className="text-slate-400 hover:text-red-600"
                          aria-label={`Remove ${r.file.name}`}
                        >
                          <X size={16} />
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex items-center gap-3">
            <BaseButton
              onClick={lodgeAll}
              disabled={lodging || stillReading || ready.length === 0}
            >
              {lodging
                ? 'Lodging…'
                : `Lodge ${ready.length} package${ready.length === 1 ? '' : 's'}`}
            </BaseButton>
            {stillReading && <span className="text-sm text-slate-500">Waiting for the scans to be read.</span>}
          </div>
        </>
      )}
    </div>
  )
}
