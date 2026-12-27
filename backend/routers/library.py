from __future__ import annotations

import io
import secrets
from datetime import timedelta

import qrcode
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from db import dict_row, dict_rows, get_conn, iso_now, iso_offset, utc_now
from helpers import expire_stale_sessions, fetch_tables_with_state, parse_iso

router = APIRouter(tags=["Library & QR Tables"])


class CheckInBody(BaseModel):
    duration_min: int = Field(25, ge=5, le=120)
    course_tag: str | None = None
    collab_enabled: bool = False
    collab_note: str | None = None


class SessionActionBody(BaseModel):
    action: str  # break | resume | extend | leave | toggle_collab
    course_tag: str | None = None
    collab_enabled: bool | None = None
    collab_note: str | None = None


class DistractionBody(BaseModel):
    away_seconds: int = Field(1, ge=0, le=3600)


class CollabPingBody(BaseModel):
    from_table_id: str
    to_table_id: str
    message: str


class PingRespondBody(BaseModel):
    status: str  # accepted | declined


@router.get("/api/tables")
def api_list_tables(zone: str | None = None):
    conn = get_conn()
    try:
        items = fetch_tables_with_state(conn)
        if zone in ("library", "campus"):
            items = [t for t in items if t["zone"] == zone]
        return {"tables": items}
    finally:
        conn.close()


@router.get("/api/tables/{table_id}")
def api_get_table(table_id: str):
    conn = get_conn()
    try:
        items = fetch_tables_with_state(conn)
        found = next((t for t in items if t["id"].lower() == table_id.lower()), None)
        if not found:
            raise HTTPException(404, "Table not found")
        pings = dict_rows(
            conn.execute(
                "SELECT * FROM collab_pings WHERE to_table_id=? OR from_table_id=? ORDER BY id DESC LIMIT 10",
                (found["id"], found["id"]),
            ).fetchall()
        )
        return {"table": found, "pings": pings}
    finally:
        conn.close()


@router.post("/api/tables/{table_id}/checkin")
def api_table_checkin(table_id: str, body: CheckInBody):
    conn = get_conn()
    try:
        expire_stale_sessions(conn)
        table = conn.execute("SELECT * FROM tables WHERE UPPER(id)=UPPER(?)", (table_id,)).fetchone()
        if not table:
            raise HTTPException(404, "Table not found")
        tid = table["id"]
        # Enforce zone rule server-side: library = Pomodoro ONLY
        collab = 1 if (body.collab_enabled and table["zone"] == "campus") else 0
        collab_note = (body.collab_note or "").strip() if collab else None
        conn.execute("UPDATE table_sessions SET status='ended' WHERE table_id=? AND status IN ('focus','break')", (tid,))
        token = secrets.token_hex(8)
        cur = conn.execute(
            """
            INSERT INTO table_sessions
                (table_id, status, duration_min, started_at, ends_at, break_until, collab_enabled, course_tag, collab_note, distraction_count, away_seconds, session_token)
            VALUES (?, 'focus', ?, ?, ?, NULL, ?, ?, ?, 0, 0, ?)
            """,
            (tid, body.duration_min, iso_now(), iso_offset(minutes=body.duration_min), collab, (body.course_tag or "General Study").strip(), collab_note, token),
        )
        conn.commit()
        sess = dict_row(conn.execute("SELECT * FROM table_sessions WHERE id=?", (cur.lastrowid,)).fetchone())
        return {"table_id": tid, "zone": table["zone"], "session": {**sess, "collab_enabled": bool(collab), "minutes_left": body.duration_min, "break_minutes_left": 0}}
    finally:
        conn.close()


