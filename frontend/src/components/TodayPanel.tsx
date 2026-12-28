import MemoryPanel from './MemoryPanel'
import React, { useEffect, useRef, useState } from 'react'
import { AlertTriangle, CalendarClock, Check, GraduationCap, Loader2, SlidersHorizontal, X } from 'lucide-react'
import { myJson } from '../api'
import { displayText } from '../tabs/AgentTab'

interface Course { code: string; name: string }
interface Exam {
  id: number | string; course: string; date: string; time: string; place: string | null; days_left: number
  midterm: number | null; needed: number | null; reachable: boolean; raising: string | null
}
type Card =
  | ({ id: string; kind: 'exam' } & Omit<Exam, 'id'>)
  | { id: string; kind: 'sessions'; sessions: { id: number; course: string; topic: string; minutes: number }[] }
  | { id: string; kind: 'plan'; exams: Exam[]; missed: number; daily_minutes: number; version: string; details: Record<string, string | string[]> }
  | { id: string; kind: 'attendance'; course: Course; absent: number; limit: number; hours_left: number; day: string | null; starts: string | null; room: string | null }
type LimitKind = 'attendance_hours' | 'exam_days' | 'daily_minutes'
interface Rule { id: number; kind: LimitKind | 'hide'; card: string; value: number | null; course: Course | null }
interface Today { suggested_minutes?: number; cards: Card[]; rules: Rule[]; limits: Record<LimitKind, number>; skipped: string[] }

const SHOWN = 3
const text = (value: string | number = '') => String(displayText(value))
const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString('tr-TR', { day: 'numeric', month: 'long', weekday: 'short' })
const when = (days: number) => (days === 0 ? 'bugün' : days === 1 ? 'yarın' : `${days} gün sonra`)
const withCurrent = (options: number[], current: number) => [...new Set([...options, current])].sort((a, b) => a - b)

function goal(e: Omit<Exam, 'id'>): string {
  if (e.raising) return `Not yükseltme, şu an ${e.raising}`
  if (e.midterm == null) return ''
  return `Vize ${e.midterm} · ${e.reachable ? `geçmek için finalden ${e.needed}` : 'final tek başına geçirmiyor'}`
}

function ruleText(r: Rule): string {
  if (r.kind === 'attendance_hours') return `Devamsızlığı ${r.value} saat kala söyle`
  if (r.kind === 'exam_days') return `Sınavları ${r.value} gün kala söyle`
  if (r.kind === 'daily_minutes') return `Günde ${r.value} dk çalışma planla`
  if (r.card === 'plan') return 'Çalışma planı önerme'
  if (r.card === 'sessions') return 'Günün çalışmalarını gösterme'
  const course = r.course ? text(r.course.name) : 'Silinen sınav'
  return r.card.startsWith('exam') ? `${course} sınavını gösterme` : `${course} devamsızlığını gösterme`
}

