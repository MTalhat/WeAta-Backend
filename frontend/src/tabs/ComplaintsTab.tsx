import React, { useEffect, useState } from 'react'
import UploadNotice from '../components/UploadNotice'
import { AlertTriangle, Camera, ChevronDown, Eye, Loader2, RotateCcw, Shield, Sparkles, X } from 'lucide-react'
import { apiJson, BUILDINGS, compressImage, timeAgo } from '../api'

const URL_BASE = '/api/complaints'
const USER_KEY = 'weata-user-id'
let memoryId = ''

/** Temporary identity until the shared login exists: a random id kept in this browser. */
function userId(): string {
  try {
    const saved = localStorage.getItem(USER_KEY)
    if (saved) return saved
  } catch {
    // storage blocked: the id lives until reload
  }
  if (!memoryId) {
    // crypto.randomUUID is missing on plain http, getRandomValues is not
    memoryId = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join('')
    try {
      localStorage.setItem(USER_KEY, memoryId)
    } catch {
      // same as above
    }
  }
  return memoryId
}

const asMe = () => ({ 'X-User-Id': userId() })

function errorText(e: any): string {
  try {
    const detail = JSON.parse(e.message).detail
    if (typeof detail === 'string') return detail
  } catch {
    // plain message from apiJson
  }
  return e instanceof Error && e.message ? e.message : 'Could not reach the server. Please try again.'
}

