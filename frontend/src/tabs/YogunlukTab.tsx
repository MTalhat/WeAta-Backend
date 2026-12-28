import React, { useEffect, useState } from 'react'
import UploadNotice from '../components/UploadNotice'
import { Activity, Camera, Film, Loader2, ShieldCheck, Users, Video } from 'lucide-react'
import { apiForm, apiJson, compressImage, timeAgo, VENUES } from '../api'

const DENSITY_VENUES = [
  ...VENUES,
  'Merkez Kütüphane Girişi',
  'Ring Durağı',
]

export default function YogunlukTab() {
  const [venues, setVenues] = useState<any[]>([])
  const [history, setHistory] = useState<any[]>([])
  const [venue, setVenue] = useState(DENSITY_VENUES[0])
  const [loadingMode, setLoadingMode] = useState<'video' | 'image' | null>(null)
  const [videoPreview, setVideoPreview] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)

  const load = async () => {
    const data = await apiJson('/api/yogunluk')
    setVenues(data.venues || [])
    setHistory(data.history || [])
  }

  useEffect(() => {
    load()
    return () => {
      if (videoPreview) URL.revokeObjectURL(videoPreview)
    }
  }, [])

  const onVideoUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]
    if (!f) return
    if (videoPreview) URL.revokeObjectURL(videoPreview)
    setVideoPreview(URL.createObjectURL(f))
    setLoadingMode('video')
    setMsg(null)
    setErr(null)
    try {
      const fd = new FormData()
      fd.append('video', f)
      fd.append('venue', venue)
      const res = await apiForm('/api/yogunluk/video', fd)
      const p = res.pulse
      setMsg(
        `${venue} yoğunluğu güncellendi: %${p.density_percent} (${p.crowd_label}) · ~${p.est_people} kişi · ~${p.est_wait_min} dk bekleme · ${res.frames_analyzed} kare analiz edildi (${(res.latency_ms / 1000).toFixed(1)}s, ${res.model}). ${res.privacy_note}`,
      )
      await load()
    } catch (error: any) {
      setErr(`Hata: ${error.message}`)
    } finally {
      setLoadingMode(null)
      e.target.value = ''
    }
  }

  const onPhotoSnap = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]
    if (!f) return
    setLoadingMode('image')
    setMsg(null)
    setErr(null)
    try {
      const small = await compressImage(f, 768)
      const fd = new FormData()
      fd.append('image', small)
      fd.append('venue', venue)
      const res = await apiForm('/api/yogunluk/snap', fd)
      const p = res.pulse
      setMsg(
        `${venue} yoğunluğu (fotoğraf): %${p.density_percent} (${p.crowd_label}) · ~${p.est_people} kişi · ~${p.est_wait_min} dk (${(res.latency_ms / 1000).toFixed(1)}s). ${res.privacy_note}`,
      )
      await load()
    } catch (error: any) {
      setErr(`Hata: ${error.message}`)
    } finally {
      setLoadingMode(null)
      e.target.value = ''
    }
  }

  const crowdColor = (lvl: string) =>
    lvl === 'low'
      ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
      : lvl === 'medium'
        ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
        : 'bg-rose-500/15 text-rose-300 border-rose-500/30'

  const barColor = (lvl: string) =>
    lvl === 'low' ? 'bg-emerald-400' : lvl === 'medium' ? 'bg-amber-400' : 'bg-rose-400'

  const crowdText = (v: any) =>
    v.crowd_label || (v.crowd_level === 'low' ? 'Az Yoğun' : v.crowd_level === 'medium' ? 'Orta Yoğun' : 'Çok Yoğun')

  const pctValue = (v: any) =>
    typeof v.density_percent === 'number'
      ? v.density_percent
      : v.crowd_level === 'low'
        ? 30
        : v.crowd_level === 'medium'
          ? 62
          : 90

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Canlı Yoğunluk Analizi</h1>
          <p className="text-xs text-slate-400">
            Fotoğraftan veya videodan seçilen karelerle yoğunluk yüzdesi tahmin edilir.
          </p>
        </div>
        <div className="flex items-center gap-2 text-xs text-emerald-300 bg-emerald-500/10 border border-emerald-500/20 rounded-xl px-3 py-1.5">
          <ShieldCheck className="w-4 h-4" /> Yüzlerin görünmediği bir açı seç
        </div>
      </div>

      {/* Video & Photo Upload Bar */}
      <div className="card-glass rounded-2xl p-4 space-y-3">
        <UploadNotice video />
        <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3">
          <select
            value={venue}
            onChange={(e) => setVenue(e.target.value)}
            className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2.5 text-sm flex-1"
          >
            {DENSITY_VENUES.map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>

          <label className="cursor-pointer py-2.5 px-5 rounded-xl bg-amber-400 hover:bg-amber-300 text-slate-950 font-semibold text-sm flex items-center justify-center gap-2 transition">
            {loadingMode === 'video' ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" /> Video analiz ediliyor…
              </>
            ) : (
              <>
                <Video className="w-4 h-4" /> Video Yükle
              </>
            )}
            <input
              type="file"
              accept="video/*"
              className="hidden"
              onChange={onVideoUpload}
              disabled={loadingMode !== null}
            />
          </label>

          <label className="cursor-pointer py-2.5 px-4 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-100 border border-slate-700 font-semibold text-sm flex items-center justify-center gap-2 transition">
            {loadingMode === 'image' ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" /> Sayılıyor…
              </>
            ) : (
              <>
                <Camera className="w-4 h-4" /> Fotoğraf
              </>
            )}
            <input
              type="file"
              accept="image/*"
              capture="environment"
              className="hidden"
              onChange={onPhotoSnap}
              disabled={loadingMode !== null}
            />
          </label>
        </div>

        {videoPreview && (
          <video
            src={videoPreview}
            controls
            muted
            className="w-full max-h-52 rounded-xl border border-slate-800 bg-black object-contain"
          />
        )}
      </div>

      {msg && (
        <div className="text-xs text-emerald-200 bg-emerald-500/10 border border-emerald-500/30 rounded-2xl px-4 py-3">
          {msg}
        </div>
      )}
      {err && (
        <div className="text-xs text-rose-200 bg-rose-500/10 border border-rose-500/30 rounded-2xl px-4 py-3">
          {err}
        </div>
      )}

      {/* Venue Density Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        {venues.map((v) => {
          const pct = pctValue(v)
          return (
            <div key={v.id} className="card-glass rounded-2xl p-4 space-y-3">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-1.5 text-sm font-semibold text-white">
                    <Activity className="w-4 h-4 text-amber-300" /> {v.venue}
                  </div>
                  <span className="text-[11px] text-slate-500">
                    {timeAgo(v.created_at)}
                    {v.media_type === 'video' ? ` · 🎥 ${v.frames_analyzed || 1} kare` : ''}
                  </span>
                </div>
                <span className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full border ${crowdColor(v.crowd_level)}`}>
                  {crowdText(v)}
                </span>
              </div>

              <div className="flex items-baseline justify-between gap-2">
                <div className="flex items-baseline gap-2">
                  <span className="text-3xl font-bold text-white">%{pct}</span>
                  <span className="text-xs text-slate-400">yoğunluk</span>
                </div>
                <span className="text-xs text-slate-300 font-mono">~{v.est_wait_min} dk</span>
              </div>

              <div className="h-2 rounded-full bg-slate-800 overflow-hidden">
                <div
                  className={`h-full rounded-full transition-all ${barColor(v.crowd_level)}`}
                  style={{ width: `${Math.max(6, Math.min(100, pct))}%` }}
                />
              </div>

              <div className="flex items-center justify-between text-xs text-slate-400">
                <span className="flex items-center gap-1">
                  <Users className="w-3.5 h-3.5" /> ~{v.est_people} kişi
                </span>
                {v.trend_label && <span>Trend: {v.trend_label}</span>}
              </div>

              {v.note && <p className="text-xs text-slate-400">{v.note}</p>}
            </div>
          )
        })}
      </div>

      {/* Recent Density History */}
      <div className="card-glass rounded-2xl p-4">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-3">
          Son Yoğunluk Ölçümleri
        </h3>
        <div className="divide-y divide-slate-800/80">
          {history.map((h) => (
            <div key={h.id} className="py-2.5 flex items-center justify-between text-xs gap-3">
              <div className="flex items-center gap-2 min-w-0">
                {h.media_type === 'video' ? (
                  <Film className="w-3.5 h-3.5 text-amber-300 shrink-0" />
                ) : (
                  <Camera className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                )}
                <span className="font-semibold text-slate-200 shrink-0">{h.venue}</span>
                <span className="text-slate-500 truncate">{h.note}</span>
              </div>
              <div className="shrink-0 text-right font-mono text-slate-300">
                %{pctValue(h)} · ~{h.est_people} kişi · ~{h.est_wait_min} dk
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
