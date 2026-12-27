import React, { useEffect, useRef, useState } from 'react'
import { Check, ExternalLink, Loader2, Send, ShieldCheck, X } from 'lucide-react'
import { apiJson } from '../api'
import ClubsTab from './ClubsTab'
import ExamPrep from './ExamPrep'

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
  action?: Action
}

interface Msg {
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

type Page = 'home' | 'agent' | 'library' | 'meal' | 'rag' | 'lost-found' | 'complaints' | 'study'
function errorText(e: any): string {
  try {
    const { detail } = JSON.parse(e.message)
    return typeof detail === 'string' ? detail : 'Please check the fields and try again.'
  } catch {
    return e instanceof Error ? e.message : 'İşlem başarısız. Tekrar dene.'
  }
}

const AGENT_STORAGE_KEY = 'weata_agent_messages'

function loadSavedMessages(): Msg[] {
  try {
    const raw = sessionStorage.getItem(AGENT_STORAGE_KEY)
    const parsed = raw ? JSON.parse(raw) : []
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

function renderInlineMarkdown(text: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = []
  const re = /(\*\*(.+?)\*\*|`([^`]+)`|\*([^*\n]+)\*)/g
  let last = 0
  let match: RegExpExecArray | null
  let key = 0
  while ((match = re.exec(text)) !== null) {
    if (match.index > last) nodes.push(text.slice(last, match.index))
    if (match[2] !== undefined) {
      nodes.push(<strong key={key++} className="font-semibold text-white">{match[2]}</strong>)
    } else if (match[3] !== undefined) {
      nodes.push(<code key={key++} className="px-1.5 py-0.5 rounded bg-slate-950/90 border border-slate-700 text-cyan-300 font-mono text-[12px]">{match[3]}</code>)
    } else if (match[4] !== undefined) {
      nodes.push(<em key={key++} className="italic">{match[4]}</em>)
    }
    last = re.lastIndex
  }
  if (last < text.length) nodes.push(text.slice(last))
  return nodes
}

function splitTableRow(line: string): string[] {
  let s = line.trim()
  if (s.startsWith('|')) s = s.slice(1)
  if (s.endsWith('|')) s = s.slice(0, -1)
  return s.split('|').map((cell) => cell.trim())
}

const TABLE_SEP_RE = /^\|?[\s:-]+\|[\s|:-]*$/

function MarkdownText({ text }: { text: string }) {
  const lines = text.replace(/\r\n/g, '\n').split('\n')
  const blocks: React.ReactNode[] = []
  let inCode = false
  let codeLines: string[] = []
  let tableLines: string[] = []
  let key = 0

  const flushCode = () => {
    if (!codeLines.length) return
    blocks.push(
      <pre key={key++} className="overflow-x-auto rounded-xl bg-slate-950 border border-slate-800 p-3 text-xs font-mono text-cyan-300 leading-relaxed my-1.5">
        <code>{codeLines.join('\n')}</code>
      </pre>,
    )
    codeLines = []
  }

  const flushTable = () => {
    if (!tableLines.length) return
    if (tableLines.length >= 2 && TABLE_SEP_RE.test(tableLines[1].trim())) {
      const header = splitTableRow(tableLines[0])
      const body = tableLines.slice(2).map(splitTableRow)
      const colCount = Math.max(header.length, ...body.map((r) => r.length))
      const pad = (row: string[]) => Array.from({ length: colCount }, (_, i) => row[i] ?? '')
      blocks.push(
        <div key={key++} className="overflow-x-auto my-2 rounded-xl border border-slate-700/80">
          <table className="w-full text-xs text-left border-collapse">
            <thead className="bg-slate-950/90 text-white font-semibold">
              <tr>
                {pad(header).map((cell, ci) => (
                  <th key={ci} className="px-3 py-2 border-b border-slate-700/80 whitespace-nowrap">
                    {renderInlineMarkdown(cell)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800 bg-slate-900/40">
              {body.map((row, ri) => (
                <tr key={ri}>
                  {pad(row).map((cell, ci) => (
                    <td key={ci} className="px-3 py-1.5 whitespace-nowrap">
                      {renderInlineMarkdown(cell)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      )
    } else {
      for (const l of tableLines) {
        blocks.push(<p key={key++}>{renderInlineMarkdown(l)}</p>)
      }
    }
    tableLines = []
  }

  for (let idx = 0; idx < lines.length; idx++) {
    const raw = lines[idx]
    if (raw.trim().startsWith('```')) {
      flushTable()
      if (inCode) {
        flushCode()
        inCode = false
      } else {
        inCode = true
      }
      continue
    }
    if (inCode) {
      codeLines.push(raw)
      continue
    }
    const line = raw.trimEnd()
    const tLeft = line.trimStart()
    const isTableLine =
      tLeft.startsWith('|') ||
      (tLeft.includes('|') &&
        (tableLines.length > 0 || (idx + 1 < lines.length && TABLE_SEP_RE.test(lines[idx + 1].trim()))))
    if (isTableLine) {
      tableLines.push(line)
      continue
    }
    flushTable()
    if (!line.trim()) {
      blocks.push(<div key={key++} className="h-2" />)
      continue
    }
    const h = line.match(/^(#{1,3})\s+(.+)$/)
    if (h) {
      const cls = h[1].length === 1 ? 'text-base font-bold text-white' : h[1].length === 2 ? 'text-[15px] font-bold text-white' : 'text-sm font-semibold text-white'
      blocks.push(<div key={key++} className={`${cls} pt-1`}>{renderInlineMarkdown(h[2])}</div>)
      continue
    }
    const b = line.trimStart().match(/^[-*•]\s+(.+)$/)
    if (b) {
      blocks.push(
        <div key={key++} className="flex items-start gap-2 pl-1">
          <span className="text-teal-300 font-bold leading-relaxed">•</span>
          <span className="flex-1 min-w-0">{renderInlineMarkdown(b[1])}</span>
        </div>,
      )
      continue
    }
    const n = line.trimStart().match(/^(\d+\.)\s+(.+)$/)
    if (n) {
      blocks.push(
        <div key={key++} className="flex items-start gap-2 pl-1">
          <span className="text-cyan-300 font-semibold leading-relaxed shrink-0">{n[1]}</span>
          <span className="flex-1 min-w-0">{renderInlineMarkdown(n[2])}</span>
        </div>,
      )
      continue
    }
    blocks.push(<p key={key++}>{renderInlineMarkdown(line)}</p>)
  }
  if (inCode) flushCode()
  flushTable()
  return <div className="space-y-1 break-words">{blocks}</div>
}

export default function AgentTab({ active, onPage }: { active: boolean; onPage: (page: Page) => void }) {
  const [clubs, setClubs] = useState(false)
  const [focus, setFocus] = useState('')
  const [revision, setRevision] = useState(0)
  const started = useRef(false)
  const [messages, setMessages] = useState<Msg[]>(() => loadSavedMessages())
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [view, setView] = useState<'agent' | 'exam'>('agent')
  const [provider, setProvider] = useState<string>()
  const [status, setStatus] = useState('')
  const [partial, setPartial] = useState('')
  const latest = useRef<HTMLDivElement>(null)

  useEffect(() => {
    try {
      sessionStorage.setItem(AGENT_STORAGE_KEY, JSON.stringify(messages))
    } catch {
      // ignore storage quota errors
    }
  }, [messages])

  useEffect(() => {
    if (!active || started.current) return
    started.current = true
    apiJson('/api/agent/actions')
      .then(({ actions, provider }: { actions: Action[]; provider?: string }) => {
        setProvider(provider)
        const waiting = actions.filter((a) => a.status === 'pending')
        if (waiting.length) {
          setMessages((m) => {
            const existing = new Set(m.flatMap((x) => (x.results || []).flatMap((r) => (r.action ? [r.action.id] : []))))
            const fresh = waiting.filter((a) => !existing.has(a.id))
            if (!fresh.length) return m
            return [{ role: 'assistant', text: 'Onayını bekleyen işlemler var.', results: fresh.map((action) => ({ tool: action.kind, ok: true, needs_approval: true, action })) }, ...m]
          })
        }
      })
      .catch(e => add({ role: 'assistant', text: errorText(e) }))
  }, [active])

  useEffect(() => {
    const log = latest.current?.parentElement
    if (active && log && view === 'agent') log.scrollTop = log.scrollHeight
  }, [messages, active, view, partial, busy])

  const add = (m: Msg) => setMessages((all) => [...all, m])

  const work = async (question: string, call: () => Promise<Msg>) => {
    if (busy) return
    add({ role: 'user', text: question })
    setBusy(true)
    try {
      const answer = await call()
      const results = answer.results || []
      const cardIds = new Set(results.flatMap(r => r.action ? [r.action.id] : []))
      // An edit moves the same card to the latest turn, leaving only one approve button.
      setMessages(all => [...all.map(m => !cardIds.size ? m : ({
        ...m, results: m.results?.filter(r => !r.action || !cardIds.has(r.action.id)),
      })), answer])
      const page = results.find(r => r.page)?.page
      if (page === 'clubs') {
        const item = results.find(r => r.action)?.action?.payload
        const search = results.find(r => r.tool.startsWith('search_'))
        setFocus(item?.club_id || item?.event_id || search?.data?.[0]?.id || (search?.tool === 'search_events' ? 'ETKINLIK' : ''))
        setClubs(true)
      } else if (page && ['home', 'agent', 'library', 'meal', 'rag', 'lost-found', 'complaints', 'study'].includes(page)) {
        setClubs(false)
        onPage(page as Page)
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
      const text = !res.ok ? res.error || 'That did not work.' : res.needs_approval ? 'Kartı kontrol edip onaylayabilirsin.' : ''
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
        <ExamPrep onSchedule={() => { setView('agent'); run('Prepare my study schedule with the topics I got wrong', 'prepare_study_schedule') }} />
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
              try { sessionStorage.removeItem(AGENT_STORAGE_KEY) } catch {}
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
          <div key={i} ref={i === lastQuestion ? latest : undefined} className={`scroll-mt-20 md:scroll-mt-0 ${m.role === 'user' ? 'flex justify-end' : 'space-y-3'}`}>
            {m.text && (
              <div className={`max-w-[92%] break-words w-fit rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${m.role === 'user' ? 'bg-teal-500/20 border border-teal-400/30 text-white whitespace-pre-wrap' : 'bg-slate-900/90 border border-slate-800 text-slate-200'}`}>
                {m.role === 'user' ? m.text : <MarkdownText text={m.text} />}
              </div>
            )}
            {m.results?.map((r, j) => (r.action ? <ApprovalCard key={r.action.id} initial={r.action} locked={busy} onDecision={() => setRevision(n => n + 1)} /> : r.tool === 'exam_question' ? <ChatQuestion key={j} data={r.data} upload={() => setView('exam')} /> : r.page === 'clubs' ? null : <ResultTable key={j} result={r} run={run} busy={busy} />))}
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
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ message, history }),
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

function ResultTable({ result, run, busy }: { result: ToolResult; run: RunTool; busy: boolean }) {
  if (!result.columns) return null
  // Rows of these two tables lead to the obvious next errand for that course.
  const next: Record<string, [string, (row: (string | number)[]) => void]> = {
    my_transcript: ['Belge al', (row) => run(`Course result: ${row[1]}`, 'prepare_document', { kind: 'course_result', course: String(row[1]) })],
    my_grades: ['Finalde kaç lazım?', (row) => run(`Final needed: ${row[0]}`, 'final_needed', { course: String(row[0]) })],
  }
  const follow = next[result.tool]
  return (
    <section className="rounded-2xl border border-slate-800 bg-slate-950/50 overflow-hidden">
      <h3 className="px-4 pt-3 text-sm font-semibold text-white">{result.title}</h3>
      {!!result.rows?.length && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead>
              <tr className="text-xs text-slate-400">
                {result.columns.map((c) => <th key={c} className="px-4 py-2 font-medium whitespace-nowrap">{c}</th>)}
                {follow && <th><span className="sr-only">Next step</span></th>}
              </tr>
            </thead>
            <tbody>
              {result.rows.map((row, i) => (
                <tr key={i} className="border-t border-slate-800/80 text-slate-200">
                  {row.map((v, j) => <td key={j} className="px-4 py-2 tabular-nums">{v}</td>)}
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
      {result.note && <p className="px-4 py-3 text-sm text-slate-300">{result.note}</p>}
    </section>
  )
}

function ApprovalCard({ initial, locked, onDecision }: { initial: Action; locked: boolean; onDecision: () => void }) {
  const [action, setAction] = useState(initial)
  const [draft, setDraft] = useState(initial.payload)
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
      setAction(await apiJson(`/api/agent/actions/${action.id}/${what}`, { method: 'POST' }))
      onDecision()
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  const field = 'mt-1 w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm text-slate-100 focus:outline-none focus:border-teal-400'
  return (
    <section className={`rounded-2xl border p-4 space-y-3 ${waiting ? 'border-amber-400/50 bg-amber-400/5' : 'border-slate-800 bg-slate-950/50'}`}>
      <div className="flex items-start justify-between gap-3">
        <h3 className="font-semibold text-white">{action.title}</h3>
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
              <dt className="text-xs text-slate-400">{name}</dt>
              <dd className="text-slate-200 whitespace-pre-wrap break-words">
                {Array.isArray(value) ? <ul className="space-y-0.5">{value.map((v) => <li key={v}>{v}</li>)}</ul> : value}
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
        {action.result && <p className="text-teal-200">{action.result.message}</p>}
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
