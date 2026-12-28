from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import os
import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageOps


class LLMUnavailableError(Exception):
    """Raised when the local LLM server is offline, timed out, or returned invalid output."""


def load_backend_env(env_path: Path | None = None) -> None:
    """Load key=value pairs from backend/.env into os.environ without overriding existing vars."""
    path = env_path or (Path(__file__).resolve().parent / ".env")
    if not path.is_file():
        return
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                val = val[1:-1]
            if key:
                os.environ.setdefault(key, val)
    except OSError:
        pass


load_backend_env()

LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "http://127.0.0.1:8081/v1")
LLM_MODEL = os.environ.get("LLM_MODEL", "Qwen4-35B-A3B")
LLM_TIMEOUT = float(os.environ.get("LLM_TIMEOUT", "120"))

# Single lock protects llama-server -np 1 slot from concurrent collisions
_llm_lock = asyncio.Lock()
_queue_waiters = 0
_active_task: str | None = None
_last_latency_ms: int | None = None

# Cache /health probes briefly so frequent UI polls don't stall if the model restarts
_HEALTH_CACHE_TTL_SEC = 3.0
_health_cache_ok = False
_health_cache_ts = 0.0


def get_ai_status() -> dict[str, Any]:
    return {
        "model": model_for("chat"),
        "endpoint": LLM_BASE_URL,
        "busy": _llm_lock.locked(),
        "active_task": _active_task,
        "queued": _queue_waiters,
        "last_latency_ms": _last_latency_ms,
    }


async def check_llm_health(force: bool = False) -> bool:
    global _health_cache_ok, _health_cache_ts
    now = time.monotonic()
    if not force and _health_cache_ts > 0.0 and (now - _health_cache_ts) < _HEALTH_CACHE_TTL_SEC:
        return _health_cache_ok
    base = LLM_BASE_URL.rstrip("/")
    if base.endswith("/v1"):
        health_url = base[:-3] + "/health"
    else:
        health_url = base + "/health"
    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            r = await client.get(health_url)
            ok = r.status_code == 200
    except Exception:
        ok = False
    _health_cache_ok = ok
    _health_cache_ts = time.monotonic()
    return ok


def resize_image_bytes(raw_bytes: bytes, max_side: int = 512, quality: int = 80) -> bytes:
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
            try:
                data = json.loads(candidate)
                if isinstance(data, dict):
                    return data
            except Exception as exc:
                raise LLMUnavailableError(f"Could not parse JSON from model output: {text[:240]}") from exc
    raise LLMUnavailableError(f"Could not parse JSON from model output: {text[:240]}")


_ROLES = ("chat", "background", "vision", "fallback")
# The universal upload can also contain a lost ID. Classifying it is already disclosure.
_PRIVATE_PHOTOS = {"lost_found_vlm", "lost_found_vlm_structured", "universal_snap"}
_background_lock = asyncio.Lock()


def model_for(role: str) -> str:
    """Resolve the current deployment's role without changing the team default."""
    if role not in _ROLES:
        raise ValueError("Unknown model role")
    return os.getenv(f"LLM_ROLE_{role.upper()}", "").strip() or LLM_MODEL


def roles_configured() -> bool:
    return any(os.getenv(f"LLM_ROLE_{role.upper()}", "").strip() for role in _ROLES)


def lost_found_local_only() -> bool:
    return os.getenv("LLM_LOST_FOUND_VISION", "").lower().strip() not in {"1", "yes", "true", "on"}


def lost_found_model() -> str:
    return LLM_MODEL if lost_found_local_only() else model_for("vision")


