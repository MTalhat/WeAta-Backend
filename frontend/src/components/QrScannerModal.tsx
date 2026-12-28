import React, { useEffect, useRef, useState } from 'react'
import { Html5Qrcode } from 'html5-qrcode'
import jsQR from 'jsqr'
import { Camera, ImageUp, Loader2, QrCode, X } from 'lucide-react'

interface Props {
  open: boolean
  onClose: () => void
  onScanned: (tableId: string, qrCode?: string | null) => void
  expectedTableId?: string | null
  purpose?: 'claim' | 'reclaim'
}

function extractTablePayload(decoded: string): { tableId: string; code: string | null } | null {
  const txt = (decoded || '').trim()
  try {
    const u = new URL(txt)
    const m = u.pathname.match(/\/t\/([A-Za-z0-9-]+)/i)
    if (m) return { tableId: m[1].toUpperCase(), code: u.searchParams.get('code') }
  } catch {
    // not a full URL
  }
  const pathMatch = txt.match(/\/t\/([A-Za-z0-9-]+)/i)
  if (pathMatch) {
    const codeMatch = txt.match(/[?&]code=([^&]+)/i)
    return { tableId: pathMatch[1].toUpperCase(), code: codeMatch ? decodeURIComponent(codeMatch[1]) : null }
  }
  const rawMatch = txt.match(/^(LIB|CMP)-?\d{2}$/i)
  if (rawMatch) {
    const clean = txt.toUpperCase().replace(/[^A-Z0-9]/g, '')
    return { tableId: `${clean.slice(0, 3)}-${clean.slice(3)}`, code: null }
  }
  return null
}

async function fileToCanvas(file: File, maxSide: number): Promise<HTMLCanvasElement> {
  // createImageBitmap respects EXIF orientation from Samsung S24 Ultra / iPhone cameras
  let imgSource: ImageBitmap | HTMLImageElement
  let srcW = 0
  let srcH = 0
  if ('createImageBitmap' in window) {
    try {
      const bmp = await createImageBitmap(file, { imageOrientation: 'from-image' } as any)
      imgSource = bmp
      srcW = bmp.width
      srcH = bmp.height
    } catch {
      const img = new Image()
      const url = URL.createObjectURL(file)
      await new Promise<void>((res, rej) => {
        img.onload = () => { URL.revokeObjectURL(url); res() }
        img.onerror = () => { URL.revokeObjectURL(url); rej(new Error('Image decode failed')) }
        img.src = url
      })
      imgSource = img
      srcW = img.width
      srcH = img.height
    }
  } else {
    const img = new Image()
    const url = URL.createObjectURL(file)
    await new Promise<void>((res, rej) => {
      img.onload = () => { URL.revokeObjectURL(url); res() }
      img.onerror = () => { URL.revokeObjectURL(url); rej(new Error('Image decode failed')) }
      img.src = url
    })
    imgSource = img
    srcW = img.width
    srcH = img.height
  }

  const scale = Math.min(1, maxSide / Math.max(srcW, srcH))
  const canvas = document.createElement('canvas')
  canvas.width = Math.max(1, Math.round(srcW * scale))
  canvas.height = Math.max(1, Math.round(srcH * scale))
  const ctx = canvas.getContext('2d', { willReadFrequently: true })!
  ctx.drawImage(imgSource as CanvasImageSource, 0, 0, canvas.width, canvas.height)
  if ('close' in imgSource) imgSource.close()
  return canvas
}

