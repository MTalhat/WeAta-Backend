from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse

from db import dict_row, dict_rows, get_conn, iso_now, iso_offset
from helpers import read_image_upload
from llm import (
    LLM_MODEL,
    LLMUnavailableError,
    _chat,
    bytes_to_data_url,
    extract_json,
    model_for,
    resize_image_bytes,
)

router = APIRouter(tags=["Yoğunluk"])

MAX_VIDEO_BYTES = 40 * 1024 * 1024  # 40 MB upload cap
ALLOWED_VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".3gp"}
MAX_VIDEO_FRAMES = 4
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")
GEMINI_FALLBACK_MODELS: tuple[str, ...] = (
    "gemini-flash-lite-latest",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
)
GEMINI_TIMEOUT = float(os.environ.get("GEMINI_TIMEOUT", "15"))

CROWD_LABELS_TR: dict[str, str] = {
    "low": "Az Yoğun",
    "medium": "Orta Yoğun",
    "high": "Çok Yoğun",
}

TREND_LABELS_TR: dict[str, str] = {
    "increasing": "Artıyor",
    "steady": "Sabit",
    "decreasing": "Azalıyor",
}

DEFAULT_VENUES: tuple[str, ...] = (
    "Main Dining Hall",
    "Engineering Cafe",
    "North Bistro",
    "Merkez Kütüphane Girişi",
    "Ring Durağı",
)


# ---------------------------------------------------------------------------
# Module-Scoped Metadata Table (Zero Changes to db.py Required)
# ---------------------------------------------------------------------------


