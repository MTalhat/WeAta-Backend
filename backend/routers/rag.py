from __future__ import annotations

from typing import Any

import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from db import dict_rows, get_conn
from helpers import fetch_tables_with_state, public_lf_item
from llm import LLMUnavailableError, answer_rag, stream_rag

router = APIRouter(tags=["RAG (Ask Campus)"])


class RagAskBody(BaseModel):
    question: str


def _build_rag_context(conn) -> tuple[str, list[str]]:
    tables = fetch_tables_with_state(conn)
    free_lib = [t["id"] for t in tables if t["zone"] == "library" and not t["occupied"]]
    busy_lib = [
        f"{t['id']} (free in {t['session']['minutes_left']}m)"
        for t in tables if t["zone"] == "library" and t["occupied"]
    ]
    free_cmp = [t["id"] for t in tables if t["zone"] == "campus" and not t["occupied"]]
    collab_cmp = [
        f"{t['id']} ({t['session'].get('course_tag') or 'Open'} - {t['session'].get('collab_note') or 'open to collab'}, {t['session']['minutes_left']}m left)"
        for t in tables if t["zone"] == "campus" and t["occupied"] and t["session"]["collab_enabled"]
    ]

    meals = dict_rows(conn.execute("SELECT * FROM meal_pulses ORDER BY id DESC").fetchall())
    latest_meals: dict[str, dict[str, Any]] = {}
    for m in meals:
        if m["venue"] not in latest_meals:
            latest_meals[m["venue"]] = m

    lf_rows = dict_rows(conn.execute("SELECT * FROM lost_found_items WHERE status != 'returned' ORDER BY id DESC LIMIT 15").fetchall())
    safe_lf_lines = []
    for row in lf_rows:
        pub = public_lf_item(row)
        tag = "[REDACTED SENSITIVE ID - owner hidden]" if pub["is_sensitive"] else "[PUBLIC ITEM]"
        safe_lf_lines.append(f"- {tag} ({pub['entry_type'].upper()}) {pub['public_title']} @ {pub['location_text']}: {pub['public_description']} (status: {pub['status']})")

    complaints = dict_rows(conn.execute("SELECT title, category, severity, building, location_text, report_count, status FROM complaints WHERE status != 'resolved' ORDER BY severity DESC, report_count DESC LIMIT 10").fetchall())
    info = dict_rows(conn.execute("SELECT entity, hours, location, notes FROM campus_info").fetchall())

    lines = [
        "=== LIBRARY & CAMPUS TABLES ===",
        f"Free Library (Pomodoro-only) tables: {', '.join(free_lib) or 'None right now'}",
        f"Occupied Library tables: {', '.join(busy_lib) or 'None'}",
        f"Free Campus tables: {', '.join(free_cmp) or 'None right now'}",
        f"Collaborative Campus tables (opt-in active): {', '.join(collab_cmp) or 'None'}",
        "",
        "=== LIVE CAMPUS DENSITY / YOĞUNLUK ===",
        *[f"- {m['venue']}: ~{m['est_people']} people, ~{m['est_wait_min']} min wait ({m['crowd_level']}). {m.get('note') or ''}" for m in latest_meals.values()],
        "",
        "=== LOST & FOUND (PUBLIC-SAFE PROJECTION ONLY) ===",
        *(safe_lf_lines or ["- No active items"]),
        "",
        "=== ACTIVE CAMPUS COMPLAINTS / OPS ===",
        *[f"- [Sev {c['severity']}/4, {c['report_count']} reports, {c['status']}] {c['title']} ({c['building']} - {c['location_text']})" for c in complaints],
        "",
        "=== CAMPUS HOURS & SERVICES ===",
        *[f"- {i['entity']} ({i['location']}): {i['hours']} — {i['notes']}" for i in info],
    ]
    sources = ["Library/Campus QR Tables", "Canlı Yoğunluk Ölçümleri", "Lost & Found (Privacy-Safe)", "Complaints", "Campus Hours"]
    return "\n".join(lines), sources


@router.post("/api/rag/ask")
async def api_rag_ask(body: RagAskBody):
    q = body.question.strip()
    if not q:
        raise HTTPException(400, "Question cannot be empty.")
    conn = get_conn()
    try:
        context, sources = _build_rag_context(conn)
    finally:
        conn.close()
    answer, ms = await answer_rag(q, context)
    return {"answer": answer, "sources": sources, "latency_ms": ms}


@router.post("/api/rag/ask/stream")
async def api_rag_ask_stream(body: RagAskBody):
    q = body.question.strip()
    if not q:
        raise HTTPException(400, "Question cannot be empty.")
    conn = get_conn()
    try:
        context, sources = _build_rag_context(conn)
    finally:
        conn.close()

    async def gen():
        yield f"data: {json.dumps({'sources': sources}, ensure_ascii=False)}\n\n"
        try:
            async for tok in stream_rag(q, context):
                yield f"data: {json.dumps({'token': tok}, ensure_ascii=False)}\n\n"
        except LLMUnavailableError as exc:
            yield f"data: {json.dumps({'error': str(exc)}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")
