from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import time
from typing import Any

import httpx
from PIL import Image, ImageOps

LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "http://127.0.0.1:8081/v1")
LLM_MODEL = os.environ.get("LLM_MODEL", "Qwen4-35B-A3B")
LLM_TIMEOUT = float(os.environ.get("LLM_TIMEOUT", "120"))

# Single lock protects llama-server -np 1 slot from concurrent collisions
_llm_lock = asyncio.Lock()
_queue_waiters = 0
_active_task: str | None = None
_last_latency_ms: int | None = None


def get_ai_status() -> dict[str, Any]:
    return {
        "model": LLM_MODEL,
        "endpoint": LLM_BASE_URL,
        "busy": _llm_lock.locked(),
        "active_task": _active_task,
        "queued": _queue_waiters,
        "last_latency_ms": _last_latency_ms,
    }


async def check_llm_health() -> bool:
    base = LLM_BASE_URL.rstrip("/")
    if base.endswith("/v1"):
        health_url = base[:-3] + "/health"
    else:
        health_url = base + "/health"
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            r = await client.get(health_url)
            return r.status_code == 200
    except Exception:
        return False


def resize_image_bytes(raw_bytes: bytes, max_side: int = 768, quality: int = 82) -> bytes:
    """Resize uploaded phone photos to keep CPU mmproj vision encoding fast."""
    img = Image.open(io.BytesIO(raw_bytes))
    img = ImageOps.exif_transpose(img)
    if img.mode != "RGB":
        img = img.convert("RGB")
    w, h = img.size
    if max(w, h) > max_side:
        scale = max_side / float(max(w, h))
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=quality, optimize=True)
    return out.getvalue()


def bytes_to_data_url(jpeg_bytes: bytes) -> str:
    b64 = base64.b64encode(jpeg_bytes).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if match:
        candidate = match.group(0)
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except Exception:
            # Strip trailing commas before closing braces/brackets
            candidate = re.sub(r",\s*([}\]])", r"\1", candidate)
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
    raise ValueError(f"Could not parse JSON from model output: {text[:240]}")


async def _chat(
    messages: list[dict[str, Any]],
    task_name: str,
    temperature: float = 0.15,
    max_tokens: int = 450,
    enable_thinking: bool = False,
) -> tuple[str, int]:
    global _queue_waiters, _active_task, _last_latency_ms
    _queue_waiters += 1
    try:
        async with _llm_lock:
            _queue_waiters = max(0, _queue_waiters - 1)
            _active_task = task_name
            t0 = time.perf_counter()
            payload: dict[str, Any] = {
                "model": LLM_MODEL,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "chat_template_kwargs": {"enable_thinking": enable_thinking},
            }
            async with httpx.AsyncClient(timeout=LLM_TIMEOUT) as client:
                r = await client.post(f"{LLM_BASE_URL.rstrip('/')}/chat/completions", json=payload)
                r.raise_for_status()
                body = r.json()
            latency_ms = int((time.perf_counter() - t0) * 1000)
            _last_latency_ms = latency_ms
            content = body["choices"][0]["message"].get("content", "") or ""
            return content.strip(), latency_ms
    finally:
        if _active_task == task_name:
            _active_task = None
        if _queue_waiters > 0 and not _llm_lock.locked():
            _queue_waiters = 0


