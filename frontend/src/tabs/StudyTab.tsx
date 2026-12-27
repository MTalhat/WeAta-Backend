import React, { useEffect, useState } from 'react'
import { BookMarked, Calendar, Eye, Flame, Loader2, Plus, Sparkles, Trash2, Upload } from 'lucide-react'
import { apiForm, apiJson } from '../api'

export default function StudyTab({ onGoLibrary }: { onGoLibrary: () => void }) {
  const [data, setData] = useState<any>(null)
  const [curriculum, setCurriculum] = useState<any>(null)
  const [activeYearFilter, setActiveYearFilter] = useState<number | 'current'>('current')
  const [showAddCourse, setShowAddCourse] = useState(false)
  const [showBulk, setShowBulk] = useState(false)
  const [bulkText, setBulkText] = useState('3. Yarıyıl\n\tZ\tMBM299\tÖrnek Ders\tDr. Örnek\t4.0\t')
  const [cCode, setCCode] = useState('')
  const [cName, setCName] = useState('')
  const [cYear, setCYear] = useState(2)
  const [cSem, setCSem] = useState(3)
  const [cCredits, setCCredits] = useState(3)

  const [showAdd, setShowAdd] = useState(false)
  const [course, setCourse] = useState('')
  const [examDate, setExamDate] = useState('')
  const [examTime, setExamTime] = useState('09:30')
  const [difficulty, setDifficulty] = useState(4)
  const [confidence, setConfidence] = useState(2)
  const [notes, setNotes] = useState('')

  const [question, setQuestion] = useState('I have finals starting soon. Where should I start today?')
  const [plan, setPlan] = useState<string | null>(null)
  const [planMs, setPlanMs] = useState<number | null>(null)
  const [planLoading, setPlanLoading] = useState(false)

  const [filterActiveSem, setFilterActiveSem] = useState(true)
  const [importing, setImporting] = useState(false)
  const [importResult, setImportResult] = useState<any>(null)
  const [importErr, setImportErr] = useState<string | null>(null)

  const onImportFinals = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setImporting(true)
    setImportResult(null)
    setImportErr(null)
    try {
      const fd = new FormData()
      fd.append('file', file)
      fd.append('filter_active_semester', String(filterActiveSem))
      const res = await apiForm('/api/study/finals/import', fd)
      setImportResult(res)
      await load()
    } catch (err: any) {
      setImportErr(err.message || 'Import failed')
    } finally {
      setImporting(false)
      e.target.value = ''
    }
  }

  const load = async () => {
    const [res, curr] = await Promise.all([
      apiJson('/api/study/summary'),
      apiJson('/api/curriculum'),
    ])
    setData(res)
    setCurriculum(curr)
  }

  useEffect(() => {
    load()
  }, [])

  const updateSemester = async (sem: number) => {
    const year = Math.ceil(sem / 2)
    await apiJson('/api/curriculum/profile', {
      method: 'PUT',
      body: JSON.stringify({
        major: curriculum?.profile?.major || 'Bilgisayar Mühendisliği',
        current_year: year,
        current_semester: sem,
      }),
    })
    await load()
  }

  const updateFaculty = async (faculty: string) => {
    await apiJson('/api/curriculum/profile', {
      method: 'PUT',
      body: JSON.stringify({
        major: faculty,
        current_year: curriculum?.profile?.current_year || 2,
        current_semester: curriculum?.profile?.current_semester || 3,
      }),
    })
    await load()
  }

  const addCourse = async (e: React.FormEvent) => {
    e.preventDefault()
    await apiJson('/api/curriculum/courses', {
      method: 'POST',
      body: JSON.stringify({ code: cCode, name: cName, year: cYear, semester: cSem, credits: cCredits }),
    })
    setCCode(''); setCName(''); setShowAddCourse(false)
    await load()
  }

  const importBulk = async () => {
    await apiJson('/api/curriculum/bulk', {
      method: 'POST',
      body: JSON.stringify({ text: bulkText }),
    })
    setShowBulk(false)
    await load()
  }

  const deleteCourse = async (id: number) => {
    await apiJson(`/api/curriculum/courses/${id}`, { method: 'DELETE' })
    await load()
  }

  const addFinal = async (e: React.FormEvent) => {
    e.preventDefault()
    await apiJson('/api/study/finals', {
      method: 'POST',
      body: JSON.stringify({ course, exam_date: examDate, exam_time: examTime, difficulty, confidence, notes }),
    })
    setCourse(''); setExamDate(''); setNotes(''); setShowAdd(false)
    await load()
  }

  const removeFinal = async (id: number) => {
    await apiJson(`/api/study/finals/${id}`, { method: 'DELETE' })
    await load()
  }

  const askPlanner = async () => {
    setPlanLoading(true)
    setPlan('')
    setPlanMs(null)
    const t0 = performance.now()
    try {
      const res = await fetch('/api/study/plan/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question }),
      })
      if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`)
      const reader = res.body.getReader()
      const dec = new TextDecoder()
      let buf = ''
      let acc = ''
      while (true) {
        const { value, done } = await reader.read()
        if (done) break
        buf += dec.decode(value, { stream: true })
        const parts = buf.split('\n\n')
        buf = parts.pop() || ''
        for (const p of parts) {
          if (!p.startsWith('data:')) continue
          const payload = p.slice(5).trim()
          if (payload === '[DONE]') continue
          try {
            const obj = JSON.parse(payload)
            if (obj.token) {
              acc += obj.token
              setPlan(acc)
            }
          } catch {
            // skip malformed chunk
          }
        }
      }
      setPlanMs(Math.round(performance.now() - t0))
    } catch (e: any) {
      setPlan(`Error: ${e.message}`)
    } finally {
      setPlanLoading(false)
    }
  }

  if (!data) return <div className="p-8 text-center text-slate-400">Loading study analytics…</div>

  const maxMin = Math.max(60, ...data.daily.map((d: any) => d.minutes))

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Study Assistant</h1>
          <p className="text-xs text-slate-400">Weekly Pomodoro logs, tab/phone distraction guard, finals calendar &amp; local AI planner.</p>
        </div>
        <button onClick={onGoLibrary} className="px-3.5 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs">
          Start Pomodoro Session
        </button>
      </div>

      {/* Top KPI Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="card-glass rounded-2xl p-4">
          <div className="text-[11px] uppercase text-slate-400">Last 7 Days</div>
          <div className="text-2xl font-bold text-white mt-1">{data.total_hours}h</div>
          <div className="text-xs text-slate-500">{data.session_count} sessions</div>
        </div>
        <div className="card-glass rounded-2xl p-4">
          <div className="text-[11px] uppercase text-slate-400 flex items-center gap-1"><Eye className="w-3 h-3 text-emerald-400" /> Focus Score</div>
          <div className="text-2xl font-bold text-emerald-300 mt-1">{data.avg_focus_score}/100</div>
          <div className="text-xs text-slate-500">Pomodoro integrity</div>
        </div>
        <div className="card-glass rounded-2xl p-4">
          <div className="text-[11px] uppercase text-slate-400">Phone/Tab Switches</div>
          <div className="text-2xl font-bold text-amber-300 mt-1">{data.total_distractions}</div>
          <div className="text-xs text-slate-500">{data.total_away_seconds}s away total</div>
        </div>
        <div className="card-glass rounded-2xl p-4">
          <div className="text-[11px] uppercase text-slate-400 flex items-center gap-1"><Flame className="w-3 h-3 text-orange-400" /> Streak</div>
          <div className="text-2xl font-bold text-orange-300 mt-1">{data.streak_days}d</div>
          <div className="text-xs text-slate-500">consecutive study days</div>
        </div>
      </div>

      {/* 7-Day Study Chart */}
      <div className="card-glass rounded-2xl p-5">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">Weekly Study Minutes &amp; Focus Switches</h3>
          <span className="text-[11px] text-slate-500">Auto-recorded from QR Pomodoro</span>
        </div>
        <div className="grid grid-cols-7 gap-2 items-end h-36">
          {data.daily.map((d: any) => {
            const hPct = Math.max(4, Math.round((d.minutes / maxMin) * 100))
            return (
              <div key={d.date} className="flex flex-col items-center gap-1.5 h-full justify-end">
                <div className="text-[10px] font-mono text-slate-300">{d.minutes}m</div>
                <div className="w-full max-w-[36px] bg-slate-800/80 rounded-t-xl overflow-hidden flex items-end h-24">
                  <div
                    className={`w-full rounded-t-xl transition-all ${d.distractions >= 2 ? 'bg-gradient-to-t from-amber-500 to-amber-300' : 'bg-gradient-to-t from-emerald-500 to-cyan-400'}`}
                    style={{ height: `${hPct}%` }}
                  />
                </div>
                <div className="text-[11px] text-slate-400 font-medium">{d.label}</div>
              </div>
            )
          })}
        </div>
      </div>

      {/* AI Planner */}
      <div className="card-glass rounded-2xl p-5 space-y-3 border border-indigo-500/30">
        <div className="flex items-center gap-2">
          <Sparkles className="w-4 h-4 text-indigo-300" />
          <h3 className="text-sm font-semibold text-white">Finals Strategy — &ldquo;Where Should I Start?&rdquo;</h3>
        </div>
        <div className="flex flex-col sm:flex-row gap-2">
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            className="flex-1 rounded-xl bg-slate-900 border border-slate-700 px-3 py-2.5 text-sm"
          />
          <button
            onClick={askPlanner}
            disabled={planLoading}
            className="px-4 py-2.5 rounded-xl bg-indigo-500 hover:bg-indigo-400 text-slate-950 font-semibold text-sm flex items-center justify-center gap-1.5"
          >
            {planLoading ? <><Loader2 className="w-4 h-4 animate-spin" /> Planning…</> : <><Sparkles className="w-4 h-4" /> Ask Qwen4</>}
          </button>
        </div>
        {plan && (
          <div className="bg-slate-900/90 border border-slate-800 rounded-2xl p-4 text-xs leading-relaxed text-slate-200 whitespace-pre-wrap">
            {planMs && <div className="text-[10px] text-slate-500 mb-1">Generated locally in {(planMs / 1000).toFixed(1)}s</div>}
            {plan}
          </div>
        )}
      </div>

      {/* 4-Year Curriculum & Active Semester */}
      {curriculum && (
        <div className="card-glass rounded-2xl p-5 space-y-3 border border-emerald-500/20">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                <BookMarked className="w-4 h-4 text-emerald-300" /> 4-Year Curriculum &amp; Faculty
              </h3>
              <p className="text-[11px] text-slate-400">
                <strong className="text-white">{curriculum.active_faculty}</strong> · <strong className="text-emerald-300">{curriculum.profile.current_semester}. Yarıyıl</strong> ({curriculum.current_courses.length} active lectures · {curriculum.courses.length} total)
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={curriculum.active_faculty}
                onChange={(e) => updateFaculty(e.target.value)}
                className="rounded-xl bg-slate-900 border border-cyan-500/40 px-2.5 py-1.5 text-xs font-semibold text-cyan-200"
              >
                {(curriculum.faculties || ['Bilgisayar Mühendisliği']).map((fac: string) => (
                  <option key={fac} value={fac}>{fac}</option>
                ))}
              </select>
              <select
                value={curriculum.profile.current_semester}
                onChange={(e) => updateSemester(Number(e.target.value))}
                className="rounded-xl bg-slate-900 border border-emerald-500/40 px-2.5 py-1.5 text-xs font-semibold text-emerald-200"
              >
                {[1, 2, 3, 4, 5, 6, 7, 8].map((s) => (
                  <option key={s} value={s}>
                    {s}. Yarıyıl (Y{Math.ceil(s / 2)} · {s % 2 === 1 ? 'Güz' : 'Bahar'})
                  </option>
                ))}
              </select>
              <button onClick={() => { setShowBulk(!showBulk); setShowAddCourse(false) }} className="px-2.5 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-medium">
                Paste OBS / Bulk
              </button>
              <button onClick={() => { setShowAddCourse(!showAddCourse); setShowBulk(false) }} className="px-2.5 py-1.5 rounded-xl bg-emerald-500/20 border border-emerald-500/30 text-emerald-200 text-xs font-semibold">
                + Class
              </button>
            </div>
          </div>

          {showAddCourse && (
            <form onSubmit={addCourse} className="p-3 rounded-2xl bg-slate-900/90 border border-slate-800 grid grid-cols-2 sm:grid-cols-6 gap-2">
              <input value={cCode} onChange={(e) => setCCode(e.target.value)} placeholder="Code (MBM203)" required className="rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-xs" />
              <input value={cName} onChange={(e) => setCName(e.target.value)} placeholder="Course name" required className="col-span-2 rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-xs" />
              <select value={cSem} onChange={(e) => { const s = Number(e.target.value); setCSem(s); setCYear(Math.ceil(s / 2)) }} className="rounded-xl bg-slate-950 border border-slate-700 px-2 py-2 text-xs">
                {[1, 2, 3, 4, 5, 6, 7, 8].map((s) => <option key={s} value={s}>{s}. Yarıyıl</option>)}
              </select>
              <input type="number" min={1} max={30} value={cCredits} onChange={(e) => setCCredits(Number(e.target.value))} className="rounded-xl bg-slate-950 border border-slate-700 px-2 py-2 text-xs" placeholder="AKTS" />
              <button type="submit" className="rounded-xl bg-emerald-500 text-slate-950 font-semibold text-xs py-2">Add</button>
            </form>
          )}

          {showBulk && (
            <div className="p-3 rounded-2xl bg-slate-900/90 border border-slate-800 space-y-2">
              <div className="text-[11px] text-slate-400">Paste your full OBS transcript directly (<code>N. Yarıyıl</code> + tab rows) or <code>Y2 S3 | MBM203 | Veri Yapıları | 5</code></div>
              <textarea value={bulkText} onChange={(e) => setBulkText(e.target.value)} rows={4} className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-xs font-mono" />
              <button onClick={importBulk} className="px-4 py-1.5 rounded-xl bg-emerald-500 text-slate-950 font-semibold text-xs">Parse &amp; Import</button>
            </div>
          )}

          <div className="flex flex-wrap gap-1.5 text-xs">
            <button onClick={() => setActiveYearFilter('current')} className={`px-3 py-1 rounded-full ${activeYearFilter === 'current' ? 'bg-emerald-500 text-slate-950 font-semibold' : 'bg-slate-900 text-slate-400'}`}>
              Active ({curriculum.profile.current_semester}. Yarıyıl · {curriculum.current_courses.length})
            </button>
            {[1, 2, 3, 4].map((y) => (
              <button key={y} onClick={() => setActiveYearFilter(y)} className={`px-3 py-1 rounded-full ${activeYearFilter === y ? 'bg-slate-700 text-white font-semibold' : 'bg-slate-900 text-slate-400'}`}>
                Year {y}
              </button>
            ))}
          </div>

          {(activeYearFilter === 'current'
            ? curriculum.current_courses
            : curriculum.courses.filter((c: any) => c.year === activeYearFilter)
          ).length === 0 ? (
            <div className="rounded-xl bg-slate-900/60 border border-dashed border-slate-700 p-4 text-xs text-slate-400 text-center">
              No courses loaded for <strong>{curriculum.active_faculty}</strong> yet. Click <strong>Paste OBS / Bulk</strong> to import this department&apos;s transcript!
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
              {(activeYearFilter === 'current'
                ? curriculum.current_courses
                : curriculum.courses.filter((c: any) => c.year === activeYearFilter)
              ).map((c: any) => (
                <div key={c.id} className="rounded-xl bg-slate-900/70 border border-slate-800 px-3 py-2.5 flex items-start justify-between gap-2 text-xs">
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="font-mono text-emerald-300 font-semibold">{c.code}</span>
                      {c.grade && (
                        <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-200">{c.grade}</span>
                      )}
                    </div>
                    <div className="font-semibold text-white mt-0.5">{c.name}</div>
                    {c.instructor && <div className="text-[10px] text-slate-400 truncate mt-0.5">{c.instructor}</div>}
                    <div className="text-[10px] text-slate-500 mt-0.5">{c.semester}. Yarıyıl · {c.credits} AKTS</div>
                  </div>
                  <button onClick={() => deleteCourse(c.id)} className="text-slate-600 hover:text-rose-400 shrink-0"><Trash2 className="w-3.5 h-3.5" /></button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Finals Calendar */}
      <div className="card-glass rounded-2xl p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-white flex items-center gap-2"><Calendar className="w-4 h-4 text-cyan-300" /> Finals Calendar</h3>
          <div className="flex flex-wrap items-center gap-2">
            <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-400 cursor-pointer">
              <input type="checkbox" checked={filterActiveSem} onChange={(e) => setFilterActiveSem(e.target.checked)} className="accent-cyan-400" />
              Active sem only
            </label>
            <label className={`cursor-pointer px-3 py-1.5 rounded-xl bg-cyan-500/20 hover:bg-cyan-500/30 border border-cyan-500/35 text-cyan-200 text-xs font-semibold flex items-center gap-1.5 ${importing ? 'opacity-60 pointer-events-none' : ''}`}>
              {importing ? <><Loader2 className="w-3.5 h-3.5 animate-spin" /> Parsing…</> : <><Upload className="w-3.5 h-3.5" /> Import .xlsx / PDF / Screenshot</>}
              <input type="file" accept=".xlsx,.xlsm,.csv,.pdf,.txt,image/*" className="hidden" onChange={onImportFinals} disabled={importing} />
            </label>
            <button onClick={() => setShowAdd(!showAdd)} className="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold flex items-center gap-1">
              <Plus className="w-3.5 h-3.5" /> Add Exam
            </button>
          </div>
        </div>

        {importErr && (
          <div className="text-xs text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-xl px-3 py-2">{importErr}</div>
        )}

        {importResult && (
          <div className="text-xs bg-emerald-500/10 border border-emerald-500/30 rounded-2xl p-3 space-y-1.5 text-emerald-100">
            <div className="font-semibold">
              Imported {importResult.added_count} new · {importResult.updated_count} updated ({importResult.file_type}, {(importResult.latency_ms / 1000).toFixed(1)}s)
            </div>
            {importResult.summary && <p className="text-slate-200 leading-relaxed">{importResult.summary}</p>}
            {importResult.tool_calls_log?.length > 0 && (
              <div className="text-[11px] font-mono text-emerald-200/80 pt-1 border-t border-emerald-500/20 space-y-0.5">
                {importResult.tool_calls_log.map((t: any, i: number) => (
                  <div key={i}>• {t.tool}({t.args?.course ? `"${t.args.course}", ${t.args.exam_date} ${t.args.exam_time || ''}` : ''})</div>
                ))}
              </div>
            )}
          </div>
        )}

        {showAdd && (
          <form onSubmit={addFinal} className="p-3 rounded-2xl bg-slate-900/90 border border-slate-800 space-y-2">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <input value={course} onChange={(e) => setCourse(e.target.value)} placeholder="Course name" required className="rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm" />
              <input type="date" value={examDate} onChange={(e) => setExamDate(e.target.value)} required className="rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm" />
              <input type="time" value={examTime} onChange={(e) => setExamTime(e.target.value)} className="rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm" />
            </div>
            <div className="grid grid-cols-2 gap-3 text-xs text-slate-300">
              <label className="space-y-1">
                <span>Difficulty: {difficulty}/5</span>
                <input type="range" min={1} max={5} value={difficulty} onChange={(e) => setDifficulty(Number(e.target.value))} className="w-full accent-rose-400" />
              </label>
              <label className="space-y-1">
                <span>Confidence: {confidence}/5</span>
                <input type="range" min={1} max={5} value={confidence} onChange={(e) => setConfidence(Number(e.target.value))} className="w-full accent-emerald-400" />
              </label>
            </div>
            <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Key topics to review..." className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-sm" />
            <button type="submit" className="w-full py-2 rounded-xl bg-cyan-500 text-slate-950 font-semibold text-xs">Save Final Exam</button>
          </form>
        )}

        <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
          {data.finals.map((f: any) => (
            <div key={f.id} className="rounded-2xl bg-slate-900/70 border border-slate-800 p-3.5 flex items-start justify-between gap-2">
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-white text-sm">{f.course}</span>
                  <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${f.days_left <= 3 ? 'bg-rose-500/20 text-rose-300' : 'bg-cyan-500/20 text-cyan-300'}`}>
                    {f.days_left <= 0 ? 'Today!' : `in ${f.days_left}d`}
                  </span>
                </div>
                <div className="text-[11px] text-slate-400">{f.exam_date} at {f.exam_time} {f.location ? `· ${f.location}` : ''}</div>
                <div className="text-[11px] text-slate-300">
                  Diff {f.difficulty}/5 · Conf {f.confidence}/5 · Logged {f.hours_logged_week}h this week
                </div>
                {f.notes && <p className="text-[11px] text-slate-500">{f.notes}</p>}
              </div>
              <button onClick={() => removeFinal(f.id)} className="p-1.5 text-slate-500 hover:text-rose-400">
                <Trash2 className="w-4 h-4" />
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
