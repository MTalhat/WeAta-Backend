import { useEffect, useState } from 'react'
import { Check, ChevronRight, Search, Users, X } from 'lucide-react'
import { myJson as apiJson } from '../api'

type Club = { id: string; name: string; category: string; member: boolean }
type EventItem = { id: string; name: string; club: string; starts: string; location: string; registered: boolean; needs_member: boolean }
type Directory = { clubs: Club[]; events: EventItem[] }
interface Props {
  run: (label: string, tool: string, args?: object) => void
  focus: string
  busy: boolean
  revision: number
  close: () => void
}
const fold = (s: string) => s.toLocaleLowerCase('tr').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/ı/g, 'i')

export default function ClubsTab({ run, focus, busy, revision, close }: Props) {
  const [data, setData] = useState<Directory>()
  const [showEvents, setEvents] = useState(focus.startsWith('ETKINLIK'))
  const [query, setQuery] = useState('')
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    setError('')
    apiJson<Directory>('/api/clubs', { signal: controller.signal })
      .then(setData).catch(() => { if (!controller.signal.aborted) setError('Kulüpler yüklenemedi.') })
    return () => controller.abort()
  }, [revision])
  useEffect(() => { setQuery(''); setEvents(focus.startsWith('ETKINLIK')) }, [focus])
  const events = (data?.events || []).filter(e => fold([e.name, e.club, e.location].join(' ')).includes(fold(query.trim())))
    .sort((a, b) => Number(b.id === focus) - Number(a.id === focus))
  const list = (data?.clubs || []).filter(c => fold(c.name + ' ' + c.category).includes(fold(query.trim())))
    .sort((a, b) => Number(b.id === focus) - Number(a.id === focus))
  return (
    <aside aria-label="Kulüpler" className="min-w-0 rounded-3xl border border-slate-700 bg-slate-900/80 p-4 space-y-3">
      <div className="flex items-center gap-2">
        <Users className="w-5 text-teal-300" />
        <h2 className="flex-1 text-lg font-semibold text-white">{showEvents ? 'Etkinlikler' : 'Kulüpler'}</h2>
        <button onClick={close} aria-label="Kulüpleri kapat" className="p-1 rounded-full hover:bg-slate-700"><X size={18}/></button>
      </div>
      <div className="grid grid-cols-2 gap-1 rounded-xl bg-slate-950/80 p-1">
        {['Kulüpler', 'Etkinlikler'].map((title, i) => (
          <button key={title} className="text-sm rounded-lg px-2 py-1.5 text-slate-400 aria-pressed:text-white aria-pressed:bg-slate-700"
            aria-pressed={showEvents === Boolean(i)} onClick={() => { setEvents(Boolean(i)); setQuery('') }}>{title}</button>
        ))}
      </div>
      <label className="flex items-center gap-2 rounded-xl bg-slate-950/70 px-3 border border-slate-700">
        <Search size={15} className="text-slate-400"/>
        <input value={query} onChange={e => setQuery(e.target.value)} aria-label="Dizinde ara" placeholder={showEvents ? "Etkinlik, yer veya kulüp" : "Kulüp veya ilgi alanı"} className="bg-transparent w-full py-2.5 text-sm outline-none" />
      </label>
      <div className="space-y-2 overflow-y-auto max-h-40 lg:max-h-[55vh]" key={focus}>
        {error && <p role="alert">{error}</p>}
        {!error && !data && <p role="status">Yükleniyor…</p>}
        {data && !(showEvents ? events : list).length && <p className="text-sm text-slate-400">Eşleşme yok.</p>}
        {showEvents ? events.map(e => (
          <div key={e.id} className={`rounded-xl border p-3 text-xs space-y-1 ${e.id === focus ? 'border-teal-400 bg-teal-500/10' : 'border-slate-800 bg-slate-950/50'}`}>
            <p className="font-semibold text-white text-sm">{e.name}</p>
            <p>{e.club}</p>
            <p className="text-slate-400">{e.starts} · {e.location}</p>
            <button className="text-teal-300 disabled:text-slate-500 py-1" disabled={busy || e.registered || e.needs_member}
              onClick={() => run(e.name + ' etkinliğine katıl', 'prepare_event', {event_id: e.id})}>
              {e.registered ? 'Kayıtlısın' : e.needs_member ? 'Kulüp üyeliği gerekli' : 'Katılım kartı hazırla'}
            </button>
          </div>
        )) : list.map(c => (
          <div key={c.id} className={`rounded-xl p-3 border ${focus === c.id ? 'border-teal-400/60 bg-teal-400/10' : 'border-slate-800 bg-slate-950/50'}`}>
            <div className="flex justify-between items-center gap-2 text-sm font-medium text-white">
              {c.name}
              {c.member && <span className="flex gap-1 text-xs text-teal-300 items-center"><Check size={14}/> Üye</span>}
            </div>
            <div className="flex justify-between gap-1 items-center mt-1 text-xs">
              <span className="text-slate-400 capitalize">{c.category}</span>
              <button disabled={busy} className="flex gap-1 items-center text-teal-300 py-1 hover:underline disabled:opacity-50"
                onClick={() => run(c.name + (c.member ? ' üyeliğinden ayrıl' : ' için üyelik hazırla'), 'prepare_membership',
                  { club_id: c.id, operation: c.member ? 'leave' : 'join' })}>
                {c.member ? 'Ayrıl' : 'Üye ol'}<ChevronRight size={14}/>
              </button>
            </div>
          </div>
        ))}
      </div>
    </aside>
  )
}