const STATUS: Record<string, { label: string; style: string }> = {
  open: { label: 'Received', style: 'bg-sky-500/20 text-sky-300 border-sky-500/30' },
  assigned: { label: 'In progress', style: 'bg-amber-500/20 text-amber-300 border-amber-500/30' },
  resolved: { label: 'Resolved', style: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/30' },
}

const LEVELS: Record<string, { label: string; range: string; style: string }> = {
  critical: { label: 'Critical', range: '9–10', style: 'bg-rose-500/20 text-rose-300 border-rose-500/30' },
  high: { label: 'High', range: '6–8', style: 'bg-orange-500/20 text-orange-300 border-orange-500/30' },
  medium: { label: 'Medium', range: '4–5', style: 'bg-amber-500/20 text-amber-300 border-amber-500/30' },
  low: { label: 'Low', range: '1–3', style: 'bg-sky-500/20 text-sky-300 border-sky-500/30' },
}

function Priority({ of }: { of: any }) {
  const level = LEVELS[of.priority_level]
  return <span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full border ${level.style}`}>Priority {of.priority}/10 · {level.label}</span>
}

const field = 'w-full min-w-0 rounded-xl bg-slate-900 border border-slate-700 px-3 py-2.5 text-base sm:text-sm'

export default function ComplaintsTab() {
  const [mode, setMode] = useState<'student' | 'ops'>('student')
  const [error, setError] = useState<string | null>(null)

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Campus Reports</h1>
          <p className="text-xs text-slate-400">
            {mode === 'student' ? 'Only you see your reports. AI routes them to the right team.' : 'All issues, grouped and sorted by urgency.'}
          </p>
        </div>
        <div className="flex bg-slate-900 p-1 rounded-xl border border-slate-800 text-xs">
          <button onClick={() => { setMode('student'); setError(null) }} className={`px-3 py-2 rounded-lg font-medium ${mode === 'student' ? 'bg-slate-700 text-white' : 'text-slate-400'}`}>
            My Reports
          </button>
          <button onClick={() => { setMode('ops'); setError(null) }} className={`px-3 py-2 rounded-lg font-medium flex items-center gap-1 ${mode === 'ops' ? 'bg-rose-500/25 text-rose-200' : 'text-slate-400'}`}>
            <Shield className="w-3.5 h-3.5" /> Dean / Ops
          </button>
        </div>
      </div>

      {error && <div role="alert" className="text-xs text-rose-200 bg-rose-500/10 border border-rose-500/30 rounded-xl px-3 py-2">{error}</div>}
      {mode === 'student' ? <StudentView setError={setError} /> : <OpsView setError={setError} />}
    </div>
  )
}

type ViewProps = { setError: (text: string | null) => void }

function StudentView({ setError }: ViewProps) {
  const [reports, setReports] = useState<any[] | null>(null)
  const [detail, setDetail] = useState<any>(null)
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const [building, setBuilding] = useState(BUILDINGS[0])
  const [loc, setLoc] = useState('')
  const [note, setNote] = useState('')
  const [sending, setSending] = useState(false)
  const [sent, setSent] = useState<string | null>(null)

  const load = async () => {
    const data = await apiJson(`${URL_BASE}/mine`, { headers: asMe() })
    setReports(data.reports)
  }

  useEffect(() => {
    load().catch((e) => setError(errorText(e)))
    const timer = setInterval(() => load().catch(() => {}), 10000)
    return () => clearInterval(timer)
  }, [])

  const pick = (f: File | null) => {
    if (preview) URL.revokeObjectURL(preview)
    setFile(f)
    setPreview(f ? URL.createObjectURL(f) : null)
  }

  const submit = async () => {
    setSending(true)
    setError(null)
    setSent(null)
    try {
      const fd = new FormData()
      if (file) fd.append('image', await compressImage(file, 768))
      fd.append('building', building)
      fd.append('location_text', loc.trim() || 'Not specified')
      fd.append('note', note)
      const res = await fetch(`${URL_BASE}/snap`, { method: 'POST', body: fd, headers: asMe() })
      if (!res.ok) throw new Error(await res.text())
      const { report } = await res.json()
      setSent(`Report sent: ${report.title} (priority ${report.priority}/10)`)
      pick(null)
      setNote('')
      await load().catch(() => {})
    } catch (e) {
      setError(errorText(e))
    } finally {
      setSending(false)
    }
  }

  const toggle = async (id: number) => {
    if (detail?.id === id) return setDetail(null)
    try {
      setDetail((await apiJson(`${URL_BASE}/mine/${id}`, { headers: asMe() })).report)
      setError(null)
    } catch (e) {
      setError(errorText(e))
    }
  }

  const reopen = async (id: number) => {
    try {
      setDetail((await apiJson(`${URL_BASE}/mine/${id}/reopen`, { method: 'POST', headers: asMe() })).report)
      setError(null)
      await load()
    } catch (e) {
      setError(errorText(e))
    }
  }

  return (
    <>
      <div className="card-glass rounded-2xl p-4 space-y-3">
        <UploadNotice />
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div className="relative">
            <label className="h-full min-h-28 flex flex-col items-center justify-center border-2 border-dashed border-slate-700 hover:border-rose-400/50 rounded-2xl p-4 cursor-pointer bg-slate-900/50">
              {preview ? (
                <img src={preview} alt="Selected photo" className="max-h-40 rounded-xl object-contain" />
              ) : (
                <>
                  <Camera className="w-6 h-6 text-rose-300 mb-1" />
                  <span className="text-xs text-slate-300">Add a photo (required)</span>
                </>
              )}
              <input type="file" accept="image/*" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) pick(f) }} />
            </label>
            {preview && (
              <button onClick={() => pick(null)} aria-label="Remove photo" className="absolute top-2 right-2 p-2 rounded-full bg-slate-950/80 text-slate-200">
                <X className="w-4 h-4" />
              </button>
            )}
          </div>
          <div className="sm:col-span-2 space-y-2">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <select aria-label="Building" value={building} onChange={(e) => setBuilding(e.target.value)} className={field}>
                {BUILDINGS.map((b) => <option key={b}>{b}</option>)}
              </select>
              <input aria-label="Exact spot" value={loc} maxLength={120} onChange={(e) => setLoc(e.target.value)} placeholder="Exact spot, e.g. 2nd floor" className={field} />
            </div>
            <textarea aria-label="Description" value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} rows={3} placeholder="What is wrong?" className={field} />
            <button onClick={submit} disabled={sending || !file} className="w-full py-3 rounded-xl bg-rose-500 hover:bg-rose-400 disabled:opacity-40 text-slate-950 font-semibold text-sm flex items-center justify-center gap-2">
              {sending ? <><Loader2 className="w-4 h-4 animate-spin" /> Sending…</> : 'Send Report'}
            </button>
            <p className="text-[11px] text-slate-500">Açıklaman da fotoğrafla birlikte incelenir. Kişisel bilgi yazma.</p>
          </div>
        </div>
        {sent && <div role="status" className="text-xs text-emerald-200 bg-emerald-500/10 border border-emerald-500/30 rounded-xl px-3 py-2">{sent}</div>}
      </div>

      <div className="space-y-2.5">
        {reports?.length === 0 && <p className="text-sm text-slate-400 text-center py-6">You have not sent a report yet.</p>}
        {reports?.map((r) => {
          const open = detail?.id === r.id
          const status = STATUS[r.status]
          return (
            <div key={r.id} className="card-glass rounded-2xl p-4">
              <button onClick={() => toggle(r.id)} aria-expanded={open} className="w-full flex gap-3 text-left">
                {r.image_path && <img src={r.image_path} alt="" className="w-16 h-16 rounded-xl object-cover shrink-0 border border-slate-700" />}
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full border ${status.style}`}>{status.label}</span>
                    <Priority of={r} />
                    <span className="text-[11px] text-slate-500">{timeAgo(r.created_at)}</span>
                  </div>
                  <h3 className="text-sm font-semibold text-white break-words">{r.title}</h3>
                  <p className="text-[11px] text-slate-500 break-words">{r.building} · {r.location_text}</p>
                </div>
                <ChevronDown className={`w-4 h-4 shrink-0 text-slate-500 transition ${open ? 'rotate-180' : ''}`} />
              </button>
              {open && (
                <div className="mt-3 pt-3 border-t border-slate-800 space-y-3">
                  {r.note && <p className="text-sm text-slate-300 whitespace-pre-wrap break-words">{r.note}</p>}
                  <ol className="space-y-2">
                    {detail.history.map((h: any, i: number) => (
                      <li key={i} className="text-xs text-slate-300">
                        <span className="font-semibold">{h.status === 'open' && i > 0 ? 'Reopened' : STATUS[h.status].label}</span>
                        <span className="text-slate-500"> · {timeAgo(h.created_at)}</span>
                        {h.note && <p className="text-slate-400 break-words">{h.note}</p>}
                      </li>
                    ))}
                  </ol>
                  {r.status === 'resolved' && (
                    <button onClick={() => reopen(r.id)} className="w-full sm:w-auto px-4 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-sm font-medium text-slate-100 flex items-center justify-center gap-2">
                      <RotateCcw className="w-4 h-4" /> Still a problem
                    </button>
                  )}
                </div>
              )}
            </div>
          )
        })}
      </div>
    </>
  )
}

