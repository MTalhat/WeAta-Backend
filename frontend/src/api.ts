import { useEffect, useRef } from 'react'

async function parseErrorMessage(res: Response): Promise<string> {
  const text = await res.text().catch(() => res.statusText)
  try {
    const parsed = JSON.parse(text)
    if (typeof parsed?.detail === 'string') return parsed.detail
    if (Array.isArray(parsed?.detail) && parsed.detail[0]?.msg) {
      const loc = Array.isArray(parsed.detail[0].loc) ? parsed.detail[0].loc.slice(1).join('.') : ''
      return loc ? `${loc}: ${parsed.detail[0].msg}` : parsed.detail[0].msg
    }
  } catch {
    // not json
  }
  return text || `HTTP ${res.status}`
}

export async function apiJson<T = any>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(options?.headers || {}) },
  })
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res))
  }
  return res.json()
}

export async function apiForm<T = any>(url: string, formData: FormData, headers?: Record<string, string>): Promise<T> {
  const res = await fetch(url, { method: 'POST', body: formData, headers })
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res))
  }
  return res.json()
}

/** Resize photos client-side before upload so CPU vision encoding stays fast (~2-5s). */
export async function compressImage(file: File, maxSide = 768, quality = 0.82): Promise<File> {
  if (!file.type.startsWith('image/')) return file
  return new Promise((resolve) => {
    const img = new Image()
    const objUrl = URL.createObjectURL(file)
    img.onload = () => {
      URL.revokeObjectURL(objUrl)
      const scale = Math.min(1, maxSide / Math.max(img.width, img.height))
      const canvas = document.createElement('canvas')
      canvas.width = Math.max(1, Math.round(img.width * scale))
      canvas.height = Math.max(1, Math.round(img.height * scale))
      const ctx = canvas.getContext('2d')
      if (!ctx) return resolve(file)
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height)
      canvas.toBlob(
        (blob) => {
          if (!blob) return resolve(file)
          resolve(new File([blob], file.name.replace(/\.[^.]+$/, '') + '.jpg', { type: 'image/jpeg' }))
        },
        'image/jpeg',
        quality,
      )
    }
    img.onerror = () => {
      URL.revokeObjectURL(objUrl)
      resolve(file)
    }
    img.src = objUrl
  })
}

export function playChime() {
  try {
    const AudioCtx = window.AudioContext || (window as any).webkitAudioContext
    const ctx = new AudioCtx()
    const notes = [523.25, 659.25, 783.99]
    notes.forEach((freq, i) => {
      const osc = ctx.createOscillator()
      const gain = ctx.createGain()
      osc.type = 'sine'
      osc.frequency.value = freq
      gain.gain.setValueAtTime(0.001, ctx.currentTime + i * 0.18)
      gain.gain.exponentialRampToValueAtTime(0.22, ctx.currentTime + i * 0.18 + 0.04)
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + i * 0.18 + 0.55)
      osc.connect(gain)
      gain.connect(ctx.destination)
      osc.start(ctx.currentTime + i * 0.18)
      osc.stop(ctx.currentTime + i * 0.18 + 0.6)
    })
  } catch {
    // ignore audio blocks
  }
}

export function timeAgo(iso?: string | null): string {
  if (!iso) return ''
  const diff = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000))
  if (diff < 60) return `${diff}s ago`
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`
  return `${Math.floor(diff / 86400)}d ago`
}

export const BUILDINGS = [
  'Central Library',
  'Engineering Hall',
  'CS Building',
  'Student Union',
  'North Lawn',
  'Innovation Lab',
]

export const VENUES = ['Main Dining Hall', 'Engineering Cafe', 'North Bistro']

export function getActiveUser(): string | null {
  return localStorage.getItem('weata_user')
}

export function setActiveUser(name: string): void {
  localStorage.setItem('weata_user', name.trim())
  window.dispatchEvent(new CustomEvent('weata-user-changed', { detail: name.trim() }))
}

/** Tells the server whose records to use. Headers cannot carry letters such as "ğ", so the name is encoded. */
export function studentHeaders(): Record<string, string> {
  const user = getActiveUser()
  return user ? { 'X-User-Id': encodeURIComponent(user) } : {}
}

/** apiJson for the signed-in student's own records: agent, clubs and exam prep. */
export function myJson<T = any>(url: string, options?: RequestInit): Promise<T> {
  return apiJson<T>(url, { ...options, headers: { ...studentHeaders(), ...(options?.headers || {}) } })
}

export function getWatcherId(): string {
  const user = getActiveUser()
  if (user) return user.toLowerCase()
  let id = localStorage.getItem('weata_watcher_id')
  if (!id) {
    id = `w-${Math.random().toString(36).slice(2, 10)}`
    localStorage.setItem('weata_watcher_id', id)
  }
  return id
}

/** Auto-reconnecting WebSocket hook for instant phone <-> PC updates. */
export function useRealtime(user: string | null, onEvent: (ev: any) => void) {
  const cbRef = useRef(onEvent)
  cbRef.current = onEvent

  useEffect(() => {
    let closed = false
    let ws: WebSocket | null = null
    let timer: any = null
    let pingTimer: any = null

    const connect = () => {
      if (closed) return
      const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
      const qs = user ? `?user=${encodeURIComponent(user)}` : ''
      ws = new WebSocket(`${proto}://${window.location.host}/ws${qs}`)

      ws.onopen = () => {
        pingTimer = setInterval(() => {
          if (ws?.readyState === WebSocket.OPEN) ws.send('ping')
        }, 25000)
      }
      ws.onmessage = (msg) => {
        if (msg.data === 'pong') return
        try {
          cbRef.current(JSON.parse(msg.data))
        } catch {
          // ignore non-json
        }
      }
      ws.onclose = () => {
        clearInterval(pingTimer)
        if (!closed) timer = setTimeout(connect, 2000)
      }
      ws.onerror = () => {
        ws?.close()
      }
    }

    connect()
    return () => {
      closed = true
      clearTimeout(timer)
      clearInterval(pingTimer)
      ws?.close()
    }
  }, [user])
}
