import React, { useEffect, useRef, useState } from 'react'
import { Check, FilePlus2, Loader2, Trash2, X } from 'lucide-react'
import { apiForm, myJson as apiJson, studentHeaders } from '../api'

interface CourseFile { id: number; name: string; status: 'used' | 'skipped'; reason: string; pages: number; thin_pages: number }
interface Question { id: number; topic: string; question: string; options: string[]; week: number }
interface Result { correct: boolean; answer: number; explanation: string; source: { file: string; week: number; page: number; unit: string; quote: string } }
interface Page {
  course: { code: string; name: string }
  weeks: { week: number; files: CourseFile[] }[]
  weak_topics: string[]
  repeat: Question[]
  answered: number
  correct: number
}

const SAMPLE_COURSE = 'CS201'
const weekName = (week: number) => (week ? `Week ${week}` : 'No week')

function errorText(e: any): string {
  try {
    const { detail } = JSON.parse(e.message)
    return typeof detail === 'string' ? detail : 'Please check the file and try again.'
  } catch {
    return e instanceof Error && e.message ? e.message : 'Something went wrong. Please try again.'
  }
}

/** Practice questions written from the lecturer's files, each with its week and slide. */
export default function ExamPrep({ onSchedule }: { onSchedule: () => void }) {
  const [courses, setCourses] = useState<{ code: string; name: string }[]>([])
  const [code, setCode] = useState(SAMPLE_COURSE)
  const [page, setPage] = useState<Page | null>(null)
  const [skippedWeeks, setSkippedWeeks] = useState<number[]>([])
  const [question, setQuestion] = useState<Question | null>(null)
  const [choice, setChoice] = useState<number | null>(null)
  const [result, setResult] = useState<Result | null>(null)
  const [busy, setBusy] = useState('')
  const [message, setMessage] = useState('')
  const picker = useRef<HTMLInputElement>(null)
  const shownCode = useRef(code)

  const base = `/api/exam-prep/courses/${code}`

  const refresh = async () => {
    const next = await apiJson<Page>(base)
    if (shownCode.current === next.course.code) setPage(next)
  }

  useEffect(() => {
    apiJson('/api/exam-prep/courses')
      .then((r) => {
        setCourses(r.courses)
        if (r.courses.length && !r.courses.some((c: any) => c.code === SAMPLE_COURSE)) setCode(r.courses[0].code)
      })
      .catch((e) => setMessage(errorText(e)))
  }, [])

  useEffect(() => {
    shownCode.current = code
    setPage(null)
    setSkippedWeeks([])
    clearQuestion()
    setMessage('')
    refresh().catch((e) => setMessage(errorText(e)))
  }, [code])

  const clearQuestion = (next: Question | null = null) => {
    setQuestion(next)
    setChoice(null)
    setResult(null)
  }

  const work = async (label: string, job: () => Promise<void>) => {
    if (busy) return
    setBusy(label)
    setMessage('')
    try {
      await job()
    } catch (e) {
      setMessage(errorText(e))
    } finally {
      setBusy('')
    }
  }

  const usable = (page?.weeks || []).filter((w) => w.files.some((f) => f.status === 'used')).map((w) => w.week)
  const chosen = usable.filter((w) => !skippedWeeks.includes(w))

  const addFiles = (files: File[]) =>
    work('Reading files…', async () => {
      const failed: string[] = []
      const owner = studentHeaders() // the student may be switched while files are still uploading
      for (const file of files) {
        const form = new FormData()
        form.append('file', file)
        try {
          await apiForm(`${base}/files`, form, owner)
        } catch (e) {
          failed.push(`${file.name}: ${errorText(e)}`)
        }
      }
      await refresh()
      setMessage(failed.join('\n'))
    })

  const ask = () =>
    work('Writing and checking a question…', async () => {
      clearQuestion()
      const r = await apiJson(`${base}/questions`, { method: 'POST', body: JSON.stringify({ weeks: chosen }) })
      if (shownCode.current !== code) return
      if (r.question) setQuestion(r.question)
      else setMessage('No question passed the source check this time. Try again or choose more weeks.')
    })

  const answer = (picked: number) =>
    work('Checking…', async () => {
      const r = await apiJson<Result>(`/api/exam-prep/questions/${question!.id}/answer`, { method: 'POST', body: JSON.stringify({ choice: picked }) })
      setChoice(picked)
      setResult(r)
      await refresh()
    })

  const flag = () =>
    work('Removing…', async () => {
      setPage(await apiJson<Page>(`/api/exam-prep/questions/${question!.id}/flag`, { method: 'POST' }))
      clearQuestion()
      setMessage('Question removed. It no longer counts toward your score or your next study schedule.')
    })

  const nextRepeat = page?.repeat.find((q) => q.id !== question?.id)
  const primary = 'px-4 py-2.5 rounded-xl bg-teal-400 hover:bg-teal-300 disabled:opacity-40 text-slate-950 font-semibold text-sm'
  const plain = 'px-4 py-2.5 rounded-xl border border-slate-600 hover:border-slate-400 disabled:opacity-40 text-slate-200 text-sm'

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold text-white">Exam prep</h1>
        <p className="text-sm text-slate-400">Practice from your lecturer's own slides.</p>
      </div>

      <div className="flex flex-wrap items-end justify-between gap-3">
        <label className="text-xs text-slate-400">
          Course
          <select value={code} disabled={!!busy} onChange={(e) => setCode(e.target.value)} className="mt-1 block rounded-xl bg-slate-900 border border-slate-700 px-3 py-2.5 text-sm text-slate-100">
            {courses.map((c) => <option key={c.code} value={c.code}>{c.code} {c.name}</option>)}
          </select>
        </label>
        <div className="flex gap-2">
          <input
            ref={picker} type="file" multiple accept=".pdf,.pptx" className="hidden" aria-label="Course files"
            onChange={(e) => { const files = Array.from(e.target.files || []); e.target.value = ''; if (files.length) addFiles(files) }}
          />
          <button disabled={!!busy || !page} onClick={() => picker.current?.click()} className={`${plain} flex items-center gap-1.5`}>
            <FilePlus2 className="w-4 h-4" /> Add files
          </button>
        </div>
      </div>

      <div role="status" className="text-sm">
        {busy && <p className="flex items-center gap-2 text-teal-300"><Loader2 className="w-4 h-4 animate-spin" /> {busy}</p>}
        {message && <p className="text-amber-200 whitespace-pre-line">{message}</p>}
      </div>

      {page && !page.weeks.length && (
        <section className="card-glass rounded-2xl p-5 space-y-3 text-sm text-slate-300">
          <p>Add the slides your lecturer shared (.pptx or .pdf). Questions are written only from them, and each answer shows the slide it came from.</p>
          <p className="text-slate-400">Old copies and grade lists are skipped. The text of the slides is saved, the files are not.</p>
          {code === SAMPLE_COURSE && (
            <button disabled={!!busy} onClick={() => work('Loading…', async () => { await apiJson(`${base}/sample`, { method: 'POST' }); await refresh() })} className={primary}>
              Try it with a sample course
            </button>
          )}
        </section>
      )}

      {page && page.weeks.length > 0 && (
        <div className="grid md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-4 items-start">
          <section className="card-glass rounded-2xl p-4 space-y-3" aria-label="Course files by week">
            {page.weeks.map(({ week, files }) => (
              <div key={week} className="space-y-1.5">
                <label className={`flex items-center gap-2 text-sm font-semibold ${usable.includes(week) ? 'text-white' : 'text-slate-500'}`}>
                  <input
                    type="checkbox" className="accent-teal-400 w-4 h-4" disabled={!usable.includes(week)} checked={chosen.includes(week)}
                    onChange={() => setSkippedWeeks((s) => (s.includes(week) ? s.filter((w) => w !== week) : [...s, week]))}
                  />
                  {weekName(week)}
                </label>
                <ul className="pl-6 space-y-1.5">
                  {files.map((f) => (
                    <li key={f.id} className="flex items-start justify-between gap-2 text-sm">
                      <div className="min-w-0">
                        <div className={`break-words ${f.status === 'used' ? 'text-slate-200' : 'text-slate-500 line-through'}`}>{f.name}</div>
                        <div className="text-xs text-slate-400">
                          {f.status === 'used' ? `${f.pages - f.thin_pages} of ${f.pages} pages have enough text` : f.reason}
                        </div>
                      </div>
                      <button
                        disabled={!!busy} aria-label={`Remove ${f.name}`} className="p-1.5 text-slate-500 hover:text-rose-300 disabled:opacity-40"
                        onClick={() => {
                          if (f.status === 'used' && !window.confirm(`Remove ${f.name} with its questions and answers?`)) return
                          work('Removing…', async () => {
                            await apiJson(`/api/exam-prep/files/${f.id}`, { method: 'DELETE' })
                            clearQuestion()
                            await refresh()
                          })
                        }}
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </section>

          <div className="space-y-4 order-first md:order-none">
            <section className="card-glass rounded-2xl p-4 space-y-4" aria-label="Practice">
              {question ? (
                <>
                  <div>
                    <div className="text-xs text-slate-400">{weekName(question.week)}, {question.topic}</div>
                    <h2 className="mt-1 text-base font-semibold text-white">{question.question}</h2>
                  </div>
                  <div className="grid gap-2">
                    {question.options.map((option, i) => {
                      const right = result && i === result.answer
                      const wrong = result && i === choice && !result.correct
                      return (
                        <button
                          key={i} disabled={!!busy || !!result} onClick={() => answer(i)}
                          className={`flex items-center justify-between gap-2 text-left text-sm px-3.5 py-2.5 rounded-xl border ${right ? 'border-teal-400 bg-teal-400/10 text-white' : wrong ? 'border-rose-400 bg-rose-400/10 text-white' : 'border-slate-700 bg-slate-900 text-slate-200 enabled:hover:border-teal-400/60'}`}
                        >
                          <span>{option}</span>
                          {right && <Check className="w-4 h-4 shrink-0 text-teal-300" aria-label="Correct answer" />}
                          {wrong && <X className="w-4 h-4 shrink-0 text-rose-300" aria-label="Your answer" />}
                        </button>
                      )
                    })}
                  </div>
                  {result && (
                    <div className="text-sm space-y-2" role="status">
                      <p className={result.correct ? 'text-teal-200' : 'text-rose-200'}>{result.correct ? 'Correct.' : 'Not correct.'} <span className="text-slate-300">{result.explanation}</span></p>
                      <figure className="rounded-xl bg-slate-950/60 px-3.5 py-3">
                        <blockquote className="text-slate-200">“{result.source.quote}”</blockquote>
                        <figcaption className="mt-1.5 text-xs text-slate-400 break-words">{weekName(result.source.week)}, {result.source.unit} {result.source.page}, {result.source.file}</figcaption>
                      </figure>
                      <button disabled={!!busy} onClick={flag} className="py-1 text-xs text-slate-400 underline underline-offset-4 hover:text-slate-200 disabled:opacity-40">This question is faulty</button>
                    </div>
                  )}
                </>
              ) : (
                <p className="text-sm text-slate-300">
                  {page.answered ? `${page.correct} of ${page.answered} answers correct so far.` : 'Choose the weeks your exam covers, then start.'}
                </p>
              )}
              <div className="flex flex-wrap gap-2">
                <button disabled={!!busy || !chosen.length || (!!question && !result)} onClick={ask} className={primary}>{question ? 'Next question' : 'Ask me a question'}</button>
                {nextRepeat && (!question || result) && (
                  <button disabled={!!busy} onClick={() => clearQuestion(nextRepeat)} className={plain}>Repeat a wrong one</button>
                )}
              </div>
            </section>

            {page.weak_topics.length > 0 && (
              <section className="card-glass rounded-2xl p-4 space-y-3 text-sm">
                <h2 className="font-semibold text-white">Study these again</h2>
                <ul className="list-disc pl-5 text-slate-300">{page.weak_topics.map((t) => <li key={t}>{t}</li>)}</ul>
                <button disabled={!!busy} onClick={onSchedule} className={plain}>Put them first in my study schedule</button>
              </section>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
