import React, { useEffect, useState } from 'react'
import { Camera, Loader2, ShieldCheck, Users, Utensils } from 'lucide-react'
import { apiForm, apiJson, compressImage, timeAgo, VENUES } from '../api'

export default function MealTab() {
  const [venues, setVenues] = useState<any[]>([])
  const [history, setHistory] = useState<any[]>([])
  const [venue, setVenue] = useState(VENUES[0])
  const [loading, setLoading] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)

  const load = async () => {
    const data = await apiJson('/api/meal')
    setVenues(data.venues || [])
    setHistory(data.history || [])
  }

  useEffect(() => {
    load()
  }, [])

  const onSnap = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]
    if (!f) return
    setLoading(true)
    setMsg(null)
    try {
      const small = await compressImage(f, 768)
      const fd = new FormData()
      fd.append('image', small)
      fd.append('venue', venue)
      const res = await apiForm('/api/meal/snap', fd)
      setMsg(`Updated ${venue}: ~${res.pulse.est_people} people, ~${res.pulse.est_wait_min}m wait (${(res.latency_ms / 1000).toFixed(1)}s). ${res.privacy_note}`)
      await load()
    } catch (err: any) {
      setMsg(`Error: ${err.message}`)
    } finally {
      setLoading(false)
      e.target.value = ''
    }
  }

  const crowdColor = (lvl: string) =>
    lvl === 'low' ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
      : lvl === 'medium' ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
      : 'bg-rose-500/15 text-rose-300 border-rose-500/30'

  const crowdWidth = (lvl: string) => lvl === 'low' ? '30%' : lvl === 'medium' ? '62%' : '92%'
  const barColor = (lvl: string) => lvl === 'low' ? 'bg-emerald-400' : lvl === 'medium' ? 'bg-amber-400' : 'bg-rose-400'

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Dining Line Pulse</h1>
          <p className="text-xs text-slate-400">Snap any queue → local VLM estimates wait time, then deletes the photo in RAM.</p>
        </div>
        <div className="flex items-center gap-2 text-xs text-emerald-300 bg-emerald-500/10 border border-emerald-500/20 rounded-xl px-3 py-1.5">
          <ShieldCheck className="w-4 h-4" /> Zero faces stored
        </div>
      </div>

      {/* Live Snap Bar */}
      <div className="card-glass rounded-2xl p-4 flex flex-col sm:flex-row items-stretch sm:items-center gap-3">
        <select value={venue} onChange={(e) => setVenue(e.target.value)} className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2.5 text-sm flex-1">
          {VENUES.map((v) => <option key={v}>{v}</option>)}
        </select>
        <label className="cursor-pointer py-2.5 px-5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-sm flex items-center justify-center gap-2 transition">
          {loading ? <><Loader2 className="w-4 h-4 animate-spin" /> Counting locally…</> : <><Camera className="w-4 h-4" /> Snap Queue</>}
          <input type="file" accept="image/*" capture="environment" className="hidden" onChange={onSnap} disabled={loading} />
        </label>
      </div>

      {msg && (
        <div className="text-xs text-emerald-200 bg-emerald-500/10 border border-emerald-500/30 rounded-2xl px-4 py-3">{msg}</div>
      )}

      {/* Venue Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        {venues.map((v) => (
          <div key={v.id} className="card-glass rounded-2xl p-4 space-y-3">
            <div className="flex items-start justify-between">
              <div>
                <div className="flex items-center gap-1.5 text-sm font-semibold text-white">
                  <Utensils className="w-4 h-4 text-amber-300" /> {v.venue}
                </div>
                <span className="text-[11px] text-slate-500">{timeAgo(v.created_at)}</span>
              </div>
              <span className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full border ${crowdColor(v.crowd_level)}`}>
                {v.crowd_level}
              </span>
            </div>
            <div className="flex items-baseline gap-2">
              <span className="text-3xl font-bold text-white">~{v.est_wait_min}m</span>
              <span className="text-xs text-slate-400 flex items-center gap-1"><Users className="w-3.5 h-3.5" /> ~{v.est_people} in line</span>
            </div>
            <div className="h-2 rounded-full bg-slate-800 overflow-hidden">
              <div className={`h-full rounded-full transition-all ${barColor(v.crowd_level)}`} style={{ width: crowdWidth(v.crowd_level) }} />
            </div>
            {v.note && <p className="text-xs text-slate-400">{v.note}</p>}
          </div>
        ))}
      </div>

      {/* Recent Pulse History */}
      <div className="card-glass rounded-2xl p-4">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-3">Recent Anonymous Pulses</h3>
        <div className="divide-y divide-slate-800/80">
          {history.map((h) => (
            <div key={h.id} className="py-2.5 flex items-center justify-between text-xs gap-3">
              <div>
                <span className="font-semibold text-slate-200">{h.venue}</span>
                <span className="text-slate-500 ml-2">{h.note}</span>
              </div>
              <div className="shrink-0 text-right font-mono text-slate-300">
                ~{h.est_wait_min}m · {h.est_people}ppl
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
