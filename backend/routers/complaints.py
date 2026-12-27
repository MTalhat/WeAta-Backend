from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from db import dict_row, dict_rows, get_conn, iso_now
from helpers import make_cluster_id, read_image_upload, save_safe_image
from llm import analyze_complaint, generate_ops_briefing

router = APIRouter(tags=["Complaints & Ops"])


class ComplaintPatchBody(BaseModel):
    status: str


@router.get("/api/complaints")
def api_list_complaints():
    conn = get_conn()
    try:
        rows = dict_rows(conn.execute("SELECT * FROM complaints ORDER BY CASE status WHEN 'open' THEN 0 WHEN 'assigned' THEN 1 ELSE 2 END, severity DESC, report_count DESC, id DESC").fetchall())
        return {"complaints": rows}
    finally:
        conn.close()


@router.delete("/api/complaints/{complaint_id}")
def api_delete_complaint(complaint_id: int):
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM complaints WHERE id=?", (complaint_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(404, "Complaint not found")
        return {"ok": True}
    finally:
        conn.close()


@router.post("/api/complaints/snap")
async def api_complaint_snap(
    image: UploadFile | None = File(None),
    note: str = Form(""),
    building: str = Form("Engineering Hall"),
    location_text: str = Form("Main Corridor"),
):
    raw = await read_image_upload(image) if image else None
    if not raw and not note.strip():
        raise HTTPException(400, "Provide a photo or a short description.")
    parsed, ms = await analyze_complaint(raw, note, building)
    title = (parsed.get("title") or note or "Campus Issue")[:90]
    cat = (parsed.get("category") or "facility").lower()
    sev = max(1, min(4, int(parsed.get("severity") or 2)))
    summary = (parsed.get("summary") or note or "Submitted for review.")[:220]
    team = (parsed.get("suggested_team") or "Campus Facilities")[:60]

    cluster = make_cluster_id(building, cat, title)
    conn = get_conn()
    try:
        existing = conn.execute(
            "SELECT * FROM complaints WHERE cluster_id=? AND status != 'resolved' ORDER BY id DESC LIMIT 1",
            (cluster,),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE complaints SET report_count=report_count+1, severity=MAX(severity, ?) WHERE id=?",
                (sev, existing["id"]),
            )
            conn.commit()
            return {"deduplicated": True, "latency_ms": ms, "complaint": dict_row(conn.execute("SELECT * FROM complaints WHERE id=?", (existing["id"],)).fetchone())}
        img_path = save_safe_image(raw, "cmp") if raw else None
        cur = conn.execute(
            """
            INSERT INTO complaints (title, category, severity, summary, suggested_team, image_path, building, location_text, cluster_id, report_count, status, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,1,'open',?)
            """,
            (title, cat, sev, summary, team, img_path, building, location_text, cluster, iso_now()),
        )
        conn.commit()
        return {"deduplicated": False, "latency_ms": ms, "complaint": dict_row(conn.execute("SELECT * FROM complaints WHERE id=?", (cur.lastrowid,)).fetchone())}
    finally:
        conn.close()


@router.post("/api/complaints/{complaint_id}/upvote")
def api_complaint_upvote(complaint_id: int):
    conn = get_conn()
    try:
        conn.execute("UPDATE complaints SET report_count=report_count+1 WHERE id=?", (complaint_id,))
        conn.commit()
        return {"complaint": dict_row(conn.execute("SELECT * FROM complaints WHERE id=?", (complaint_id,)).fetchone())}
    finally:
        conn.close()


@router.patch("/api/complaints/{complaint_id}")
def api_complaint_patch(complaint_id: int, body: ComplaintPatchBody):
    if body.status not in ("open", "assigned", "resolved"):
        raise HTTPException(400, "Invalid status")
    conn = get_conn()
    try:
        conn.execute("UPDATE complaints SET status=? WHERE id=?", (body.status, complaint_id))
        conn.commit()
        return {"complaint": dict_row(conn.execute("SELECT * FROM complaints WHERE id=?", (complaint_id,)).fetchone())}
    finally:
        conn.close()


@router.post("/api/complaints/briefing")
async def api_complaints_briefing():
    conn = get_conn()
    try:
        complaints = dict_rows(conn.execute("SELECT * FROM complaints ORDER BY severity DESC, report_count DESC").fetchall())
        meals = dict_rows(conn.execute("SELECT venue, est_people, est_wait_min, crowd_level FROM meal_pulses ORDER BY id DESC LIMIT 3").fetchall())
        ctx = "OPEN TICKETS:\n" + "\n".join(
            f"- [{c['status'].upper()} | Sev {c['severity']}/4 | {c['report_count']} reports] {c['title']} @ {c['building']} ({c['location_text']}) -> Team: {c['suggested_team']}"
            for c in complaints
        )
        ctx += "\n\nDINING:\n" + "\n".join(f"- {m['venue']}: ~{m['est_wait_min']}m wait ({m['crowd_level']})" for m in meals)
    finally:
        conn.close()
    text, ms = await generate_ops_briefing(ctx)
    return {"briefing": text, "latency_ms": ms}
