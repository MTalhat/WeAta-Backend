from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import threading
import os
import re
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageOps


class LLMUnavailableError(Exception):
    """Public error with a safe description, never a provider response."""

    def __init__(self, message="Yapay zekâ bağlı değil", *, allow_fallback=True):
        super().__init__(message)
        self.allow_fallback = allow_fallback


class LLMBudgetError(LLMUnavailableError):
    """The next generation cannot fit within this process's remaining budget."""

    def __init__(self):
        super().__init__("Yapay zekâ harcama sınırı doldu.", allow_fallback=False)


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
            # Process credentials and spending caps must never come from a file.
            if key and key.upper() not in {"OPENROUTER_API_KEY", "LLM_BUDGET_USD"}:
                os.environ.setdefault(key, val)
    except OSError:
        pass


load_backend_env()

_ENDPOINT = "https://openrouter.ai/api/v1"
LLM_BASE_URL = _ENDPOINT
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "120"))
_EMBER = "meta/muse-ember-1.1"
_GLIMMER = "meta/muse-glimmer-1.5"
_QWEN = "qwen/qwen4-35b-a3b"
_DEFAULTS = {"chat": _EMBER, "background": _GLIMMER, "vision": _QWEN, "fallback": _QWEN}
# Maximum USD per million input/output tokens for routing and in-flight reservations.
_PRICES = {
    _EMBER: {"prompt": 0.15, "completion": 0.75},
    _GLIMMER: {"prompt": 0.60, "completion": 2.40},
    _QWEN: {"prompt": 0.05, "completion": 0.35},
}


def model_for(role: str) -> str:
    if role not in _DEFAULTS:
        raise ValueError("Unknown model role")
    return os.getenv(f"LLM_ROLE_{role.upper()}", "").strip() or _DEFAULTS[role]


LLM_MODEL = model_for("chat")


def roles_configured() -> bool:
    """Preserve pre-existing provider preferences when no roles were explicitly configured."""
    return any(os.getenv(f"LLM_ROLE_{role.upper()}", "").strip() for role in _DEFAULTS)


def _api_key() -> str:
    return os.getenv("OPENROUTER_API_KEY", "").strip()


def _limit() -> float:
    try:
        value = float(os.getenv("LLM_BUDGET_USD", "1"))
    except ValueError:
        return 0.0
    return value if math.isfinite(value) and value >= 0 else 0.0


# Only the server launcher may enable this. No request or environment switch.
DEMO_UNCAPPED_CHAT = False
_chat_task: ContextVar[asyncio.Task | None] = ContextVar("chat_task", default=None)


@contextmanager
def chat_session() -> Iterator[None]:
    """Scope the demo exemption to the current task, including nested calls."""
    if not DEMO_UNCAPPED_CHAT:
        yield
        return
    token = _chat_task.set(asyncio.current_task())
    try:
        yield
    finally:
        _chat_task.reset(token)


class _Meter:
    """Reserve before dispatch so even concurrent turns share one process budget."""

    def __init__(self):
        self.lock = threading.Lock()
        self.slots = asyncio.Semaphore(4)
        self.queued = self.running = 0
        self.cost = self.reserved = self.rejected_estimate = 0.0
        self.demo_cost = self.demo_reserved = 0.0
        self.last_ms = None
        self.auth_failed = False
        self.health = False
        self.checked_at = 0.0
        self.models = {
            model: {"calls": 0, "success": 0, "latency_ms": [], "cost": 0.0, "unpriced": 0}
            for model in _PRICES
        }

    def _quota_used(self):
        return round(self.cost - self.demo_cost + self.reserved - self.demo_reserved, 9)

    def budget_exhausted(self):
        # A positive remainder can still be too small. Recheck when pending calls settle.
        with self.lock:
            used = self._quota_used()
            limit = _limit()
            return used >= limit or round(used + self.rejected_estimate, 9) > limit

    def check_budget(self, estimate) -> bool:
        if self.auth_failed:
            raise LLMUnavailableError("Yapay zekâ bağlı değil", allow_fallback=False)
        # ContextVar values propagate to new tasks. The task identity must also match.
        if DEMO_UNCAPPED_CHAT and _chat_task.get() is not None and _chat_task.get() is asyncio.current_task():
            return True
        if round(self._quota_used() + estimate, 9) > _limit():
            self.rejected_estimate = estimate
            raise LLMBudgetError()
        return False

    def reserve(self, model, estimate):
        with self.lock:
            demo = self.check_budget(estimate)
            if demo:
                self.demo_reserved = round(self.demo_reserved + estimate, 9)
            else:
                self.rejected_estimate = 0.0
            self.reserved = round(self.reserved + estimate, 9)
            self.models[model]["calls"] += 1
            return demo

    def finish(self, model, estimate, cost, success, elapsed, *, demo):
        with self.lock:
            record = self.models[model]
            record["success"] += int(success)
            record["latency_ms"].append(elapsed)
            self.last_ms = elapsed
            if cost is None:
                # No receipt after dispatch, e.g. a timeout. Keep the reservation.
                record["unpriced"] += 1
                return
            if demo:
                self.demo_reserved = round(self.demo_reserved - estimate, 9)
                self.demo_cost = round(self.demo_cost + cost, 9)
            self.reserved = round(self.reserved - estimate, 9)
            self.cost = round(self.cost + cost, 9)
            record["cost"] = round(record["cost"] + cost, 9)