async function decodeQrFileRobust(file: File, fallbackScan: (f: File) => Promise<string>): Promise<string> {
  // Stage 1: Native hardware BarcodeDetector (available on Android Chrome / S24 Ultra)
  if ('BarcodeDetector' in window) {
    try {
      const detector = new (window as any).BarcodeDetector({ formats: ['qr_code'] })
      const canvas = await fileToCanvas(file, 1600)
      const found = await detector.detect(canvas)
      if (found?.[0]?.rawValue) return found[0].rawValue
    } catch {
      // fall through
    }
  }

  // Stage 2 & 3: jsQR across multiple scales + high-contrast grayscale (handles screen moiré)
  for (const maxSide of [1280, 900, 640]) {
    try {
      const canvas = await fileToCanvas(file, maxSide)
      const ctx = canvas.getContext('2d', { willReadFrequently: true })!
      const imgData = ctx.getImageData(0, 0, canvas.width, canvas.height)
      const direct = jsQR(imgData.data, imgData.width, imgData.height, { inversionAttempts: 'attemptBoth' })
      if (direct?.data) return direct.data

      // Boost contrast / binarize for glare & laptop screen photos
      const boosted = new Uint8ClampedArray(imgData.data)
      let sum = 0
      const pxCount = imgData.width * imgData.height
      for (let i = 0; i < boosted.length; i += 4) {
        const lum = 0.299 * boosted[i] + 0.587 * boosted[i + 1] + 0.114 * boosted[i + 2]
        sum += lum
      }
      const avg = sum / Math.max(1, pxCount)
      for (let i = 0; i < boosted.length; i += 4) {
        const lum = 0.299 * boosted[i] + 0.587 * boosted[i + 1] + 0.114 * boosted[i + 2]
        const v = lum < avg * 0.92 ? 0 : 255
        boosted[i] = v
        boosted[i + 1] = v
        boosted[i + 2] = v
        boosted[i + 3] = 255
      }
      const hiContrast = jsQR(boosted, imgData.width, imgData.height, { inversionAttempts: 'attemptBoth' })
      if (hiContrast?.data) return hiContrast.data
    } catch {
      // fall through
    }
  }

  // Stage 4: Fallback to html5-qrcode on a resized JPEG (never the raw 50MP file)
  const smallCanvas = await fileToCanvas(file, 1024)
  const blob = await new Promise<Blob>((resolve, reject) =>
    smallCanvas.toBlob((b) => (b ? resolve(b) : reject(new Error('Blob encode failed'))), 'image/jpeg', 0.92),
  )
  const resized = new File([blob], 'qr.jpg', { type: 'image/jpeg' })
  return fallbackScan(resized)
}

