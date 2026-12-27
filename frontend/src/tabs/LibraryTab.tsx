import React, { useEffect, useState } from 'react'
import { Bell, BellOff, BookOpen, Clock, Plug, Printer, QrCode, Radio, ScanLine, Send, Users, X } from 'lucide-react'
import { apiJson, getActiveUser, getWatcherId, playChime, useRealtime } from '../api'
import QrScannerModal from '../components/QrScannerModal'

interface Props {
  onOpenDesk: (tableId: string, zone: string, viaScan?: boolean, qrCode?: string | null) => void
}

export default function LibraryTab({ onOpenDesk }: Props) {
  const [tables, setTables] = useState<any[]>([])
  const [filter, setFilter] = useState<'all' | 'library' | 'campus'>('all')
  const [outletOnly, setOutletOnly] = useState(false)
  const [floorFilter, setFloorFilter] = useState<string>('all')
  const [alerts, setAlerts] = useState<any[]>([])
  const [liveToast, setLiveToast] = useState<string | null>(null)
  const [activeUser, setUserState] = useState<string | null>(() => getActiveUser())
  const [qrTable, setQrTable] = useState<any>(null)
  const [qrUrl, setQrUrl] = useState<string | null>(null)
  const [scanOpen, setScanOpen] = useState(false)
  const [scanExpectedId, setScanExpectedId] = useState<string | null>(null)
  const [pingTarget, setPingTarget] = useState<any>(null)
  const [pingFrom, setPingFrom] = useState('CMP-02')
  const [pingMsg, setPingMsg] = useState('Grabbing coffee in 10m — want to review?')
  const [pingStatus, setPingStatus] = useState<string | null>(null)
  const watcherId = getWatcherId()

  useEffect(() => {
    const onChange = (e: any) => setUserState(e.detail)
    window.addEventListener('weata-user-changed', onChange)
    return () => window.removeEventListener('weata-user-changed', onChange)
  }, [])

  const load = async () => {
    const wid = getWatcherId()
    const [data, alertRes] = await Promise.all([
      apiJson(`/api/tables?watcher_id=${encodeURIComponent(wid)}`),
      apiJson(`/api/tables/watch-alerts?watcher_id=${encodeURIComponent(wid)}`).catch(() => ({ alerts: [] })),
    ])
    setTables(data.tables || [])
    if (alertRes.alerts?.length) {
      setAlerts((prev) => {
        const existingIds = new Set(prev.map((x) => `${x.table_id}-${x.id}`))
        const fresh = alertRes.alerts.filter((x: any) => !existingIds.has(`${x.table_id}-${x.id}`))
        if (fresh.length) playChime()
        return [...fresh, ...prev].slice(0, 4)
      })
    }
  }

  // Instant WebSocket push updates — 0ms wait between phone & PC!
  useRealtime(activeUser || watcherId, (ev) => {
    if (ev.type === 'seat_opened') {
      setAlerts((prev) => [{ id: Date.now(), ...ev }, ...prev].slice(0, 4))
      playChime()
      load()
      return
    }
    if (ev.type === 'table_updated') {
      if (ev.action === 'checkin' || ev.action === 'reclaim') {
        setLiveToast(`${ev.by || 'Someone'} just picked ${ev.table_id}`)
        setTimeout(() => setLiveToast(null), 3500)
      } else if (ev.action === 'leave') {
        setLiveToast(`${ev.table_id} is now free`)
        setTimeout(() => setLiveToast(null), 3500)
      }
      load()
      return
    }
    if (ev.type === 'watch_updated' || ev.type === 'collab_ping' || ev.type === 'ping_updated') {
      load()
    }
  })

  useEffect(() => {
    load()
    const iv = setInterval(load, 25000) // light fallback poll only
    return () => clearInterval(iv)
  }, [activeUser])

  useEffect(() => {
    if (!qrTable) {
      setQrUrl(null)
      return
    }
    let cancelled = false
    setQrUrl(null)
    apiJson(`/api/qr/${encodeURIComponent(qrTable.id)}/info`)
      .then((info) => {
        if (!cancelled && info?.url) setQrUrl(info.url)
      })
      .catch(() => {
        if (!cancelled) setQrUrl(null)
      })
    return () => { cancelled = true }
  }, [qrTable?.id])

  const toggleWatch = async (table: any) => {
    if (table.is_watching) {
      await apiJson(`/api/tables/${table.id}/watch?watcher_id=${encodeURIComponent(watcherId)}`, { method: 'DELETE' })
    } else {
      await apiJson(`/api/tables/${table.id}/watch`, {
        method: 'POST',
        body: JSON.stringify({ watcher_id: watcherId }),
      })
    }
    await load()
  }

  const shown = tables.filter((t) => {
    if (filter !== 'all' && t.zone !== filter) return false
    if (outletOnly && !t.has_outlet) return false
    if (floorFilter !== 'all' && String(t.floor) !== floorFilter) return false
    return true
  })
  const freeLib = tables.filter((t) => t.zone === 'library' && !t.occupied).length
  const freeCmp = tables.filter((t) => t.zone === 'campus' && !t.occupied).length
  const collabCount = tables.filter((t) => t.zone === 'campus' && t.occupied && t.session?.collab_enabled).length
  const floors = Array.from(new Set(tables.map((t) => t.floor))).sort()

  const sendPing = async () => {
    if (!pingTarget) return
    const senderToken = localStorage.getItem(`weata_seat_token_${pingFrom.toUpperCase()}`)
    if (!senderToken) {
      setPingStatus(`You must be checked into ${pingFrom} on this device to send a ping.`)
      return
    }
    try {
      await apiJson('/api/collab/ping', {
        method: 'POST',
        body: JSON.stringify({
          from_table_id: pingFrom,
          from_session_token: senderToken,
          to_table_id: pingTarget.id,
          message: pingMsg,
        }),
      })
      setPingStatus(`Ping sent to ${pingTarget.id}!`)
      setTimeout(() => { setPingTarget(null); setPingStatus(null) }, 1200)
    } catch (e: any) {
      setPingStatus(e.message)
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Library &amp; Campus Seats</h1>
          <p className="text-xs text-slate-400">
            <span className="text-indigo-300">Library QR</span> = Pomodoro only · <span className="text-cyan-300">Campus QR</span> = optional collab · <span className="text-amber-300">Session token locked</span>
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => { setScanExpectedId(null); setScanOpen(true) }}
            className="px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs flex items-center gap-1.5 shadow-lg shadow-emerald-500/20"
          >
            <ScanLine className="w-4 h-4" /> Scan Table QR
          </button>
          <a
            href="/api/qr-sheet"
            target="_blank"
            rel="noreferrer"
            className="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-200 flex items-center gap-1.5"
          >
            <Printer className="w-3.5 h-3.5" /> Print All QRs
          </a>
        </div>
      </div>

      {/* Live Push Indicator / Toast */}
      {liveToast && (
        <div className="inline-flex items-center gap-2 rounded-full bg-cyan-500/15 border border-cyan-400/35 px-3.5 py-1.5 text-xs font-medium text-cyan-200">
          <Radio className="w-3.5 h-3.5 text-cyan-300 animate-pulse" /> {liveToast}
        </div>
      )}

      {/* Live Watch-Seat Alerts */}
      {alerts.length > 0 && (
        <div className="space-y-1.5">
          {alerts.map((a, i) => (
            <div key={`${a.id}-${i}`} className="flex items-center justify-between gap-2 rounded-2xl bg-emerald-500/15 border border-emerald-400/40 px-4 py-2.5 text-xs text-emerald-100">
              <div className="flex items-center gap-2">
                <Bell className="w-4 h-4 text-emerald-300" />
                <span><strong>{a.table_id} ({a.label})</strong> just opened up in {a.building}!</span>
              </div>
              <div className="flex items-center gap-2">
                <button onClick={() => { setScanExpectedId(a.table_id); setScanOpen(true) }} className="px-2.5 py-1 rounded-lg bg-emerald-500 text-slate-950 font-semibold">Scan to Claim</button>
                <button onClick={() => setAlerts((prev) => prev.filter((_, idx) => idx !== i))} className="text-emerald-200/70 hover:text-white"><X className="w-3.5 h-3.5" /></button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex items-center gap-1 bg-slate-900 p-1 rounded-xl border border-slate-800 text-xs">
          {[
            { id: 'all', label: `All (${tables.length})` },
            { id: 'library', label: `Library (${freeLib} free)` },
            { id: 'campus', label: `Campus (${freeCmp} free · ${collabCount} collab)` },
          ].map((f) => (
            <button
              key={f.id}
              onClick={() => setFilter(f.id as any)}
              className={`px-3 py-1.5 rounded-lg font-medium transition ${filter === f.id ? 'bg-slate-700 text-white' : 'text-slate-400 hover:text-slate-200'}`}
            >
              {f.label}
            </button>
          ))}
        </div>

        <button
          onClick={() => setOutletOnly(!outletOnly)}
          className={`px-3 py-1.5 rounded-xl border text-xs font-medium flex items-center gap-1 transition ${outletOnly ? 'bg-amber-500/20 border-amber-400/50 text-amber-200' : 'bg-slate-900 border-slate-800 text-slate-400'}`}
        >
          <Plug className="w-3.5 h-3.5" /> Outlets
        </button>

        <select
          value={floorFilter}
          onChange={(e) => setFloorFilter(e.target.value)}
          className="px-3 py-1.5 rounded-xl bg-slate-900 border border-slate-800 text-xs text-slate-300"
        >
          <option value="all">All Floors</option>
          {floors.map((fl) => <option key={fl} value={String(fl)}>Floor {fl}</option>)}
        </select>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
        {shown.map((t) => {
          const isLib = t.zone === 'library'
          const occ = t.occupied
          const collab = occ && t.session?.collab_enabled
          return (
            <div
              key={t.id}
              className={`card-glass rounded-2xl p-4 flex flex-col justify-between gap-3 border transition ${
                occ
                  ? collab
                    ? 'border-cyan-500/40'
                    : 'border-amber-500/30'
                  : 'border-emerald-500/25 hover:border-emerald-400/50'
              }`}
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs font-bold text-slate-300">{t.id}</span>
                      <span className={`text-[10px] font-semibold uppercase px-2 py-0.5 rounded-full ${isLib ? 'bg-indigo-500/20 text-indigo-300' : 'bg-cyan-500/20 text-cyan-300'}`}>
                        {isLib ? 'Focus Only' : 'Collab Allowed'}
                      </span>
                    </div>
                    <h3 className="text-sm font-semibold text-white mt-1">{t.label}</h3>
                    <p className="text-xs text-slate-400">{t.building} · Floor {t.floor} · {t.capacity} seats</p>
                  </div>
                  <div className="flex items-center gap-1.5">
                    {t.has_outlet ? <span title="Power outlet" className="p-1.5 rounded-lg bg-slate-800/80 text-amber-300"><Plug className="w-3.5 h-3.5" /></span> : null}
                    <button onClick={() => setQrTable(t)} title="Show printable QR" className="p-1.5 rounded-lg bg-slate-800/80 text-slate-300 hover:text-white">
                      <QrCode className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>

                <div className="mt-3">
                  {!occ ? (
                    <div className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-300 bg-emerald-500/10 border border-emerald-500/20 px-2.5 py-1 rounded-full">
                      <span className="w-2 h-2 rounded-full bg-emerald-400" /> Available now
                    </div>
                  ) : (
                    <div className="space-y-1.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <div className={`inline-flex items-center gap-1.5 text-xs font-medium px-2.5 py-1 rounded-full ${
                          t.session.status === 'break'
                            ? 'text-sky-300 bg-sky-500/10 border border-sky-500/25'
                            : 'text-amber-300 bg-amber-500/10 border border-amber-500/25'
                        }`}>
                          <Clock className="w-3.5 h-3.5" />
                          {t.session.status === 'break' ? `On break · ${t.session.break_minutes_left}m` : `Occupied · free in ${t.session.minutes_left}m`}
                        </div>
                        {t.watcher_count > 0 && (
                          <span className="text-[10px] px-2 py-0.5 rounded-full bg-slate-800 text-amber-200">{t.watcher_count} watching</span>
                        )}
                      </div>
                      {t.session.course_tag && (
                        <div className="text-xs text-slate-300 flex items-center gap-1.5">
                          <BookOpen className="w-3.5 h-3.5 text-slate-400" />
                          <span>{t.session.course_tag}{t.session.owner_alias ? ` · ${t.session.owner_alias}` : ''}</span>
                        </div>
                      )}
                      {collab && (
                        <div className="text-xs text-cyan-200 bg-cyan-500/10 border border-cyan-500/25 rounded-xl px-2.5 py-1.5 flex items-start gap-1.5">
                          <Users className="w-3.5 h-3.5 shrink-0 mt-0.5 text-cyan-300" />
                          <span>{t.session.collab_note || 'Open to collaborate!'}</span>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>

              <div className="flex gap-2">
                {!occ ? (
                  <button
                    onClick={() => { setScanExpectedId(t.id); setScanOpen(true) }}
                    className="flex-1 py-2 rounded-xl bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/35 text-xs font-semibold text-emerald-200 flex items-center justify-center gap-1.5 transition"
                  >
                    <ScanLine className="w-3.5 h-3.5" /> Scan QR to Claim
                  </button>
                ) : (
                  <button
                    onClick={() => onOpenDesk(t.id, t.zone, false)}
                    className="flex-1 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-white transition"
                  >
                    Open Desk
                  </button>
                )}
                {occ && (
                  <button
                    onClick={() => toggleWatch(t)}
                    title={t.is_watching ? 'Stop watching' : 'Notify me when free'}
                    className={`px-3 py-2 rounded-xl border text-xs font-semibold flex items-center gap-1 transition ${
                      t.is_watching
                        ? 'bg-amber-500/20 border-amber-400/40 text-amber-200'
                        : 'bg-slate-900 border-slate-700 text-slate-300 hover:text-white'
                    }`}
                  >
                    {t.is_watching ? <BellOff className="w-3.5 h-3.5" /> : <Bell className="w-3.5 h-3.5" />}
                    {t.is_watching ? 'Watching' : 'Watch'}
                  </button>
                )}
                {collab && (
                  <button
                    onClick={() => setPingTarget(t)}
                    className="px-3 py-2 rounded-xl bg-cyan-500/20 hover:bg-cyan-500/30 border border-cyan-500/30 text-cyan-200 text-xs font-semibold flex items-center gap-1"
                  >
                    <Send className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
            </div>
          )
        })}
      </div>

      {/* Printable QR Modal */}
      {qrTable && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="card-glass w-full max-w-xs rounded-3xl p-5 text-center space-y-3">
            <div className="flex justify-between items-center">
              <span className="font-mono text-xs font-bold text-slate-300">{qrTable.id}</span>
              <button onClick={() => setQrTable(null)} className="p-1.5 rounded-full bg-slate-800 text-slate-300"><X className="w-4 h-4" /></button>
            </div>
            <img src={`/api/qr/${qrTable.id}`} alt={`QR for ${qrTable.id}`} className="w-52 h-52 mx-auto rounded-2xl bg-white p-2" />
            <div>
              <h3 className="font-semibold text-white text-sm">{qrTable.label}</h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Zone tag: <strong className={qrTable.zone === 'library' ? 'text-indigo-300' : 'text-cyan-300'}>{qrTable.zone.toUpperCase()}</strong> — {qrTable.zone === 'library' ? 'Pomodoro only' : 'Optional collab enabled'}
              </p>
            </div>
            {qrUrl && (
              <div className="font-mono text-[10px] text-slate-300 bg-slate-900 border border-slate-800 rounded-xl px-2.5 py-2 break-all select-all">
                {qrUrl}
              </div>
            )}
            <p className="text-[11px] text-slate-400">Scan this sticker with your phone camera or the Scan Table QR button to claim.</p>
          </div>
        </div>
      )}

      <QrScannerModal
        open={scanOpen}
        expectedTableId={scanExpectedId}
        onClose={() => { setScanOpen(false); setScanExpectedId(null) }}
        onScanned={(tid, code) => {
          setScanOpen(false)
          setScanExpectedId(null)
          const found = tables.find((t) => t.id.toUpperCase() === tid.toUpperCase())
          onOpenDesk(tid, found?.zone || (tid.startsWith('CMP') ? 'campus' : 'library'), true, code)
        }}
      />

      {/* Collab Ping Modal */}
      {pingTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="card-glass w-full max-w-sm rounded-3xl p-5 space-y-3">
            <div className="flex justify-between items-center">
              <h3 className="font-semibold text-white">Ping {pingTarget.id}</h3>
              <button onClick={() => setPingTarget(null)} className="p-1.5 rounded-full bg-slate-800 text-slate-300"><X className="w-4 h-4" /></button>
            </div>
            <p className="text-xs text-slate-400">Selective campus collab ping (never available in Library focus zones).</p>
            <select value={pingFrom} onChange={(e) => setPingFrom(e.target.value)} className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm">
              {tables.filter((t) => t.zone === 'campus').map((t) => <option key={t.id} value={t.id}>From {t.id} ({t.label})</option>)}
            </select>
            <textarea value={pingMsg} onChange={(e) => setPingMsg(e.target.value)} rows={2} className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm" />
            {pingStatus && <div className="text-xs text-emerald-300">{pingStatus}</div>}
            <button onClick={sendPing} className="w-full py-2.5 rounded-xl bg-cyan-500 text-slate-950 font-semibold text-sm flex items-center justify-center gap-2">
              <Send className="w-4 h-4" /> Send P2P Ping
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
