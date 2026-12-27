from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import time
from collections.abc import AsyncIterator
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
    acquired = False
    try:
        async with _llm_lock:
            acquired = True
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
        if not acquired:
            _queue_waiters = max(0, _queue_waiters - 1)
        if _active_task == task_name:
            _active_task = None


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


FINALS_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_my_courses",
            "description": "Return the student's active semester courses (code and name) to filter faculty-wide schedules.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_existing_finals",
            "description": "Return exams already saved in the student's finals calendar to avoid duplicates.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_final_exam",
            "description": "Add or update one final exam in the student's calendar.",
            "parameters": {
                "type": "object",
                "properties": {
                    "course": {"type": "string", "description": "Course code and/or name, e.g. 'MBM203 Veri Yapıları ve Algoritmalar'"},
                    "exam_date": {"type": "string", "description": "ISO date YYYY-MM-DD"},
                    "exam_time": {"type": "string", "description": "24h time HH:MM"},
                    "location": {"type": "string", "description": "Room/hall if given, else empty string"},
                    "notes": {"type": "string", "description": "Extra note like section/group/exam duration"},
                    "difficulty": {"type": "integer", "minimum": 1, "maximum": 5},
                },
                "required": ["course", "exam_date", "exam_time"],
            },
        },
    },
]


async def _chat_raw(
    messages: list[dict[str, Any]],
    task_name: str,
    tools: list[dict[str, Any]] | None = None,
    temperature: float = 0.1,
    max_tokens: int = 3072,
) -> tuple[dict[str, Any], int]:
    global _queue_waiters, _active_task, _last_latency_ms
    _queue_waiters += 1
    acquired = False
    try:
        async with _llm_lock:
            acquired = True
            _queue_waiters = max(0, _queue_waiters - 1)
            _active_task = task_name
            t0 = time.perf_counter()
            payload: dict[str, Any] = {
                "model": LLM_MODEL,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "chat_template_kwargs": {"enable_thinking": False},
            }
            if tools:
                payload["tools"] = tools
                payload["tool_choice"] = "auto"
            async with httpx.AsyncClient(timeout=LLM_TIMEOUT) as client:
                r = await client.post(f"{LLM_BASE_URL.rstrip('/')}/chat/completions", json=payload)
                r.raise_for_status()
                body = r.json()
            latency_ms = int((time.perf_counter() - t0) * 1000)
            _last_latency_ms = latency_ms
            return body["choices"][0]["message"], latency_ms
    finally:
        if not acquired:
            _queue_waiters = max(0, _queue_waiters - 1)
        if _active_task == task_name:
            _active_task = None


async def _stream_chat(
    messages: list[dict[str, Any]],
    task_name: str,
    temperature: float = 0.25,
    max_tokens: int = 450,
) -> AsyncIterator[str]:
    """Stream SSE text deltas directly from llama-server under the single -np 1 lock."""
    global _queue_waiters, _active_task, _last_latency_ms
    _queue_waiters += 1
    acquired = False
    try:
        async with _llm_lock:
            acquired = True
            _queue_waiters = max(0, _queue_waiters - 1)
            _active_task = task_name
            t0 = time.perf_counter()
            payload: dict[str, Any] = {
                "model": LLM_MODEL,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": True,
                "chat_template_kwargs": {"enable_thinking": False},
            }
            async with httpx.AsyncClient(timeout=LLM_TIMEOUT) as client:
                async with client.stream("POST", f"{LLM_BASE_URL.rstrip('/')}/chat/completions", json=payload) as r:
                    r.raise_for_status()
                    async for line in r.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data)
                            delta = chunk["choices"][0].get("delta", {}).get("content")
                            if delta:
                                yield delta
                        except Exception:
                            continue
            _last_latency_ms = int((time.perf_counter() - t0) * 1000)
    finally:
        if not acquired:
            _queue_waiters = max(0, _queue_waiters - 1)
        if _active_task == task_name:
            _active_task = None