export default function QrScannerModal({ open, onClose, onScanned, expectedTableId, purpose = 'claim' }: Props) {
  const scannerRef = useRef<Html5Qrcode | null>(null)
  const regionId = 'weata-qr-reader'
  const [status, setStatus] = useState<'idle' | 'camera' | 'decoding' | 'error'>('idle')
  const [errMsg, setErrMsg] = useState<string | null>(null)

  const stopCamera = async () => {
    const inst = scannerRef.current
    scannerRef.current = null
    if (inst) {
      try {
        if (inst.isScanning) await inst.stop()
      } catch {
        // ignore stop race
      }
      try {
        inst.clear()
      } catch {
        // ignore
      }
    }
  }

  const handleDecoded = async (text: string) => {
    const parsed = extractTablePayload(text)
    if (!parsed) {
      await stopCamera()
      setStatus('error')
      setErrMsg(`Not a valid WeAta table QR: ${text.slice(0, 60)}`)
      return
    }
    if (expectedTableId && parsed.tableId !== expectedTableId.toUpperCase()) {
      await stopCamera()
      setStatus('error')
      setErrMsg(`Scanned ${parsed.tableId}, expected ${expectedTableId.toUpperCase()}.`)
      return
    }
    if (!parsed.code) {
      await stopCamera()
      setStatus('error')
      setErrMsg(`QR for ${parsed.tableId} is missing its desk verification code. Scan the official WeAta sticker.`)
      return
    }
    await stopCamera()
    onScanned(parsed.tableId, parsed.code)
  }

  const startCamera = async () => {
    setErrMsg(null)
    setStatus('camera')
    try {
      await stopCamera()
      const inst = new Html5Qrcode(regionId)
      scannerRef.current = inst
      await inst.start(
        { facingMode: 'environment' },
        { fps: 10, qrbox: { width: 220, height: 220 } },
        (decoded) => {
          handleDecoded(decoded)
        },
        () => {
          // frame without QR — ignore
        },
      )
    } catch (e: any) {
      setStatus('error')
      const raw = e?.message || String(e || '')
      if (/https|secure|permission|notallowed|undefined/i.test(raw)) {
        setErrMsg('Live camera needs HTTPS or localhost. Use "Photo / Upload QR" below or scan directly with your phone Camera app.')
      } else {
        setErrMsg(raw || 'Could not start camera.')
      }
    }
  }

  const scanFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setErrMsg(null)
    setStatus('decoding')
    try {
      await stopCamera()
      const decoded = await decodeQrFileRobust(file, async (resized) => {
        const inst = new Html5Qrcode(regionId)
        scannerRef.current = inst
        return inst.scanFile(resized, false)
      })
      await handleDecoded(decoded)
    } catch {
      setStatus('error')
      setErrMsg('Could not detect a sharp QR in that photo. Hold the phone closer, avoid screen glare, or scan directly from your phone Camera app.')
    } finally {
      e.target.value = ''
    }
  }

  useEffect(() => {
    if (!open) {
      stopCamera()
      setStatus('idle')
      setErrMsg(null)
    }
    return () => {
      stopCamera()
    }
  }, [open])

  if (!open) return null

  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/80 p-0 sm:p-4 backdrop-blur-sm">
      <div className="card-glass w-full max-w-md rounded-t-3xl sm:rounded-3xl p-5 space-y-4 shadow-2xl">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <QrCode className="w-5 h-5 text-emerald-400" />
            <div>
              <h2 className="text-base font-bold text-white">
                {expectedTableId
                  ? `Scan ${expectedTableId} QR${purpose === 'reclaim' ? ' to Reclaim' : ''}`
                  : 'Scan Table QR'}
              </h2>
              <p className="text-[11px] text-slate-400">
                {purpose === 'reclaim'
                  ? 'Confirm you are physically at this empty desk by scanning its QR sticker.'
                  : 'You must scan the physical desk QR to claim it.'}
              </p>
            </div>
          </div>
          <button
            onClick={async () => { await stopCamera(); onClose() }}
            className="p-2 rounded-full bg-slate-800 text-slate-300 hover:text-white"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="rounded-2xl overflow-hidden bg-slate-950 border border-slate-800 min-h-[180px] flex items-center justify-center relative">
          <div id={regionId} className="w-full" />
          {status === 'idle' && (
            <div className="absolute inset-0 flex flex-col items-center justify-center p-5 text-center pointer-events-none">
              <QrCode className="w-10 h-10 text-slate-600 mb-2" />
              <p className="text-xs text-slate-400">QR kodu tarayıcıda okunur. Fotoğraf modele gönderilmez.</p>
            </div>
          )}
          {status === 'decoding' && (
            <div className="absolute inset-0 bg-slate-950/90 flex flex-col items-center justify-center gap-2 text-xs text-emerald-300">
              <Loader2 className="w-6 h-6 animate-spin" /> Decoding high-res photo…
            </div>
          )}
        </div>

        {errMsg && (
          <div className="text-xs text-amber-200 bg-amber-500/10 border border-amber-500/30 rounded-xl px-3 py-2">
            {errMsg}
          </div>
        )}

        <div className="grid grid-cols-2 gap-2">
          <button
            onClick={startCamera}
            className="py-3 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs flex items-center justify-center gap-1.5"
          >
            <Camera className="w-4 h-4" /> Open Camera
          </button>
          <label className="cursor-pointer py-3 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-white font-semibold text-xs flex items-center justify-center gap-1.5">
            <ImageUp className="w-4 h-4" /> Pick QR Photo
            <input type="file" accept="image/*" className="hidden" onChange={scanFile} />
          </label>
        </div>

        <div className="text-[11px] text-slate-300 bg-slate-900/90 border border-slate-800 rounded-xl px-3 py-2 text-center leading-relaxed">
          <strong className="text-emerald-300">Fastest on phone:</strong> Point your normal <strong>Camera app</strong> directly at the QR sticker — it opens the desk immediately without reloading the browser tab.
        </div>
      </div>
    </div>
  )
}