def _route(messages, task_name, role):
    # Enforce the image boundary at the transport, even if the caller omitted role.
    image = any(
        isinstance(part, dict) and (part.get("type") in {"image_url", "image", "input_image"} or "image_url" in part)
        for message in messages
        if isinstance(message.get("content"), list)
        for part in message["content"]
    )
    if image or role == "vision":
        if task_name in _PRIVATE_PHOTOS:
            return "vision", (lost_found_model(),)
        return "vision", (model_for("vision"),)
    primary = model_for(role)
    backup = model_for("fallback") if role == "chat" else LLM_MODEL
    return role, (primary, backup) if primary != backup else (primary,)


def _payload(model, messages, task_name, temperature, max_tokens, enable_thinking=False):
    payload = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
    if model.startswith("meta/muse-"):
        # Reasoning and visible text share the completion budget.
        background = model.startswith("meta/muse-glimmer")
        payload["max_tokens"] = min(8192, max_tokens + (4096 if background else 2048))
        payload["reasoning"] = {"effort": "medium" if background else "low"}
    else:
        payload["chat_template_kwargs"] = {"enable_thinking": enable_thinking}
    if task_name in _PRIVATE_PHOTOS and lost_found_local_only():
        # The loopback address can also be the bridge. It rejects this field.
        payload["lost_found_local_only"] = True
    return payload


@asynccontextmanager
async def _slot(role, model, task_name):
    global _queue_waiters, _active_task, _last_latency_ms
    if role == "background" and model != LLM_MODEL and model != model_for("chat"):
        # Glimmer can be slow. Never hold the foreground slot while waiting for it.
        async with _background_lock:
            yield
        return

    _queue_waiters += 1
    try:
        await _llm_lock.acquire()
    finally:
        _queue_waiters -= 1
    _active_task = task_name
    started = time.perf_counter()
    try:
        yield
    finally:
        _last_latency_ms = int((time.perf_counter() - started) * 1000)
        _active_task = None
        _llm_lock.release()


async def _chat(
    messages: list[dict[str, Any]],
    task_name: str,
    temperature: float = 0.15,
    max_tokens: int = 450,
    enable_thinking: bool = False,
    role: str = "chat",
) -> tuple[str, int]:
    message, ms = await _chat_raw(messages, task_name, temperature=temperature, max_tokens=max_tokens,
                                  enable_thinking=enable_thinking, role=role)
    return message["content"].strip(), ms


async def analyze_snap(image_bytes: bytes, note: str = "") -> tuple[dict[str, Any], int]:
    """Universal VLM router: classify any campus photo into meal, lost_found, or complaint."""
    resized = await asyncio.to_thread(resize_image_bytes, image_bytes, max_side=448)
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
        task_name="universal_snap", role="vision",
        max_tokens=420,
    )
    return extract_json(text), ms


async def analyze_meal_line(image_bytes: bytes, venue: str) -> tuple[dict[str, Any], int]:
    resized = await asyncio.to_thread(resize_image_bytes, image_bytes, max_side=448)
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
        task_name="meal_snap", role="vision",
        max_tokens=200,
    )
    return extract_json(text), ms


async def analyze_found_item(image_bytes: bytes, hint: str = "") -> tuple[dict[str, Any], int]:
    resized = await asyncio.to_thread(resize_image_bytes, image_bytes, max_side=512)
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
        task_name="lost_found_vlm", role="vision",
        max_tokens=300,
    )
    return extract_json(text), ms


async def analyze_complaint(image_bytes: bytes | None, note: str, building: str) -> tuple[dict[str, Any], int]:
    user_content: list[dict[str, Any]] = []
    if image_bytes:
        resized = await asyncio.to_thread(resize_image_bytes, image_bytes, max_side=448)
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
        task_name="complaint_vlm", role="vision" if image_bytes else "chat",
        max_tokens=260,
    )
    return extract_json(text), ms