async def stream_rag(question: str, context: str) -> AsyncIterator[str]:
    prompt = (
        "Answer the student's campus question using ONLY the live campus data below.\n"
        "Strict privacy rule: never invent or reveal private owner names or ID numbers for sensitive/redacted items—tell the student to use Lost & Found 'Verify Match' instead.\n"
        "Be concise, practical, and direct (bullet points welcome, max ~120 words).\n\n"
        f"LIVE CAMPUS DATA:\n{context}\n\n"
        f"QUESTION: {question}"
    )
    async for tok in _stream_chat(
        [
            {"role": "system", "content": "You are CampusBrain, a fast local campus assistant running on-device."},
            {"role": "user", "content": prompt},
        ],
        task_name="rag_stream",
        temperature=0.2,
        max_tokens=360,
    ):
        yield tok


async def stream_study_plan(question: str, context: str) -> AsyncIterator[str]:
    prompt = (
        "You are a practical university Study Assistant helping a student plan for upcoming finals.\n"
        "Use their EXACT exam dates, confidence ratings, weekly study hours, and focus/distraction metrics below.\n"
        "Give a clear priority order, explain why (urgency vs low confidence vs low hours), and suggest specific next Pomodoro blocks (25m or 50m) plus 1 concrete focus tip if distractions are high.\n"
        "Keep it crisp and actionable (max ~180 words).\n\n"
        f"STUDENT STUDY DATA:\n{context}\n\n"
        f"STUDENT QUESTION: {question}"
    )
    async for tok in _stream_chat(
        [
            {"role": "system", "content": "You are a sharp, encouraging academic study planner running locally on the student's laptop."},
            {"role": "user", "content": prompt},
        ],
        task_name="study_plan_stream",
        temperature=0.3,
        max_tokens=450,
    ):
        yield tok


async def run_finals_single_shot(
    tool_executor,
    extracted_text: str | None = None,
    image_bytes: bytes | None = None,
    filter_active_semester: bool = True,
    active_courses_hint: list[str] | None = None,
    default_year: int = 2027,
) -> tuple[str, list[dict[str, Any]], int]:
    """Single-shot structured extraction (1 LLM call instead of a 3-round tool loop)."""
    filter_rule = (
        f"ONLY include exams matching the student's active semester courses: {', '.join(active_courses_hint or [])}. Skip all other courses."
        if (filter_active_semester and active_courses_hint)
        else "Include ALL final exams visible in the schedule."
    )
    sys_prompt = (
        "Extract final exams as STRICT valid JSON ONLY (no markdown fences, no commentary).\n"
        f"- {filter_rule}\n"
        f"- Convert dates like '12.01.2027', '12 Ocak', or '12/01' to ISO YYYY-MM-DD (default year: {default_year}).\n"
        "- Convert times to 24h HH:MM (default '09:00' if missing).\n"
        'Schema: {"finals": [{"course": "CODE Name", "exam_date": "YYYY-MM-DD", "exam_time": "HH:MM", "location": "", "notes": "", "difficulty": 3}]}'
    )

    user_content: Any
    if image_bytes:
        resized = resize_image_bytes(image_bytes, max_side=1024, quality=88)
        user_content = [
            {"type": "image_url", "image_url": {"url": bytes_to_data_url(resized)}},
            {"type": "text", "text": "Extract all matching final exams from this screenshot as JSON."},
        ]
    else:
        user_content = f"Extract all matching final exams from this table as JSON:\n\n{extracted_text or ''}"

    raw_text, ms = await _chat(
        [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_content},
        ],
        task_name="finals_import_fast",
        temperature=0.05,
        max_tokens=2048,
    )
    data = extract_json(raw_text)
    exams = data.get("finals") or data.get("exams") or []
    tool_log: list[dict[str, Any]] = []
    for ex in exams:
        if isinstance(ex, dict) and ex.get("course") and ex.get("exam_date"):
            res = tool_executor("add_final_exam", ex)
            tool_log.append({"tool": "add_final_exam", "args": ex, "result": res})
    summary = f"Extracted {len(tool_log)} matching exam(s) via single-shot Qwen4 call."
    return summary, tool_log, ms