function OpsView({ setError }: ViewProps) {
  const [items, setItems] = useState<any[]>([])
  const [briefing, setBriefing] = useState<string | null>(null)
  const [drafting, setDrafting] = useState(false)

  const load = async () => setItems((await apiJson(URL_BASE)).complaints)

  useEffect(() => {
    load().catch((e) => setError(errorText(e)))
    const timer = setInterval(() => load().catch(() => {}), 10000)
    return () => clearInterval(timer)
  }, [])

  const setStatus = async (id: number, status: string) => {
    try {
      await apiJson(`${URL_BASE}/${id}`, { method: 'PATCH', body: JSON.stringify({ status }) })
      setError(null)
      await load()
    } catch (e) {
      setError(errorText(e))
    }
  }

  const runBriefing = async () => {
    setDrafting(true)
    try {
      setBriefing((await apiJson(`${URL_BASE}/briefing`, { method: 'POST' })).briefing)
      setError(null)
    } catch (e) {
      setError(errorText(e))
    } finally {
      setDrafting(false)
    }
  }

  const sections = [
    ...Object.entries(LEVELS).map(([key, l]) => ({ title: `${l.label} (${l.range})`, items: items.filter((c) => c.status !== 'resolved' && c.priority_level === key) })),
    { title: 'Resolved', items: items.filter((c) => c.status === 'resolved') },
  ].filter((s) => s.items.length > 0)

  return (
    <>
      <div className="card-glass rounded-2xl p-4 space-y-3 border border-rose-500/30">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-sm font-semibold text-white">Dean &amp; Facilities Dispatch Briefing</div>
          <button onClick={runBriefing} disabled={drafting} className="px-4 py-2 rounded-xl bg-rose-500 hover:bg-rose-400 text-slate-950 font-semibold text-xs flex items-center gap-1.5">
            {drafting ? <><Loader2 className="w-3.5 h-3.5 animate-spin" /> Drafting…</> : <><Sparkles className="w-3.5 h-3.5" /> Generate AI Briefing</>}
          </button>
        </div>
        {briefing && <p className="text-xs text-slate-200 whitespace-pre-wrap leading-relaxed bg-slate-900/90 border border-slate-800 rounded-xl p-3">{briefing}</p>}
      </div>

      {sections.map((s) => (
      <section key={s.title} className="space-y-2.5">
        <h2 className="text-sm font-semibold text-slate-200">{s.title} · {s.items.length}</h2>
        {s.items.map((c) => (
          <div key={c.id} className="card-glass rounded-2xl p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex gap-3 min-w-0">
              {c.image_path && <img src={c.image_path} alt="" className="w-16 h-16 rounded-xl object-cover shrink-0 border border-slate-700" />}
              <div className="space-y-1 min-w-0">
                <div className="flex flex-wrap items-center gap-1.5">
                  <Priority of={c} />
                  <span className="text-[10px] uppercase px-2 py-0.5 rounded-full bg-slate-800 text-slate-300">{c.category}</span>
                  <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-800 text-amber-300">{c.report_count} reports</span>
                  {!!c.needs_review && (
                    <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-violet-500/20 text-violet-200 flex items-center gap-1"><Eye className="w-3 h-3" /> Needs review</span>
                  )}
                  <span className="text-[10px] text-slate-500">{timeAgo(c.created_at)}</span>
                </div>
                <h3 className="text-sm font-semibold text-white flex items-center gap-1.5">
                  {c.priority_level === 'critical' && <AlertTriangle className="w-3.5 h-3.5 shrink-0 text-rose-400" />} {c.title}
                </h3>
                <p className="text-xs text-slate-400 break-words">{c.summary}</p>
                <p className="text-[11px] text-slate-500">{c.building} · {c.location_text} → Team: <span className="text-slate-300">{c.suggested_team}</span></p>
              </div>
            </div>
            <select aria-label={`Status of ${c.title}`} value={c.status} onChange={(e) => setStatus(c.id, e.target.value)} className="shrink-0 rounded-xl bg-slate-900 border border-slate-700 px-3 py-2.5 text-base sm:text-xs font-semibold">
              <option value="open">Open</option>
              <option value="assigned">Assigned</option>
              <option value="resolved">Resolved</option>
            </select>
          </div>
        ))}
      </section>
      ))}
    </>
  )
}