async def analyze_snap(image_bytes: bytes, note: str = "") -> tuple[dict[str, Any], int]:
    """Universal VLM router: classify any campus photo into meal, lost_found, or complaint."""
    resized = resize_image_bytes(image_bytes, max_side=768)
    data_url = bytes_to_data_url(resized)
    prompt = (
        "Classify this campus photo into EXACTLY one route:\n"
        "- 'meal': cafeteria/dining queue, people waiting in line, crowded food hall\n"
        "- 'lost_found': a found personal object (ID card, student card, bank card, passport, charger, mouse, bottle, keys, glasses, laptop, bag)\n"
        "- 'complaint': maintenance issue, broken fixture, spill, icy stairs, pothole, hazard, blocked ramp, flickering light\n\n"
        f"Optional user note: {note or '(none)'}\n\n"
        "Respond with valid JSON ONLY (no markdown fences) with these keys:\n"
        "{\n"
        '  "route": "meal" | "lost_found" | "complaint",\n'
        '  "venue": "Main Dining Hall | Engineering Cafe | North Bistro (for meal)",\n'
        '  "est_people": integer (for meal, else 0),\n'
        '  "est_wait_min": integer (for meal, else 0),\n'
        '  "crowd_level": "low" | "medium" | "high",\n'
        '  "category": "id_card|bank_card|passport|charger|mouse|bottle|electronics|keys|other|facility|accessibility|it|safety|cleanliness",\n'
        '  "is_sensitive": true/false (TRUE if photo contains student ID, passport, license, bank card, or personal ID numbers/faces on a card),\n'
        '  "title": "short safe public title WITHOUT any person name or ID number",\n'
        '  "description": "short safe public description WITHOUT any person name or ID number",\n'
        '  "private_owner_name": "name printed on ID card if sensitive, else null",\n'
        '  "private_id_last4": "last 4 digits of ID/card if visible and sensitive, else null",\n'
        '  "severity": integer 1-4 (for complaint, else 1),\n'
        '  "suggested_team": "team name for complaint, else null"\n'
        "}"
    )
    text, ms = await _chat(
        [
            {"role": "system", "content": "You are a campus vision router. Output strict valid JSON only. Never leak personal names or ID numbers inside public title or description."},
            {"role": "user", "content": [{"type": "image_url", "image_url": {"url": data_url}}, {"type": "text", "text": prompt}]},
        ],
        task_name="universal_snap",
        max_tokens=420,
    )
    return extract_json(text), ms


async def analyze_meal_line(image_bytes: bytes, venue: str) -> tuple[dict[str, Any], int]:
    resized = resize_image_bytes(image_bytes, max_side=768)
    data_url = bytes_to_data_url(resized)
    prompt = (
        f"Estimate the queue/crowd size in this photo for '{venue}'. "
        "Do NOT identify any faces or individuals. Return valid JSON ONLY:\n"
        '{"est_people": int, "est_wait_min": int, "crowd_level": "low"|"medium"|"high", "note": "brief 1-sentence anonymous queue summary"}'
    )
    text, ms = await _chat(
        [
            {"role": "system", "content": "Return strict valid JSON only. Never describe faces or identify people."},
            {"role": "user", "content": [{"type": "image_url", "image_url": {"url": data_url}}, {"type": "text", "text": prompt}]},
        ],
        task_name="meal_snap",
        max_tokens=200,
    )
    return extract_json(text), ms


async def analyze_found_item(image_bytes: bytes, hint: str = "") -> tuple[dict[str, Any], int]:
    resized = resize_image_bytes(image_bytes, max_side=768)
    data_url = bytes_to_data_url(resized)
    prompt = (
        "Inspect this found campus item photo.\n"
        "PRIVACY RULE: If it is an ID card, student card, passport, driver license, debit/credit card, or contains personal name/ID numbers, "
        "set is_sensitive=true, put the detected owner name in private_owner_name and last 4 digits of ID/card in private_id_last4, "
        "and keep public_title and public_description completely free of ANY name, face details, or numbers.\n"
        "If it is a safe object (charger, mouse, water bottle, umbrella, keys, notebook, jacket), set is_sensitive=false.\n"
        f"Finder hint: {hint or '(none)'}\n\n"
        "Return valid JSON ONLY:\n"
        '{"category": "id_card|bank_card|passport|charger|mouse|bottle|electronics|keys|other", '
        '"is_sensitive": bool, '
        '"public_title": "safe short title", '
        '"public_description": "safe short description", '
        '"private_owner_name": "string or null", '
        '"private_id_last4": "4 digits or null"}'
    )
    text, ms = await _chat(
        [
            {"role": "system", "content": "You are a privacy-first campus Lost & Found vision classifier. Output strict valid JSON only."},
            {"role": "user", "content": [{"type": "image_url", "image_url": {"url": data_url}}, {"type": "text", "text": prompt}]},
        ],
        task_name="lost_found_vlm",
        max_tokens=300,
    )
    return extract_json(text), ms


