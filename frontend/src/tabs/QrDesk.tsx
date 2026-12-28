import React, { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Bell, BellOff, Coffee, Eye, Lock, LogOut, Play, Plus, ScanLine, Shield, Users } from 'lucide-react'
import { apiJson, getActiveUser, getWatcherId, myJson, playChime, studentHeaders, useRealtime } from '../api'
import QrScannerModal from '../components/QrScannerModal'

interface Props {
  tableId: string
  viaScan?: boolean
  qrCode?: string | null
  onMarkScanned?: (code?: string | null) => void
  onBack: () => void
}

function tokenKey(tableId: string) {
  return `weata_seat_token_${tableId.toUpperCase()}`
}

export default function QrDesk({ tableId, viaScan = false, qrCode = null, onMarkScanned, onBack }: Props) {
  const [scanOpen, setScanOpen] = useState(false)
  const [scanPurpose, setScanPurpose] = useState<'claim' | 'reclaim'>('claim')
  const [localQrCode, setLocalQrCode] = useState<string | null>(() => qrCode || new URLSearchParams(window.location.search).get('code'))
  const [localScanned, setLocalScanned] = useState<boolean>(viaScan)
  const invalidQrRef = useRef(false)
  const [table, setTable] = useState<any>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [pings, setPings] = useState<any[]>([])
  const [curriculum, setCurriculum] = useState<any>(null)
  const [duration, setDuration] = useState(25)
  const [course, setCourse] = useState('')
  const [collabEnabled, setCollabEnabled] = useState(false)
  const [collabNote, setCollabNote] = useState('')
  const [secondsLeft, setSecondsLeft] = useState(0)
  const [distractions, setDistractions] = useState(0)
  const [awaySeconds, setAwaySeconds] = useState(0)
  const [myToken, setMyToken] = useState<string | null>(() => localStorage.getItem(tokenKey(tableId)))
  const [activeUser, setUserState] = useState<string | null>(() => getActiveUser())
  const [error, setError] = useState<string | null>(null)
  const [errorCode, setErrorCode] = useState<number | null>(null)
  const hiddenAtRef = useRef<number | null>(null)
  const chimedRef = useRef(false)
  const pendingReclaimRef = useRef(false)
  const watcherId = getWatcherId()

  useEffect(() => {
    if (qrCode) {
      invalidQrRef.current = false
      setLocalQrCode(qrCode)
      setLocalScanned(true)
    }
  }, [qrCode])

  useEffect(() => {
    if (viaScan) setLocalScanned(true)
  }, [viaScan])

  const getActiveQrCode = () => {
    if (localQrCode) return localQrCode
    if (invalidQrRef.current) return null
    return qrCode || new URLSearchParams(window.location.search).get('code') || null
  }

  useEffect(() => {
    const onChange = (e: any) => setUserState(e.detail)
    window.addEventListener('weata-user-changed', onChange)
    return () => window.removeEventListener('weata-user-changed', onChange)
  }, [])

  // Instant WebSocket updates for this desk!
  useRealtime(activeUser || watcherId, (ev) => {
    const tid = tableId.toUpperCase()
    if (
      (ev.table_id && String(ev.table_id).toUpperCase() === tid) ||
      ev.type === 'collab_ping' ||
      ev.type === 'ping_updated'
    ) {
      load()
    }
  })

  const load = async () => {
    const wid = getWatcherId()
    const savedToken = localStorage.getItem(tokenKey(tableId))
    const headers: Record<string, string> = savedToken ? { 'X-Session-Token': savedToken } : {}
    try {
      const [data, curr] = await Promise.all([
        apiJson(`/api/tables/${tableId}?watcher_id=${encodeURIComponent(wid)}`, { headers }),
        myJson('/api/curriculum').catch(() => null),
      ])
      setLoadError(null)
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
        setCourse(data.table.session.course_tag || 'Veri Yapıları ve Algoritmalar')
        // Server-verified ownership: clear stale token if another device reclaimed this desk!
        if (!data.table.is_owner && savedToken) {
          localStorage.removeItem(tokenKey(tableId))
          setMyToken(null)
        } else if (data.table.is_owner && savedToken) {
          setMyToken(savedToken)
        }
      } else {
        localStorage.removeItem(tokenKey(tableId))
        setMyToken(null)
      }
    } catch (e: any) {
      setLoadError(e.message || 'Could not load desk.')
    }
  }

  useEffect(() => {
    setMyToken(localStorage.getItem(tokenKey(tableId)))
    setLocalQrCode(qrCode || new URLSearchParams(window.location.search).get('code'))
    setLocalScanned(viaScan)
    load()
    const poll = setInterval(load, 15000)
    return () => clearInterval(poll)
  }, [tableId])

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

  // Phone/tab switch detector — only runs for the owner holding the session_token
  useEffect(() => {
    const isFocusing = table?.session?.status === 'focus' && Boolean(myToken)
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
            body: JSON.stringify({ away_seconds: away, session_token: myToken }),
          })
          if (res.recorded) {
            setDistractions(res.distraction_count)
            setAwaySeconds(res.away_seconds)
          }
        } catch {
          // ignore if token expired
        }
      }
    }
    document.addEventListener('visibilitychange', onVisibility)
    return () => document.removeEventListener('visibilitychange', onVisibility)
  }, [table?.session?.status, tableId, myToken])

  const openScanner = (purpose: 'claim' | 'reclaim') => {
    setError(null)
    setErrorCode(null)
    setScanPurpose(purpose)
    pendingReclaimRef.current = purpose === 'reclaim'
    setScanOpen(true)
  }

  const startSession = async (reclaim = false, overrideQrCode?: string | null) => {
    const activeCode = (overrideQrCode ?? getActiveQrCode() ?? '').trim()
    if (!activeCode) {
      openScanner(reclaim ? 'reclaim' : 'claim')
      return
    }
    if (reclaim && !window.confirm(`Is ${table.id} actually empty? Reclaiming will end the current session.`)) {
      return
    }
    setError(null)
    setErrorCode(null)
    chimedRef.current = false
    try {
      const endpoint = reclaim ? `/api/tables/${tableId}/reclaim` : `/api/tables/${tableId}/checkin`
      const payload: Record<string, any> = {
        qr_code: activeCode,
        duration_min: duration,
        course_tag: course,
        owner_alias: getActiveUser() || null,
        collab_enabled: table.zone === 'campus' ? collabEnabled : false,
        collab_note: table.zone === 'campus' ? collabNote : null,
      }
      if (reclaim) {
        payload.confirm = true
      }
      const resp = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...studentHeaders() },
        body: JSON.stringify(payload),
      })
      if (!resp.ok) {
        const text = await resp.text().catch(() => resp.statusText)
        let detail = text || `HTTP ${resp.status}`
        try {
          const parsed = JSON.parse(text)
          if (typeof parsed?.detail === 'string') detail = parsed.detail
        } catch {
          // non-json error body
        }
        setErrorCode(resp.status)
        if (resp.status === 403) {
          invalidQrRef.current = true
          setLocalQrCode(null)
          setLocalScanned(false)
          setError(`Invalid or missing desk QR (403): ${detail}`)
        } else if (resp.status === 409) {
          setError(`Desk already claimed (409): ${detail}`)
          await load()
        } else {
          setError(detail)
        }
        return
      }
      const res = await resp.json()
      if (res.session_token) {
        localStorage.setItem(tokenKey(tableId), res.session_token)
        setMyToken(res.session_token)
      }
      await load()
    } catch (e: any) {
      setErrorCode(null)
      setError(e.message || 'Could not start session')
    }
  }

  const doAction = async (action: string, extra?: Record<string, any>) => {
    if (!myToken) {
      setError('You do not hold the session token for this desk.')
      return
    }
    setError(null)
    try {
      await myJson(`/api/tables/${tableId}/action`, {
        method: 'POST',
        body: JSON.stringify({ action, session_token: myToken, ...extra }),
      })
      if (action === 'leave') {
        localStorage.removeItem(tokenKey(tableId))
        setMyToken(null)
      }
      await load()
    } catch (e: any) {
      setError(e.message || 'Action rejected')
    }
  }

  const toggleWatch = async () => {
    if (!table) return
    const wid = getWatcherId()
    if (table.is_watching) {
      await apiJson(`/api/tables/${tableId}/watch?watcher_id=${encodeURIComponent(wid)}`, { method: 'DELETE' })
    } else {
      await apiJson(`/api/tables/${tableId}/watch`, {
        method: 'POST',
        body: JSON.stringify({ watcher_id: wid }),
      })
    }
    await load()
  }

  const respondPing = async (pingId: number, status: 'accepted' | 'declined') => {
    if (!myToken) {
      setError('Missing desk session token.')
      return
    }
    try {
      await apiJson(`/api/collab/pings/${pingId}/respond`, {
        method: 'POST',
        body: JSON.stringify({ status, session_token: myToken }),
      })
      await load()
    } catch (e: any) {
      setError(e.message || 'Could not respond to ping')
    }
  }

  if (!table) {
    return (
      <div className="max-w-lg mx-auto p-8 text-center space-y-3">
        <div className="text-slate-400">{loadError || 'Loading desk…'}</div>
        {loadError && (
          <button onClick={onBack} className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-slate-800 text-xs text-white">
            <ArrowLeft className="w-4 h-4" /> Back to Seats
          </button>
        )}
      </div>
    )
  }

  const isLib = table.zone === 'library'
  const activeQrCode = getActiveQrCode()
  const mm = String(Math.floor(secondsLeft / 60)).padStart(2, '0')
  const ss = String(secondsLeft % 60).padStart(2, '0')
  const totalSec = (table.session?.duration_min || 25) * 60
  const pct = table.session ? Math.min(100, Math.max(0, ((totalSec - secondsLeft) / totalSec) * 100)) : 0
  const isOwner = Boolean(table.session && table.is_owner)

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
            {isOwner ? <><Lock className="w-3.5 h-3.5 text-emerald-400" /><span>Token Verified</span></> : <><Eye className="w-3.5 h-3.5 text-emerald-400" /><span>Focus Guard</span></>}
          </div>
        </div>

        {error && (
          <div className={`text-xs rounded-xl px-3 py-2 flex items-center justify-between gap-2 border ${
            errorCode === 409
              ? 'text-amber-200 bg-amber-500/10 border-amber-500/30'
              : 'text-rose-300 bg-rose-500/10 border-rose-500/30'
          }`}>
            <span>{error}</span>
            {errorCode === 403 && (
              <button
                onClick={() => openScanner(table.session ? 'reclaim' : 'claim')}
                className="shrink-0 px-2.5 py-1 rounded-lg bg-rose-500/20 hover:bg-rose-500/30 border border-rose-400/40 text-rose-100 font-semibold"
              >
                Re-scan QR
              </button>
            )}
          </div>
        )}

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
              <div className="flex items-center justify-between gap-2">
                <label className="text-xs text-slate-400">Lecture you&apos;re studying</label>
                {curriculum?.profile && (
                  <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 truncate max-w-[210px]">
                    {curriculum.active_faculty} · {curriculum.profile.current_semester}. Yarıyıl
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
                    <optgroup label={`Current (${curriculum.profile.current_semester}. Yarıyıl)`}>
                      {curriculum.current_courses.map((c: any) => (
                        <option key={c.id} value={c.name}>{c.code} — {c.name}</option>
                      ))}
                    </optgroup>
                  )}
                  <optgroup label="All Other Semesters">
                    {curriculum.courses
                      .filter((c: any) => c.semester !== curriculum.profile.current_semester)
                      .map((c: any) => (
                        <option key={c.id} value={c.name}>{c.semester}. Yarıyıl · {c.code} — {c.name}</option>
                      ))}
                  </optgroup>
                </select>
              ) : (
                <input value={course} onChange={(e) => setCourse(e.target.value)} className="w-full mt-1 rounded-xl bg-slate-900 border border-slate-700 px-3 py-2.5 text-sm" placeholder="e.g., Veri Yapıları" />
              )}
            </div>

            {isLib ? (
              <div className="flex items-center gap-2 text-xs text-indigo-200 bg-indigo-500/10 border border-indigo-500/25 rounded-2xl px-3.5 py-3">
                <Shield className="w-4 h-4 shrink-0 text-indigo-300" />
                <span>Tagged <strong>Library</strong> — collaborative pings are disabled automatically. Only your device token can control this timer.</span>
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
                    placeholder="e.g., Solving Sayısal Tasarım labs, open to quick chat"
                    className="w-full rounded-xl bg-slate-950/70 border border-cyan-500/30 px-3 py-2 text-xs"
                  />
                )}
              </div>
            )}

            {localScanned && activeQrCode ? (
              <button onClick={() => startSession(false)} className="w-full py-3.5 rounded-2xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-sm flex items-center justify-center gap-2">
                <Play className="w-4 h-4" /> Start Pomodoro &amp; Lock Desk
              </button>
            ) : (
              <button onClick={() => openScanner('claim')} className="w-full py-3.5 rounded-2xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-sm flex items-center justify-center gap-2">
                <ScanLine className="w-4 h-4" /> Scan {table.id} QR to Claim
              </button>
            )}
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
            </div>

            {isOwner ? (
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
            ) : (
              <div className="rounded-2xl bg-slate-900/90 border border-slate-700 p-4 space-y-3">
                <div className="flex items-start gap-2 text-xs text-slate-300">
                  <Lock className="w-4 h-4 text-amber-300 shrink-0 mt-0.5" />
                  <span>This desk is locked by another student&apos;s session token. You can watch it to get alerted the second it opens up.</span>
                </div>
                <div className="flex gap-2">
                  <button onClick={toggleWatch} className={`flex-1 py-2.5 rounded-xl text-xs font-semibold flex items-center justify-center gap-1.5 ${table.is_watching ? 'bg-amber-500/20 border border-amber-400/40 text-amber-200' : 'bg-emerald-500 text-slate-950'}`}>
                    {table.is_watching ? <><BellOff className="w-3.5 h-3.5" /> Watching ({table.watcher_count})</> : <><Bell className="w-3.5 h-3.5" /> Watch This Seat</>}
                  </button>
                  <button onClick={() => startSession(true)} className="px-3 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs font-semibold flex items-center gap-1.5">
                    {!activeQrCode && <ScanLine className="w-3.5 h-3.5 text-amber-300" />}
                    Desk empty? Reclaim
                  </button>
                </div>
              </div>
            )}

            {!isLib && isOwner && (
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

      <QrScannerModal
        open={scanOpen}
        purpose={scanPurpose}
        expectedTableId={table.id}
        onClose={() => {
          pendingReclaimRef.current = false
          setScanOpen(false)
        }}
        onScanned={(_tid, code) => {
          const shouldReclaim = pendingReclaimRef.current
          pendingReclaimRef.current = false
          setScanOpen(false)
          if (!code) {
            setErrorCode(403)
            setError('Scanned QR is missing its desk verification code. Please scan the official WeAta sticker.')
            return
          }
          invalidQrRef.current = false
          setLocalQrCode(code)
          setLocalScanned(true)
          onMarkScanned?.(code)
          if (shouldReclaim) {
            startSession(true, code)
          }
        }}
      />
    </div>
  )
}
