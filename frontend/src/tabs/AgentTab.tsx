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
  needs_approval?: boolean
  superseded?: string[]
  action?: Action
}

interface Msg {
  id?: string // keeps a half-edited card on screen when a message is added above it
  role: 'user' | 'assistant'
  text: string
  results?: ToolResult[]
}

type RunTool = (label: string, tool: string, args?: object) => void

const LOOK_UP: [string, string, object?][] = [
  ["Bugünkü dersler", 'my_timetable', { day: 'today' }],
  ['Haftalık program', 'my_timetable'],
  ['Notlar', 'my_grades'],
  ['Transkript', 'my_transcript'],
  ['Devamsızlık', 'my_attendance'],
  ['Finaller', 'exam_calendar'],
  ['Bugünkü çalışmalar', 'study_progress'],
]
const ERRANDS: [string, string, object?][] = [
  ['Çalışma planı hazırla', 'prepare_study_schedule'],
  ['Gelecek dönemi planla', 'prepare_registration'],
  ['Öğrenci belgesi al', 'prepare_document', { kind: 'student_certificate' }],
  ['Transkript belgesi al', 'prepare_document', { kind: 'transcript' }],
]

type Page = 'home' | 'agent' | 'library' | 'yogunluk' | 'rag' | 'lost-found' | 'complaints' | 'study'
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

export default function AgentTab({ active, onPage }: { active: boolean; onPage: (page: Page) => void }) {
  const [clubs, setClubs] = useState(false)
  const [focus, setFocus] = useState('')
  const [revision, setRevision] = useState(0)
  const [key] = useState(storageKey)
  const [messages, setMessages] = useState<Msg[]>(() => loadSavedMessages(key))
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

  const work = async (question: string, call: () => Promise<Msg>) => {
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
      const page = results.find(r => r.page)?.page
      if (page === 'clubs') {
        const item = results.find(r => r.action)?.action?.payload
        const search = results.find(r => r.tool.startsWith('search_'))
        setFocus(item?.club_id || item?.event_id || search?.data?.[0]?.id || (search?.tool === 'search_events' ? 'ETKINLIK' : ''))
        setClubs(true)
      } else if (page && ['home', 'agent', 'library', 'meal', 'rag', 'lost-found', 'complaints', 'study'].includes(page)) {
        setClubs(false)
        onPage((page === 'meal' ? 'yogunluk' : page) as Page) // the agent still calls the crowd tab "meal"
      }
    } catch (e) {
      add({ role: 'assistant', text: errorText(e) })
    } finally {
      setBusy(false)
      setPartial('')
      setStatus('')
    }
  }

  const ask = (text: string) => {
    const message = text.trim()
    if (!message) return
    setInput('')
    const history = messages.filter((m) => m.text).slice(-10).map((m) => ({ role: m.role, content: m.text.slice(0, 4000) }))
    work(message, async () => {
      const res = await streamAnswer(message, history, setPartial, setStatus)
      return { role: 'assistant', text: res.reply, results: res.actions.filter((a: ToolResult) => a.ok) }
    })
  }

  const run: RunTool = (label, tool, args = {}) =>
    work(label, async () => {
      const res: ToolResult = await apiJson('/api/agent/run', { method: 'POST', body: JSON.stringify({ tool, args }) })
      const text = !res.ok ? String(displayText(res.error || 'İşlem başarısız.')) : res.needs_approval ? 'Kartı kontrol edip onaylayabilirsin.' : ''
      return { role: 'assistant', text, results: res.ok ? [res] : [] }
    })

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
            <ShieldCheck className="w-4 h-4 text-teal-300 shrink-0" /> Son adımı sen onaylarsın. {provider ? <strong className="text-amber-200 font-medium">Bulut bağlantısı · {provider} · Yalnız demo verisi</strong> : "Demo verileri kullanılır."}
          </p>
        </div>
        {messages.length > 0 && (
          <button
            type="button"
            onClick={() => {
              setMessages([])
              try { sessionStorage.removeItem(key) } catch {}
            }}
            className="shrink-0 text-xs px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-700 hover:border-slate-500 text-slate-300 hover:text-white"
          >
            Temizle
          </button>
        )}
      </div>

      <div className="card-glass [color-scheme:dark] rounded-3xl p-4 space-y-4 min-h-[300px] md:max-h-[58vh] md:overflow-y-auto" role="log" aria-label="Sohbet">
        {!messages.length && (
          <div className="space-y-5">
            <div className="rounded-2xl bg-gradient-to-br from-teal-400/10 to-transparent p-4 border border-teal-400/20">
              <p className="text-white text-lg font-semibold">Bugün neye bakalım?</p>
              <div className="flex flex-wrap gap-2 mt-3">
                {['Bugün hangi derslerim var?', 'AGNO’m kaç?', 'Bu hafta ne var?'].map(q =>
                  <button key={q} className="rounded-full border border-teal-400/30 px-3 py-2 text-xs text-teal-100 hover:bg-teal-400/10" onClick={() => ask(q)}>{q}</button>
                )}
              </div>
            </div>
            <div className="grid sm:grid-cols-2 gap-5">
            <Shortcuts title="İşlem hazırla" items={ERRANDS} run={run} busy={busy} />
            <Shortcuts title="Bilgilerime bak" items={LOOK_UP} run={run} busy={busy} />
            </div>
          </div>
        )}
        {messages.map((m, i) => (
          <div key={m.id} ref={i === lastQuestion ? latest : undefined} className={`scroll-mt-20 md:scroll-mt-0 ${m.role === 'user' ? 'flex justify-end' : 'space-y-3'}`}>
            {m.text && (
              <div className={`max-w-[92%] break-words w-fit rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${m.role === 'user' ? 'bg-teal-500/20 border border-teal-400/30 text-white whitespace-pre-wrap' : 'bg-slate-900/90 border border-slate-800 text-slate-200'}`}>
                {m.role === 'user' ? m.text : <MarkdownText text={m.text} />}
              </div>
            )}
            {m.results?.map((r, j) => (r.action ? <ApprovalCard key={r.action.id + JSON.stringify(r.action.payload)} action={r.action} locked={busy || syncState !== 'ok'} onDecision={decided} onStale={() => sync(true)} /> : r.tool === 'exam_question' ? <ChatQuestion key={j} data={r.data} upload={() => setView('exam')} /> : r.page === 'clubs' ? null : <ResultTable key={j} result={r} run={run} busy={busy} />))}
          </div>
        ))}
        {busy && (partial ? (
          <div role="status" className="text-sm text-slate-100 leading-relaxed"><MarkdownText text={partial} /></div>
        ) : (
          <div className="flex items-center gap-2 text-sm text-teal-300" role="status">
            <Loader2 className="w-4 h-4 animate-spin" /> {status || 'Kontrol ediyorum…'}
          </div>
        ))}
      </div>

      {messages.length > 0 && (
        <div className="flex gap-2 overflow-x-auto no-scrollbar">
          {[...ERRANDS, ...LOOK_UP].map(([label, tool, args]) => (
            <button key={label} disabled={busy} onClick={() => run(label, tool, args)} className="shrink-0 text-xs px-3 py-2 rounded-full bg-slate-900 border border-slate-700 hover:border-teal-400/60 text-slate-300 hover:text-white disabled:opacity-50">
              {label}
            </button>
          ))}
        </div>
      )}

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