@router.post("/api/tables/{table_id}/action")
def api_table_action(table_id: str, body: SessionActionBody):
    conn = get_conn()
    try:
        table = conn.execute("SELECT * FROM tables WHERE UPPER(id)=UPPER(?)", (table_id,)).fetchone()
        if not table:
            raise HTTPException(404, "Table not found")
        tid = table["id"]
        sess = conn.execute(
            "SELECT * FROM table_sessions WHERE table_id=? AND status IN ('focus','break') ORDER BY id DESC LIMIT 1",
            (tid,),
        ).fetchone()
        if not sess:
            raise HTTPException(404, "No active session on this table")

        if body.action == "break":
            ends = (parse_iso(sess["ends_at"]) or utc_now()) + timedelta(minutes=10)
            conn.execute("UPDATE table_sessions SET status='break', break_until=?, ends_at=? WHERE id=?", (iso_offset(minutes=10), ends.replace(microsecond=0).isoformat(), sess["id"]))
        elif body.action == "resume":
            conn.execute("UPDATE table_sessions SET status='focus', break_until=NULL WHERE id=?", (sess["id"],))
        elif body.action == "extend":
            ends = (parse_iso(sess["ends_at"]) or utc_now()) + timedelta(minutes=25)
            conn.execute("UPDATE table_sessions SET duration_min=duration_min+25, ends_at=?, status='focus', break_until=NULL WHERE id=?", (ends.replace(microsecond=0).isoformat(), sess["id"]))
        elif body.action == "toggle_collab":
            if table["zone"] != "campus":
                raise HTTPException(400, "Collaborative mode is only available on campus-tagged tables.")
            enabled = 1 if body.collab_enabled else 0
            conn.execute(
                "UPDATE table_sessions SET collab_enabled=?, course_tag=COALESCE(?, course_tag), collab_note=? WHERE id=?",
                (enabled, body.course_tag, body.collab_note if enabled else None, sess["id"]),
            )
        elif body.action == "leave":
            started = parse_iso(sess["started_at"]) or utc_now()
            elapsed_min = max(1, int((utc_now() - started).total_seconds() // 60))
            logged_min = min(elapsed_min, sess["duration_min"])
            conn.execute("UPDATE table_sessions SET status='ended' WHERE id=?", (sess["id"],))
            if logged_min >= 1:
                score = max(40, 100 - int(sess["distraction_count"]) * 6 - int(sess["away_seconds"]) // 20)
                conn.execute(
                    """
                    INSERT INTO study_logs (course, table_id, zone, minutes, distraction_count, away_seconds, focus_score, source, logged_at)
                    VALUES (?,?,?,?,?,?,?,?,?)
                    """,
                    (sess["course_tag"] or "General Study", tid, table["zone"], logged_min, sess["distraction_count"], sess["away_seconds"], score, "pomodoro", iso_now()),
                )
        else:
            raise HTTPException(400, f"Unknown action: {body.action}")

        conn.commit()
        items = fetch_tables_with_state(conn)
        updated = next((t for t in items if t["id"] == tid), None)
        return {"table": updated}
    finally:
        conn.close()


@router.post("/api/tables/{table_id}/distraction")
def api_record_distraction(table_id: str, body: DistractionBody):
    conn = get_conn()
    try:
        sess = conn.execute(
            "SELECT id FROM table_sessions WHERE UPPER(table_id)=UPPER(?) AND status='focus' ORDER BY id DESC LIMIT 1",
            (table_id,),
        ).fetchone()
        if not sess:
            return {"recorded": False}
        conn.execute(
            "UPDATE table_sessions SET distraction_count=distraction_count+1, away_seconds=away_seconds+? WHERE id=?",
            (body.away_seconds, sess["id"]),
        )
        conn.commit()
        row = dict_row(conn.execute("SELECT distraction_count, away_seconds FROM table_sessions WHERE id=?", (sess["id"],)).fetchone())
        return {"recorded": True, **row}
    finally:
        conn.close()


@router.get("/api/collab/pings")
def api_list_pings():
    conn = get_conn()
    try:
        return {"pings": dict_rows(conn.execute("SELECT * FROM collab_pings ORDER BY id DESC LIMIT 20").fetchall())}
    finally:
        conn.close()


@router.post("/api/collab/ping")
def api_send_ping(body: CollabPingBody):
    conn = get_conn()
    try:
        target = conn.execute("SELECT * FROM tables WHERE UPPER(id)=UPPER(?)", (body.to_table_id,)).fetchone()
        if not target or target["zone"] != "campus":
            raise HTTPException(400, "Pings are only allowed on collaborative campus tables.")
        sess = conn.execute(
            "SELECT collab_enabled FROM table_sessions WHERE table_id=? AND status IN ('focus','break') ORDER BY id DESC LIMIT 1",
            (target["id"],),
        ).fetchone()
        if not sess or not sess["collab_enabled"]:
            raise HTTPException(400, "This table has not opted into collaborative mode.")
        cur = conn.execute(
            "INSERT INTO collab_pings (from_table_id, to_table_id, message, status, created_at) VALUES (?,?,?,'pending',?)",
            (body.from_table_id.upper(), target["id"], body.message.strip()[:160], iso_now()),
        )
        conn.commit()
        return {"ping": dict_row(conn.execute("SELECT * FROM collab_pings WHERE id=?", (cur.lastrowid,)).fetchone())}
    finally:
        conn.close()


@router.post("/api/collab/pings/{ping_id}/respond")
def api_respond_ping(ping_id: int, body: PingRespondBody):
    if body.status not in ("accepted", "declined"):
        raise HTTPException(400, "Invalid status")
    conn = get_conn()
    try:
        conn.execute("UPDATE collab_pings SET status=? WHERE id=?", (body.status, ping_id))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@router.get("/api/qr/{table_id}")
def api_qr_code(table_id: str, request: Request):
    conn = get_conn()
    try:
        table = conn.execute("SELECT id, zone FROM tables WHERE UPPER(id)=UPPER(?)", (table_id,)).fetchone()
        if not table:
            raise HTTPException(404, "Table not found")
        origin = str(request.base_url).rstrip("/")
        target_url = f"{origin}/t/{table['id']}?zone={table['zone']}"
        img = qrcode.make(target_url)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return Response(content=buf.getvalue(), media_type="image/png")
    finally:
        conn.close()