/** What needs the student now. The server picks the cards with fixed rules; nothing is saved before a click here. */
export default function TodayPanel({ onStudy }: { onStudy?: () => void }) {
  const [data, setData] = useState<Today | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState('')
  const [all, setAll] = useState(false)
  const [settings, setSettings] = useState(false)
  const latest = useRef(0) // a slow older answer must not replace a newer one

  const show = async (request: Promise<Today>) => {
    const mine = ++latest.current
    const next = await request
    if (mine === latest.current) setData(next)
  }
  const reload = (daily?: number) => show(myJson(`/api/today${daily ? `?daily_minutes=${daily}` : ''}`))

  useEffect(() => {
    const refresh = () => reload().catch(() => setError('Bugünün kartları yüklenemedi.'))
    refresh()
    window.addEventListener('weata-memory-changed', refresh)
    return () => { latest.current++; window.removeEventListener('weata-memory-changed', refresh) }
  }, [])

  const act = async (key: string, work: () => Promise<void>) => {
    setBusy(key)
    setError('')
    setNotice('')
    try {
      await work()
    } catch (e) {
      setError(e instanceof Error ? text(e.message) : 'İşlem başarısız. Tekrar dene.')
      await reload().catch(() => {})
    } finally {
      setBusy('')
    }
  }
  const setRule = (body: object) => act('rule', () => show(myJson('/api/today/rules', { method: 'PUT', body: JSON.stringify(body) })))
  const dropRule = (id: number) => act('rule', () => show(myJson(`/api/today/rules/${id}`, { method: 'DELETE' })))
  const savePlan = (card: Extract<Card, { kind: 'plan' }>) => act('plan', async () => {
    const saved = await myJson('/api/today/plan', { method: 'POST', body: JSON.stringify({ daily_minutes: card.daily_minutes, version: card.version }) })
    await reload()
    setNotice(text(saved.result.message))
  })
  const finish = (id: number) => act(`session-${id}`, async () => {
    await myJson(`/api/today/sessions/${id}/done`, { method: 'POST' })
    await reload()
  })

  if (!data) return error ? <p role="alert" className="text-sm text-rose-300">{error}</p> : <div className="h-28 rounded-3xl bg-slate-900/50 animate-pulse" aria-label="Bugün yükleniyor" />

  const visibleAll = data.cards.filter((c) => c.kind !== 'attendance')
  const cards = all ? visibleAll : visibleAll.slice(0, SHOWN)
  const rest = visibleAll.length - cards.length
  const rules = data.rules.filter((r) => r.kind !== 'attendance_hours' && !r.card.startsWith('attendance:'))
  const select = 'rounded-lg bg-slate-900 border border-slate-700 px-2 py-1.5 text-sm text-slate-100 focus:outline-none focus:border-teal-400'

  const hide = (card: Card) => (
    <button disabled={!!busy} onClick={() => setRule({ kind: 'hide', card: card.id })} className="text-xs text-slate-400 hover:text-slate-200 underline underline-offset-4 disabled:opacity-50">
      Bunu gösterme
    </button>
  )

  const body = (card: Card) => {
    if (card.kind === 'exam') return (
      <>
        <h3 className="font-semibold text-white flex items-center gap-2"><CalendarClock className="w-4 h-4 shrink-0 text-amber-300" /> {text(card.course)} finali {when(card.days_left)}</h3>
        <p className="text-sm text-slate-300">{[`Saat ${card.time}`, card.place && text(card.place), goal(card)].filter(Boolean).join(' · ')}</p>
        <div>{hide(card)}</div>
      </>
    )
    if (card.kind === 'attendance') return (
      <>
        <h3 className="font-semibold text-white flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0 text-rose-300" />
          {text(card.course.name)}: {card.hours_left > 0 ? `${card.hours_left} saat devamsızlık hakkın kaldı` : card.hours_left === 0 ? 'devamsızlık hakkın bitti' : 'devamsızlık sınırını aştın'}
        </h3>
        <p className="text-sm text-slate-300">
          {card.limit} saatin {card.absent} saatini kullandın.{card.day && ` Ders: ${text(card.day)} ${card.starts}, ${text(card.room || '')}.`}
        </p>
        <div>{hide(card)}</div>
      </>
    )
    if (card.kind === 'sessions') return (
      <>
        <h3 className="font-semibold text-white flex items-center gap-2"><GraduationCap className="w-4 h-4 shrink-0 text-teal-300" /> Bugünkü çalışman</h3>
        <ul className="space-y-2">
          {card.sessions.map((s) => (
            <li key={s.id} className="flex items-center justify-between gap-3 text-sm">
              <span className="text-slate-200">{text(s.course)} · {s.minutes} dk<span className="block text-xs text-slate-400">{text(s.topic)}</span></span>
              <button disabled={!!busy} onClick={() => finish(s.id)} className="shrink-0 px-3 py-1.5 rounded-lg border border-teal-400/50 text-teal-200 hover:bg-teal-400/10 text-xs font-semibold flex items-center gap-1.5 disabled:opacity-50">
                {busy === `session-${s.id}` ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />} Bitirdim
              </button>
            </li>
          ))}
        </ul>
        <div>{hide(card)}</div>
      </>
    )
    const first = card.details['First sessions'] as string[]
    return (
      <>
        <h3 className="font-semibold text-white flex items-center gap-2">
          <GraduationCap className="w-4 h-4 shrink-0 text-teal-300" />
          {card.missed ? `${card.missed} çalışman yapılmadı, planı yeniledim` : 'Sınavların için çalışma planı hazır'}
        </h3>
        {!!card.exams.length && (
          <ul className="space-y-1.5 text-sm">
            {card.exams.map((e) => (
              <li key={e.id} className="text-slate-200">
                {text(e.course)} · {when(e.days_left)}
                {goal(e) && <span className="block text-xs text-slate-400">{goal(e)}</span>}
              </li>
            ))}
          </ul>
        )}
        <label className="flex items-center gap-2 text-sm text-slate-300">
          Günde
          <select className={select} value={card.daily_minutes} disabled={!!busy} onChange={(e) => { const daily = Number(e.target.value); act('preview', () => reload(daily)) }}>
            {withCurrent([60, 90, 120, 150, 180, 240], card.daily_minutes).map((m) => <option key={m} value={m}>{m} dk</option>)}
          </select>
        </label>
        {data.suggested_minutes === card.daily_minutes && (
          <p className="text-xs leading-relaxed text-teal-200">Bu süreyi hafızandaki tercihe göre önerdim. Onaylarsan planı ve günlük süre kuralını kaydedeceğim.</p>
        )}
        <details className="text-sm">
          <summary className="cursor-pointer text-teal-300">İlk {first.length} çalışmayı gör</summary>
          <ul className="mt-2 space-y-1 text-slate-300">
            {first.map((s) => <li key={s}>{day(s.slice(0, 10))}: {text(s.slice(12))}</li>)}
          </ul>
          {Object.entries(card.details).filter(([name]) => !['Daily', 'First sessions'].includes(name)).map(([name, value]) => (
            <p key={name} className="mt-2 text-xs text-slate-400">{text(name)}: {[value].flat().map(text).join(' · ')}</p>
          ))}
        </details>
        <div className="flex items-center gap-4">
          <button disabled={!!busy} onClick={() => savePlan(card)} className="px-4 py-2.5 rounded-xl bg-teal-400 hover:bg-teal-300 disabled:opacity-50 text-slate-950 font-semibold text-sm flex items-center gap-1.5">
            {busy === 'plan' ? <Loader2 className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />} Onayla
          </button>
          {hide(card)}
        </div>
      </>
    )
  }

  const limit = (kind: LimitKind, before: string, unit: string, options: number[]) => (
    <label className="flex items-center justify-between gap-3 text-sm text-slate-300">
      {before}
      <select className={select} value={data.limits[kind]} disabled={!!busy} onChange={(e) => setRule({ kind, value: Number(e.target.value) })}>
        {withCurrent(options, data.limits[kind]).map((n) => <option key={n} value={n}>{n} {unit}</option>)}
      </select>
    </label>
  )

  return (
    <section aria-labelledby="today-title" className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <h2 id="today-title" className="text-xl font-bold text-white">Bugün</h2>
        <button onClick={() => setSettings(!settings)} aria-expanded={settings} className="text-xs text-slate-300 hover:text-white flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-slate-700">
          <SlidersHorizontal className="w-3.5 h-3.5" /> Kurallarım{!!rules.length && ` (${rules.length})`}
        </button>
      </div>

      <MemoryPanel />

      {settings && (
        <div className="card-glass rounded-2xl p-4 grid gap-4 md:grid-cols-2">
          <div className="space-y-2">
            {limit('exam_days', 'Sınavları şu kadar kala söyle', 'gün', [3, 5, 7, 14, 30])}
            {limit('daily_minutes', 'Günlük çalışma süresi', 'dk', [60, 90, 120, 150, 180, 240])}
          </div>
          <div className="space-y-2">
            <p className="text-xs text-slate-400">{rules.length ? 'Koyduğun kurallar. Sildiğinde ekran eski haline döner.' : 'Henüz kural koymadın. Önerilerde hafızandaki süre de kullanılabilir.'}</p>
            <ul className="space-y-1.5">
              {rules.map((r) => (
                <li key={r.id} className="flex items-center justify-between gap-3 text-sm text-slate-200">
                  {ruleText(r)}
                  <button disabled={!!busy} onClick={() => dropRule(r.id)} aria-label={`Kuralı sil: ${ruleText(r)}`} className="p-1.5 rounded-lg text-slate-400 hover:text-white disabled:opacity-50"><X className="w-4 h-4" /></button>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      <div role="status" className="text-sm empty:hidden">
        {notice && <p className="text-teal-200">{notice}</p>}
        {error && <p className="text-rose-300">{error}</p>}
      </div>

      {cards.length ? (
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3 items-start">
          {cards.map((card) => <article key={card.id} className="card-glass rounded-2xl p-4 space-y-3">{body(card)}</article>)}
        </div>
      ) : (
        <p className="card-glass rounded-2xl p-4 text-sm text-slate-300">Bugün senden bekleyen bir şey yok.</p>
      )}
      {rest > 0 && <button onClick={() => setAll(true)} className="text-sm text-teal-300 underline underline-offset-4">{rest} kart daha</button>}
      {!!data.skipped.length && <p className="text-xs text-amber-300">Tarihi okunamayan sınav: {data.skipped.map(text).join(', ')}. {onStudy && <button onClick={onStudy} className="underline underline-offset-4">Study sayfasında düzelt</button>}</p>}
    </section>
  )
}