async def analyze_complaint(image_bytes: bytes | None, note: str, building: str) -> tuple[dict[str, Any], int]:
    user_content: list[dict[str, Any]] = []
    if image_bytes:
        resized = resize_image_bytes(image_bytes, max_side=768)
        user_content.append({"type": "image_url", "image_url": {"url": bytes_to_data_url(resized)}})
    user_content.append(
        {
            "type": "text",
            "text": (
                f"Classify this campus issue/complaint at {building}.\n"
                f"Student note: {note or '(none)'}\n"
                "Return valid JSON ONLY:\n"
                '{"title": "short 4-7 word issue title", '
                '"category": "facility|accessibility|it|safety|cleanliness|other", '
                '"severity": 1-4 (4=urgent safety/accessibility), '
                '"summary": "1 concise sentence for facilities staff", '
                '"suggested_team": "e.g. Electrical & Maintenance / Grounds / Campus IT / Facilities Urgent"}'
            ),
        }
    )
    text, ms = await _chat(
        [
            {"role": "system", "content": "You triage campus maintenance and safety reports into strict valid JSON only."},
            {"role": "user", "content": user_content},
        ],
        task_name="complaint_vlm",
        max_tokens=260,
    )
    return extract_json(text), ms


async def answer_rag(question: str, context: str) -> tuple[str, int]:
    prompt = (
        "Answer the student's campus question using ONLY the live campus data below.\n"
        "Strict privacy rule: never invent or reveal private owner names or ID numbers for sensitive/redacted items—tell the student to use Lost & Found 'Verify Match' instead.\n"
        "Be concise, practical, and direct (bullet points welcome, max ~120 words).\n\n"
        f"LIVE CAMPUS DATA:\n{context}\n\n"
        f"QUESTION: {question}"
    )
    return await _chat(
        [
            {"role": "system", "content": "You are CampusBrain, a fast local campus assistant running on-device."},
            {"role": "user", "content": prompt},
        ],
        task_name="rag_ask",
        temperature=0.2,
        max_tokens=360,
    )


async def generate_ops_briefing(context: str) -> tuple[str, int]:
    prompt = (
        "Write a crisp Dean & Campus Operations briefing based on these live tickets and crowd metrics.\n"
        "Highlight: (1) urgent/accessibility items first, (2) recommended crew dispatch, (3) current dining bottlenecks.\n"
        "Keep it under 110 words.\n\n"
        f"{context}"
    )
    return await _chat(
        [
            {"role": "system", "content": "You are a campus operations coordinator writing an executive dispatch summary."},
            {"role": "user", "content": prompt},
        ],
        task_name="ops_briefing",
        temperature=0.2,
        max_tokens=300,
    )


async def generate_study_plan(question: str, context: str) -> tuple[str, int]:
    prompt = (
        "You are a practical university Study Assistant helping a student plan for upcoming finals.\n"
        "Use their EXACT exam dates, confidence ratings, weekly study hours, and focus/distraction metrics below.\n"
        "Give a clear priority order, explain why (urgency vs low confidence vs low hours), and suggest specific next Pomodoro blocks (25m or 50m) plus 1 concrete focus tip if distractions are high.\n"
        "Keep it crisp and actionable (max ~180 words).\n\n"
        f"STUDENT STUDY DATA:\n{context}\n\n"
        f"STUDENT QUESTION: {question}"
    )
    return await _chat(
        [
            {"role": "system", "content": "You are a sharp, encouraging academic study planner running locally on the student's laptop."},
            {"role": "user", "content": prompt},
        ],
        task_name="study_plan",
        temperature=0.3,
        max_tokens=450,
    )