_meter = _Meter()


def usage_snapshot() -> dict[str, Any]:
    with _meter.lock:
        return {
            "calls": sum(row["calls"] for row in _meter.models.values()),
            "cost": _meter.cost, "reserved": _meter.reserved, "limit": _limit(),
            "unpriced": sum(row["unpriced"] for row in _meter.models.values()),
            "models": {name: {**row, "latency_ms": list(row["latency_ms"])}
                       for name, row in _meter.models.items()},
        }


def get_ai_status() -> dict[str, Any]:
    model = model_for("chat")
    return {
        "model": model if model in _PRICES else None,
        "endpoint": _ENDPOINT,
        "busy": _meter.running > 0,
        "active_task": "OpenRouter" if _meter.running else None,
        "queued": _meter.queued,
        "last_latency_ms": _meter.last_ms,
        "usage": usage_snapshot(),
        "budget_exhausted": not DEMO_UNCAPPED_CHAT and _meter.budget_exhausted(),
    }


def _credentials() -> str:
    key = _api_key()
    if not key or LLM_BASE_URL != _ENDPOINT or not key.isascii() or not key.isprintable():
        raise LLMUnavailableError("Yapay zekâ bağlı değil", allow_fallback=False)
    return key


async def check_llm_health(force: bool = False) -> bool:
    """Validate the server credential without a billable generation."""
    try:
        key = _credentials()
    except LLMUnavailableError:
        return False
    if model_for("chat") not in _PRICES or (not DEMO_UNCAPPED_CHAT and _meter.budget_exhausted()):
        return False
    if not force and (_meter.auth_failed or (0 < _meter.checked_at and time.monotonic() - _meter.checked_at < 30)):
        return _meter.health and not _meter.auth_failed
    try:
        async with httpx.AsyncClient(timeout=3.0, follow_redirects=False, trust_env=False) as client:
            response = await client.get(f"{_ENDPOINT}/key", headers={"Authorization": f"Bearer {key}"})
            _meter.auth_failed = response.status_code in (401, 403)
            _meter.health = response.status_code == 200
    except (httpx.HTTPError, ValueError, OSError):
        _meter.health = False
    _meter.checked_at = time.monotonic()
    return _meter.health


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
                raise LLMUnavailableError("Could not parse JSON from model output.") from exc
    raise LLMUnavailableError("Could not parse JSON from model output.")


def _has_image(messages):
    return any(
        isinstance(part, dict) and (part.get("type") in {"image_url", "image", "input_image"} or "image_url" in part)
        for message in messages
        if isinstance(message.get("content"), list)
        for part in message["content"]
    )


def _request(payload, key):
    model = payload.get("model")
    messages = payload.get("messages")
    maximum = payload.get("max_tokens", 2048)
    if (model not in _PRICES or not messages or type(maximum) is not int or not 1 <= maximum <= 8192
            or (_has_image(messages) and model != model_for("vision"))):
        raise LLMUnavailableError("Unsupported model request.", allow_fallback=False)
    data = {k: payload[k] for k in ("messages", "temperature", "tools", "tool_choice", "response_format")
            if k in payload}
    price = _PRICES[model]
    effort = (payload.get("reasoning") or {}).get("effort")
    if effort not in ("low", "medium", "high"):
        effort = "medium" if model == _GLIMMER else "low"
    data.update(model=model, max_tokens=maximum, provider={"data_collection": "deny", "max_price": price},
                reasoning={"enabled": False} if model == _QWEN else {"effort": effort})
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    if len(body) > 1024 * 1024 or key.encode() in body:
        raise LLMUnavailableError("Request rejected.", allow_fallback=False)
    # Outbound UTF-8 bytes plus role/template overhead bound ordinary prompt tokenization.
    size = len(body) + 1024 + 32 * (len(messages) + len(payload.get("tools") or ()))
    estimate = (size * price["prompt"] + maximum * price["completion"]) / 1_000_000
    return model, body, estimate


