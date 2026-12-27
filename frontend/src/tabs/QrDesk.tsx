import React, { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Coffee, Eye, LogOut, Play, Plus, Shield, Users } from 'lucide-react'
import { apiJson, playChime } from '../api'

interface Props {
  tableId: string
  onBack: () => void
}

export default function QrDesk({ tableId, onBack }: Props) {
  const [table, setTable] = useState<any>(null)
  const [pings, setPings] = useState<any[]>([])
  const [curriculum, setCurriculum] = useState<any>(null)
  const [duration, setDuration] = useState(25)
  const [course, setCourse] = useState('Data Structures')
  const [collabEnabled, setCollabEnabled] = useState(false)
  const [collabNote, setCollabNote] = useState('')
  const [secondsLeft, setSecondsLeft] = useState(0)
  const [distractions, setDistractions] = useState(0)
  const [awaySeconds, setAwaySeconds] = useState(0)
  const hiddenAtRef = useRef<number | null>(null)
  const chimedRef = useRef(false)

  const load = async () => {
    const [data, curr] = await Promise.all([
      apiJson(`/api/tables/${tableId}`),
      apiJson('/api/curriculum').catch(() => null),
    ])
    setTable(data.table)
    setPings(data.pings || [])
    if (curr) {
      setCurriculum(curr)
      if (!data.table?.session && curr.current_courses?.length) {
        setCourse((prev) => prev || curr.current_courses[0].name)
      }
    }
    if (data.table?.session) {
      const endMs = new Date(data.table.session.ends_at).getTime()
      setSecondsLeft(Math.max(0, Math.round((endMs - Date.now()) / 1000)))
      setDistractions(data.table.session.distraction_count || 0)
      setAwaySeconds(data.table.session.away_seconds || 0)
      setCollabEnabled(Boolean(data.table.session.collab_enabled))
      setCollabNote(data.table.session.collab_note || '')
      setCourse(data.table.session.course_tag || 'Data Structures')
    }
  }

  useEffect(() => {
    load()
    const poll = setInterval(load, 15000)
    return () => clearInterval(poll)
  }, [tableId])

  // Countdown tick + Web Audio chime when Pomodoro finishes
  useEffect(() => {
    if (!table?.session) return
    const tick = setInterval(() => {
      setSecondsLeft((prev) => {
        if (prev <= 1) {
          if (!chimedRef.current && table.session.status === 'focus') {
            chimedRef.current = true
            playChime()
          }
          return 0
        }
        return prev - 1
      })
    }, 1000)
    return () => clearInterval(tick)
  }, [table?.session?.id, table?.session?.status])

  // Phone/tab switch distraction detector via Page Visibility API
  useEffect(() => {
    const isFocusing = table?.session?.status === 'focus'
    if (!isFocusing) return

    const onVisibility = async () => {
      if (document.hidden) {
        hiddenAtRef.current = Date.now()
      } else if (hiddenAtRef.current) {
        const away = Math.max(1, Math.round((Date.now() - hiddenAtRef.current) / 1000))
        hiddenAtRef.current = null
        try {
          const res = await apiJson(`/api/tables/${tableId}/distraction`, {
            method: 'POST',
            body: JSON.stringify({ away_seconds: away }),
          })
          if (res.recorded) {
            setDistractions(res.distraction_count)
            setAwaySeconds(res.away_seconds)
          }
        } catch {
          // non-fatal
        }
      }
    }
    document.addEventListener('visibilitychange', onVisibility)
    return () => document.removeEventListener('visibilitychange', onVisibility)
  }, [table?.session?.status, tableId])

  const startSession = async () => {
    chimedRef.current = false
    await apiJson(`/api/tables/${tableId}/checkin`, {
      method: 'POST',
      body: JSON.stringify({
        duration_min: duration,
        course_tag: course,
        collab_enabled: table.zone === 'campus' ? collabEnabled : false,
        collab_note: table.zone === 'campus' ? collabNote : null,
      }),
    })
    await load()
  }

  const doAction = async (action: string, extra?: Record<string, any>) => {
    await apiJson(`/api/tables/${tableId}/action`, {
      method: 'POST',
      body: JSON.stringify({ action, ...extra }),
    })
    await load()
  }

  const respondPing = async (pingId: number, status: 'accepted' | 'declined') => {
    await apiJson(`/api/collab/pings/${pingId}/respond`, {
      method: 'POST',
      body: JSON.stringify({ status }),
    })
    await load()
  }

  if (!table) return <div className="p-8 text-center text-slate-400">Loading desk…</div>

  const isLib = table.zone === 'library'
  const mm = String(Math.floor(secondsLeft / 60)).padStart(2, '0')
  const ss = String(secondsLeft % 60).padStart(2, '0')
  const totalSec = (table.session?.duration_min || 25) * 60
  const pct = table.session ? Math.min(100, Math.max(0, ((totalSec - secondsLeft) / totalSec) * 100)) : 0

  return (
    <div className="max-w-lg mx-auto space-y-4">
      <button onClick={onBack} className="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-white">
        <ArrowLeft className="w-4 h-4" /> Back to Seats
      </button>

      <div className="card-glass rounded-3xl p-6 space-y-5">
        <div className="flex items-start justify-between">
          <div>
            <div className="flex items-center gap-2">
              <span className="font-mono text-xs font-bold text-slate-300">{table.id}</span>
              <span className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full ${isLib ? 'bg-indigo-500/20 text-indigo-300' : 'bg-cyan-500/20 text-cyan-300'}`}>
                {isLib ? 'Library · Pomodoro Only' : 'Campus · Selective Collab'}
              </span>
            </div>
            <h1 className="text-xl font-bold text-white mt-1">{table.label}</h1>
            <p className="text-xs text-slate-400">{table.building} · Floor {table.floor}</p>
          </div>
          <div className="text-right text-[11px] text-slate-400 flex items-center gap-1 bg-slate-900/90 px-2.5 py-1.5 rounded-xl border border-slate-800">
            <Eye className="w-3.5 h-3.5 text-emerald-400" />
            <span>Focus Guard ON</span>
          </div>
        </div>

        {!table.session ? (
          <div className="space-y-4">
            <div className="grid grid-cols-3 gap-2">
              {[15, 25, 50].map((m) => (
                <button
                  key={m}
                  onClick={() => setDuration(m)}
                  className={`py-3 rounded-2xl text-sm font-semibold border transition ${duration === m ? 'bg-emerald-500/20 border-emerald-400 text-emerald-200' : 'bg-slate-900 border-slate-800 text-slate-300'}`}
                >
                  {m} min
                </button>
              ))}
            </div>

            <div>
              <div className="flex items-center justify-between">
                <label className="text-xs text-slate-400">Lecture you&apos;re studying</label>
                {curriculum?.profile && (
                  <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300">
                    Year {curriculum.profile.current_year} · Sem {curriculum.profile.current_semester}
                  </span>
                )}
              </div>
              {curriculum?.courses?.length ? (
                <select
                  value={course}
                  onChange={(e) => setCourse(e.target.value)}
                  className="w-full mt-1 rounded-xl bg-slate-900 border border-slate-700 px-3 py-2.5 text-sm"
                >
                  {curriculum.current_courses?.length > 0 && (
                    <optgroup label={`Current Semester (Y${curriculum.profile.current_year} S${curriculum.profile.current_semester})`}>
                      {curriculum.current_courses.map((c: any) => (
                        <option key={c.id} value={c.name}>{c.code} — {c.name}</option>
                      ))}
                    </optgroup>
                  )}
                  <optgroup label="All Other Years / Semesters">
                    {curriculum.courses
                      .filter((c: any) => c.semester !== curriculum.profile.current_semester)
                      .map((c: any) => (
                        <option key={c.id} value={c.name}>Y{c.year}S{c.semester} · {c.code} — {c.name}</option>
                      ))}
                  </optgroup>
                </select>
              ) : (
                <input value={course} onChange={(e) => setCourse(e.target.value)} className="w-full mt-1 rounded-xl bg-slate-900 border border-slate-700 px-3 py-2.5 text-sm" placeholder="e.g., Data Structures" />
              )}
            </div>

            {isLib ? (
              <div className="flex items-center gap-2 text-xs text-indigo-200 bg-indigo-500/10 border border-indigo-500/25 rounded-2xl px-3.5 py-3">
                <Shield className="w-4 h-4 shrink-0 text-indigo-300" />
                <span>This QR is tagged <strong>Library</strong> — collaborative pings are disabled automatically so you stay locked in.</span>
              </div>
            ) : (
              <div className="rounded-2xl border border-cyan-500/30 bg-cyan-500/10 p-3.5 space-y-2.5">
                <label className="flex items-center justify-between cursor-pointer">
                  <span className="flex items-center gap-2 text-sm font-medium text-cyan-100">
                    <Users className="w-4 h-4 text-cyan-300" /> Enable collaborative mode (optional)
                  </span>
                  <input type="checkbox" checked={collabEnabled} onChange={(e) => setCollabEnabled(e.target.checked)} className="w-4 h-4 accent-cyan-400" />
                </label>
                {collabEnabled && (
                  <input
                    value={collabNote}
                    onChange={(e) => setCollabNote(e.target.value)}
                    placeholder="e.g., Solving graph problems, open to quick chat"
                    className="w-full rounded-xl bg-slate-950/70 border border-cyan-500/30 px-3 py-2 text-xs"
                  />
                )}
              </div>
            )}

            <button onClick={startSession} className="w-full py-3.5 rounded-2xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-sm flex items-center justify-center gap-2">
              <Play className="w-4 h-4" /> Start Pomodoro &amp; Occupy Desk
            </button>
          </div>
        ) : (
          <div className="space-y-5">
            <div className="relative flex flex-col items-center justify-center py-4">
              <div className="text-6xl font-mono font-bold tracking-tight text-white">{mm}:{ss}</div>
              <div className="text-xs uppercase tracking-widest mt-1 text-emerald-300 font-semibold">
                {table.session.status === 'break' ? 'Coffee Break — Seat Held' : `Focusing · ${table.session.course_tag || 'Study'}`}
              </div>
              <div className="w-full h-2 bg-slate-800 rounded-full overflow-hidden mt-4">
                <div className="h-full bg-gradient-to-r from-emerald-500 to-cyan-400 transition-all duration-700" style={{ width: `${pct}%` }} />
              </div>
              <div className="mt-3 flex items-center gap-3 text-xs text-slate-400">
                <span>Phone/tab switches: <strong className={distractions > 0 ? 'text-amber-300' : 'text-emerald-300'}>{distractions}</strong></span>
                <span>·</span>
                <span>Away: <strong>{awaySeconds}s</strong></span>
              </div>
              <p className="text-[11px] text-slate-500 mt-1 text-center">Leaving this tab during focus increments your weekly distraction metric.</p>
            </div>

            <div className="grid grid-cols-3 gap-2">
              {table.session.status === 'focus' ? (
                <button onClick={() => doAction('break')} className="py-2.5 rounded-xl bg-sky-500/20 border border-sky-500/30 text-sky-200 text-xs font-semibold flex items-center justify-center gap-1">
                  <Coffee className="w-3.5 h-3.5" /> Break 10m
                </button>
              ) : (
                <button onClick={() => doAction('resume')} className="py-2.5 rounded-xl bg-emerald-500/20 border border-emerald-500/30 text-emerald-200 text-xs font-semibold flex items-center justify-center gap-1">
                  <Play className="w-3.5 h-3.5" /> Resume
                </button>
              )}
              <button onClick={() => doAction('extend')} className="py-2.5 rounded-xl bg-slate-800 text-slate-200 text-xs font-semibold flex items-center justify-center gap-1">
                <Plus className="w-3.5 h-3.5" /> +25m
              </button>
              <button onClick={() => doAction('leave')} className="py-2.5 rounded-xl bg-rose-500/20 border border-rose-500/30 text-rose-200 text-xs font-semibold flex items-center justify-center gap-1">
                <LogOut className="w-3.5 h-3.5" /> Finish
              </button>
            </div>

            {!isLib && (
              <div className="rounded-2xl border border-cyan-500/25 bg-cyan-500/5 p-3.5 space-y-2">
                <label className="flex items-center justify-between text-xs font-medium text-cyan-100 cursor-pointer">
                  <span>Collaborative visibility on Campus map</span>
                  <input
                    type="checkbox"
                    checked={collabEnabled}
                    onChange={(e) => {
                      const next = e.target.checked
                      setCollabEnabled(next)
                      doAction('toggle_collab', { collab_enabled: next, collab_note: collabNote, course_tag: course })
                    }}
                    className="w-4 h-4 accent-cyan-400"
                  />
                </label>
                {pings.filter((p) => p.to_table_id === table.id).length > 0 && (
                  <div className="space-y-1.5 pt-2 border-t border-cyan-500/20">
                    <div className="text-[11px] font-semibold text-cyan-300">Incoming Study Pings</div>
                    {pings.filter((p) => p.to_table_id === table.id).map((p) => (
                      <div key={p.id} className="bg-slate-900/90 rounded-xl p-2.5 text-xs flex items-center justify-between gap-2">
                        <div>
                          <span className="font-mono text-cyan-300">{p.from_table_id}</span>: {p.message}
                        </div>
                        {p.status === 'pending' ? (
                          <div className="flex gap-1">
                            <button onClick={() => respondPing(p.id, 'accepted')} className="px-2 py-1 rounded-lg bg-emerald-500 text-slate-950 font-semibold">Accept</button>
                            <button onClick={() => respondPing(p.id, 'declined')} className="px-2 py-1 rounded-lg bg-slate-800 text-slate-300">Skip</button>
                          </div>
                        ) : (
                          <span className="text-[10px] uppercase text-slate-400">{p.status}</span>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
