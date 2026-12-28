import React, { useCallback, useEffect, useRef, useState } from 'react'
import { Brain, ChevronDown, Trash2 } from 'lucide-react'
import { myJson } from '../api'

type Hint = {
  id: number
  kind: 'tercih' | 'hedef' | 'durum'
  text: string
  source: string
  created_at: string
}
type Memory = { enabled: boolean; records: Hint[]; limit: number; full: boolean }

const labels = { tercih: 'Tercih', hedef: 'Hedef', durum: 'Durum' }
const endpoint = '/api/memory'
const changed = 'weata-memory-changed'
const date = new Intl.DateTimeFormat('tr-TR', { day: 'numeric', month: 'long', year: 'numeric' })

export default function MemoryPanel() {
  const [data, setData] = useState<Memory | null>(null)
  const [expanded, setExpanded] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const latest = useRef(0)

  const reload = useCallback(async () => {
    const request = ++latest.current
    try {
      const current = await myJson<Memory>(endpoint)
      if (request === latest.current) {
        setData(current)
        setError('')
        setConfirm(false)
      }
    } catch {
      if (request === latest.current) {
        setData(null)
        setError('Hafıza yüklenemedi.')
      }
    }
  }, [])

  useEffect(() => {
    reload()
    window.addEventListener(changed, reload)
    return () => {
      latest.current++
      window.removeEventListener(changed, reload)
    }
  }, [reload])

  const update = async (path: string, options: RequestInit) => {
    setBusy(true)
    setError('')
    setConfirm(false)
    const request = ++latest.current
    try {
      const next = await myJson<Memory>(endpoint + path, options)
      if (request === latest.current) setData(next)
      window.dispatchEvent(new Event(changed))
    } catch {
      await reload()
      setError('Değişiklik kaydedilemedi. Tekrar dene.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card-glass rounded-2xl text-sm" aria-label="Hafıza">
      <button type="button" className="flex items-center w-full gap-2 text-left p-4 rounded-2xl hover:bg-white/5"
        aria-expanded={expanded} aria-controls="memory-settings" onClick={() => { setExpanded(!expanded); setConfirm(false) }}>
        <Brain className="w-4 h-4 shrink-0 text-teal-300" aria-hidden="true" />
        <span className="font-semibold text-white">Beni nasıl tanıyor?</span>
        <span className={`ml-auto text-xs ${data?.full ? 'text-amber-300' : 'text-slate-300'}`}>
          {data ? `${data.enabled ? 'Açık' : 'Kapalı'} · ${data.full ? 'Dolu' : data.records.length + ' kayıt'}` : error ? 'Yüklenemedi' : 'Yükleniyor'}
        </span>
        <ChevronDown className={`w-4 h-4 shrink-0 text-slate-400 ${expanded ? 'rotate-180' : ''}`} aria-hidden="true" />
      </button>
      <div hidden={!expanded} id="memory-settings" className="px-4 pb-4 space-y-3">
        <p className="text-xs leading-5 text-slate-300">
          Mesajların yanıt almak için OpenRouter üzerinden modele gönderilir. Hafıza açıksa uygun ifadeler, tercihlerini ve hedeflerini belirlemek için ayrıca incelenir.
        </p>
        {error && <p role="alert" className="text-rose-300">{error}{' '}
          <button type="button" onClick={reload} className="underline underline-offset-4">Yenile</button>
        </p>}
        {data && (
          <>
            <div className="border-t border-slate-700 pt-3 space-y-1.5">
              <label className="flex items-center gap-2 font-medium text-slate-100">
                <input type="checkbox" className="w-4 h-4 accent-teal-400" checked={data.enabled} disabled={busy}
                  onChange={(e) => update('', { method: 'PUT', body: JSON.stringify({ enabled: e.target.checked }) })} />
                Hafızayı kullan
              </label>
              <p className="text-xs leading-5 text-slate-300">
                {data.enabled ? 'Sohbette paylaştığın çalışma tercihlerini ve hedeflerini hatırlar. Sohbeti temizlemek bu kayıtları silmez.'
                  : 'Yeni bilgi kaydedilmez. Buradaki kayıtlar, hafızayı açana kadar sohbette ve önerilerde kullanılmaz.'}
              </p>
            </div>
            {data.full && <p role="status" className="text-amber-300">Hafıza dolu. Yeni bilgi eklemek için {data.limit} kayıttan birini sil.</p>}
            {data.records.length ? (
              <>
                <ul className="divide-y divide-slate-700">
                  {data.records.map((r) => (
                    <li key={r.id} className="flex items-start gap-3 py-3">
                      <div className="flex-1 min-w-0 break-words space-y-1">
                        <div className="text-xs text-slate-400">
                          {labels[r.kind]} · <time dateTime={r.created_at}>{date.format(new Date(r.created_at))}</time>
                        </div>
                        <p className="text-slate-100">{r.text}</p>
                        <p className="text-xs text-slate-400">Mesajından “{r.source}”</p>
                      </div>
                      <button type="button" disabled={busy} aria-label={`Kaydı sil: ${r.text}`}
                        onClick={() => update(`/${r.id}`, { method: 'DELETE' })}
                        className="inline-flex items-center gap-1.5 px-2 py-2 text-xs rounded-lg text-slate-300 hover:bg-rose-500/10 hover:text-rose-200 disabled:opacity-50">
                        <Trash2 aria-hidden="true" className="w-3.5 h-3.5" /> Sil
                      </button>
                    </li>
                  ))}
                </ul>
                {confirm ? (
                  <div className="flex gap-3 items-center flex-wrap text-sm">
                    <p className="text-slate-200">Tüm kayıtlar kalıcı olarak silinsin mi?</p>
                    <button type="button" className="rounded-lg py-2 px-3 bg-rose-500/15 text-rose-200" disabled={busy} onClick={() => update('', { method: 'DELETE' })}>Evet, sil</button>
                    <button type="button" className="text-slate-300" onClick={() => setConfirm(false)}>Vazgeç</button>
                  </div>
                ) : (
                  <button type="button" className="text-xs text-rose-300 underline underline-offset-4 disabled:opacity-50" disabled={busy} onClick={() => setConfirm(true)}>Hepsini sil</button>
                )}
              </>
            ) : <p className="text-slate-400">Henüz kayıt yok.</p>}
          </>
        )}
      </div>
    </section>
  )
}
