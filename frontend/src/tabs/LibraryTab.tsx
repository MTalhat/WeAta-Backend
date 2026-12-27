import React, { useEffect, useState } from 'react'
import { BookOpen, Clock, Plug, QrCode, Send, Users, X } from 'lucide-react'
import { apiJson } from '../api'

interface Props {
  onOpenDesk: (tableId: string, zone: string) => void
}

export default function LibraryTab({ onOpenDesk }: Props) {
  const [tables, setTables] = useState<any[]>([])
  const [filter, setFilter] = useState<'all' | 'library' | 'campus'>('all')
  const [qrTable, setQrTable] = useState<any>(null)
  const [pingTarget, setPingTarget] = useState<any>(null)
  const [pingFrom, setPingFrom] = useState('CMP-02')
  const [pingMsg, setPingMsg] = useState('Grabbing coffee in 10m — want to review?')
  const [pingStatus, setPingStatus] = useState<string | null>(null)

  const load = async () => {
    const data = await apiJson('/api/tables')
    setTables(data.tables || [])
  }

  useEffect(() => {
    load()
    const iv = setInterval(load, 10000)
    return () => clearInterval(iv)
  }, [])

  const shown = tables.filter((t) => filter === 'all' || t.zone === filter)
  const freeLib = tables.filter((t) => t.zone === 'library' && !t.occupied).length
  const freeCmp = tables.filter((t) => t.zone === 'campus' && !t.occupied).length
  const collabCount = tables.filter((t) => t.zone === 'campus' && t.occupied && t.session?.collab_enabled).length

  const sendPing = async () => {
    if (!pingTarget) return
    try {
      await apiJson('/api/collab/ping', {
        method: 'POST',
        body: JSON.stringify({ from_table_id: pingFrom, to_table_id: pingTarget.id, message: pingMsg }),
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
            <span className="text-emerald-300">Library QR</span> = Pomodoro only · <span className="text-cyan-300">Campus QR</span> = optional collab mode
          </p>
        </div>
        <div className="flex items-center gap-1.5 bg-slate-900 p-1 rounded-xl border border-slate-800 text-xs">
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
                      <div className={`inline-flex items-center gap-1.5 text-xs font-medium px-2.5 py-1 rounded-full ${
                        t.session.status === 'break'
                          ? 'text-sky-300 bg-sky-500/10 border border-sky-500/25'
                          : 'text-amber-300 bg-amber-500/10 border border-amber-500/25'
                      }`}>
                        <Clock className="w-3.5 h-3.5" />
                        {t.session.status === 'break' ? `On break · ${t.session.break_minutes_left}m` : `Occupied · free in ${t.session.minutes_left}m`}
                      </div>
                      {t.session.course_tag && (
                        <div className="text-xs text-slate-300 flex items-center gap-1.5">
                          <BookOpen className="w-3.5 h-3.5 text-slate-400" />
                          <span>{t.session.course_tag}</span>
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
                <button
                  onClick={() => onOpenDesk(t.id, t.zone)}
                  className="flex-1 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-white transition"
                >
                  {occ ? 'Open Desk Timer' : 'Scan / Check In'}
                </button>
                {collab && (
                  <button
                    onClick={() => setPingTarget(t)}
                    className="px-3 py-2 rounded-xl bg-cyan-500/20 hover:bg-cyan-500/30 border border-cyan-500/30 text-cyan-200 text-xs font-semibold flex items-center gap-1"
                  >
                    <Send className="w-3.5 h-3.5" /> Ping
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
            <button onClick={() => { onOpenDesk(qrTable.id, qrTable.zone); setQrTable(null) }} className="w-full py-2.5 rounded-xl bg-emerald-500 text-slate-950 font-semibold text-sm">
              Simulate Scan Now
            </button>
          </div>
        </div>
      )}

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
