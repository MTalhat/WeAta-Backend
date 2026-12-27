from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from db import dict_row, dict_rows, get_conn, iso_now, iso_offset
from llm import analyze_meal_line

router = APIRouter(tags=["Meal Queue"])


@router.get("/api/meal")
def api_list_meal():
    conn = get_conn()
    try:
        rows = dict_rows(conn.execute("SELECT * FROM meal_pulses ORDER BY id DESC LIMIT 30").fetchall())
        venues: dict[str, dict[str, Any]] = {}
        for r in rows:
            if r["venue"] not in venues:
                venues[r["venue"]] = r
        return {"venues": list(venues.values()), "history": rows[:15]}
    finally:
        conn.close()


@router.post("/api/meal/snap")
async def api_meal_snap(image: UploadFile = File(...), venue: str = Form("Main Dining Hall")):
    raw = await image.read()
    if not raw:
        raise HTTPException(400, "Empty image upload.")
    # Raw photo stays in RAM only — NEVER written to disk!
    parsed, ms = await analyze_meal_line(raw, venue)
    est_people = max(0, int(parsed.get("est_people") or 0))
    est_wait = max(0, int(parsed.get("est_wait_min") or max(1, est_people // 3)))
    crowd = parsed.get("crowd_level") if parsed.get("crowd_level") in ("low", "medium", "high") else ("low" if est_wait <= 4 else "medium" if est_wait <= 10 else "high")
    note = str(parsed.get("note") or "Queue pulse updated locally.")[:180]
    conn = get_conn()
    try:
        cur = conn.execute(
            "INSERT INTO meal_pulses (venue, est_people, est_wait_min, crowd_level, note, created_at, expires_at) VALUES (?,?,?,?,?,?,?)",
            (venue, est_people, est_wait, crowd, note, iso_now(), iso_offset(minutes=45)),
        )
        conn.commit()
        return {
            "pulse": dict_row(conn.execute("SELECT * FROM meal_pulses WHERE id=?", (cur.lastrowid,)).fetchone()),
            "latency_ms": ms,
            "privacy_note": "Photo processed in memory and deleted immediately.",
        }
    finally:
        conn.close()
