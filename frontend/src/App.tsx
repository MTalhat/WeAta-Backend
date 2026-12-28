import React, { useEffect, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  Bot,
  BookOpen,
  Camera,
  GraduationCap,
  Home,
  Search,
  User,
} from 'lucide-react'
import { apiJson, getActiveUser, setActiveUser, useRealtime } from './api'
import SnapModal from './components/SnapModal'
import TodayPanel from './components/TodayPanel'
import LibraryTab from './tabs/LibraryTab'
import QrDesk from './tabs/QrDesk'
import YogunlukTab from './tabs/YogunlukTab'
import LostFoundTab from './tabs/LostFoundTab'
import ComplaintsTab from './tabs/ComplaintsTab'
import StudyTab from './tabs/StudyTab'
import AgentTab from './tabs/AgentTab'

type TabId = 'home' | 'agent' | 'library' | 'yogunluk' | 'lost-found' | 'complaints' | 'study'

export default function App() {
  const [tab, setTab] = useState<TabId>(() => {
    const m = window.location.pathname.match(/^\/t\/([A-Za-z0-9-]+)$/i)
    if (m) return 'library'
    const saved = sessionStorage.getItem('weata_last_tab')
    if (saved === 'meal') return 'yogunluk'
    if (saved === 'rag') return 'agent'
    return (saved as TabId | null) || 'home'
  })
  const [deskId, setDeskId] = useState<string | null>(() => {
    const m = window.location.pathname.match(/^\/t\/([A-Za-z0-9-]+)$/i)
    return m ? m[1].toUpperCase() : null
  })
  const [deskScanned, setDeskScanned] = useState(() => /^\/t\/([A-Za-z0-9-]+)$/i.test(window.location.pathname))
  const [deskCode, setDeskCode] = useState<string | null>(() => new URLSearchParams(window.location.search).get('code'))
  const [overview, setOverview] = useState<any>(null)
  const [snapOpen, setSnapOpen] = useState(false)
  const [user, setUser] = useState<string | null>(() => getActiveUser())
  const [userModal, setUserModal] = useState(() => !getActiveUser())
  const [customName, setCustomName] = useState('')
  const [profMajor, setProfMajor] = useState('Bilgisayar Mühendisliği')
  const [profYear, setProfYear] = useState(2)
  const [profTerm, setProfTerm] = useState<'Fall' | 'Spring'>('Fall')

  const pickUser = async (name: string) => {
    const clean = name.trim()
    if (!clean) return
    setActiveUser(clean)
    setUser(clean)
    const sem = (profYear - 1) * 2 + (profTerm === 'Spring' ? 2 : 1)
    try {
      await apiJson('/api/curriculum/profile', {
        method: 'PUT',
        body: JSON.stringify({ student_name: clean, major: profMajor, current_year: profYear, current_semester: sem }),
      })
    } catch { /* ignore if offline */ }
    setUserModal(false)
    setCustomName('')
    loadOverview()
  }

  // The name can also change in another browser tab. Every screen listens to the same event.
  useEffect(() => {
    const sync = () => setUser(getActiveUser())
    const fromOtherTab = (e: StorageEvent) => {
      if (e.key === 'weata_user') window.dispatchEvent(new CustomEvent('weata-user-changed', { detail: getActiveUser() || '' }))
    }
    window.addEventListener('weata-user-changed', sync)
    window.addEventListener('storage', fromOtherTab)
    return () => {
      window.removeEventListener('weata-user-changed', sync)
      window.removeEventListener('storage', fromOtherTab)
    }
  }, [])

  // Support direct QR URL scanning like /t/LIB-01?zone=library
  useEffect(() => {
    const match = window.location.pathname.match(/^\/t\/([A-Za-z0-9-]+)$/i)
    if (match) {
      setDeskId(match[1].toUpperCase())
      setDeskScanned(true)
      setTab('library')
    }
  }, [])

  const loadOverview = async () => {
    try {
      const data = await apiJson('/api/overview')
      setOverview(data)
    } catch {
      // backend warming up
    }
  }

  useEffect(() => {
    loadOverview()
    const iv = setInterval(loadOverview, 25000)
    return () => clearInterval(iv)
  }, [])

  const [liveAlert, setLiveAlert] = useState<{ title: string; body: string; tab: TabId } | null>(null)

  const showWebAlert = (title: string, body: string, target: TabId) => {
    setLiveAlert({ title, body, tab: target })
    try {
      const ctx = new (window.AudioContext || (window as any).webkitAudioContext)()
      const osc = ctx.createOscillator()
      const gain = ctx.createGain()
      osc.type = 'sine'
      osc.frequency.value = 660
      gain.gain.value = 0.08
      osc.connect(gain); gain.connect(ctx.destination)
      osc.start(); osc.stop(ctx.currentTime + 0.18)
    } catch { /* audio blocked */ }
    if (typeof Notification !== 'undefined' && Notification.permission === 'granted') {
      try { new Notification(title, { body }) } catch { /* ignored */ }
    }
  }

  useRealtime(user, (ev) => {
    if (ev.type === 'table_updated' || ev.type === 'seat_opened') {
      loadOverview()
      if (ev.type === 'seat_opened' && tab !== 'library') {
        showWebAlert('Desk opened!', `${ev.label || ev.table_id} just opened up.`, 'library')
      }
    } else if (ev.type === 'lf_match' && tab !== 'lost-found') {
      const me = (user || '').trim().toLowerCase()
      if (me && (me === String(ev.owner_uid || '').trim().toLowerCase() || me === String(ev.finder_uid || '').trim().toLowerCase())) {
        showWebAlert('Lost & Found match!', 'A match was found. Open L&F to chat.', 'lost-found')
      }
    } else if (ev.type === 'lf_message' && tab !== 'lost-found') {
      const me = (user || '').trim().toLowerCase()
      const sender = String(ev.message?.sender_id || '').trim().toLowerCase()
      if (me && sender !== me && sender !== 'system' && (me === String(ev.owner_uid || '').trim().toLowerCase() || me === String(ev.finder_uid || '').trim().toLowerCase())) {
        showWebAlert('Lost & Found message', String(ev.message?.content || 'New message'), 'lost-found')
      }
    }
  })

  const goTab = (id: TabId) => {
    setDeskId(null)
    setDeskScanned(false)
    setDeskCode(null)
    setTab(id)
    sessionStorage.setItem('weata_last_tab', id)
    if (window.location.pathname !== '/') {
      window.history.replaceState({}, '', '/')
    }
  }

  const openDesk = (tableId: string, viaScan = false, qrCode?: string | null) => {
    setDeskId(tableId)
    setDeskScanned(viaScan)
    setDeskCode(qrCode || null)
    setTab('library')
    const qs = qrCode ? `?code=${encodeURIComponent(qrCode)}` : viaScan ? '?scanned=1' : ''
    window.history.replaceState({}, '', `/t/${tableId}${qs}`)
  }

  const localQwen = overview?.ai?.model === 'Qwen4-35B-A3B'
  const tiles = [
    {
      id: 'agent' as TabId,
      title: 'Campus Agent',
      desc: 'Live campus Q&A, hours, crowds, courses, study plans & messages',
      icon: Bot,
      accent: 'from-teal-500/25 to-cyan-500/10 border-teal-500/30',
      iconColor: 'text-teal-300',
      badge: !overview?.ai?.online ? 'AI Offline' : localQwen ? 'Local Qwen4 Ready' : 'Model hazır',
    },
    {
      id: 'library' as TabId,
      title: 'Library & Seats',
      desc: 'Zone-tagged QR Pomodoro · strict focus vs. collab',
      icon: BookOpen,
      accent: 'from-indigo-500/25 to-cyan-500/15 border-indigo-500/30',
      iconColor: 'text-indigo-300',
      badge: overview ? `${overview.library.free_library} lib · ${overview.library.free_campus} campus free` : 'Loading…',
    },
    {
      id: 'yogunluk' as TabId,
      title: 'Yoğunluk',
      desc: 'Videodan Qwen4-35B-A3B görüntü işleme ile canlı yoğunluk',
      icon: Activity,
      accent: 'from-amber-500/25 to-orange-500/10 border-amber-500/30',
      iconColor: 'text-amber-300',
      badge: overview
        ? `En sakin: ~${(overview.yogunluk || overview.meal)?.best_wait_min ?? 0} dk (${(overview.yogunluk || overview.meal)?.best_venue || 'Kampüs'})`
        : 'Loading…',
    },
    {
      id: 'lost-found' as TabId,
      title: 'Kayıp Eşya',
      desc: 'Gizli eşleştirme havuzu · yalnızca eşleşenler görür',
      icon: Search,
      accent: 'from-emerald-500/25 to-teal-500/10 border-emerald-500/30',
      iconColor: 'text-emerald-300',
      badge: overview ? `${overview.lost_found.active} active · ${overview.lost_found.sensitive_redacted} redacted` : 'Loading…',
    },
    {
      id: 'complaints' as TabId,
      title: 'Complaints',
      desc: 'VLM triage, dedup & Dean/Ops dispatch view',
      icon: AlertTriangle,
      accent: 'from-rose-500/25 to-orange-500/10 border-rose-500/30',
      iconColor: 'text-rose-300',
      badge: overview ? `${overview.complaints.open} open · ${overview.complaints.urgent} urgent` : 'Loading…',
    },
    {
      id: 'study' as TabId,
      title: 'Study Assistant',
      desc: 'Weekly log, focus check, finals & AI planner',
      icon: GraduationCap,
      accent: 'from-sky-500/25 to-emerald-500/10 border-sky-500/30',
      iconColor: 'text-sky-300',
      badge: overview ? `${overview.study.weekly_hours}h wk · ${overview.study.avg_focus}% focus` : 'Loading…',
    },
  ]

  const navItems: { id: TabId; label: string; icon: any }[] = [
    { id: 'home', label: 'Board', icon: Home },
    { id: 'agent', label: 'Agent', icon: Bot },
    { id: 'library', label: 'Library', icon: BookOpen },
    { id: 'yogunluk', label: 'Yoğunluk', icon: Activity },
    { id: 'lost-found', label: 'L&F', icon: Search },
    { id: 'complaints', label: 'Ops', icon: AlertTriangle },
    { id: 'study', label: 'Study', icon: GraduationCap },
  ]

  return (
    <div className="min-h-screen flex flex-col pb-24 md:pb-10">
      {/* Top Bar */}
      <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-[#090d16]/85 backdrop-blur-xl">
        <div className="max-w-6xl mx-auto px-4 h-15 flex items-center justify-between gap-3">
          <button onClick={() => goTab('home')} className="flex items-center gap-2.5 text-left">
            <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-emerald-400 to-cyan-500 flex items-center justify-center text-slate-950 font-black text-sm shadow-lg shadow-emerald-500/20">
              CB
            </div>
            <div className="leading-tight">
              <div className="text-sm font-bold text-white tracking-tight">CampusBrain</div>
              <div className="text-[10px] text-slate-400">Kampüs asistanı</div>
            </div>
          </button>

          <nav className="hidden md:flex items-center gap-1 bg-slate-900/90 p-1 rounded-xl border border-slate-800">
            {navItems.map((n) => {
              const Icon = n.icon
              return (
                <button
                  key={n.id}
                  onClick={() => goTab(n.id)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 transition ${
                    tab === n.id ? 'bg-slate-700 text-white' : 'text-slate-400 hover:text-white'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" /> {n.label}
                </button>
              )
            })}
          </nav>

          <div className="flex items-center gap-2">
            <button
              onClick={() => setUserModal(true)}
              className="px-2.5 py-1.5 rounded-xl bg-slate-900 border border-slate-700 hover:border-cyan-400/60 text-xs font-semibold text-cyan-200 flex items-center gap-1.5"
              title="Switch user"
            >
              <User className="w-3.5 h-3.5" /> {user || 'Sign in'}
            </button>
            <div className={`hidden sm:inline-flex items-center gap-1.5 text-[11px] font-medium px-2.5 py-1 rounded-full border ${
              overview?.ai?.online
                ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
                : 'bg-rose-500/10 border-rose-500/30 text-rose-300'
            }`}>
              <span className={`w-1.5 h-1.5 rounded-full ${overview?.ai?.online ? 'bg-emerald-400 animate-pulse' : 'bg-rose-400'}`} />
              {!overview?.ai?.online ? 'Model çevrimdışı' : localQwen ? 'Qwen 4 · Yerel'
                : overview.ai.model === 'qwen/qwen4-35b-a3b' ? 'Qwen 4 · OpenRouter'
                : overview.ai.model?.includes('/')
                ? 'OpenRouter · Bulut' : 'Model bağlı'}
            </div>
            <button
              onClick={() => setSnapOpen(true)}
              className="px-3.5 py-1.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs flex items-center gap-1.5 shadow-lg shadow-emerald-500/20"
            >
              <Camera className="w-3.5 h-3.5" /> Snap
            </button>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="max-w-6xl w-full mx-auto px-4 pt-6 flex-1">
        {liveAlert && (
          <div className="mb-4 rounded-2xl bg-emerald-500/15 border border-emerald-400/40 px-4 py-3 flex items-center justify-between gap-3">
            <div>
              <div className="text-sm font-bold text-emerald-200">{liveAlert.title}</div>
              <div className="text-xs text-emerald-100/80">{liveAlert.body}</div>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <button onClick={() => { goTab(liveAlert.tab); setLiveAlert(null) }} className="px-3 py-1.5 rounded-xl bg-emerald-400 text-slate-950 text-xs font-bold">Open</button>
              <button onClick={() => setLiveAlert(null)} className="px-2 py-1 text-xs text-slate-300 hover:text-white">×</button>
            </div>
          </div>
        )}
        {tab === 'home' && (
          <div className="space-y-6">
            <TodayPanel key={user || ''} onStudy={() => goTab('study')} />
            <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
              <div>
                <h1 className="text-3xl sm:text-4xl font-extrabold tracking-tight text-white">
                  {localQwen ? 'One local brain for your whole campus.' : 'Kampüsün tek ekranda.'}
                </h1>
                <p className="text-sm text-slate-400 mt-1.5 max-w-2xl">
                  {localQwen ? (
                    <>Runs 100% on-device with <span className="text-slate-200 font-medium">Qwen4-35B-A3B + Vision</span>. Zero cloud bills, zero face leaks, automatic PII redaction for student IDs.</>
                  ) : (
                    <>Kayıtlarını incele, çalışma planını düzenle ve bekleyen işlemlerini onayla. Bağlı modele göre metin ve görseller bulutta işlenebilir. Yalnızca uydurma demo verisi kullan.</>
                  )}
                </p>
              </div>
              <button
                onClick={() => setSnapOpen(true)}
                className="shrink-0 px-5 py-3 rounded-2xl bg-gradient-to-r from-emerald-400 to-cyan-400 text-slate-950 font-bold text-sm flex items-center justify-center gap-2 shadow-xl shadow-emerald-500/15"
              >
                <Camera className="w-4 h-4" /> Snap Anything on Campus
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {tiles.map((t) => {
                const Icon = t.icon
                return (
                  <button
                    key={t.id}
                    onClick={() => goTab(t.id)}
                    className={`text-left rounded-3xl p-5 bg-gradient-to-br border ${t.accent} hover:scale-[1.01] active:scale-[0.99] transition shadow-lg flex flex-col justify-between min-h-[155px]`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className={`p-2.5 rounded-2xl bg-slate-950/60 border border-white/10 ${t.iconColor}`}>
                        <Icon className="w-5 h-5" />
                      </div>
                      <span className="text-[11px] font-semibold px-2.5 py-1 rounded-full bg-slate-950/65 text-slate-200 border border-white/10">
                        {t.badge}
                      </span>
                    </div>
                    <div className="mt-4">
                      <h2 className="text-lg font-bold text-white">{t.title}</h2>
                      <p className="text-xs text-slate-300/80 mt-0.5">{t.desc}</p>
                    </div>
                  </button>
                )
              })}
            </div>
          </div>
        )}

        {tab === 'library' && (deskId ? <QrDesk tableId={deskId} viaScan={deskScanned} qrCode={deskCode} onMarkScanned={(c) => { setDeskScanned(true); if (c) setDeskCode(c) }} onBack={() => goTab('library')} /> : <LibraryTab onOpenDesk={(tid, _zone, viaScan, code) => openDesk(tid, Boolean(viaScan), code)} />)}
        <div hidden={tab !== 'agent'}><AgentTab key={user || ''} active={tab === 'agent'} onPage={goTab} /></div>
        {tab === 'yogunluk' && <YogunlukTab />}
        {tab === 'lost-found' && <LostFoundTab />}
        {tab === 'complaints' && <ComplaintsTab />}
        {tab === 'study' && <StudyTab onGoLibrary={() => goTab('library')} />}
      </main>

      {/* Mobile Bottom Nav */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 z-30 border-t border-slate-800/90 bg-[#090d16]/95 backdrop-blur-xl px-1 py-1.5">
        <div className="grid grid-cols-7 gap-0.5">
          {navItems.map((n) => {
            const Icon = n.icon
            const active = tab === n.id
            return (
              <button
                key={n.id}
                onClick={() => goTab(n.id)}
                className={`flex flex-col items-center justify-center py-1 rounded-xl text-[10px] font-medium ${active ? 'text-emerald-300 bg-emerald-500/10' : 'text-slate-400'}`}
              >
                <Icon className="w-4 h-4 mb-0.5" />
                {n.label}
              </button>
            )
          })}
        </div>
      </nav>

      <SnapModal open={snapOpen} onClose={() => setSnapOpen(false)} onRouted={(t) => goTab(t as TabId)} />

      {userModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="card-glass w-full max-w-xs rounded-3xl p-5 space-y-4 text-center">
            <div>
              <h2 className="text-lg font-bold text-white">Enter your name</h2>
              <p className="text-xs text-slate-400 mt-0.5">Used for Watch Seat alerts &amp; desk check-ins.</p>
            </div>
            <form onSubmit={(e) => { e.preventDefault(); pickUser(customName) }} className="space-y-2.5">
              <input
                autoFocus
                value={customName}
                onChange={(e) => setCustomName(e.target.value)}
                placeholder="Your name"
                className="w-full rounded-xl bg-slate-900 border border-slate-700 focus:border-emerald-400 focus:outline-none px-3.5 py-2.5 text-sm"
              />
              <select
                aria-label="Department"
                value={profMajor}
                onChange={(e) => setProfMajor(e.target.value)}
                className="w-full rounded-xl bg-slate-900 border border-slate-700 focus:border-emerald-400 focus:outline-none px-3 py-2 text-xs text-slate-100"
              >
                <option value="Bilgisayar Mühendisliği">Bilgisayar Mühendisliği</option>
                <option value="Yapay Zeka Mühendisliği">Yapay Zeka Mühendisliği</option>
                <option value="Endüstri Mühendisliği">Endüstri Mühendisliği</option>
                <option value="Yazılım Mühendisliği">Yazılım Mühendisliği</option>
              </select>
              <div className="grid grid-cols-2 gap-2">
                <select
                  aria-label="Year"
                  value={profYear}
                  onChange={(e) => setProfYear(Number(e.target.value))}
                  className="rounded-xl bg-slate-900 border border-slate-700 focus:border-emerald-400 focus:outline-none px-3 py-2 text-xs text-slate-100"
                >
                  {[1, 2, 3, 4].map((y) => <option key={y} value={y}>{y}. Sınıf</option>)}
                </select>
                <select
                  aria-label="Semester"
                  value={profTerm}
                  onChange={(e) => setProfTerm(e.target.value as 'Fall' | 'Spring')}
                  className="rounded-xl bg-slate-900 border border-slate-700 focus:border-emerald-400 focus:outline-none px-3 py-2 text-xs text-slate-100"
                >
                  <option value="Fall">Güz</option>
                  <option value="Spring">Bahar</option>
                </select>
              </div>
              <button type="submit" disabled={!customName.trim()} className="w-full py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 disabled:opacity-40 text-slate-950 font-semibold text-sm">
                Continue
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