def _visible_message(result, model, key, tools):
    if key in json.dumps(result, ensure_ascii=False):
        raise LLMUnavailableError("Response rejected.", allow_fallback=False)
    if result.get("error") or str(result.get("model", "")).split(":", 1)[0] != model:
        raise LLMUnavailableError("Unexpected model response.")
    choice = result["choices"][0]
    message = choice["message"]
    text = message.get("content") or ""
    calls = message.get("tool_calls") or []
    if (choice.get("finish_reason") in ("length", "error", "content_filter")
            or not isinstance(text, str) or not isinstance(calls, list)
            or (calls and not tools) or (not text.strip() and not calls)):
        raise LLMUnavailableError("Missing or incomplete output.")
    return {"role": "assistant", "content": text, "tool_calls": calls}


async def _post(client, model, body, key, estimate, tools, can_retry):
    demo = _meter.reserve(model, estimate)
    started = time.perf_counter()
    cost, success = None, False
    try:
        response = await client.post(
            f"{_ENDPOINT}/chat/completions", content=body,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        )
        status = response.status_code
        if 300 <= status < 500:
            cost = 0.0
        if status in (401, 403):
            _meter.auth_failed = True
            _meter.health = False
            raise LLMUnavailableError("Yapay zekâ bağlı değil", allow_fallback=False)
        if can_retry and (status == 429 or 500 <= status <= 599):
            return None
        if status != 200:
            raise LLMUnavailableError("OpenRouter request failed.")
        result = response.json()
        charge = (result.get("usage") or {}).get("cost")
        if type(charge) not in (int, float) or not math.isfinite(charge) or charge < 0:
            raise LLMUnavailableError("Missing price receipt.", allow_fallback=False)
        cost = charge
        message = _visible_message(result, model, key, tools)
        _meter.health = success = True
        _meter.checked_at = time.monotonic()
        return message
    finally:
        _meter.finish(model, estimate, cost, success, round((time.perf_counter() - started) * 1000), demo=demo)


async def completion(payload: dict[str, Any]) -> dict[str, Any]:
    """One model, one short retry on throttling or server failure. No partial output."""
    key = _credentials()
    if _meter.auth_failed:
        raise LLMUnavailableError("Yapay zekâ bağlı değil", allow_fallback=False)
    try:
        model, body, estimate = _request(payload, key)
        # Fail before queueing or constructing a client. Reserve atomically again at dispatch.
        with _meter.lock:
            _meter.check_budget(estimate)
        _meter.queued += 1
        try:
            await _meter.slots.acquire()
        finally:
            _meter.queued -= 1
        _meter.running += 1
        try:
            async with httpx.AsyncClient(timeout=LLM_TIMEOUT, follow_redirects=False, trust_env=False) as client:
                for can_retry in (True, False):
                    result = await _post(client, model, body, key, estimate, payload.get("tools"), can_retry)
                    if result is not None:
                        return result
                    await asyncio.sleep(0.25)
        finally:
            _meter.running -= 1
            _meter.slots.release()
    except (httpx.HTTPError, OSError, KeyError, IndexError, TypeError, AttributeError, ValueError, OverflowError):
        # Never propagate provider bodies, URLs, headers or transport exception details.
        raise LLMUnavailableError("OpenRouter connection or response error.") from None
    raise LLMUnavailableError("OpenRouter request failed.")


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
    if _has_image(messages):
        role = "vision"
    primary = model_for(role)
    backup = model_for("fallback")
    models = (primary, backup) if role in ("chat", "background") and primary != backup else (primary,)
    started = time.perf_counter()
    for model in models:
        # Reasoning and visible output share the provider's completion budget.
        extra = {_EMBER: 2048, _GLIMMER: 4096}.get(model, 0)
        payload = {"model": model, "messages": messages, "temperature": temperature,
                   "max_tokens": min(8192, max_tokens + extra)}
        if tools:
            payload.update(tools=tools, tool_choice="required")
        try:
            async with asyncio.timeout(45 if role == "chat" and model == primary else LLM_TIMEOUT):
                message = await completion(payload)
            return message, int((time.perf_counter() - started) * 1000)
        except LLMUnavailableError as exc:
            if not exc.allow_fallback or model == models[-1]:
                raise
        except TimeoutError:
            if model == models[-1]:
                raise LLMUnavailableError("Response timed out.") from None
    raise LLMUnavailableError("OpenRouter request failed.")


async def _stream_chat(
    messages: list[dict[str, Any]],
    task_name: str,
    temperature: float = 0.25,
    max_tokens: int = 450,
) -> AsyncIterator[str]:
    """Release a single verified reply to the existing streaming routes."""
    text, _ = await _chat(messages, task_name, temperature=temperature, max_tokens=max_tokens)
    yield text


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
