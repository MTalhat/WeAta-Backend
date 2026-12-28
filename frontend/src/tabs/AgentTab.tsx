import React, { useEffect, useRef, useState } from 'react'
import { Check, ExternalLink, Loader2, Send, ShieldCheck, X } from 'lucide-react'
import { getActiveUser, myJson as apiJson, studentHeaders } from '../api'
import ClubsTab from './ClubsTab'
import ExamPrep from './ExamPrep'
import MarkdownText from '../components/MarkdownText'

interface Action {
  id: string
  kind: string
  title: string
  status: 'pending' | 'done' | 'cancelled'
  details: Record<string, string | string[]>
  payload: any
  result: { message: string; url?: string } | null
}

interface ToolResult {
  tool: string
  page?: string
  data?: any
  ok: boolean
  error?: string
  title?: string
  columns?: string[]
  rows?: (string | number)[][]
  note?: string
  raising?: string[] // exams taken again to raise a grade
  needs_approval?: boolean
  superseded?: string[]
  action?: Action
}

type MemoryHint = { id: number; text: string }
const memoryChanged = 'weata-memory-changed'

interface Msg {
  id?: string // keeps a half-edited card on screen when a message is added above it
  role: 'user' | 'assistant'
  text: string
  results?: ToolResult[]
  failed?: Retry // the request never got an answer, so this text is ours and not the assistant's
}

type Retry = { label: string; tool?: string; args?: object }
type RunTool = (label: string, tool: string, args?: object) => void

// A shortcut answers with a table and no text. The model needs its rows to follow "the nearest one".
function historyText(m: Msg): string {
  if (m.failed) return ''
  if (m.text) return m.text
  return (m.results || []).filter((r) => r.columns).map((r) =>
    [r.title, r.columns!.join(' | '), ...(r.rows || []).map((row) => row.join(' | ')), r.note].filter(Boolean).join('\n')).join('\n\n')
}

// A shortcut without a tool is a question for the model. The others also work while it is offline.
const SHORTCUTS: [string, string?, object?][] = [
  ['Çalışma planı hazırla', 'prepare_study_schedule'],
  ['Ders kaydı hazırla', 'prepare_registration'],
  ['Notlar', 'my_grades'],
  ['Finaller', 'exam_calendar'],
  ['Bu hafta ne var?'],
]
const MORE_SHORTCUTS: [string, string?, object?][] = [
  ['Haftalık program', 'my_timetable'],
  ['Transkript', 'my_transcript'],
  ['Devamsızlık', 'my_attendance'],
  ['Bugünkü çalışmalar', 'study_progress'],
]

type Page = 'home' | 'agent' | 'library' | 'yogunluk' | 'lost-found' | 'complaints' | 'study'
function errorText(e: any): string {
  try {
    const { detail } = JSON.parse(e.message)
    return typeof detail === 'string' ? String(displayText(detail)) : 'Alanları kontrol edip tekrar dene.'
  } catch {
    return e instanceof Error ? e.message : 'İşlem başarısız. Tekrar dene.'
  }
}

// Each student keeps their own conversation. App remounts this tab when the student changes.
const storageKey = () => `weata_agent_messages:${(getActiveUser() || '').toLowerCase().replace(/i\u0307|ı/g, 'i')}`
const withId = (m: Msg): Msg => ({ ...m, id: m.id || `${Date.now()}-${Math.random()}` })
const cardIds = (messages: Msg[]) => new Set(messages.flatMap((m) => (m.results || []).flatMap((r) => (r.action ? [r.action.id] : []))))

function loadSavedMessages(key: string): Msg[] {
  try {
    sessionStorage.removeItem('weata_agent_messages') // the old key was shared by every student
    const raw = sessionStorage.getItem(key)
    const parsed = raw ? JSON.parse(raw) : []
    return Array.isArray(parsed) ? parsed.map(withId) : []
  } catch {
    return []
  }
}

type SavedChat = { id: number; date: string; turns: { role: string; content: string }[] }

function ChatArchive({messages, locked}: {messages: Msg[]; locked: boolean}) {
  const [items, setItems] = useState<SavedChat[]>([])
  const [query, setQuery] = useState('')
  const [notice, setNotice] = useState('')
  const [loading, setLoading] = useState(false)
  const endpoint = '/api/agent/archive'
  const run = async (action: 'save' | 'search' | 'delete', id?: number) => {
    setLoading(true)
    setNotice('')
    try {
      if (action === 'save') {
        const turns = messages.filter(m => !m.failed && m.text).map(m => ({role: m.role, content: m.text}))
        if (!turns.length || turns.length > 100 || turns.some(t => t.content.length > 4000)) {
          setNotice('Arşiv için 1–100 metin mesajı gerekir. Her mesaj en fazla 4000 karakter olabilir.')
          return
        }
        await apiJson(endpoint, {method: 'POST', body: JSON.stringify({turns})})
        setNotice('Sohbet arşivlendi.')
        setQuery('')
      }
      if (action === 'delete') await apiJson(endpoint + '/' + id, {method: 'DELETE'})
      const found = await apiJson<SavedChat[]>(endpoint + '?q=' + encodeURIComponent(action === 'save' ? '' : query))
      setItems(found)
      if (!found.length) setNotice('Kayıt bulunamadı.')
    } catch {
      setNotice('Arşiv işlemi yapılamadı.')
    } finally {
      setLoading(false)
    }
  }
  const btn = 'rounded-lg border border-slate-700 px-3 py-2 text-teal-200 disabled:opacity-50'
  return <details className="text-sm text-slate-300" onToggle={e => {
    if (e.currentTarget.open) run('search')
  }}>
    <summary className="cursor-pointer text-slate-300">Sohbet arşivi</summary>
    <div className="mt-3 space-y-3 rounded-xl border border-slate-700 p-3">
      <p className="text-xs">Yalnızca seçtiğin sohbetin metni kaydedilir. Arşiv modele gönderilmez. Sohbeti temizlemek arşivi silmez.</p>
      <form className="flex flex-wrap gap-2" onSubmit={e => {e.preventDefault(); run('search')}}>
        <input className="min-w-0 flex-1 rounded-lg bg-slate-900 px-3" value={query} maxLength={120} onChange={e => setQuery(e.target.value)} placeholder="Arşivde ara" />
        <button className={btn} disabled={loading}>Ara</button>
        <button type="button" className={btn} disabled={locked || loading || !messages.length} onClick={() => run('save')}>Bu sohbeti arşivle</button>
      </form>
      {notice && <p role="status">{notice}</p>}
      {items.map(item => <details key={item.id}>
        <summary className="cursor-pointer break-words">{new Date(item.date).toLocaleDateString('tr-TR')} · {item.turns[0].content.slice(0, 72)}</summary>
        <div className="my-2 max-h-64 overflow-y-auto space-y-2">
          {item.turns.map((turn, i) => <p key={i} className="whitespace-pre-wrap break-words"><strong>{turn.role === 'user' ? 'Sen' : 'Asistan'}</strong> · {turn.content}</p>)}
        </div>
        <button type="button" disabled={loading} className="text-rose-300 underline" onClick={() => run('delete', item.id)}>Arşivden sil</button>
      </details>)}
    </div>
  </details>
}

