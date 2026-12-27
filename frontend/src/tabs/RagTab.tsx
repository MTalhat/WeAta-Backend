import React, { useState } from 'react'
import { Loader2, Send, ShieldCheck, Sparkles } from 'lucide-react'
import { apiJson } from '../api'

interface Msg {
  role: 'user' | 'assistant'
  text: string
  sources?: string[]
  latencyMs?: number
}

const STARTERS = [
  'Where is the shortest lunch line right now and a free quiet library desk?',
  'Did anyone find a charger, mouse, or student ID card?',
  'Which campus tables are currently open to collaborating?',
  'Summarize urgent campus complaints right now.',
]

export default function RagTab() {
  const [messages, setMessages] = useState<Msg[]>([
    {
      role: 'assistant',
      text: 'Ask me anything about live campus state — free Library vs Campus QR seats, current dining wait times, safe public Lost & Found items, complaints, or campus hours. All answers run 100% locally on Qwen4-35B-A3B with PII redacted.',
      sources: ['Live SQLite DB', 'Privacy-Safe Guard'],
    },
  ])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)

  const ask = async (q: string) => {
    const query = q.trim()
    if (!query || loading) return
    setInput('')
    setMessages((m) => [...m, { role: 'user', text: query }])
    setLoading(true)
    try {
      const res = await apiJson('/api/rag/ask', {
        method: 'POST',
        body: JSON.stringify({ question: query }),
      })
      setMessages((m) => [...m, { role: 'assistant', text: res.answer, sources: res.sources, latencyMs: res.latency_ms }])
    } catch (e: any) {
      setMessages((m) => [...m, { role: 'assistant', text: `Error talking to local Qwen4: ${e.message}` }])
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="max-w-3xl mx-auto space-y-4 flex flex-col">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-white">Ask Campus (Local RAG)</h1>
          <p className="text-xs text-slate-400">Grounded directly in your live database — zero cloud calls.</p>
        </div>
        <div className="inline-flex items-center gap-1.5 text-[11px] text-emerald-300 bg-emerald-500/10 border border-emerald-500/20 px-2.5 py-1 rounded-full">
          <ShieldCheck className="w-3.5 h-3.5" /> Sensitive ID names blocked from RAG
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {STARTERS.map((s) => (
          <button
            key={s}
            onClick={() => ask(s)}
            className="text-left text-xs px-3 py-1.5 rounded-full bg-slate-900 border border-slate-700 hover:border-violet-400/60 text-slate-300 hover:text-white transition"
          >
            {s}
          </button>
        ))}
      </div>

      <div className="card-glass rounded-3xl p-4 space-y-3 min-h-[340px] max-h-[55vh] overflow-y-auto">
        {messages.map((m, i) => (
          <div key={i} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
            <div className={`max-w-[88%] rounded-2xl px-4 py-3 text-sm leading-relaxed whitespace-pre-wrap ${
              m.role === 'user'
                ? 'bg-violet-500/25 border border-violet-400/30 text-white'
                : 'bg-slate-900/90 border border-slate-800 text-slate-200'
            }`}>
              {m.role === 'assistant' && (
                <div className="flex items-center gap-1.5 text-[11px] text-violet-300 font-semibold mb-1">
                  <Sparkles className="w-3 h-3" /> Qwen4-35B-A3B Local
                  {m.latencyMs ? <span className="text-slate-500 font-normal ml-1">{(m.latencyMs / 1000).toFixed(1)}s</span> : null}
                </div>
              )}
              {m.text}
              {m.sources && m.sources.length > 0 && (
                <div className="flex flex-wrap gap-1 mt-2">
                  {m.sources.map((src) => (
                    <span key={src} className="text-[10px] px-2 py-0.5 rounded-full bg-slate-800 text-slate-400">{src}</span>
                  ))}
                </div>
              )}
            </div>
          </div>
        ))}
        {loading && (
          <div className="flex items-center gap-2 text-xs text-violet-300 px-2">
            <Loader2 className="w-4 h-4 animate-spin" /> Querying live DB &amp; reasoning locally…
          </div>
        )}
      </div>

      <form
        onSubmit={(e) => { e.preventDefault(); ask(input) }}
        className="flex gap-2"
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about seats, food lines, lost items, complaints..."
          className="flex-1 rounded-2xl bg-slate-900 border border-slate-700 px-4 py-3 text-sm focus:outline-none focus:border-violet-400"
        />
        <button
          type="submit"
          disabled={loading || !input.trim()}
          className="px-5 rounded-2xl bg-violet-500 hover:bg-violet-400 disabled:opacity-40 text-slate-950 font-semibold flex items-center gap-1.5"
        >
          <Send className="w-4 h-4" /> Ask
        </button>
      </form>
    </div>
  )
}