# TASLAK — Bircan gözden geçirecek
_CAMPUS_ROLE = "You are CampusBrain, a fast campus assistant."
# TASLAK — Bircan gözden geçirecek
_STUDY_ROLE = "You are a sharp, encouraging academic study planner."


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
            {"role": "system", "content": _CAMPUS_ROLE},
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
        "Keep it crisp and actionable (max ~130 words, concise bullets or small table).\n\n"
        f"STUDENT STUDY DATA:\n{context}\n\n"
        f"STUDENT QUESTION: {question}"
    )
    return await _chat(
        [
            {"role": "system", "content": _STUDY_ROLE},
            {"role": "user", "content": prompt},
        ],
        task_name="study_plan",
        temperature=0.3,
        max_tokens=320,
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
    *,
    enable_thinking: bool = False,
    role: str = "chat",
) -> tuple[dict[str, Any], int]:
    role, models = _route(messages, task_name, role)
    started = time.perf_counter()
    for model in models:
        payload = _payload(model, messages, task_name, temperature, max_tokens, enable_thinking)
        if tools:
            payload.update(tools=tools, tool_choice="auto")
        timeout = min(45, LLM_TIMEOUT) if role == "chat" and len(models) > 1 else LLM_TIMEOUT
        try:
            async with _slot(role, model, task_name), httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(f"{LLM_BASE_URL.rstrip('/')}/chat/completions", json=payload)
                response.raise_for_status()
                message = response.json()["choices"][0]["message"]
                text = message.get("content")
                if not (isinstance(text, str) and text.strip()) and not (tools and message.get("tool_calls")):
                    raise ValueError("Missing visible output")
                return message, int((time.perf_counter() - started) * 1000)
        except (httpx.HTTPError, KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
            if model == models[-1]:
                raise LLMUnavailableError(f"No usable response for {role}.") from exc
            logging.getLogger(__name__).warning("Switching model for %s (%s)", role, type(exc).__name__)


async def _stream_chat(
    messages: list[dict[str, Any]],
    task_name: str,
    temperature: float = 0.25,
    max_tokens: int = 450,
) -> AsyncIterator[str]:
    """Keep local streaming, but never mix an abandoned cloud response with its backup."""
    role, models = _route(messages, task_name, "chat")
    for model in models:
        payload = _payload(model, messages, task_name, temperature, max_tokens)
        payload["stream"] = True
        timeout = min(45, LLM_TIMEOUT) if len(models) > 1 else LLM_TIMEOUT
        buffered = []
        visible = False
        try:
            async with _slot(role, model, task_name), httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream("POST", f"{LLM_BASE_URL.rstrip('/')}/chat/completions", json=payload) as r:
                    r.raise_for_status()
                    async for line in r.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        chunk = json.loads(data)
                        if chunk.get("error"):
                            raise ValueError("Stream failed")
                        if not chunk.get("choices"):  # usage-only event
                            continue
                        delta = chunk["choices"][0].get("delta", {}).get("content")
                        if isinstance(delta, str) and delta:
                            visible |= bool(delta.strip())
                            if len(models) > 1:
                                buffered.append(delta)
                            else:
                                yield delta
                    else:
                        if len(models) > 1:
                            raise ValueError("Incomplete stream")
                    if not visible:
                        raise ValueError("Missing visible output")
            for part in buffered:
                yield part
            return
        except (httpx.HTTPError, KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
            if model == models[-1]:
                raise LLMUnavailableError(f"No usable stream for {role}.") from exc
            logging.getLogger(__name__).warning("Switching stream model for %s (%s)", role, type(exc).__name__)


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
            {"role": "system", "content": _CAMPUS_ROLE},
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
            {"role": "system", "content": _STUDY_ROLE},
            {"role": "user", "content": prompt},
        ],
        task_name="study_plan_stream",
        temperature=0.3,
        max_tokens=320,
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
        resized = await asyncio.to_thread(resize_image_bytes, image_bytes, max_side=768, quality=85)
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
        task_name="finals_import_fast", role="vision" if image_bytes else "chat",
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
    summary = f"Extracted {len(tool_log)} matching exam(s) via single-shot extraction."
    return summary, tool_log, ms