async function streamAnswer(message: string, history: object[], display: (text: string) => void, status: (text: string) => void) {
  const response = await fetch('/api/agent/chat/stream', {
    method: 'POST', headers: {'Content-Type': 'application/json', ...studentHeaders()}, body: JSON.stringify({ message, history }),
  })
  if (!response.ok || !response.body) throw new Error('Sohbet bağlantısı kurulamadı.')
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  let text = ''
  try {
    while (true) {
      const {done, value} = await reader.read()
      if (done) break
      buffer += value
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''
      for (const line of lines) {
        const item = JSON.parse(line)
        if (item.type === 'error') throw new Error(item.text)
        if (item.type === 'answer') return item
        if (item.type === 'status') status(item.text || (item.ok ? 'Kayıtları kontrol ediyorum…' : 'Sonucu doğruluyorum…'))
        if (item.type === 'delta') {
          text += item.text
          display(text)
        }
      }
    }
    throw new Error('Yanıt kesildi. Bekleyen kartları kontrol et.')
  } finally {
    reader.releaseLock()
  }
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

function Shortcuts({ title, items, run, busy }: { title: string; items: [string, string, object?][]; run: RunTool; busy: boolean }) {
  return (
    <section>
      <h2 className="text-sm font-semibold text-white mb-2">{title}</h2>
      <div className="grid gap-1.5">
        {items.map(([label, tool, args]) => (
          <button key={label} disabled={busy} onClick={() => run(label, tool, args)} className="text-left text-sm px-3.5 py-2.5 rounded-xl bg-slate-900 border border-slate-700 hover:border-teal-400/60 text-slate-200">
            {label}
          </button>
        ))}
      </div>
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
  'Cloud & Edge Ops': 'Bulut ve Uç Bilişim İşletimi',
}

function displayText(value: string | number = '') {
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
    .replace(/^GPA (.+)\. To retake: /, 'AGNO $1. Tekrar alınacak dersler → ')
    .replace(/^Close to the limit: /, 'Sınıra yakın dersler → ').replace(/\bnone\./g, 'yok.')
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
