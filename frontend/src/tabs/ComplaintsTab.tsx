import React, { useEffect, useState } from 'react'
import { AlertTriangle, Camera, Loader2, Shield, Sparkles, ThumbsUp } from 'lucide-react'
import { apiForm, apiJson, BUILDINGS, compressImage, timeAgo } from '../api'

export default function ComplaintsTab() {
  const [items, setItems] = useState<any[]>([])
  const [mode, setMode] = useState<'student' | 'ops'>('student')
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const [building, setBuilding] = useState('Engineering Hall')
  const [loc, setLoc] = useState('North Entrance')
  const [note, setNote] = useState('')
  const [loading, setLoading] = useState(false)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [briefing, setBriefing] = useState<string | null>(null)
  const [briefLoading, setBriefLoading] = useState(false)

  const load = async () => {
    const data = await apiJson('/api/complaints')
    setItems(data.complaints || [])
  }

  useEffect(() => {
    load()
  }, [])

  const submit = async () => {
    if (!file && !note.trim()) return
    setLoading(true)
    setFeedback(null)
    try {
      const fd = new FormData()
      if (file) fd.append('image', await compressImage(file, 768))
      fd.append('building', building)
      fd.append('location_text', loc)
      fd.append('note', note)
      const res = await apiForm('/api/complaints/snap', fd)
      setFeedback(
        res.deduplicated
          ? `Merged into existing cluster (+1 report) — priority updated (${(res.latency_ms / 1000).toFixed(1)}s).`
          : `Ticket created & routed to ${res.complaint.suggested_team} (${(res.latency_ms / 1000).toFixed(1)}s).`,
      )
      setFile(null); setPreview(null); setNote('')
      await load()
    } catch (e: any) {
      setFeedback(`Error: ${e.message}`)
    } finally {
      setLoading(false)
    }
  }

  const upvote = async (id: number) => {
    await apiJson(`/api/complaints/${id}/upvote`, { method: 'POST' })
    await load()
  }

  const setStatus = async (id: number, status: string) => {
    await apiJson(`/api/complaints/${id}`, { method: 'PATCH', body: JSON.stringify({ status }) })
    await load()
  }

  const runBriefing = async () => {
    setBriefLoading(true)
    try {
      const res = await apiJson('/api/complaints/briefing', { method: 'POST' })
      setBriefing(res.briefing)
    } finally {
      setBriefLoading(false)
    }
  }

  const sevStyle = (s: number) =>
    s >= 4 ? 'bg-rose-500/20 text-rose-300 border-rose-500/30'
      : s === 3 ? 'bg-amber-500/20 text-amber-300 border-amber-500/30'
      : 'bg-sky-500/20 text-sky-300 border-sky-500/30'

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Campus Reports &amp; Ops</h1>
          <p className="text-xs text-slate-400">Local VLM scores severity, deduplicates nearby reports, and routes teams.</p>
        </div>
        <div className="flex bg-slate-900 p-1 rounded-xl border border-slate-800 text-xs">
          <button onClick={() => setMode('student')} className={`px-3 py-1.5 rounded-lg font-medium ${mode === 'student' ? 'bg-slate-700 text-white' : 'text-slate-400'}`}>
            Student View
          </button>
          <button onClick={() => setMode('ops')} className={`px-3 py-1.5 rounded-lg font-medium flex items-center gap-1 ${mode === 'ops' ? 'bg-rose-500/25 text-rose-200' : 'text-slate-400'}`}>
            <Shield className="w-3.5 h-3.5" /> Dean / Ops View
          </button>
        </div>
      </div>

      {mode === 'student' ? (
        <div className="card-glass rounded-2xl p-4 space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <label className="flex flex-col items-center justify-center border-2 border-dashed border-slate-700 hover:border-rose-400/50 rounded-2xl p-4 cursor-pointer bg-slate-900/50">
              {preview ? (
                <img src={preview} alt="issue" className="max-h-28 rounded-xl object-contain" />
              ) : (
                <>
                  <Camera className="w-6 h-6 text-rose-300 mb-1" />
                  <span className="text-xs text-slate-300">Optional Photo</span>
                </>
              )}
              <input type="file" accept="image/*" capture="environment" className="hidden" onChange={(e) => {
                const f = e.target.files?.[0]; if (!f) return; setFile(f); setPreview(URL.createObjectURL(f))
              }} />
            </label>
            <div className="sm:col-span-2 space-y-2">
              <div className="grid grid-cols-2 gap-2">
                <select value={building} onChange={(e) => setBuilding(e.target.value)} className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm">
                  {BUILDINGS.map((b) => <option key={b}>{b}</option>)}
                </select>
                <input value={loc} onChange={(e) => setLoc(e.target.value)} placeholder="Exact spot" className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm" />
              </div>
              <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} placeholder="Describe the issue (e.g., icy steps, broken outlet, blocked ramp)..." className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm" />
              <button onClick={submit} disabled={loading || (!file && !note.trim())} className="w-full py-2.5 rounded-xl bg-rose-500 hover:bg-rose-400 disabled:opacity-40 text-slate-950 font-semibold text-sm flex items-center justify-center gap-2">
                {loading ? <><Loader2 className="w-4 h-4 animate-spin" /> Classifying locally…</> : 'Submit Report'}
              </button>
            </div>
          </div>
          {feedback && <div className="text-xs text-emerald-200 bg-emerald-500/10 border border-emerald-500/30 rounded-xl px-3 py-2">{feedback}</div>}
        </div>
      ) : (
        <div className="card-glass rounded-2xl p-4 space-y-3 border border-rose-500/30">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-sm font-semibold text-white">Dean &amp; Facilities Dispatch Briefing</div>
            <button onClick={runBriefing} disabled={briefLoading} className="px-4 py-2 rounded-xl bg-rose-500 hover:bg-rose-400 text-slate-950 font-semibold text-xs flex items-center gap-1.5">
              {briefLoading ? <><Loader2 className="w-3.5 h-3.5 animate-spin" /> Drafting…</> : <><Sparkles className="w-3.5 h-3.5" /> Generate AI Briefing</>}
            </button>
          </div>
          {briefing && <p className="text-xs text-slate-200 whitespace-pre-wrap leading-relaxed bg-slate-900/90 border border-slate-800 rounded-xl p-3">{briefing}</p>}
        </div>
      )}

      <div className="space-y-2.5">
        {items.map((c) => (
          <div key={c.id} className="card-glass rounded-2xl p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex gap-3">
              {c.image_path && <img src={c.image_path} alt={c.title} className="w-16 h-16 rounded-xl object-cover shrink-0 border border-slate-700" />}
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full border ${sevStyle(c.severity)}`}>
                    Sev {c.severity}/4
                  </span>
                  <span className="text-[10px] uppercase px-2 py-0.5 rounded-full bg-slate-800 text-slate-300">{c.category}</span>
                  <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-800 text-amber-300">{c.report_count} reports</span>
                  <span className="text-[10px] text-slate-500">{timeAgo(c.created_at)}</span>
                </div>
                <h3 className="text-sm font-semibold text-white flex items-center gap-1.5">
                  {c.severity >= 4 && <AlertTriangle className="w-3.5 h-3.5 text-rose-400" />} {c.title}
                </h3>
                <p className="text-xs text-slate-400">{c.summary}</p>
                <p className="text-[11px] text-slate-500">{c.building} · {c.location_text} → Team: <span className="text-slate-300">{c.suggested_team}</span></p>
              </div>
            </div>

            <div className="shrink-0 flex items-center gap-2">
              {mode === 'student' ? (
                <>
                  <button onClick={() => upvote(c.id)} className="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-medium text-slate-200 flex items-center gap-1">
                    <ThumbsUp className="w-3.5 h-3.5" /> Me too
                  </button>
                  <span className="text-[10px] uppercase font-semibold px-2 py-1 rounded-lg bg-slate-900 text-slate-400">{c.status}</span>
                </>
              ) : (
                <select
                  value={c.status}
                  onChange={(e) => setStatus(c.id, e.target.value)}
                  className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-1.5 text-xs font-semibold"
                >
                  <option value="open">Open</option>
                  <option value="assigned">Assigned</option>
                  <option value="resolved">Resolved</option>
                </select>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
