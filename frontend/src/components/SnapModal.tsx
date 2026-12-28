import React, { useState } from 'react'
import UploadNotice from './UploadNotice'
import { Camera, CheckCircle2, Loader2, ShieldCheck, X } from 'lucide-react'
import { apiForm, BUILDINGS, compressImage, getActiveUser } from '../api'

interface Props {
  open: boolean
  onClose: () => void
  onRouted: (tab: string) => void
}

export default function SnapModal({ open, onClose, onRouted }: Props) {
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const [building, setBuilding] = useState('Engineering Hall')
  const [location, setLocation] = useState('Main Corridor')
  const [note, setNote] = useState('')
  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState<any>(null)
  const [error, setError] = useState<string | null>(null)

  if (!open) return null

  const onPick = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]
    if (!f) return
    setFile(f)
    setPreview(URL.createObjectURL(f))
    setResult(null)
    setError(null)
  }

  const submit = async () => {
    if (!file) return
    setLoading(true)
    setError(null)
    try {
      const small = await compressImage(file, 768)
      const fd = new FormData()
      fd.append('image', small)
      fd.append('building', building)
      fd.append('location', location)
      fd.append('note', note)
      const uid = getActiveUser()
      const res = await apiForm('/api/snap', fd, uid ? { 'X-User-Id': encodeURIComponent(uid) } : undefined)
      setResult(res)
    } catch (err: any) {
      setError(err.message || 'Failed to analyze photo')
    } finally {
      setLoading(false)
    }
  }

  const resetAndClose = () => {
    setFile(null)
    setPreview(null)
    setNote('')
    setResult(null)
    setError(null)
    onClose()
  }

  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/70 p-0 sm:p-4 backdrop-blur-sm">
      <div className="card-glass w-full max-w-lg rounded-t-3xl sm:rounded-3xl p-5 shadow-2xl max-h-[90dvh] overflow-y-auto">
        <div className="flex items-center justify-between mb-4">
          <div>
            <h2 className="text-lg font-semibold text-white">Universal Campus Snap</h2>
            <p className="text-xs text-slate-400">Fotoğrafın içeriğine göre yoğunluk, kayıp eşya veya şikâyet işlemi başlatılır.</p>
          </div>
          <button onClick={resetAndClose} className="p-2 rounded-full bg-slate-800/80 text-slate-300 hover:text-white">
            <X className="w-4 h-4" />
          </button>
        </div>

        {!result ? (
          <div className="space-y-3">
            <UploadNotice />
            <label className="flex flex-col items-center justify-center border-2 border-dashed border-slate-700 hover:border-emerald-500/60 rounded-2xl p-5 cursor-pointer bg-slate-900/50 transition">
              {preview ? (
                <img src={preview} alt="preview" className="max-h-48 rounded-xl object-contain" />
              ) : (
                <>
                  <Camera className="w-9 h-9 text-emerald-400 mb-2" />
                  <span className="text-sm font-medium text-slate-200">Take or choose a campus photo</span>
                  <span className="text-xs text-slate-500 mt-1">Yüklemeden önce görüntü boyutu küçültülür.</span>
                </>
              )}
              <input type="file" accept="image/*" capture="environment" className="hidden" onChange={onPick} />
            </label>

            <div className="grid grid-cols-2 gap-2">
              <select value={building} onChange={(e) => setBuilding(e.target.value)} className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm">
                {BUILDINGS.map((b) => <option key={b}>{b}</option>)}
              </select>
              <input
                value={location}
                onChange={(e) => setLocation(e.target.value)}
                placeholder="Spot (e.g., 2F Atrium)"
                className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm"
              />
            </div>

            <input
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="Optional short note..."
              className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm"
            />

            <div className="flex items-center gap-2 text-[11px] text-emerald-300/90 bg-emerald-500/10 border border-emerald-500/20 rounded-xl px-3 py-2">
              <ShieldCheck className="w-4 h-4 shrink-0" />
              <span>Yüzleri ve kişisel bilgileri fotoğrafı çekmeden önce kapat.</span>
            </div>

            {error && <div className="text-xs text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-xl px-3 py-2">{error}</div>}

            <button
              onClick={submit}
              disabled={!file || loading}
              className="w-full py-3 rounded-xl bg-emerald-500 hover:bg-emerald-400 disabled:opacity-40 text-slate-950 font-semibold text-sm flex items-center justify-center gap-2 transition"
            >
              {loading ? <><Loader2 className="w-4 h-4 animate-spin" /> Fotoğraf inceleniyor…</> : <><Camera className="w-4 h-4" /> Analyze &amp; Route</>}
            </button>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="flex items-start gap-3 p-4 rounded-2xl bg-emerald-500/10 border border-emerald-500/30">
              <CheckCircle2 className="w-6 h-6 text-emerald-400 shrink-0 mt-0.5" />
              <div>
                <div className="text-sm font-semibold text-white">
                  Routed to <span className="uppercase text-emerald-300">{result.route.replace('_', ' ')}</span>
                  <span className="text-xs font-normal text-slate-400 ml-2">{(result.latency_ms / 1000).toFixed(1)} sn</span>
                </div>
                {result.privacy_note && <p className="text-xs text-emerald-200/80 mt-1">{result.privacy_note}</p>}
                {result.deduplicated && <p className="text-xs text-amber-300 mt-1">Merged into an existing nearby complaint cluster!</p>}
              </div>
            </div>
            <div className="flex gap-2">
              <button
                onClick={() => {
                  const map: Record<string, string> = { meal: 'yogunluk', yogunluk: 'yogunluk', lost_found: 'lost-found', complaint: 'complaints' }
                  const target = map[result.route] || 'home'
                  resetAndClose()
                  onRouted(target)
                }}
                className="flex-1 py-2.5 rounded-xl bg-emerald-500 text-slate-950 font-semibold text-sm"
              >
                Open Tab
              </button>
              <button onClick={resetAndClose} className="px-4 py-2.5 rounded-xl bg-slate-800 text-slate-200 text-sm">
                Close
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