def _ensure_density_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS density_meta (
            pulse_id INTEGER PRIMARY KEY REFERENCES meal_pulses(id) ON DELETE CASCADE,
            density_percent INTEGER NOT NULL,
            media_type TEXT NOT NULL DEFAULT 'video',
            frames_analyzed INTEGER NOT NULL DEFAULT 1,
            duration_sec REAL,
            trend TEXT NOT NULL DEFAULT 'steady',
            model_used TEXT
        )
        """
    )


def _estimate_density_percent(crowd_level: str, est_people: int, est_wait_min: int) -> int:
    """Fallback density % for legacy/seeded rows without density_meta."""
    if est_people > 0:
        approx = min(98, max(8, int(round(est_people * 2.2))))
    elif est_wait_min > 0:
        approx = min(98, max(10, est_wait_min * 6))
    else:
        approx = 20
    if crowd_level == "low":
        return min(34, approx)
    if crowd_level == "medium":
        return max(35, min(70, approx))
    return max(71, min(99, approx))


def _enrich_pulse(conn, row: dict[str, Any]) -> dict[str, Any]:
    meta = dict_row(conn.execute("SELECT * FROM density_meta WHERE pulse_id=?", (row["id"],)).fetchone())
    out = dict(row)
    crowd = out.get("crowd_level") or "low"
    if meta:
        out["density_percent"] = int(meta["density_percent"])
        out["media_type"] = meta.get("media_type") or "video"
        out["frames_analyzed"] = int(meta.get("frames_analyzed") or 1)
        out["duration_sec"] = meta.get("duration_sec")
        out["trend"] = meta.get("trend") or "steady"
        out["model_used"] = meta.get("model_used") or LLM_MODEL
    else:
        out["density_percent"] = _estimate_density_percent(
            crowd,
            int(out.get("est_people") or 0),
            int(out.get("est_wait_min") or 0),
        )
        out["media_type"] = "image"
        out["frames_analyzed"] = 1
        out["duration_sec"] = None
        out["trend"] = "steady"
        out["model_used"] = LLM_MODEL
    out["crowd_label"] = CROWD_LABELS_TR.get(crowd, crowd)
    out["trend_label"] = TREND_LABELS_TR.get(out["trend"], "Sabit")
    return out


# ---------------------------------------------------------------------------
# Video Reading & Keyframe Extraction via ffmpeg (Zero Persisted Video)
# ---------------------------------------------------------------------------


async def _read_video_upload(video: UploadFile) -> tuple[bytes, str]:
    filename = (video.filename or "upload.mp4").strip()
    ext = Path(filename).suffix.lower()
    ctype = (video.content_type or "").lower()
    if ext not in ALLOWED_VIDEO_EXTS and not ctype.startswith("video/"):
        raise HTTPException(
            400,
            "Desteklenmeyen dosya türü. Lütfen geçerli bir video dosyası (.mp4, .mov, .webm, .mkv) yükleyin.",
        )
    if ext not in ALLOWED_VIDEO_EXTS:
        ext = ".mp4"

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await video.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_VIDEO_BYTES:
            raise HTTPException(413, "Video dosyası çok büyük (en fazla 40 MB).")
        chunks.append(chunk)
    raw = b"".join(chunks)
    if not raw:
        raise HTTPException(400, "Boş video dosyası yüklendi.")
    return raw, ext


def _probe_duration_sec(video_path: Path) -> float | None:
    try:
        proc = subprocess.run(
            [
                "ffprobe",
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            val = float(proc.stdout.strip())
            if val > 0:
                return round(val, 2)
    except Exception:
        pass
    return None


def _extract_keyframes_sync(
    raw_bytes: bytes,
    ext: str,
    max_frames: int = MAX_VIDEO_FRAMES,
) -> tuple[list[bytes], float | None]:
    """Decode uploaded video in a temporary directory, extract evenly-spaced resized JPEGs, and wipe immediately."""
    with tempfile.TemporaryDirectory(prefix="weata_vid_") as tmp:
        tmp_dir = Path(tmp)
        vid_path = tmp_dir / f"input{ext}"
        vid_path.write_bytes(raw_bytes)

        duration = _probe_duration_sec(vid_path)
        frame_paths: list[Path] = []

        if duration and duration >= 0.8:
            # Extract evenly spaced frames at 15%, 40%, 65%, 85%
            ratios = [0.15, 0.40, 0.65, 0.85][:max_frames]
            for idx, ratio in enumerate(ratios):
                ts = max(0.0, min(duration - 0.05, duration * ratio))
                out_jpg = tmp_dir / f"frame_{idx:02d}.jpg"
                proc = subprocess.run(
                    [
                        "ffmpeg",
                        "-hide_banner",
                        "-loglevel", "error",
                        "-ss", f"{ts:.3f}",
                        "-i", str(vid_path),
                        "-frames:v", "1",
                        "-q:v", "3",
                        "-y",
                        str(out_jpg),
                    ],
                    capture_output=True,
                    timeout=20,
                    check=False,
                )
                if proc.returncode == 0 and out_jpg.is_file() and out_jpg.stat().st_size > 0:
                    frame_paths.append(out_jpg)

        # Fallback extraction for very short videos or streams without duration metadata
        if not frame_paths:
            pattern = tmp_dir / "fallback_%02d.jpg"
            proc = subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel", "error",
                    "-i", str(vid_path),
                    "-vf", "fps=1",
                    "-frames:v", str(max_frames),
                    "-q:v", "3",
                    "-y",
                    str(pattern),
                ],
                capture_output=True,
                timeout=25,
                check=False,
            )
            frame_paths = sorted(p for p in tmp_dir.glob("fallback_*.jpg") if p.stat().st_size > 0)

        # Ultra-short (<1s) fallback: grab the very first decodable frame
        if not frame_paths:
            single_jpg = tmp_dir / "single.jpg"
            subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel", "error",
                    "-i", str(vid_path),
                    "-frames:v", "1",
                    "-q:v", "3",
                    "-y",
                    str(single_jpg),
                ],
                capture_output=True,
                timeout=20,
                check=False,
            )
            if single_jpg.is_file() and single_jpg.stat().st_size > 0:
                frame_paths = [single_jpg]

        if not frame_paths:
            raise HTTPException(400, "Videodan kare çıkarılamadı. Dosyanın geçerli bir video olduğundan emin olun.")

        jpeg_frames: list[bytes] = []
        for fp in frame_paths[:max_frames]:
            jpeg_frames.append(resize_image_bytes(fp.read_bytes(), max_side=384, quality=75))
        return jpeg_frames, duration


# ---------------------------------------------------------------------------
# Qwen4-35B-A3B Primary + Gemini Flash Vision Fallback (for local API-key test)
# ---------------------------------------------------------------------------


def _get_gemini_api_key() -> str:
    env_val = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_val:
        return env_val
    env_file = Path(__file__).resolve().parent.parent / ".env"
    if env_file.is_file():
        try:
            for line in env_file.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                k, v = stripped.split("=", 1)
                if k.strip() == "GEMINI_API_KEY":
                    return v.strip().strip('"').strip("'")
        except Exception:
            return ""
    return ""


async def _call_gemini_multiframe_json(
    system_prompt: str,
    user_prompt: str,
    jpeg_frames: list[bytes],
) -> tuple[dict[str, Any], int, str]:
    api_key = _get_gemini_api_key()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not configured")

    parts: list[dict[str, Any]] = [
        {
            "inlineData": {
                "mimeType": "image/jpeg",
                "data": base64.b64encode(frame).decode("ascii"),
            }
        }
        for frame in jpeg_frames
    ]
    parts.append({"text": user_prompt})
    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    models_to_try: list[str] = []
    for m in (GEMINI_MODEL, *GEMINI_FALLBACK_MODELS):
        if m and m not in models_to_try:
            models_to_try.append(m)

    last_err: Exception | None = None
    async with httpx.AsyncClient(timeout=GEMINI_TIMEOUT) as client:
        for model_name in models_to_try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
            t0 = time.perf_counter()
            try:
                resp = await client.post(
                    url,
                    headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                    json=payload,
                )
                resp.raise_for_status()
                body = resp.json()
                latency_ms = int((time.perf_counter() - t0) * 1000)
                candidates = body.get("candidates") or []
                if not candidates:
                    raise ValueError(f"Gemini ({model_name}) returned no candidates")
                resp_parts = (candidates[0].get("content") or {}).get("parts") or []
                text = "".join(p.get("text", "") for p in resp_parts if isinstance(p, dict)).strip()
                return extract_json(text), latency_ms, f"gemini:{model_name}"
            except Exception as exc:
                last_err = exc
                continue
    raise last_err or RuntimeError("All Gemini models failed")


async def _analyze_density_qwen(
    jpeg_frames: list[bytes],
    venue: str,
    media_type: str = "video",
    duration_sec: float | None = None,
) -> tuple[dict[str, Any], int, str]:
    """Primary: local Qwen4-35B-A3B Vision via llm._chat; fallback: Gemini Flash if GEMINI_API_KEY is set."""
    content_blocks: list[dict[str, Any]] = [
        {"type": "image_url", "image_url": {"url": bytes_to_data_url(frame)}}
        for frame in jpeg_frames
    ]
    dur_info = f" (video duration ~{duration_sec:.1f}s)" if duration_sec else ""
    if media_type == "video" and len(jpeg_frames) > 1:
        source_desc = (
            f"These {len(jpeg_frames)} chronological frames were sampled evenly from a short campus crowd video "
            f"at '{venue}'{dur_info}. Estimate the true occupancy/queue density across the video — do NOT double-count "
            "the same people appearing in consecutive frames."
        )
    else:
        source_desc = f"Inspect this campus crowd/queue frame for '{venue}' and estimate density."

    system_prompt = (
        "You are a privacy-first campus crowd-density vision analyzer. "
        "Never identify faces or individuals. Output strict valid JSON only."
    )
    prompt = (
        f"{source_desc}\n"
        "PRIVACY RULE: NEVER identify faces, names, clothing of individuals, or personal details.\n"
        "Return strict valid JSON ONLY matching this schema:\n"
        '{"est_people": int, '
        '"density_percent": int (0 to 100), '
        '"est_wait_min": int, '
        '"crowd_level": "low"|"medium"|"high", '
        '"trend": "increasing"|"steady"|"decreasing", '
        '"note": "Kısa, 1 cümlelik anonim Türkçe yoğunluk özeti"}'
    )
    content_blocks.append({"type": "text", "text": prompt})

    # 1. Primary: Team's local Qwen4-35B-A3B Vision server
    try:
        text, ms = await _chat(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": content_blocks},
            ],
            task_name="yogunluk_video_vlm" if media_type == "video" else "yogunluk_snap_vlm",
            role="vision",
            temperature=0.1,
            max_tokens=240,
        )
        return extract_json(text), ms, model_for("vision")
    except LLMUnavailableError:
        if not _get_gemini_api_key():
            raise
    except Exception:
        if not _get_gemini_api_key():
            raise

    # 2. Fallback for testing when local Qwen4 server is offline and GEMINI_API_KEY is configured
    try:
        return await _call_gemini_multiframe_json(system_prompt, prompt, jpeg_frames)
    except Exception as exc:
        raise LLMUnavailableError(f"Yerel Qwen4 kapalı ve Gemini Vision yedeği başarısız oldu: {exc}") from exc


def _normalize_density_result(parsed: dict[str, Any]) -> dict[str, Any]:
    est_people = max(0, int(parsed.get("est_people") or 0))
    raw_pct = parsed.get("density_percent")
    if raw_pct is not None:
        density_percent = max(0, min(100, int(round(float(raw_pct)))))
    else:
        density_percent = min(98, max(5, int(round(est_people * 2.2)))) if est_people else 15

    raw_wait = parsed.get("est_wait_min")
    est_wait = max(0, int(raw_wait)) if raw_wait is not None else max(1, est_people // 3)

    crowd = str(parsed.get("crowd_level") or "").strip().lower()
    if crowd not in ("low", "medium", "high"):
        crowd = "low" if density_percent < 35 else "medium" if density_percent <= 70 else "high"

    trend = str(parsed.get("trend") or "").strip().lower()
    if trend not in ("increasing", "steady", "decreasing"):
        trend = "steady"

    note = str(parsed.get("note") or "Yoğunluk Qwen4-35B-A3B ile anonim olarak güncellendi.").strip()[:180]
    return {
        "est_people": est_people,
        "density_percent": density_percent,
        "est_wait_min": est_wait,
        "crowd_level": crowd,
        "trend": trend,
        "note": note,
    }


def _persist_density_pulse(
    venue: str,
    metrics: dict[str, Any],
    media_type: str,
    frames_analyzed: int,
    duration_sec: float | None,
    model_used: str = LLM_MODEL,
) -> dict[str, Any]:
    conn = get_conn()
    try:
        _ensure_density_table(conn)
        cur = conn.execute(
            "INSERT INTO meal_pulses (venue, est_people, est_wait_min, crowd_level, note, created_at, expires_at) VALUES (?,?,?,?,?,?,?)",
            (
                venue,
                metrics["est_people"],
                metrics["est_wait_min"],
                metrics["crowd_level"],
                metrics["note"],
                iso_now(),
                iso_offset(minutes=45),
            ),
        )
        pulse_id = cur.lastrowid
        conn.execute(
            """
            INSERT INTO density_meta (pulse_id, density_percent, media_type, frames_analyzed, duration_sec, trend, model_used)
            VALUES (?,?,?,?,?,?,?)
            """,
            (
                pulse_id,
                metrics["density_percent"],
                media_type,
                frames_analyzed,
                duration_sec,
                metrics["trend"],
                model_used,
            ),
        )
        conn.commit()
        row = dict_row(conn.execute("SELECT * FROM meal_pulses WHERE id=?", (pulse_id,)).fetchone())
        return _enrich_pulse(conn, row)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Interactive Turkish Video Density Demo UI (/api/yogunluk/ui)
# ---------------------------------------------------------------------------

_YOGUNLUK_UI_HTML = r"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>WeATA — Canlı Yoğunluk Analizi (Qwen4-35B-A3B)</title>
<style>
  :root { --bg:#0f172a; --card:#1e293b; --border:#334155; --text:#f1f5f9; --muted:#94a3b8; --green:#22c55e; --amber:#f59e0b; --red:#ef4444; --indigo:#6366f1; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--text); }
  main { max-width:920px; margin:24px auto 60px; padding:0 16px; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:16px; padding:18px; margin-bottom:16px; }
  h1 { margin:0 0 6px; font-size:20px; }
  .sub { color:var(--muted); font-size:13px; margin:0 0 14px; }
  .row { display:flex; gap:10px; flex-wrap:wrap; align-items:center; }
  select, input[type="file"] { background:var(--bg); color:var(--text); border:1px solid var(--border); border-radius:10px; padding:10px 12px; font-size:13px; }
  .btn { border:none; border-radius:10px; padding:10px 16px; font-weight:700; font-size:13px; cursor:pointer; background:var(--indigo); color:#fff; }
  .btn:disabled { opacity:.55; cursor:not-allowed; }
  .grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(260px,1fr)); gap:12px; }
  .bar-bg { height:10px; border-radius:999px; background:#0b1220; overflow:hidden; margin:8px 0; }
  .bar-fill { height:100%; border-radius:999px; transition:.25s; }
  .pill { display:inline-block; padding:3px 9px; border-radius:999px; font-size:11px; font-weight:700; }
  .low { background:rgba(34,197,94,.18); color:#86efac; }
  .medium { background:rgba(245,158,11,.18); color:#fde68a; }
  .high { background:rgba(239,68,68,.18); color:#fca5a5; }
  video { max-width:100%; max-height:220px; border-radius:12px; margin-top:10px; display:none; border:1px solid var(--border); }
  .status { margin-top:10px; font-size:13px; color:#a5f3fc; }
</style>
</head>
<body>
<main>
  <div class="card">
    <h1>🎥 WeATA — Kampüs Yoğunluk Analizi</h1>
    <p class="sub">Yüklenen videodan kareler çıkarılır, yerel <strong>Qwen4-35B-A3B Vision</strong> ile yoğunluk (%) hesaplanır ve video anında silinir.</p>
    <div class="row">
      <select id="venue">
        <option>Main Dining Hall</option>
        <option>Engineering Cafe</option>
        <option>North Bistro</option>
        <option>Merkez Kütüphane Girişi</option>
        <option>Ring Durağı</option>
      </select>
      <input id="videoFile" type="file" accept="video/*" onchange="previewVid()" />
      <button id="btnSend" class="btn" onclick="uploadVideo()">🚀 Videodan Yoğunluk Hesapla</button>
    </div>
    <video id="vidPreview" controls muted></video>
    <div id="status" class="status"></div>
  </div>

  <div id="venues" class="grid"></div>
</main>
<script>
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function previewVid(){
  const f = document.getElementById('videoFile').files[0];
  const v = document.getElementById('vidPreview');
  if(!f){v.style.display='none';return;}
  v.src = URL.createObjectURL(f); v.style.display='block';
}
async function load(){
  const r = await fetch('/api/yogunluk');
  const d = await r.json();
  document.getElementById('venues').innerHTML = (d.venues||[]).map(v=>{
    const col = v.crowd_level==='low'?'#22c55e':v.crowd_level==='medium'?'#f59e0b':'#ef4444';
    const src = v.media_type==='video' ? `🎥 Video (${v.frames_analyzed} kare)` : '📷 Fotoğraf';
    return `<div class="card" style="margin:0;">
      <div class="row" style="justify-content:space-between;">
        <strong>${esc(v.venue)}</strong>
        <span class="pill ${esc(v.crowd_level)}">${esc(v.crowd_label)}</span>
      </div>
      <div style="font-size:32px;font-weight:800;margin-top:8px;">%${v.density_percent}</div>
      <div class="sub" style="margin:2px 0 6px;">~${v.est_people} kişi · ~${v.est_wait_min} dk bekleme · ${src}</div>
      <div class="bar-bg"><div class="bar-fill" style="width:${v.density_percent}%;background:${col};"></div></div>
      <div class="sub" style="margin:6px 0 0;">${esc(v.note||'')}</div>
    </div>`;
  }).join('');
}
async function uploadVideo(){
  const f = document.getElementById('videoFile').files[0];
  if(!f) return alert('Önce bir video seç.');
  const btn = document.getElementById('btnSend');
  const st = document.getElementById('status');
  btn.disabled = true; st.textContent = '⏳ Video kareleri çıkarılıyor ve Qwen4-35B-A3B ile analiz ediliyor...';
  try {
    const fd = new FormData();
    fd.append('video', f);
    fd.append('venue', document.getElementById('venue').value);
    const r = await fetch('/api/yogunluk/video', { method:'POST', body:fd });
    const d = await r.json();
    if(!r.ok) throw new Error(d.detail || 'Analiz başarısız');
    st.textContent = `✅ ${d.pulse.venue}: %${d.pulse.density_percent} (${d.pulse.crowd_label}) · ~${d.pulse.est_people} kişi · ${d.frames_analyzed} kare (${(d.latency_ms/1000).toFixed(1)} sn)`;
    await load();
  } catch(e){
    st.textContent = '⚠️ Hata: ' + e.message;
  } finally { btn.disabled = false; }
}
load();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Routes (/api/yogunluk/* primary + /api/meal/* backward-compatible aliases)
# ---------------------------------------------------------------------------


@router.get("/api/yogunluk/ui", response_class=HTMLResponse)
def api_yogunluk_ui():
    """Interactive browser test UI for video crowd-density calculation."""
    return HTMLResponse(content=_YOGUNLUK_UI_HTML)


@router.get("/api/yogunluk")
@router.get("/api/meal", include_in_schema=False)
def api_list_yogunluk():
    conn = get_conn()
    try:
        _ensure_density_table(conn)
        rows = dict_rows(conn.execute("SELECT * FROM meal_pulses ORDER BY id DESC LIMIT 30").fetchall())
        enriched = [_enrich_pulse(conn, r) for r in rows]
        venues: dict[str, dict[str, Any]] = {}
        for r in enriched:
            if r["venue"] not in venues:
                venues[r["venue"]] = r
        return {"venues": list(venues.values()), "history": enriched[:15]}
    finally:
        conn.close()


@router.post("/api/yogunluk/video")
async def api_yogunluk_video(
    video: UploadFile = File(...),
    venue: str = Form("Main Dining Hall"),
    max_frames: int = Form(MAX_VIDEO_FRAMES),
):
    """Upload a short video -> extract keyframes via ffmpeg -> compute crowd density with Qwen4-35B-A3B Vision."""
    raw, ext = await _read_video_upload(video)
    clamped_frames = max(1, min(6, int(max_frames)))
    jpeg_frames, duration_sec = await asyncio.to_thread(_extract_keyframes_sync, raw, ext, clamped_frames)

    parsed, ms, model_used = await _analyze_density_qwen(
        jpeg_frames,
        venue=venue,
        media_type="video",
        duration_sec=duration_sec,
    )
    metrics = _normalize_density_result(parsed)
    pulse = _persist_density_pulse(
        venue=venue,
        metrics=metrics,
        media_type="video",
        frames_analyzed=len(jpeg_frames),
        duration_sec=duration_sec,
        model_used=model_used,
    )
    return {
        "pulse": pulse,
        "model": model_used,
        "frames_analyzed": len(jpeg_frames),
        "duration_sec": duration_sec,
        "latency_ms": ms,
        "privacy_note": "Video yalnızca geçici bellekte işlendi ve kare çıkarımı sonrası hemen silindi.",
    }


@router.post("/api/yogunluk/snap")
@router.post("/api/meal/snap", include_in_schema=False)
async def api_yogunluk_snap(
    image: UploadFile = File(...),
    venue: str = Form("Main Dining Hall"),
):
    """Single-frame photo fallback -> compute crowd density with Qwen4-35B-A3B Vision (or Gemini fallback)."""
    raw = await read_image_upload(image)
    jpeg_frame = await asyncio.to_thread(resize_image_bytes, raw, 448, 80)
    parsed, ms, model_used = await _analyze_density_qwen([jpeg_frame], venue=venue, media_type="image")
    metrics = _normalize_density_result(parsed)
    pulse = _persist_density_pulse(
        venue=venue,
        metrics=metrics,
        media_type="image",
        frames_analyzed=1,
        duration_sec=None,
        model_used=model_used,
    )
    return {
        "pulse": pulse,
        "model": model_used,
        "frames_analyzed": 1,
        "latency_ms": ms,
        "privacy_note": "Fotoğraf yalnızca bellekte işlendi ve hemen silindi.",
    }
