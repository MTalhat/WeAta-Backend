import React, { useEffect, useRef, useState } from 'react'
import { Bell, Camera, CheckCheck, CheckCircle2, Handshake, Loader2, Lock, MessageCircle, Search, Send, ShieldAlert, ShieldCheck, X } from 'lucide-react'
import { apiForm, apiJson, BUILDINGS, compressImage, getActiveUser, playChime, timeAgo, useRealtime } from '../api'

export default function LostFoundTab() {
  const [activeUser, setActiveUserState] = useState<string>(() => getActiveUser() || 'Student')
  const [items, setItems] = useState<any[]>([])
  const [claims, setClaims] = useState<any[]>([])
  const [matches, setMatches] = useState<any[]>([])
  const [notifications, setNotifications] = useState<any[]>([])
  const [poolStats, setPoolStats] = useState<any>(null)
  const [view, setView] = useState<'matches' | 'my' | 'found' | 'lost' | 'verify'>('matches')

  // Live notification banner & chat modal state
  const [liveBanner, setLiveBanner] = useState<{ text: string; matchId?: number | null } | null>(null)
  const [activeMatchId, setActiveMatchId] = useState<number | null>(null)
  const [chatMessages, setChatMessages] = useState<any[]>([])
  const [chatLocked, setChatLocked] = useState(false)
  const [chatInput, setChatInput] = useState('')
  const [chatRole, setChatRole] = useState<'owner' | 'finder'>('owner')
  const [chatSending, setChatSending] = useState(false)
  const [chatError, setChatError] = useState<string | null>(null)
  const chatEndRef = useRef<HTMLDivElement | null>(null)
  const activeMatchRef = useRef<number | null>(null)
  activeMatchRef.current = activeMatchId

  // Found upload form
  const [foundFile, setFoundFile] = useState<File | null>(null)
  const [foundPreview, setFoundPreview] = useState<string | null>(null)
  const [foundBuilding, setFoundBuilding] = useState('Engineering Hall')
  const [foundLoc, setFoundLoc] = useState('Main Lobby')
  const [foundAlias, setFoundAlias] = useState(() => getActiveUser() || 'Finder')
  const [foundHint, setFoundHint] = useState('')
  const [foundLoading, setFoundLoading] = useState(false)
  const [foundResult, setFoundResult] = useState<any>(null)

  // Lost report form
  const [lostCat, setLostCat] = useState('id_card')
  const [lostTitle, setLostTitle] = useState('')
  const [lostDesc, setLostDesc] = useState('')
  const [lostOwnerName, setLostOwnerName] = useState('')
  const [lostLast4, setLostLast4] = useState('')
  const [lostBuilding, setLostBuilding] = useState('Engineering Hall')
  const [lostLoc, setLostLoc] = useState('')
  const [lostAlias, setLostAlias] = useState(() => getActiveUser() || '')
  const [lostMsg, setLostMsg] = useState<string | null>(null)

  // Verify sensitive ID match
  const [vName, setVName] = useState('')
  const [vLast4, setVLast4] = useState('')
  const [vAlias, setVAlias] = useState('')
  const [vResult, setVResult] = useState<any>(null)

  // Safe P2P claim modal
  const [claimItem, setClaimItem] = useState<any>(null)
  const [claimAlias, setClaimAlias] = useState('')
  const [claimNote, setClaimNote] = useState('Meet at Student Union lobby')

  const userHeaders = (u = activeUser) => ({ 'X-User-Id': u })

  const load = async (u = activeUser) => {
    const data = await apiJson(`/api/lost-found?user_id=${encodeURIComponent(u)}`, {
      headers: userHeaders(u),
    })
    setItems(data.items || [])
    setClaims(data.claims || [])
    setMatches(data.matches || [])
    setNotifications(data.notifications || [])
    setPoolStats(data.stats || null)
  }

  const openChat = async (matchId: number) => {
    setChatError(null)
    setActiveMatchId(matchId)
    setLiveBanner(null)
    try {
      const res = await apiJson(`/api/lost-found/matches/${matchId}/messages?user_id=${encodeURIComponent(activeUser)}`, {
        headers: userHeaders(),
      })
      setChatMessages(res.messages || [])
      setChatLocked(Boolean(res.is_locked))
      if (res.viewer_role === 'finder' || res.viewer_role === 'owner') {
        setChatRole(res.viewer_role)
      }
      setTimeout(() => chatEndRef.current?.scrollIntoView({ behavior: 'smooth' }), 50)
    } catch (e: any) {
      setChatError(e.message || 'Could not load chat messages')
    }
  }

  const sendChatMessage = async (e?: React.FormEvent) => {
    e?.preventDefault()
    if (!activeMatchId || !chatInput.trim() || chatLocked) return
    setChatSending(true)
    setChatError(null)
    try {
      const user = activeUser || (chatRole === 'finder' ? 'Finder' : 'Owner')
      const res = await apiJson(`/api/lost-found/matches/${activeMatchId}/messages?user_id=${encodeURIComponent(user)}`, {
        method: 'POST',
        headers: userHeaders(user),
        body: JSON.stringify({
          sender_id: user,
          sender_role: chatRole,
          sender_alias: chatRole === 'finder' ? 'Eşyayı Bulan' : 'Eşyayı Arayan',
          content: chatInput.trim(),
        }),
      })
      if (res.message) {
        setChatMessages((prev) => (prev.some((m) => m.id === res.message.id) ? prev : [...prev, res.message]))
      }
      setChatInput('')
      setTimeout(() => chatEndRef.current?.scrollIntoView({ behavior: 'smooth' }), 50)
    } catch (err: any) {
      setChatError(err.message || 'Could not send message')
    } finally {
      setChatSending(false)
    }
  }

  const resolveMatch = async () => {
    if (!activeMatchId) return
    if (!window.confirm('Eşyanın teslim edildiğini onaylıyor musun? Sohbet salt-okunur kilitlenecek.')) return
    setChatError(null)
    try {
      await apiJson(`/api/lost-found/matches/${activeMatchId}/resolve?user_id=${encodeURIComponent(activeUser)}`, {
        method: 'POST',
        headers: userHeaders(),
        body: JSON.stringify({ resolved_by: activeUser }),
      })
      setChatLocked(true)
      await openChat(activeMatchId)
      await load()
    } catch (err: any) {
      setChatError(err.message || 'Could not close match')
    }
  }

  useEffect(() => {
    load(activeUser)
  }, [activeUser])

  useEffect(() => {
    const onUserChanged = (e: any) => {
      const next = (e?.detail || getActiveUser() || 'Student').trim()
      setActiveUserState(next)
      setFoundAlias(next)
      setLostAlias(next)
    }
    window.addEventListener('weata-user-changed', onUserChanged)
    return () => window.removeEventListener('weata-user-changed', onUserChanged)
  }, [])

  const isMyEvent = (ev: any) => {
    const me = activeUser.trim().toLowerCase()
    if (!me) return false
    const owner = String(ev?.owner_uid || '').trim().toLowerCase()
    const finder = String(ev?.finder_uid || '').trim().toLowerCase()
    return me === owner || me === finder || (ev?.match_id && matches.some((m) => m.id === ev.match_id))
  }

  useRealtime(activeUser, (ev) => {
    if (ev.type === 'lf_match') {
      if (!isMyEvent(ev)) {
        load()
        return
      }
      playChime()
      setLiveBanner({
        text: `"${ev.title || 'Eşya'}" için eşleşme bulundu — buluşma sohbetini aç!`,
        matchId: ev.match_id || null,
      })
      load()
      return
    }
    if (ev.type === 'lf_message') {
      if (!isMyEvent(ev)) return
      if (activeMatchRef.current && activeMatchRef.current === ev.match_id && ev.message) {
        setChatMessages((prev) => (prev.some((m) => m.id === ev.message.id) ? prev : [...prev, ev.message]))
        setTimeout(() => chatEndRef.current?.scrollIntoView({ behavior: 'smooth' }), 50)
      } else {
        playChime()
        setLiveBanner({
          text: `${ev.message?.sender_alias || 'Eşleşme'} yeni mesaj gönderdi — sohbeti aç!`,
          matchId: ev.match_id || null,
        })
      }
      return
    }
    if (ev.type === 'lf_resolved') {
      load()
      if (activeMatchRef.current && activeMatchRef.current === ev.match_id) {
        openChat(ev.match_id)
      }
    }
  })

  const submitFound = async () => {
    if (!foundFile) return
    setFoundLoading(true)
    setFoundResult(null)
    try {
      const small = await compressImage(foundFile, 768)
      const fd = new FormData()
      fd.append('image', small)
      fd.append('building', foundBuilding)
      fd.append('location_text', foundLoc)
      fd.append('reporter_alias', foundAlias.trim() || activeUser)
      fd.append('user_id', activeUser)
      fd.append('hint', foundHint)
      const r = await fetch('/api/lost-found/found', { method: 'POST', headers: userHeaders(), body: fd })
      const res = await r.json()
      if (!r.ok) throw new Error(res.detail || `HTTP ${r.status}`)
      setFoundResult(res)
      setFoundFile(null)
      setFoundPreview(null)
      await load()
    } catch (e: any) {
      window.alert(e.message || 'Upload failed')
    } finally {
      setFoundLoading(false)
    }
  }

  const submitLost = async (e: React.FormEvent) => {
    e.preventDefault()
    const res = await apiJson('/api/lost-found/lost', {
      method: 'POST',
      headers: userHeaders(),
      body: JSON.stringify({
        category: lostCat,
        title: lostTitle || (lostCat === 'id_card' ? 'Missing Student ID' : 'Lost Item'),
        description: lostDesc,
        free_text: lostDesc.trim() || lostTitle.trim() || null,
        owner_name: lostOwnerName || null,
        id_last4: lostLast4 || null,
        building: lostBuilding,
        location_text: lostLoc || lostBuilding,
        reporter_alias: lostAlias.trim() || activeUser,
        user_id: activeUser,
      }),
    })
    setLostMsg(
      res.auto_matches_created > 0
        ? `🎯 Eşleşme bulundu (${res.auto_matches_created})! Eşleşmelerim & Sohbet sekmesinden iletişime geçebilirsin.`
        : '🔒 Kayıp ilanın gizli havuza kaydedildi (kimse göremez) — eşleşme çıkınca bildirim gelecek.',
    )
    setLostTitle(''); setLostDesc(''); setLostOwnerName(''); setLostLast4('')
    await load()
  }

  const runVerify = async (e: React.FormEvent) => {
    e.preventDefault()
    const res = await apiJson('/api/lost-found/check-match', {
      method: 'POST',
      headers: userHeaders(),
      body: JSON.stringify({ owner_name: vName, id_last4: vLast4, claimant_alias: vAlias || activeUser || vName || 'Owner' }),
    })
    setVResult(res)
    await load()
  }

  const submitSafeClaim = async () => {
    if (!claimItem) return
    await apiJson('/api/lost-found/claims', {
      method: 'POST',
      headers: userHeaders(),
      body: JSON.stringify({ found_item_id: claimItem.id, claimant_alias: claimAlias || activeUser || 'Owner', handoff_note: claimNote }),
    })
    setClaimItem(null)
    await load()
  }

  const completeClaim = async (claim: any) => {
    try {
      let body: Record<string, string> = {}
      if (claim.is_sensitive) {
        const entered = window.prompt('Enter the claim code (ID-XXXX) or last 4 digits of the ID to complete handoff:')
        if (!entered) return
        body = /^ID-/i.test(entered.trim()) ? { claim_code: entered.trim() } : { last4: entered.trim() }
      }
      await apiJson(`/api/lost-found/claims/${claim.id}/verify`, { method: 'POST', body: JSON.stringify(body) })
      await load()
    } catch (e: any) {
      window.alert(e.message || 'Verification failed')
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-white">Kayıp Eşya — Gizli Eşleştirme</h1>
          <p className="text-xs text-slate-400">
            İlanlar herkese açık yayınlanmaz; veritabanında gizli tutulur ve{' '}
            <span className="text-emerald-300">yalnızca ilanı açan ile eşleşen kişi görebilir.</span>
          </p>
        </div>
        <div className="flex flex-wrap gap-1 bg-slate-900 p-1 rounded-xl border border-slate-800 text-xs">
          {[
            { id: 'matches', label: `Eşleşmeler & Sohbet (${matches.filter((m) => m.status === 'ACTIVE').length})` },
            { id: 'my', label: `Benim İlanlarım (${items.length})` },
            { id: 'found', label: 'Eşya Buldum' },
            { id: 'lost', label: 'Eşyamı Kaybettim' },
            { id: 'verify', label: 'Kimlik Doğrula' },
          ].map((t) => (
            <button
              key={t.id}
              onClick={() => setView(t.id as any)}
              className={`px-3 py-1.5 rounded-lg font-medium transition ${view === t.id ? 'bg-slate-700 text-white' : 'text-slate-400 hover:text-slate-200'}`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {poolStats && (
        <div className="rounded-2xl bg-indigo-500/10 border border-indigo-500/25 px-4 py-2 text-xs text-indigo-200 flex items-center gap-2">
          <Lock className="w-3.5 h-3.5 text-indigo-300 shrink-0" />
          <span>
            <strong>Gizli Havuz ({activeUser}):</strong> Sistemde eşleşme bekleyen{' '}
            <strong>{poolStats.open_found_count ?? 0}</strong> bulunan ve <strong>{poolStats.open_lost_count ?? 0}</strong> kayıp kaydı var — başkalarının ilanları gösterilmez.
          </span>
        </div>
      )}

      {liveBanner && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl bg-emerald-500/15 border border-emerald-400/40 px-4 py-2.5 text-xs text-emerald-100">
          <div className="flex items-center gap-2">
            <Bell className="w-4 h-4 text-emerald-300 shrink-0 animate-pulse" />
            <span>{liveBanner.text}</span>
          </div>
          <div className="flex items-center gap-2">
            {liveBanner.matchId && (
              <button
                onClick={() => openChat(liveBanner.matchId!)}
                className="px-3 py-1 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold flex items-center gap-1"
              >
                <MessageCircle className="w-3.5 h-3.5" /> Open Chat
              </button>
            )}
            <button onClick={() => setLiveBanner(null)} className="text-emerald-200/70 hover:text-white">
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      )}

      {view === 'my' && (
        <div className="space-y-4">
          {items.length === 0 ? (
            <div className="card-glass rounded-2xl p-6 text-center text-xs text-slate-400">
              👤 <strong>{activeUser}</strong> adına kayıtlı gizli ilan yok. Başka kullanıcıların ilanları gizlilik gereği burada listelenmez — kayıp veya bulunan eşya eklediğinde yalnızca sen ve eşleşen kişi görür.
            </div>
          ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {items.map((item) => (
              <div
                key={item.id}
                className={`card-glass rounded-2xl p-4 space-y-2.5 border ${
                  item.is_sensitive ? 'border-amber-500/40 bg-amber-500/[0.04]' : 'border-slate-800'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full ${item.entry_type === 'found' ? 'bg-emerald-500/20 text-emerald-300' : 'bg-rose-500/20 text-rose-300'}`}>
                      {item.entry_type}
                    </span>
                    {item.is_sensitive ? (
                      <span className="inline-flex items-center gap-1 text-[10px] font-bold uppercase px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-300 border border-amber-500/30">
                        <Lock className="w-3 h-3" /> PII Redacted
                      </span>
                    ) : (
                      <span className="text-[10px] uppercase px-2 py-0.5 rounded-full bg-slate-800 text-slate-300">{item.category}</span>
                    )}
                  </div>
                  <span className="text-[11px] text-slate-500">{timeAgo(item.created_at)}</span>
                </div>

                {item.is_sensitive ? (
                  <div className="rounded-xl bg-slate-900/90 border border-amber-500/20 p-3 flex items-center gap-3">
                    <div className="p-2.5 rounded-xl bg-amber-500/15 text-amber-300"><ShieldAlert className="w-5 h-5" /></div>
                    <div className="text-xs text-slate-300">
                      <div className="font-semibold text-amber-200">{item.public_title}</div>
                      <div className="text-slate-400 mt-0.5">Name, ID number &amp; photo are hidden locally to prevent leaks.</div>
                    </div>
                  </div>
                ) : (
                  <div className="flex gap-3">
                    {item.image_path && <img src={item.image_path} alt={item.public_title} className="w-20 h-20 rounded-xl object-cover shrink-0 border border-slate-700" />}
                    <div>
                      <h3 className="text-sm font-semibold text-white">{item.public_title}</h3>
                      <p className="text-xs text-slate-400 mt-0.5">{item.public_description}</p>
                    </div>
                  </div>
                )}

                <div className="flex items-center justify-between pt-1 text-xs">
                  <span className="text-slate-400">{item.location_text} · <span className="text-slate-500">{item.reporter_alias}</span></span>
                  {item.status === 'returned' ? (
                    <span className="text-emerald-400 font-semibold flex items-center gap-1"><CheckCircle2 className="w-3.5 h-3.5" /> Teslim Edildi</span>
                  ) : (
                    <span className="text-amber-300 text-[11px] uppercase font-semibold">🔒 Gizli Bekliyor</span>
                  )}
                </div>
              </div>
            ))}
          </div>
          )}

          {claims.length > 0 && (
            <div className="card-glass rounded-2xl p-4 space-y-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">Active P2P Claims &amp; Handoffs</h3>
              {claims.map((c) => (
                <div key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-2 border-t border-slate-800/80 text-xs">
                  <div>
                    <span className="font-mono font-bold text-emerald-300 mr-2">{c.claim_code}</span>
                    <span className="font-semibold text-white">{c.public_title}</span>
                    <span className="text-slate-400 ml-2">→ {c.claimant_alias} ({c.handoff_note})</span>
                  </div>
                  <div className="flex items-center gap-2">
                    {c.match_id && (
                      <button
                        onClick={() => openChat(c.match_id)}
                        className="px-2.5 py-1 rounded-lg bg-cyan-500/20 border border-cyan-500/35 text-cyan-200 font-semibold flex items-center gap-1"
                      >
                        <MessageCircle className="w-3.5 h-3.5" /> Open Chat
                      </button>
                    )}
                    {c.status !== 'completed' ? (
                      <button onClick={() => completeClaim(c)} className="px-2.5 py-1 rounded-lg bg-emerald-500 text-slate-950 font-semibold">
                        {c.is_sensitive ? 'Verify & Return' : 'Mark Returned'}
                      </button>
                    ) : (
                      <span className="text-emerald-400 font-semibold">Completed</span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {view === 'matches' && (
        <div className="space-y-4">
          {notifications.length > 0 && (
            <div className="card-glass rounded-2xl p-4 space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-1.5">
                  <Bell className="w-3.5 h-3.5 text-emerald-300" /> Recent Match Alerts
                </h3>
              </div>
              <div className="space-y-1.5">
                {notifications.slice(0, 6).map((n) => (
                  <div key={n.id} className="flex flex-wrap items-center justify-between gap-2 py-2 border-t border-slate-800/80 text-xs">
                    <div>
                      <span className="font-semibold text-cyan-300 mr-1.5">{n.user_id}</span>
                      <span className="text-slate-200">{n.message}</span>
                      <span className="text-slate-500 ml-2">{timeAgo(n.created_at)}</span>
                    </div>
                    {n.match_id && (
                      <button
                        onClick={() => openChat(n.match_id)}
                        className="px-2.5 py-1 rounded-lg bg-emerald-500/20 border border-emerald-500/35 text-emerald-200 font-semibold flex items-center gap-1"
                      >
                        <MessageCircle className="w-3.5 h-3.5" /> Open Chat
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {matches.length === 0 ? (
            <div className="card-glass rounded-2xl p-8 text-center text-xs text-slate-400">
              No matches yet. When an owner matches a found item (or claims one), both sides get notified here with a private meetup chat.
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {matches.map((m) => {
                const fItem = m.found_item || {}
                const lItem = m.lost_item || {}
                const resolved = m.status === 'RESOLVED'
                return (
                  <div key={m.id} className={`card-glass rounded-2xl p-4 space-y-3 border ${resolved ? 'border-slate-700/70' : 'border-cyan-500/35'}`}>
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full ${resolved ? 'bg-slate-700 text-slate-300' : 'bg-emerald-500/20 text-emerald-300'}`}>
                            {m.status}
                          </span>
                          <span className="text-[11px] font-mono text-cyan-300">{Math.round(m.score || 0)}% match</span>
                        </div>
                        <h3 className="text-sm font-semibold text-white mt-1.5">{fItem.public_title || lItem.public_title || `Match #${m.id}`}</h3>
                        <p className="text-xs text-slate-400 mt-0.5">
                          Finder: <strong className="text-slate-200">{fItem.reporter_alias || 'Finder'}</strong> · Owner: <strong className="text-slate-200">{lItem.reporter_alias || 'Owner'}</strong>
                        </p>
                        {fItem.location_text && <p className="text-[11px] text-slate-500 mt-0.5">{fItem.location_text}</p>}
                      </div>
                      <span className="text-[11px] text-slate-500">{timeAgo(m.created_at)}</span>
                    </div>
                    <button
                      onClick={() => openChat(m.id)}
                      className="w-full py-2 rounded-xl bg-cyan-500/20 hover:bg-cyan-500/30 border border-cyan-500/35 text-cyan-100 font-semibold text-xs flex items-center justify-center gap-1.5"
                    >
                      <MessageCircle className="w-3.5 h-3.5" /> {resolved ? 'View Closed Chat' : 'Open Meetup Chat'}
                    </button>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      )}

      {view === 'found' && (
        <div className="card-glass rounded-2xl p-5 max-w-lg mx-auto space-y-3">
          <h2 className="text-base font-semibold text-white">Snap Found Item (Auto PII Firewall)</h2>
          <label className="flex flex-col items-center justify-center border-2 border-dashed border-slate-700 hover:border-amber-400/60 rounded-2xl p-5 cursor-pointer bg-slate-900/50">
            {foundPreview ? (
              <img src={foundPreview} alt="found preview" className="max-h-44 rounded-xl object-contain" />
            ) : (
              <>
                <Camera className="w-8 h-8 text-amber-300 mb-1.5" />
                <span className="text-sm text-slate-200">Take photo of found item or ID card</span>
                <span className="text-xs text-slate-500 mt-0.5">Local Qwen4 hides ID names/numbers automatically</span>
              </>
            )}
            <input
              type="file"
              accept="image/*"
              capture="environment"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (!f) return
                setFoundFile(f)
                setFoundPreview(URL.createObjectURL(f))
              }}
            />
          </label>
          <div className="grid grid-cols-2 gap-2">
            <select value={foundBuilding} onChange={(e) => setFoundBuilding(e.target.value)} className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm">
              {BUILDINGS.map((b) => <option key={b}>{b}</option>)}
            </select>
            <input value={foundLoc} onChange={(e) => setFoundLoc(e.target.value)} placeholder="Exact spot" className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm" />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <input value={foundAlias} onChange={(e) => setFoundAlias(e.target.value)} placeholder="Your name/alias" className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm" />
            <input value={foundHint} onChange={(e) => setFoundHint(e.target.value)} placeholder="Optional hint" className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm" />
          </div>
          <button
            onClick={submitFound}
            disabled={!foundFile || foundLoading}
            className="w-full py-3 rounded-xl bg-emerald-500 hover:bg-emerald-400 disabled:opacity-40 text-slate-950 font-semibold text-sm flex items-center justify-center gap-2"
          >
            {foundLoading ? <><Loader2 className="w-4 h-4 animate-spin" /> Running VLM Privacy Gate…</> : 'Analyze & Publish Safely'}
          </button>
          {foundResult && (
            <div className="text-xs rounded-xl p-3 bg-emerald-500/10 border border-emerald-500/30 text-emerald-200 space-y-1">
              <div className="font-semibold">{foundResult.privacy_action}</div>
              <div>Processed in {(foundResult.latency_ms / 1000).toFixed(1)}s · Auto-matches created: {foundResult.auto_matches_created}</div>
            </div>
          )}
        </div>
      )}

      {view === 'lost' && (
        <form onSubmit={submitLost} className="card-glass rounded-2xl p-5 max-w-lg mx-auto space-y-3">
          <h2 className="text-base font-semibold text-white">Report Lost or Stolen Item</h2>
          <select value={lostCat} onChange={(e) => setLostCat(e.target.value)} className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm">
            <option value="id_card">Student ID Card (Private Match)</option>
            <option value="bank_card">Bank / Debit Card (Private Match)</option>
            <option value="passport">Passport / License (Private Match)</option>
            <option value="charger">Charger / Cable (Public)</option>
            <option value="mouse">Mouse / Electronics (Public)</option>
            <option value="bottle">Water Bottle (Public)</option>
            <option value="other">Other Item (Public)</option>
          </select>
          <input value={lostTitle} onChange={(e) => setLostTitle(e.target.value)} placeholder="Item title (e.g., Missing Student ID / Black Mouse)" className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm" required />
          <textarea value={lostDesc} onChange={(e) => setLostDesc(e.target.value)} placeholder="Identifying details (optional)" rows={2} className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm" />
          {['id_card', 'bank_card', 'passport'].includes(lostCat) && (
            <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/25 space-y-2">
              <div className="text-[11px] text-amber-200 flex items-center gap-1.5"><Lock className="w-3.5 h-3.5" /> Kept private — used only for local VLM matching</div>
              <div className="grid grid-cols-2 gap-2">
                <input value={lostOwnerName} onChange={(e) => setLostOwnerName(e.target.value)} placeholder="Full name on ID" className="rounded-xl bg-slate-950/70 border border-amber-500/30 px-3 py-2 text-sm" />
                <input value={lostLast4} onChange={(e) => setLostLast4(e.target.value)} maxLength={4} placeholder="Last 4 digits" className="rounded-xl bg-slate-950/70 border border-amber-500/30 px-3 py-2 text-sm" />
              </div>
            </div>
          )}
          <div className="grid grid-cols-2 gap-2">
            <select value={lostBuilding} onChange={(e) => setLostBuilding(e.target.value)} className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm">
              {BUILDINGS.map((b) => <option key={b}>{b}</option>)}
            </select>
            <input value={lostLoc} onChange={(e) => setLostLoc(e.target.value)} placeholder="Last seen spot" className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm" />
          </div>
          <input value={lostAlias} onChange={(e) => setLostAlias(e.target.value)} placeholder="Your alias / contact note" className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm" />
          <button type="submit" className="w-full py-3 rounded-xl bg-rose-500 hover:bg-rose-400 text-slate-950 font-semibold text-sm">Submit Lost Report</button>
          {lostMsg && <div className="text-xs text-emerald-300 bg-emerald-500/10 border border-emerald-500/30 rounded-xl p-3">{lostMsg}</div>}
        </form>
      )}

      {view === 'verify' && (
        <form onSubmit={runVerify} className="card-glass rounded-2xl p-5 max-w-lg mx-auto space-y-3">
          <div className="flex items-center gap-2 text-amber-300">
            <ShieldCheck className="w-5 h-5" />
            <h2 className="text-base font-semibold text-white">Private ID Match Verification</h2>
          </div>
          <p className="text-xs text-slate-400">
            Matches locally against redacted ID cards without exposing anyone else&apos;s data.
            <span className="block text-slate-500 mt-1">Demo seed: try name <strong>Alex Morgan</strong> + last 4 <strong>4821</strong>.</span>
          </p>
          <input value={vName} onChange={(e) => setVName(e.target.value)} placeholder="Name printed on ID" className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2.5 text-sm" />
          <div className="grid grid-cols-2 gap-2">
            <input value={vLast4} onChange={(e) => setVLast4(e.target.value)} maxLength={4} placeholder="Last 4 digits" className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2.5 text-sm" />
            <input value={vAlias} onChange={(e) => setVAlias(e.target.value)} placeholder="Your pickup alias" className="rounded-xl bg-slate-900 border border-slate-700 px-3 py-2.5 text-sm" />
          </div>
          <button type="submit" className="w-full py-3 rounded-xl bg-amber-400 hover:bg-amber-300 text-slate-950 font-semibold text-sm flex items-center justify-center gap-2">
            <Search className="w-4 h-4" /> Check Private Records
          </button>
          {vResult && (
            vResult.matched ? (
              <div className="space-y-2 p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-200">
                <div className="font-semibold">Match Confirmed!</div>
                {vResult.matches.map((m: any) => (
                  <div key={m.claim_id} className="flex flex-wrap items-center justify-between gap-2">
                    <div className="space-y-0.5">
                      <div>Claim Code: <strong className="font-mono text-white text-sm">{m.claim_code}</strong> ({m.confidence}% match)</div>
                      <div>Found at <strong>{m.location_text}</strong> · Finder: {m.finder_alias}</div>
                    </div>
                    {m.match_id && (
                      <button
                        type="button"
                        onClick={() => openChat(m.match_id)}
                        className="px-3 py-1.5 rounded-lg bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-semibold flex items-center gap-1"
                      >
                        <MessageCircle className="w-3.5 h-3.5" /> Open Chat
                      </button>
                    )}
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-xs p-3 rounded-xl bg-slate-900 border border-slate-700 text-slate-300">No matching redacted ID found yet.</div>
            )
          )}
        </form>
      )}

      {activeMatchId !== null && (() => {
        const curMatch = matches.find((m) => m.id === activeMatchId)
        const fItem = curMatch?.found_item || {}
        const lItem = curMatch?.lost_item || {}
        return (
          <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/75 p-0 sm:p-4 backdrop-blur-sm">
            <div className="card-glass w-full max-w-md rounded-t-3xl sm:rounded-3xl p-4 flex flex-col max-h-[85vh] space-y-3">
              <div className="flex items-start justify-between gap-2 pb-2 border-b border-slate-800">
                <div>
                  <div className="flex items-center gap-2">
                    <MessageCircle className="w-4 h-4 text-cyan-300" />
                    <h3 className="text-sm font-bold text-white">{fItem.public_title || lItem.public_title || `Match #${activeMatchId}`}</h3>
                    <span className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full ${chatLocked ? 'bg-slate-700 text-slate-300' : 'bg-emerald-500/20 text-emerald-300'}`}>
                      {chatLocked ? 'Closed' : `${Math.round(curMatch?.score || 100)}%`}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-400 mt-0.5">
                    {fItem.location_text || 'Campus'} · {fItem.reporter_alias || 'Finder'} ↔ {lItem.reporter_alias || 'Owner'}
                  </p>
                </div>
                <button onClick={() => setActiveMatchId(null)} className="p-1.5 rounded-full bg-slate-800 text-slate-300 hover:text-white">
                  <X className="w-4 h-4" />
                </button>
              </div>

              <div className="flex items-center justify-between gap-2 text-[11px]">
                <div className="flex items-center gap-1 bg-slate-900 p-0.5 rounded-lg border border-slate-800">
                  {(['owner', 'finder'] as const).map((r) => (
                    <button
                      key={r}
                      type="button"
                      onClick={() => setChatRole(r)}
                      className={`px-2.5 py-1 rounded-md font-semibold capitalize transition ${chatRole === r ? 'bg-cyan-500 text-slate-950' : 'text-slate-400'}`}
                    >
                      As {r}
                    </button>
                  ))}
                </div>
                {!chatLocked && (
                  <button
                    type="button"
                    onClick={resolveMatch}
                    className="px-2.5 py-1 rounded-lg bg-emerald-500/20 hover:bg-emerald-500/30 border border-emerald-500/35 text-emerald-200 font-semibold flex items-center gap-1"
                  >
                    <CheckCheck className="w-3.5 h-3.5" /> Item Returned · Close Chat
                  </button>
                )}
              </div>

              <div className="flex-1 overflow-y-auto space-y-2 pr-1 min-h-[180px] max-h-[340px]">
                {chatMessages.map((msg) => {
                  const isSys = msg.sender_id === 'system'
                  const mine = !isSys && msg.sender_alias === (getActiveUser() || (chatRole === 'finder' ? 'Finder' : 'Owner'))
                  if (isSys) {
                    return (
                      <div key={msg.id} className="text-center text-[11px] text-emerald-200/90 bg-emerald-500/10 border border-emerald-500/20 rounded-xl px-3 py-1.5">
                        {msg.content}
                      </div>
                    )
                  }
                  return (
                    <div key={msg.id} className={`flex flex-col ${mine ? 'items-end' : 'items-start'}`}>
                      <span className="text-[10px] text-slate-500 mb-0.5 px-1">
                        {msg.sender_alias} · {timeAgo(msg.created_at)}
                      </span>
                      <div className={`max-w-[82%] rounded-2xl px-3 py-2 text-xs leading-relaxed ${
                        mine ? 'bg-cyan-500 text-slate-950 font-medium' : 'bg-slate-800 text-slate-100'
                      }`}>
                        {msg.content}
                      </div>
                    </div>
                  )
                })}
                <div ref={chatEndRef} />
              </div>

              {chatError && <div className="text-xs text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-xl px-3 py-1.5">{chatError}</div>}

              {chatLocked ? (
                <div className="text-center text-xs text-slate-400 bg-slate-900 border border-slate-800 rounded-xl py-2.5">
                  Item returned — this chat is closed (read-only).
                </div>
              ) : (
                <form onSubmit={sendChatMessage} className="flex gap-2">
                  <input
                    value={chatInput}
                    onChange={(e) => setChatInput(e.target.value)}
                    placeholder="Suggest a meetup spot & time…"
                    className="flex-1 rounded-xl bg-slate-900 border border-slate-700 focus:border-cyan-400 focus:outline-none px-3 py-2 text-xs"
                  />
                  <button
                    type="submit"
                    disabled={!chatInput.trim() || chatSending}
                    className="px-3.5 py-2 rounded-xl bg-cyan-500 hover:bg-cyan-400 disabled:opacity-40 text-slate-950 font-semibold text-xs flex items-center gap-1"
                  >
                    <Send className="w-3.5 h-3.5" /> Send
                  </button>
                </form>
              )}
            </div>
          </div>
        )
      })()}

      {claimItem && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="card-glass w-full max-w-sm rounded-3xl p-5 space-y-3">
            <div className="flex justify-between items-center">
              <h3 className="font-semibold text-white">Claim {claimItem.public_title}</h3>
              <button onClick={() => setClaimItem(null)} className="p-1.5 rounded-full bg-slate-800 text-slate-300"><X className="w-4 h-4" /></button>
            </div>
            <input value={claimAlias} onChange={(e) => setClaimAlias(e.target.value)} placeholder="Your name/alias" className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm" />
            <input value={claimNote} onChange={(e) => setClaimNote(e.target.value)} placeholder="Pickup spot & time" className="w-full rounded-xl bg-slate-900 border border-slate-700 px-3 py-2 text-sm" />
            <button onClick={submitSafeClaim} className="w-full py-2.5 rounded-xl bg-emerald-500 text-slate-950 font-semibold text-sm">Create P2P Handoff Code</button>
          </div>
        </div>
      )}
    </div>
  )
}
