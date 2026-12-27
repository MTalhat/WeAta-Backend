import React, { useEffect, useRef, useState } from 'react'
import { Check, ExternalLink, Loader2, Send, ShieldCheck, X } from 'lucide-react'
import { apiJson } from '../api'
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
  ["Today's classes", 'my_timetable', { day: 'today' }],
  ['Weekly timetable', 'my_timetable'],
  ['Grades', 'my_grades'],
  ['Transcript', 'my_transcript'],
  ['Attendance', 'my_attendance'],
  ['Final exams', 'exam_calendar'],
  ['Study today', 'study_progress'],
]
const ERRANDS: [string, string, object?][] = [
  ['Prepare my study schedule', 'prepare_study_schedule'],
  ['Plan next semester', 'prepare_registration'],
  ['Get a student certificate', 'prepare_document', { kind: 'student_certificate' }],
  ['Get my transcript document', 'prepare_document', { kind: 'transcript' }],
]

/** FastAPI errors arrive as a JSON string inside Error.message. */
function errorText(e: any): string {
  try {
    const { detail } = JSON.parse(e.message)
    return typeof detail === 'string' ? detail : 'Please check the fields and try again.'
  } catch {
    return 'Something went wrong. Please try again.'
  }
}

export default function AgentTab() {
  const [messages, setMessages] = useState<Msg[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [view, setView] = useState<'agent' | 'exam'>('agent')
  const latest = useRef<HTMLDivElement>(null)

  useEffect(() => {
    apiJson('/api/agent/actions')
      .then(({ actions }: { actions: Action[] }) => {
        const waiting = actions.filter((a) => a.status === 'pending')
        if (waiting.length) {
          setMessages((m) => [{ role: 'assistant', text: 'These are still waiting for your approval.', results: waiting.map((action) => ({ tool: action.kind, ok: true, needs_approval: true, action })) }, ...m])
        }
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    latest.current?.scrollIntoView({ block: 'start' })
  }, [messages])

  const add = (m: Msg) => setMessages((all) => [...all, m])

  const work = async (question: string, call: () => Promise<Msg>) => {
    if (busy) return
    add({ role: 'user', text: question })
    setBusy(true)
    try {
      add(await call())
    } catch (e) {
      add({ role: 'assistant', text: errorText(e) })
    } finally {
      setBusy(false)
    }
  }

  const ask = (text: string) => {
    const message = text.trim()
    if (!message) return
    setInput('')
    const history = messages.filter((m) => m.text).slice(-10).map((m) => ({ role: m.role, content: m.text.slice(0, 4000) }))
    work(message, async () => {
      const res = await apiJson('/api/agent/chat', { method: 'POST', body: JSON.stringify({ message, history }) })
      return { role: 'assistant', text: res.reply, results: res.actions.filter((a: ToolResult) => a.ok) }
    })
  }

  const run: RunTool = (label, tool, args = {}) =>
    work(label, async () => {
      const res: ToolResult = await apiJson('/api/agent/run', { method: 'POST', body: JSON.stringify({ tool, args }) })
      const text = !res.ok ? res.error || 'That did not work.' : res.needs_approval ? 'It is ready. Check it and approve.' : ''
      return { role: 'assistant', text, results: res.ok ? [res] : [] }
    })

  const lastQuestion = messages.map((m) => m.role).lastIndexOf('user')

  return (
    <div className={`${view === 'exam' ? 'max-w-5xl' : 'max-w-3xl'} mx-auto space-y-4`}>
      <div className="flex gap-1 w-fit p-1 rounded-xl bg-slate-900 border border-slate-800">
        {([['agent', 'Agent'], ['exam', 'Exam prep']] as const).map(([id, label]) => (
          <button key={id} aria-pressed={view === id} onClick={() => setView(id)} className={`px-4 py-2 rounded-lg text-sm font-medium ${view === id ? 'bg-slate-700 text-white' : 'text-slate-400 hover:text-white'}`}>
            {label}
          </button>
        ))}
      </div>

      {view === 'exam' && (
        <ExamPrep onSchedule={() => { setView('agent'); run('Prepare my study schedule with the topics I got wrong', 'prepare_study_schedule') }} />
      )}

      <div className={view === 'agent' ? 'space-y-4' : 'hidden'}>
      <div>
        <h1 className="text-xl font-bold text-white">Campus Agent</h1>
        <p className="text-sm text-slate-400 flex items-center gap-1.5">
          <ShieldCheck className="w-4 h-4 text-teal-300 shrink-0" /> It does the work. You approve the last step.
        </p>
      </div>

      <div className="card-glass [color-scheme:dark] rounded-3xl p-4 space-y-4 min-h-[300px] md:max-h-[58vh] md:overflow-y-auto" role="log" aria-label="Conversation">
        {!messages.length && (
          <div className="grid sm:grid-cols-2 gap-5">
            <Shortcuts title="Do it for me" items={ERRANDS} run={run} busy={busy} />
            <Shortcuts title="Look it up" items={LOOK_UP} run={run} busy={busy} />
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} ref={i === lastQuestion ? latest : undefined} className={`scroll-mt-20 md:scroll-mt-0 ${m.role === 'user' ? 'flex justify-end' : 'space-y-3'}`}>
            {m.text && (
              <div className={`max-w-[88%] w-fit rounded-2xl px-4 py-2.5 text-sm leading-relaxed whitespace-pre-wrap ${m.role === 'user' ? 'bg-teal-500/20 border border-teal-400/30 text-white' : 'bg-slate-900/90 border border-slate-800 text-slate-200'}`}>
                {m.text}
              </div>
            )}
            {m.results?.map((r, j) => (r.action ? <ApprovalCard key={r.action.id} initial={r.action} /> : <ResultTable key={j} result={r} run={run} busy={busy} />))}
          </div>
        ))}
        {busy && (
          <div className="flex items-center gap-2 text-sm text-teal-300" role="status">
            <Loader2 className="w-4 h-4 animate-spin" /> Working on it…
          </div>
        )}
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
          aria-label="Message to the agent"
          placeholder="Write to my advisor about course selection"
          className="flex-1 min-w-0 rounded-2xl bg-slate-900 border border-slate-700 px-4 py-3 text-sm focus:outline-none focus:border-teal-400"
        />
        <button type="submit" disabled={busy || !input.trim()} className="px-5 rounded-2xl bg-teal-400 hover:bg-teal-300 disabled:opacity-40 text-slate-950 font-semibold flex items-center gap-1.5">
          <Send className="w-4 h-4" /> Send
        </button>
      </form>
      </div>
    </div>
  )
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
    my_transcript: ['Get document', (row) => run(`Course result: ${row[1]}`, 'prepare_document', { kind: 'course_result', course: String(row[1]) })],
    my_grades: ['Final needed?', (row) => run(`Final needed: ${row[0]}`, 'final_needed', { course: String(row[0]) })],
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

function ApprovalCard({ initial }: { initial: Action }) {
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
        <span className={`text-xs whitespace-nowrap pt-1 ${waiting ? 'text-amber-300' : 'text-slate-400'}`}>{waiting ? 'Waiting for you' : action.status === 'done' ? 'Approved' : 'Cancelled'}</span>
      </div>

      {isMessage && waiting ? (
        <div className="grid gap-2 text-xs text-slate-400">
          <label>To<input className={field} value={draft.recipient} maxLength={120} onChange={(e) => setDraft({ ...draft, recipient: e.target.value })} /></label>
          <label>Subject<input className={field} value={draft.subject} maxLength={150} onChange={(e) => setDraft({ ...draft, subject: e.target.value })} /></label>
          <label>Message<textarea className={field} rows={6} value={draft.body} maxLength={3000} onChange={(e) => setDraft({ ...draft, body: e.target.value })} /></label>
        </div>
      ) : (
        <dl className="grid gap-2 text-sm">
          {Object.entries(action.details).map(([name, value]) => (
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
          <button disabled={busy} onClick={() => decide('approve')} className="px-4 py-2.5 rounded-xl bg-teal-400 hover:bg-teal-300 disabled:opacity-50 text-slate-950 font-semibold text-sm flex items-center gap-1.5">
            {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />} Approve
          </button>
          <button disabled={busy} onClick={() => decide('cancel')} className="px-4 py-2.5 rounded-xl border border-slate-600 hover:border-slate-400 disabled:opacity-50 text-slate-200 text-sm flex items-center gap-1.5">
            <X className="w-4 h-4" /> Cancel
          </button>
        </div>
      )}
      <div role="status" className="text-sm">
        {action.result && <p className="text-teal-200">{action.result.message}</p>}
        {error && <p className="text-rose-300">{error}</p>}
      </div>
      {action.result?.url && (
        <a href={action.result.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-sm text-teal-300 underline underline-offset-4">
          <ExternalLink className="w-4 h-4" /> Open document
        </a>
      )}
    </section>
  )
}