export default function AgentTab({ active, onPage, aiOnline }: { active: boolean; onPage: (page: Page) => void; aiOnline?: boolean }) {
  const [clubs, setClubs] = useState(false)
  const [focus, setFocus] = useState('')
  const [revision, setRevision] = useState(0)
  const [key] = useState(storageKey)
  const [messages, setMessages] = useState<Msg[]>(() => loadSavedMessages(key))
  const [hints, setHints] = useState<MemoryHint[]>([])
  const [undoError, setUndoError] = useState('')
  const generation = useRef(0)
  const shownMessages = useRef(messages)
  shownMessages.current = messages
  const [syncState, setSyncState] = useState<'waiting' | 'ok' | 'failed'>('waiting')
  const syncRound = useRef(0)
  const [check, setCheck] = useState(0)
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  const [input, setInput] = useState('')
  const [more, setMore] = useState(false)
  const [busy, setBusy] = useState(false)
  const [view, setView] = useState<'agent' | 'exam'>('agent')
  const [provider, setProvider] = useState<string>()
  const [status, setStatus] = useState('')
  const [partial, setPartial] = useState('')
  const latest = useRef<HTMLDivElement>(null)

  useEffect(() => {
    try {
      sessionStorage.setItem(key, JSON.stringify(messages))
    } catch {
      // ignore storage quota errors
    }
  }, [messages])

  // A saved conversation can be older than the server's records, for example after an approval in
  // another tab. The server decides what each card shows, and buttons wait for its first answer.
  // Later checks keep the buttons on, or a click that also focuses the window would be lost.
  const sync = async (quiet = false) => {
    const round = ++syncRound.current
    if (!quiet) setSyncState('waiting')
    const asked = [...cardIds(shownMessages.current)].slice(-200) // the server reads at most 200
    try {
      const { actions, provider }: { actions: Action[]; provider?: string } =
        await apiJson(`/api/agent/actions?ids=${asked.join(',')}`)
      if (round !== syncRound.current) return // a newer check is on its way, this answer may be old
      const current = new Map(actions.map((a) => [a.id, a]))
      setProvider(provider)
      setMessages((all) => {
        const updated = all.map((m) => ({
          ...m,
          results: m.results?.flatMap((r) => {
            if (!r.action) return [r]
            const action = current.get(r.action.id)
            if (action) return [{ ...r, action }]
            return asked.includes(r.action.id) ? [] : [r] // the server no longer knows this card
          }),
        }))
        const present = cardIds(all)
        const fresh = actions.filter((a) => a.status === 'pending' && !present.has(a.id))
        if (!fresh.length) return updated
        return [withId({ role: 'assistant', text: 'Onayını bekleyen işlemler var.', results: fresh.map((action) => ({ tool: action.kind, ok: true, needs_approval: true, action })) }), ...updated]
      })
      setSyncState('ok')
    } catch {
      if (round === syncRound.current) setSyncState((s) => (quiet && s === 'ok' ? s : 'failed'))
    }
  }

  const decided = (action: Action) => {
    setMessages((all) => all.map((m) => ({ ...m, results: m.results?.map((r) => (r.action?.id === action.id ? { ...r, action } : r)) })))
    setRevision((n) => n + 1)
    sync(true)
  }

  useEffect(() => {
    if (!active) return
    sync()
    const onFocus = () => sync(true)
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [active])

  useEffect(() => {
    if (check) sync(true)
  }, [check])

  useEffect(() => {
    const log = latest.current?.parentElement
    if (active && log && view === 'agent') log.scrollTop = log.scrollHeight
  }, [messages, active, view, partial, busy])

  const add = (m: Msg) => setMessages((all) => [...all, withId(m)])

  const work = async (question: string, call: () => Promise<Msg>, retry: Retry) => {
    if (busy) return
    add({ role: 'user', text: question })
    setBusy(true)
    try {
      const answer = await call()
      if (!mounted.current) return // the student was switched, so this answer must not move the new one
      const results = answer.results || []
      // A replaced card leaves the screen together with the one that moved.
      const moved = new Set([...cardIds([answer]), ...results.flatMap(r => r.superseded || [])])
      // An edit moves the same card to the latest turn, leaving only one approve button.
      setMessages(all => [...all.map(m => !moved.size ? m : ({
        ...m, results: m.results?.filter(r => !r.action || !moved.has(r.action.id)),
      })), withId(answer)])
      if (moved.size) setCheck(n => n + 1) // a new card can replace an older one
      // One or two clubs named in the answer is a suggestion in a conversation. Do not put the whole list next to it.
      const found: { id: string; name: string }[] = results.filter(r => r.tool === 'search_clubs').flatMap(r => r.data || [])
      const named = new Map(found.filter(c => answer.text.includes(c.name)).map(c => [c.id, c]))
      const suggestion = named.size === 1 || named.size === 2
      const page = results.find(r => r.page && !(suggestion && r.tool === 'search_clubs'))?.page
      if (page === 'clubs') {
        const item = results.find(r => r.action)?.action?.payload
        const search = results.find(r => r.tool.startsWith('search_'))
        setFocus(item?.club_id || item?.event_id || search?.data?.[0]?.id || (search?.tool === 'search_events' ? 'ETKINLIK' : ''))
        setClubs(true)
      } else if (page === 'exam_prep') {
        setClubs(false)
        setView('exam')
      } else if (page && ['home', 'agent', 'library', 'meal', 'rag', 'lost-found', 'complaints', 'study'].includes(page)) {
        setClubs(false)
        onPage((page === 'meal' ? 'yogunluk' : page === 'rag' ? 'agent' : page) as Page) // the agent still calls the crowd tab "meal"
      }
    } catch (e) {
      if (!mounted.current) return
      add({ role: 'assistant', text: errorText(e), failed: retry })
      setCheck(n => n + 1) // a cut answer may still have left a card behind
    } finally {
      setBusy(false)
      setPartial('')
      setStatus('')
    }
  }

  const undo = async (id: number) => {
    setUndoError('')
    try {
      await apiJson('/api/memory/' + id, {method: 'DELETE'})
      setHints(old => old.filter(h => h.id !== id))
      window.dispatchEvent(new Event(memoryChanged))
    } catch {
      setUndoError('Kayıt silinemedi. Bugün ekranından kontrol edebilirsin.')
    }
  }

  useEffect(() => {
    let revision = 0
    const syncHints = async () => {
      const current = ++revision
      try {
        const data = await apiJson<{enabled: boolean; records: MemoryHint[]}>('/api/memory')
        if (current === revision) setHints(old => old.filter(h => data.enabled && data.records.some(r => r.id === h.id)))
      } catch { /* The panel can be reopened to refresh. */ }
    }
    window.addEventListener(memoryChanged, syncHints)
    return () => { revision++; window.removeEventListener(memoryChanged, syncHints) }
  }, [])

  const ask = (text: string, before = messages) => {
    const message = text.trim()
    if (!message) return
    setInput('')
    const current = generation.current
    const history = before.filter((m, i) => !m.failed && !before[i + 1]?.failed).map((m) => ({ role: m.role, content: historyText(m).slice(0, 4000) })).filter((t) => t.content).slice(-10)
    work(message, async () => {
      const res = await streamAnswer(message, history, setPartial, setStatus, (records) => {
        if (!mounted.current) return
        if (generation.current === current) setHints(old => [...old, ...records])
        window.dispatchEvent(new Event(memoryChanged))
      })
      return { role: 'assistant', text: res.reply, results: res.actions.filter((a: ToolResult) => a.ok) }
    }, { label: message })
  }

  const run: RunTool = (label, tool, args = {}) =>
    work(label, async () => {
      const res: ToolResult = await apiJson('/api/agent/run', { method: 'POST', body: JSON.stringify({ tool, args }) })
      const text = !res.ok ? String(displayText(res.error || 'İşlem başarısız.')) : res.needs_approval ? 'Kartı kontrol edip onaylayabilirsin.' : ''
      return { role: 'assistant', text, results: res.ok ? [res] : [] }
    }, { label, tool, args })

  // Repeat the request in place of the failed attempt, so the question is not asked twice.
  const tryAgain = (failure: Msg) => {
    if (busy || !failure.failed) return
    const { label, tool, args } = failure.failed
    const at = messages.findIndex((m) => m.id === failure.id)
    // "Temizle" during the request removes the question, so the message above can be a waiting card.
    const asked = messages[at - 1]?.role === 'user' && messages[at - 1].text === label
    const before = messages.filter((_, i) => i !== at && !(asked && i === at - 1))
    setMessages(before)
    if (tool) run(label, tool, args)
    else ask(label, before)
  }

  const waiting = new Set(messages.flatMap((m) => (m.results || []).flatMap((r) => (r.action?.status === 'pending' ? [r.action.id] : [])))).size
  const lastQuestion = messages.map((m) => m.role).lastIndexOf('user')

  return (
    <div className={`${clubs ? 'max-w-6xl' : view === 'exam' ? 'max-w-5xl' : 'max-w-3xl'} mx-auto space-y-4`}>
      <div className="flex gap-1 w-fit max-w-full p-1 rounded-xl bg-slate-900 border border-slate-800">
        {([['agent', 'Sohbet'], ['exam', 'Sınav hazırlığı']] as const).map(([id, label]) => (
          <button key={id} aria-pressed={view === id} onClick={() => setView(id)} className={`px-4 py-2 rounded-lg text-sm font-medium ${view === id ? 'bg-slate-700 text-white' : 'text-slate-400 hover:text-white'}`}>
            {label}
          </button>
        ))}
        <button aria-pressed={view === 'agent' && clubs} onClick={() => { setView('agent'); setClubs(view !== 'agent' || !clubs) }}
          className="px-3 py-2 rounded-lg text-sm text-teal-300 aria-pressed:bg-teal-400/10">Kulüpler</button>
      </div>

      {view === 'exam' && (
        <ExamPrep onSchedule={() => { setView('agent'); run('Yanlış yaptığım konularla çalışma planı hazırla', 'prepare_study_schedule') }} />
      )}

      <div className={view === 'agent' ? (clubs ? 'grid gap-4 lg:grid-cols-[minmax(0,1fr)_20rem] items-start' : '') : 'hidden'}>
      <div className="min-w-0 space-y-4">
      <div className="flex items-start justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-white">Kampüs asistanı</h1>
          <p className="text-sm text-slate-400 flex items-center gap-1.5">
            <ShieldCheck className="w-4 h-4 text-teal-300 shrink-0" /> Son adımı sen onaylarsın. {aiOnline && provider ? <strong className="text-amber-200 font-medium">{provider} · Yalnız demo verisi</strong> : "Demo verileri kullanılır."}
          </p>
        </div>
        {messages.length > 0 && (
          <button
            type="button"
            onClick={() => {
              if (busy) return
              generation.current++
              setHints([])
              setUndoError('')
              setMessages([])
              try { sessionStorage.removeItem(key) } catch {}
              sync(true) // cards that still wait for approval come back
            }}
            className="shrink-0 text-xs px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-700 hover:border-slate-500 text-slate-300 hover:text-white"
          >
            Temizle
          </button>
        )}
      </div>

      <ChatArchive messages={messages} locked={busy} />
      <div className="card-glass [color-scheme:dark] rounded-3xl p-4 space-y-4 min-h-[300px] md:max-h-[58vh] md:overflow-y-auto" role="log" aria-label="Sohbet">
        <Today active={active} revision={revision} waiting={waiting} />
        {messages.map((m, i) => (
          <div key={m.id} ref={i === lastQuestion ? latest : undefined} className={`scroll-mt-20 md:scroll-mt-0 ${m.role === 'user' ? 'flex justify-end' : 'space-y-3'}`}>
            {m.text && (
              <div className={`max-w-[92%] break-words w-fit rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${m.role === 'user' ? 'bg-teal-500/20 border border-teal-400/30 text-white whitespace-pre-wrap' : 'bg-slate-900/90 border border-slate-800 text-slate-200'}`}>
                {m.role === 'user' ? m.text : <MarkdownText text={m.text} />}
              </div>
            )}
            {m.failed && i === messages.length - 1 && (
              <button type="button" disabled={busy} onClick={() => tryAgain(m)} className="text-sm text-teal-300 hover:text-teal-200 underline underline-offset-4 disabled:opacity-50">Tekrar dene</button>
            )}
            {m.results?.map((r, j) => (r.action ? <ApprovalCard key={r.action.id + JSON.stringify(r.action.payload)} action={r.action} locked={busy || syncState !== 'ok'} onDecision={decided} onStale={() => sync(true)} /> : r.tool === 'exam_question' ? <ChatQuestion key={j} data={r.data} upload={() => setView('exam')} /> : r.page === 'clubs' ? null : <ResultTable key={j} result={r} run={run} busy={busy} />))}
          </div>
        ))}
        {!!hints.length && <aside aria-live="polite" className="space-y-2">
          {hints.map(hint => (
            <div key={hint.id} className="flex flex-wrap items-center gap-x-2 rounded-xl border border-teal-400/20 bg-teal-400/5 px-3 py-2 text-sm text-teal-100">
              <span>Hatırladım: {hint.text}</span>
              <span aria-hidden="true">·</span>
              <button type="button" className="font-semibold text-teal-300 underline underline-offset-4" onClick={() => undo(hint.id)}>Geri al</button>
            </div>
          ))}
        </aside>}
        {undoError && <p role="alert" className="text-sm text-rose-300">{undoError}</p>}
        {busy && (partial ? (
          <div role="status" className="text-sm text-slate-100 leading-relaxed"><MarkdownText text={partial} /></div>
        ) : (
          <div className="flex items-center gap-2 text-sm text-teal-300" role="status">
            <Loader2 className="w-4 h-4 animate-spin" /> {status || 'Kontrol ediyorum…'}
          </div>
        ))}
      </div>

      <div className="flex flex-wrap gap-2" role="group" aria-label="Kısayollar">
        {[...SHORTCUTS, ...(more ? MORE_SHORTCUTS : [])].map(([label, tool, args]) => (
          <button key={label} type="button" disabled={busy} onClick={() => (tool ? run(label, tool, args) : ask(label))} className="text-xs px-3 py-2 rounded-full bg-slate-900 border border-slate-700 hover:border-teal-400/60 text-slate-300 hover:text-white disabled:opacity-50">
            {label}
          </button>
        ))}
        <button type="button" aria-expanded={more} onClick={() => setMore(!more)} className="text-xs px-3 py-2 rounded-full text-teal-300 hover:text-teal-200 underline underline-offset-4">
          {more ? 'Daha az' : 'Tüm işlemler'}
        </button>
      </div>

      {syncState === 'failed' && (
        <p role="alert" className="text-sm text-amber-200">
          Kartların güncel durumu alınamadı, onay düğmeleri kapalı.{' '}
          <button type="button" onClick={() => sync()} className="underline underline-offset-4 hover:text-white">Tekrar dene</button>
        </p>
      )}

      <form onSubmit={(e) => { e.preventDefault(); ask(input) }} className="flex gap-2">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          maxLength={2000}
          aria-label="Asistana yaz"
          placeholder="Bir soru sor veya işlem iste…"
          className="flex-1 min-w-0 rounded-2xl bg-slate-900 border border-slate-700 px-4 py-3 text-sm focus:outline-none focus:border-teal-400"
        />
        <button type="submit" disabled={busy || !input.trim()} className="px-5 rounded-2xl bg-teal-400 hover:bg-teal-300 disabled:opacity-40 text-slate-950 font-semibold flex items-center gap-1.5">
          <Send className="w-4 h-4" /> Gönder
        </button>
      </form>
      </div>
      {clubs && <ClubsTab busy={busy} run={run} revision={revision} focus={focus} close={() => setClubs(false)} />}
      </div>
    </div>
  )
}

async function streamAnswer(message: string, history: object[], display: (text: string) => void,
                            status: (text: string) => void, remember: (records: MemoryHint[]) => void) {
  const response = await fetch('/api/agent/chat/stream', {
    method: 'POST', headers: {'Content-Type': 'application/json', ...studentHeaders()}, body: JSON.stringify({ message, history }),
  })
  if (!response.ok || !response.body) throw new Error('Sohbet bağlantısı kurulamadı.')
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  // Resolve on the verified answer. Keep draining optional memory events off the critical path.
  return new Promise<{reply: string; actions: ToolResult[]}>((resolve, reject) => {
    const consume = async () => {
      let buffer = ''
      let text = ''
      let answered = false
      try {
        while (true) {
          const {done, value} = await reader.read()
          if (done) break
          buffer += value
          const lines = buffer.split('\n')
          buffer = lines.pop() || ''
          for (const line of lines) {
            const item = JSON.parse(line)
            if (answered) {
              if (item.type === 'memory') remember(item.records)
              continue
            }
            if (item.type === 'error') throw new Error(item.text)
            if (item.type === 'answer') {
              answered = true
              resolve(item)
            }
            if (item.type === 'status') status(item.text || (item.ok ? 'Kayıtları kontrol ediyorum…' : 'Sonucu doğruluyorum…'))
            if (item.type === 'delta') {
              text += item.text
              display(text)
            }
          }
        }
        if (!answered) throw new Error('Yanıt kesildi. Bekleyen kartları kontrol et.')
      } finally {
        reader.releaseLock()
      }
    }
    consume().catch(reject)
  })
}

interface Practice {
  id: number
  question: string
  options: string[]
}
interface Review {
  correct: boolean
  explanation: string
  answer: number
  source: {page: number; quote: string}
}

function ChatQuestion({data, upload}: {data: {week: number; course?: string; upload?: boolean}; upload: () => void}) {
  const [question, setQuestion] = useState<Practice>()
  const [review, setReview] = useState<Review>()
  const [choice, setChoice] = useState<number>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const send = async () => {
    setBusy(true)
    setError('')
    try {
      if (question) {
        const response = await apiJson<Review>(`/api/exam-prep/questions/${question.id}/answer`, {
          method: 'POST', body: JSON.stringify({choice}),
        })
        setReview(response)
      } else {
        const res = await apiJson(`/api/exam-prep/courses/${encodeURIComponent(data.course!)}/questions`, {
          method: 'POST', body: JSON.stringify({weeks:[data.week]}),
        })
        if (!res.question) throw new Error('Kaynak kontrolünden geçen soru bulunamadı.')
        setQuestion(res.question)
      }
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }
  const button = 'rounded-xl bg-teal-400 text-slate-950 font-medium py-2 px-3 text-sm disabled:opacity-50'
  if (data.upload) return <button className={button} onClick={upload}>Sınav hazırlığını aç</button>
  if (!data.course) return null
  return <section className="rounded-2xl p-4 bg-slate-900 border border-slate-700 space-y-3 text-sm">
    <h3 className="text-teal-300">{data.course} · {data.week}. hafta</h3>
    {question && <>
      <p className="text-white">{question.question}</p>
      {question.options.map((option, index) =>
        <button key={index} disabled={busy || !!review} onClick={() => setChoice(index)}
          aria-pressed={choice === index} className={`block w-full text-left border p-2 rounded-xl ${review?.answer === index ? 'border-emerald-400' : choice === index ? 'border-teal-300 bg-slate-800' : 'border-slate-700'}`}>
          {option}
        </button>)}
    </>}
    {!review && <button onClick={send} disabled={busy || (!!question && choice === undefined)} className={button}>
      {busy ? 'Kontrol ediyorum…' : question ? 'Cevabımı kaydet' : 'Slayttan soru hazırla ve kaydet'}
    </button>}
    {review && <div role="status" className="space-y-2">
      <p>{review.correct ? 'Doğru.' : 'Doğru seçenek ' + question!.options[review.answer] + '.'} {review.explanation}</p>
      <blockquote className="border-l-2 border-teal-400 pl-3 text-slate-300">Sayfa {review.source.page} · {review.source.quote}</blockquote>
    </div>}
    {error && <p role="alert" className="text-rose-300">{error}</p>}
  </section>
}

// Local calendar day. The server counts in UTC and is a day behind here until 03:00.
const isoDay = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

function daysUntil(day: string, now: Date) {
  const left = Math.round((Date.parse(day) - Date.parse(isoDay(now))) / 86_400_000)
  return left === 0 ? 'bugün' : left === 1 ? 'yarın' : `${left} gün sonra`
}

/** The day at a glance. It reads the records directly, so it also works while the model is offline. */
function Today({ active, revision, waiting }: { active: boolean; revision: number; waiting: number }) {
  const [lines, setLines] = useState<[string, string[], boolean?][]>()
  const [failed, setFailed] = useState(false)
  const [now, setNow] = useState(() => new Date())
  const round = useRef(0)

  const load = async () => {
    const mine = ++round.current
    const at = new Date()
    const read = async (tool: string, args: object = {}) => {
      const res: ToolResult = await apiJson('/api/agent/run', { method: 'POST', body: JSON.stringify({ tool, args }) })
      if (!res.ok) throw new Error(res.error)
      return { ...res, rows: res.rows || [] }
    }
    try {
      const [{ rows: classes }, { rows: exams, raising }, { rows: attendance }, { rows: study }] = await Promise.all([
        read('my_timetable', { day: Object.keys(days)[(at.getDay() + 6) % 7] }), read('exam_calendar'), read('my_attendance'), read('study_progress'),
      ])
      if (mine !== round.current) return
      const exam = exams.find(([day, time]) => new Date(`${day}T${time}`) > at)
      const close = attendance.filter((r) => Number(r[3]) <= 3) // the server's own "close to the limit"
      const open = study.filter((r) => r[4] === 'no')
      setNow(at)
      setLines([
        ['Dersler', classes.length ? classes.map(([, time, course, room]) => `${time} · ${displayText(course)} · ${displayText(room)}`) : ['Bugün dersin yok.']],
        ['Sıradaki final', [exam ? `${displayText(exam[2])} · ${daysUntil(String(exam[0]), at)} ${exam[1]} · ${displayText(exam[3])}${raising?.includes(String(exam[2])) ? ' · not yükseltme' : ''}` : 'Yaklaşan final yok.']],
        ...(open.length ? [['Çalışma', open.map((r) => `${displayText(r[1])} · ${displayText(r[2])} · ${r[3]} dk`)] as [string, string[]]] : []),
        ...(close.length ? [['Devamsızlık', close.map((r) => `${displayText(r[0])} · ${Number(r[3]) > 0 ? `${r[3]} saat hakkın kaldı` : 'hakkın kalmadı'}`), true] as [string, string[], boolean]] : []),
      ])
      setFailed(false)
    } catch {
      if (mine === round.current) setFailed(true)
    }
  }

  useEffect(() => {
    if (!active) return
    load()
    const timer = setInterval(load, 60_000) // an open screen must not keep yesterday or a started exam
    window.addEventListener('focus', load)
    return () => {
      clearInterval(timer)
      window.removeEventListener('focus', load)
    }
  }, [active, revision])

  return (
    <section aria-label="Bugün" className="rounded-2xl bg-slate-900/70 border border-slate-800 p-4">
      <h2 className="font-semibold text-white">Bugün <span className="font-normal text-sm text-slate-400">{now.toLocaleDateString('tr-TR', { day: 'numeric', month: 'long', weekday: 'long' })}</span></h2>
      {lines && !failed && (
        <dl className="mt-3 grid gap-2 text-sm sm:grid-cols-[7.5rem_minmax(0,1fr)]">
          {[...lines, ...(waiting ? [['Onay', [`${waiting} işlem onayını bekliyor.`], true] as [string, string[], boolean]] : [])].map(([name, values, warn]) => (
            <React.Fragment key={name}>
              <dt className="text-slate-400">{name}</dt>
              <dd className={`break-words ${warn ? 'text-amber-200' : 'text-slate-200'}`}>{values.map((v) => <div key={v}>{v}</div>)}</dd>
            </React.Fragment>
          ))}
        </dl>
      )}
      {!lines && !failed && <p className="mt-2 text-sm text-slate-400">Bilgilerin alınıyor…</p>}
      {failed && <p role="alert" className="mt-2 text-sm text-amber-200">Bugünün bilgileri alınamadı. <button type="button" onClick={load} className="underline underline-offset-4 hover:text-white">Tekrar dene</button></p>}
    </section>
  )
}

// Keep API keys, course names, and the student's message intact. Only localize display text.
const labels: Record<string, string> = {
  To: 'Kime', Subject: 'Konu', Message: 'Mesaj', Document: 'Belge', Language: 'Dil', Covers: 'Kapsam',
  Course: 'Ders', Courses: 'Dersler', Total: 'Toplam', 'Left out': 'Dışarıda kalanlar', Daily: 'Günlük süre',
  'Total per course': 'Ders başına toplam', 'First sessions': 'İlk çalışma oturumları',
  'Topics you got wrong': 'Yanlış yaptığın konular', 'Also kept, on top of this daily time': 'Ayrıca korunan dersler',
  Skipped: 'Atlananlar', 'Save this study schedule': 'Çalışma planını kaydet',
  'Mark session complete': 'Oturumu tamamlandı olarak işaretle', 'Reopen study session': 'Oturumu yeniden aç',
  'This semester': 'Bu dönem', 'Final exams': 'Final sınavları', 'Study today': 'Bugünkü çalışmalar',
  Transcript: 'Transkript', Attendance: 'Devamsızlık', Day: 'Gün', Time: 'Saat', Room: 'Derslik', Date: 'Tarih',
  Place: 'Yer', 'Days left': 'Kalan gün', Code: 'Kod', Start: 'Başlangıç', End: 'Bitiş', Retake: 'Tekrar',
  Semester: 'Dönem', Grade: 'Harf notu', Credits: 'Kredi', Midterm: 'Vize', Target: 'Hedef', 'Final needed': 'Gereken final notu',
  Absent: 'Devamsızlık', Limit: 'Sınır', 'Hours left': 'Kalan saat', Id: 'No', Topic: 'Konu', Minutes: 'Dakika', Done: 'Bitti',
  yes: 'Evet', no: 'Hayır', none: 'Yok', 'not announced': 'Açıklanmadı', 'not reachable': 'Ulaşılamaz',
  'student certificate': 'Öğrenci belgesi', transcript: 'Transkript', 'course result': 'Ders sonuç belgesi',
  Turkish: 'Türkçe', English: 'İngilizce', 'No classes.': 'Ders yok.', 'No upcoming finals.': 'Yaklaşan final yok.',
  'No study schedule yet.': 'Henüz çalışma planın yok.', 'Session marked complete.': 'Oturum tamamlandı.',
  'Session reopened.': 'Oturum yeniden açıldı.', 'There is no upcoming final to plan for.': 'Planlanacak final yok.',
  'This plan has changed since the card was prepared. Ask for a new one.': 'Plan değişti. Yeni kart iste.',
  'Only a message waiting for approval can be edited.': 'Yalnızca onay bekleyen mesaj düzenlenebilir.',
}
const days: Record<string, string> = {
  Monday: 'Pazartesi', Tuesday: 'Salı', Wednesday: 'Çarşamba', Thursday: 'Perşembe',
  Friday: 'Cuma', Saturday: 'Cumartesi', Sunday: 'Pazar', 'whole week': 'Tüm hafta',
}

const courseNames: Record<string, string> = {
  'Calc II': 'Matematik II', 'Calc I': 'Matematik I', 'Physics II': 'Fizik II', 'Physics I': 'Fizik I',
  'Intro to Programming': 'Programlamaya Giriş', 'OOP & Design': 'Nesne Yönelimli Programlama ve Tasarım',
  'Data Structures': 'Veri Yapıları', 'Linear Algebra': 'Lineer Cebir', 'Digital Logic': 'Sayısal Mantık',
  'Probability & Stats': 'Olasılık ve İstatistik', 'Computer Architecture': 'Bilgisayar Mimarisi',
  Algorithms: 'Algoritmalar', 'Database Systems': 'Veritabanı Sistemleri', 'Operating Systems': 'İşletim Sistemleri',
  'Computer Networks': 'Bilgisayar Ağları', 'Software Engineering': 'Yazılım Mühendisliği',
  'Machine Learning': 'Makine Öğrenmesi', Compilers: 'Derleyiciler', 'Distributed Systems': 'Dağıtık Sistemler',
  'AI & Vision Systems': 'Yapay Zekâ ve Görüntü Sistemleri', Cybersecurity: 'Siber Güvenlik',
  'Senior Capstone II': 'Bitirme Projesi II', 'Senior Capstone I': 'Bitirme Projesi I',
  'Cloud & Edge Ops': 'Bulut ve Uç Bilişim İşletimi', 'General Chemistry': 'Genel Kimya',
  'English II': 'İngilizce II', 'English I': 'İngilizce I', 'Turkish Language II': 'Türk Dili II', 'Turkish Language I': 'Türk Dili I',
  'History of the Turkish Republic': 'Atatürk İlkeleri ve İnkılap Tarihi',
}

export function displayText(value: string | number = '') {
  if (typeof value === 'number') return value
  if (Object.hasOwn(labels, value)) return labels[value]
  for (const [name, label] of Object.entries(courseNames)) value = value.replaceAll(name, label)
  return value.replace(/^Room /, 'Derslik ').replace(/^Hall /, 'Salon ')
    .replace(/^Timetable: /, 'Ders programı · ').replace(/^Final needed: /, 'Gereken final notu · ')
    .replace(/^Suggested courses for semester (\d+)$/, '$1. dönem için öneriler')
    .replace(/^Register for semester (\d+)$/, '$1. dönem ders kaydı')
    .replace(/^Send message to /, 'Mesaj taslağı · ')
    .replace(/^Issue (.*)$/, (_, kind) => (labels[kind] || kind) + ' talebi')
    .replace(/\b(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|whole week)\b/g, day => days[day])
    .replace(/\bcompleted courses\b/g, 'tamamlanmış ders').replace(/\bcredits\b/g, 'kredi')
    .replace(/ \(retake\)/g, ' (tekrar)').replace(/\bkept free\b/g, 'boş bırakıldı')
    .replace(/offered in Spring/g, 'bahar döneminde açılır').replace(/offered in Fall/g, 'güz döneminde açılır')
    .replace(/no timetable entry/g, 'programda yok').replace(/overlaps (\w+)/g, '$1 ile çakışıyor')
    .replace(/over (\d+) kredi/g, '$1 kredi sınırını aşıyor')
    .replace(/\b(?:minutes|min)\b/g, 'dk').replace(/Full review, start with /g, 'Genel tekrar, önce ')
    .replace(/Full review/g, 'Genel tekrar').replace(/Course notes/g, 'Ders notları')
    .replace(/Series convergence/g, 'Serilerin yakınsaklığı').replace(/polar integrals/g, 'kutupsal integraller')
    .replace(/Taylor polynomials/g, 'Taylor polinomları').replace(/Graphs/g, 'Çizgeler')
    .replace(/dynamic programming/g, 'dinamik programlama').replace(/AVL trees/g, 'AVL ağaçları')
    .replace(/Eigenvalues/g, 'Özdeğerler').replace(/orthogonality proofs/g, 'diklik ispatları')
    .replace(/Maxwell equations/g, 'Maxwell denklemleri').replace(/induction/g, 'indüksiyon').replace(/optics/g, 'optik')
    .replace(/Karnaugh maps/g, 'Karnaugh haritaları').replace(/flip-flops/g, 'flip-floplar').replace(/finite state machines/g, 'sonlu durum makineleri')
    .replace(/Conditional probability/g, 'Koşullu olasılık').replace(/random variables/g, 'rastgele değişkenler').replace(/normal distribution/g, 'normal dağılım')
    .replace(/^GPA (.+)\. To retake: /, 'AGNO $1. Tekrar alınacak dersler → ')
    .replace(/^Close to the limit: /, 'Sınıra yakın dersler → ').replace(/\bnone\./g, 'yok.')
    .replace(/Grade improvement: /, 'Not yükseltme sınavı → ')
    .replace(/Skipped invalid exam dates: /, 'Geçersiz tarih nedeniyle atlananlar → ')
    .replace(/^(\d+) of (\d+) planned dk done\.$/, 'Planlanan $2 dakikanın $1 dakikası tamamlandı.')
    .replace(/^Counts midterm (\d+)%, final (\d+)%, at least (\d+) in the final\..*$/,
      'Vize %$1, final %$2 etkili. Final alt sınırı $3. Bağıl değerlendirmede sonuç değişebilir.')
    .replace(/^Registered for (.*)\.$/, 'Ders kaydın yapıldı → $1.')
    .replace(/^Study schedule saved: (\d+) days, (\d+) sessions\.$/, 'Çalışma planı kaydedildi. $1 gün, $2 oturum.')
    .replace(/^Message approved and saved.*$/, 'Mesaj demo giden kutusuna kaydedildi. E-posta gönderilmedi.')
    .replace(/^.* is ready\.$/, 'Belgen hazır.').replace(/^This action is already .*$/, 'Bu kart artık onay beklemiyor.')
}

function detailText(name: string, value: string) {
  return ['To', 'Subject', 'Message', 'Konum', 'Açıklama'].includes(name) ? value : displayText(value)
}

function ResultTable({ result, run, busy }: { result: ToolResult; run: RunTool; busy: boolean }) {
  if (!result.columns) return null
  // Rows of these two tables lead to the obvious next errand for that course.
  const next: Record<string, [string, (row: (string | number)[]) => void]> = {
    my_transcript: ['Belge al', (row) => run(`Ders sonuç belgesi · ${row[1]}`, 'prepare_document', { kind: 'course_result', course: String(row[1]) })],
    my_grades: ['Finalde kaç lazım?', (row) => run(`Gereken final notu · ${row[0]}`, 'final_needed', { course: String(row[0]) })],
  }
  const follow = next[result.tool]
  return (
    <section className="rounded-2xl border border-slate-800 bg-slate-950/50 overflow-hidden">
      <h3 className="px-4 pt-3 text-sm font-semibold text-white">{displayText(result.title)}</h3>
      {!!result.rows?.length && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead>
              <tr className="text-xs text-slate-400">
                {result.columns.map((c) => <th key={c} className="px-4 py-2 font-medium whitespace-nowrap">{displayText(c)}</th>)}
                {follow && <th><span className="sr-only">Sonraki adım</span></th>}
              </tr>
            </thead>
            <tbody>
              {result.rows.map((row, i) => (
                <tr key={i} className="border-t border-slate-800/80 text-slate-200">
                  {row.map((v, j) => <td key={j} className="px-4 py-2 tabular-nums">{displayText(v)}</td>)}
                  {follow && (
                    <td className="px-4 py-2 text-right">
                      <button disabled={busy} onClick={() => follow[1](row)} className="text-xs text-teal-300 hover:text-teal-200 underline underline-offset-4 whitespace-nowrap">{follow[0]}</button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {result.note && <p className="px-4 py-3 text-sm text-slate-300">{displayText(result.note)}</p>}
    </section>
  )
}

function ApprovalCard({ action, locked, onDecision, onStale }: { action: Action; locked: boolean; onDecision: (action: Action) => void; onStale: () => void }) {
  const [draft, setDraft] = useState(action.payload)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const waiting = action.status === 'pending'
  const isMessage = action.kind === 'message'

  const decide = async (what: 'approve' | 'cancel') => {
    setBusy(true)
    setError('')
    try {
      // What is approved is always the text on screen.
      if (what === 'approve' && isMessage) {
        await apiJson(`/api/agent/actions/${action.id}/message`, { method: 'PUT', body: JSON.stringify(draft) })
      }
      onDecision(await apiJson(`/api/agent/actions/${action.id}/${what}`, { method: 'POST' }))
    } catch (e) {
      setError(errorText(e))
      onStale()
    } finally {
      setBusy(false)
    }
  }

  const field = 'mt-1 w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm text-slate-100 focus:outline-none focus:border-teal-400'
  return (
    <section className={`rounded-2xl border p-4 space-y-3 ${waiting ? 'border-amber-400/50 bg-amber-400/5' : 'border-slate-800 bg-slate-950/50'}`}>
      <div className="flex items-start justify-between gap-3">
        <h3 className="font-semibold text-white">{displayText(action.title)}</h3>
        <span className={`text-xs whitespace-nowrap pt-1 ${waiting ? 'text-amber-300' : 'text-slate-400'}`}>{waiting ? 'Onay bekliyor' : action.status === 'done' ? 'Onaylandı' : 'İptal edildi'}</span>
      </div>

      {isMessage && waiting ? (
        <div className="grid gap-2 text-xs text-slate-400">
          <label>Kime<input className={field} value={draft.recipient} maxLength={120} onChange={(e) => setDraft({ ...draft, recipient: e.target.value })} /></label>
          <label>Konu<input className={field} value={draft.subject} maxLength={150} onChange={(e) => setDraft({ ...draft, subject: e.target.value })} /></label>
          <label>Mesaj<textarea className={field} rows={3} value={draft.body} maxLength={3000} onChange={(e) => setDraft({ ...draft, body: e.target.value })} /></label>
        </div>
      ) : (
        <dl className="grid gap-2 text-sm">
          {Object.entries(action.details).filter(([name]) => name !== 'operation').map(([name, value]) => (
            <div key={name}>
              <dt className="text-xs text-slate-400">{displayText(name)}</dt>
              <dd className="text-slate-200 whitespace-pre-wrap break-words">
                {Array.isArray(value) ? <ul className="space-y-0.5">{value.map((v) => <li key={v}>{detailText(name, v)}</li>)}</ul> : detailText(name, value)}
              </dd>
            </div>
          ))}
        </dl>
      )}

      {waiting && (
        <div className="flex gap-2">
          <button disabled={busy || locked} onClick={() => decide('approve')} className="px-4 py-2.5 rounded-xl bg-teal-400 hover:bg-teal-300 disabled:opacity-50 text-slate-950 font-semibold text-sm flex items-center gap-1.5">
            {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />} Onayla
          </button>
          <button disabled={busy || locked} onClick={() => decide('cancel')} className="px-4 py-2.5 rounded-xl border border-slate-600 hover:border-slate-400 disabled:opacity-50 text-slate-200 text-sm flex items-center gap-1.5">
            <X className="w-4 h-4" /> Vazgeç
          </button>
        </div>
      )}
      <div role="status" className="text-sm">
        {action.result && <p className="text-teal-200">{displayText(action.result.message)}</p>}
        {error && <p className="text-rose-300">{error}</p>}
      </div>
      {action.result?.url && (
        <a href={action.result.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-sm text-teal-300 underline underline-offset-4">
          <ExternalLink className="w-4 h-4" /> Belgeyi aç
        </a>
      )}
    </section>
  )
}
