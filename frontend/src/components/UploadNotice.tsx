import React from 'react'

export default function UploadNotice({ video = false }: { video?: boolean }) {
  return (
    <p role="note" className="rounded-xl border border-amber-500/25 bg-amber-500/10 px-3 py-2 text-xs leading-5 text-amber-100">
      Fotoğraf incelenmek için OpenRouter'a gönderilir. Kimlik kartı yüklüyorsan numarayı kapat.
      {video && <span className="block">Video yüklersen seçilen kareler OpenRouter'a gönderilir.</span>}
    </p>
  )
}
