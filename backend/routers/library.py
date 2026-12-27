from __future__ import annotations

import html as html_lib
import io
import os
import secrets
import socket
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import qrcode
from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from db import dict_row, dict_rows, get_conn, iso_now, iso_offset, utc_now
from helpers import expire_stale_sessions, fetch_tables_with_state, notify_seat_watchers, parse_iso
from realtime import hub

router = APIRouter(tags=["Library & QR Tables"])


class CheckInBody(BaseModel):
    qr_code: str
    duration_min: int = Field(25, ge=5, le=120)
    course_tag: str | None = None
    owner_alias: str | None = None
    collab_enabled: bool = False
    collab_note: str | None = None


class ReclaimBody(BaseModel):
    qr_code: str
    duration_min: int = Field(25, ge=5, le=120)
    course_tag: str | None = None
    owner_alias: str | None = None
    collab_enabled: bool = False
    collab_note: str | None = None
    confirm: bool = False


class SessionActionBody(BaseModel):
    action: str  # break | resume | extend | leave | toggle_collab
    session_token: str
    course_tag: str | None = None
    collab_enabled: bool | None = None
    collab_note: str | None = None


class DistractionBody(BaseModel):
    away_seconds: int = Field(1, ge=0, le=3600)
    session_token: str


class WatchSeatBody(BaseModel):
    watcher_id: str


class CollabPingBody(BaseModel):
    from_table_id: str
    from_session_token: str
    to_table_id: str
    message: str


class PingRespondBody(BaseModel):
    status: str  # accepted | declined
    session_token: str


_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}


def _verify_token(provided: str | None, expected: str | None) -> bool:
    if not provided or not expected:
        return False
    return secrets.compare_digest(provided.strip(), expected.strip())


def _detect_lan_ip() -> str:
    """Best-effort detection of the machine's non-loopback LAN IPv4 address."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(0.5)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127.") and ip != "0.0.0.0":
            return ip
    except OSError:
        pass
    finally:
        sock.close()
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127.") and ip != "0.0.0.0":
            return ip
    except OSError:
        pass
    return "127.0.0.1"


def _resolve_qr_origin(request: Request) -> str:
    """Resolve a phone-reachable origin for QR codes.

    Priority:
      1. PUBLIC_BASE_URL env var (trailing slash stripped).
      2. X-Forwarded-Proto + X-Forwarded-Host headers.
      3. request.base_url.
    If the resolved host (from #2 or #3) is loopback/wildcard, replace it with
    the detected LAN IPv4 address while preserving the port.
    """
    public_base = (os.environ.get("PUBLIC_BASE_URL") or "").strip().rstrip("/")
    if public_base:
        return public_base

    fwd_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
    fwd_host = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
    if fwd_proto and fwd_host:
        raw_origin = f"{fwd_proto}://{fwd_host}"
    elif fwd_host:
        raw_origin = f"{request.url.scheme}://{fwd_host}"
    else:
        raw_origin = str(request.base_url)

    parsed = urlsplit(raw_origin)
    scheme = parsed.scheme or "http"
    host = (parsed.hostname or "").lower()
    port = parsed.port

    if host in _LOOPBACK_HOSTS:
        host = _detect_lan_ip()
    elif ":" in host:
        host = f"[{host}]"

    default_port = 443 if scheme == "https" else 80
    if port and port != default_port:
        return f"{scheme}://{host}:{port}"
    return f"{scheme}://{host}"


def _build_qr_target_url(origin: str, table_id: str, zone: str, qr_code: str) -> str:
    return f"{origin.rstrip('/')}/t/{table_id}?zone={zone}&code={qr_code}"


def regenerate_qr_stickers(origin: str | None = None, port: int = 8000, out_dir: Path | None = None) -> dict:
    """Regenerate local printable qr_codes/*.png and qr_codes/index.html from the DB."""
    if origin:
        base_origin = origin.strip().rstrip("/")
    else:
        env_base = (os.environ.get("PUBLIC_BASE_URL") or "").strip().rstrip("/")
        base_origin = env_base or f"http://{_detect_lan_ip()}:{port}"

    target_dir = Path(out_dir) if out_dir else Path(__file__).resolve().parent.parent.parent / "qr_codes"
    target_dir.mkdir(parents=True, exist_ok=True)

    conn = get_conn()
    try:
        tables = dict_rows(conn.execute("SELECT * FROM tables ORDER BY zone DESC, id ASC").fetchall())
    finally:
        conn.close()

    cards = []
    files = []
    for t in tables:
        target_url = _build_qr_target_url(base_origin, t["id"], t["zone"], t["qr_code"])
        png_path = target_dir / f"{t['id']}.png"
        img = qrcode.make(target_url)
        img.save(png_path)
        files.append(str(png_path))

        badge_bg = "#312e81" if t["zone"] == "library" else "#0e7490"
        badge_txt = "LIBRARY · POMODORO ONLY" if t["zone"] == "library" else "CAMPUS · OPTIONAL COLLAB"
        tid = html_lib.escape(str(t["id"]))
        tlabel = html_lib.escape(str(t["label"]))
        tbld = html_lib.escape(str(t["building"]))
        tflr = html_lib.escape(str(t["floor"]))
        turl = html_lib.escape(target_url)
        cards.append(
            f"""
    <div class="card">
      <div class="tag" style="background:{badge_bg}">{badge_txt}</div>
      <img src="{tid}.png" alt="{tid}" />
      <div class="id">{tid}</div>
      <div class="label">{tlabel}</div>
      <div class="meta">{tbld} · Floor {tflr}</div>
      <div class="url">{turl}</div>
    </div>"""
        )

    esc_origin = html_lib.escape(base_origin)
    index_html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>WeAta {len(tables)} Table QRs</title>
<style>
  body {{ font-family: system-ui, sans-serif; background: #fff; color: #0f172a; margin: 24px; }}
  .bar {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 18px; flex-wrap: wrap; }}
  .origin {{ font-family: monospace; font-size: 12px; color: #334155; background: #f1f5f9; padding: 4px 10px; border-radius: 8px; }}
  .grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; }}
  .card {{ border: 1.5px dashed #94a3b8; border-radius: 16px; padding: 16px; text-align: center; page-break-inside: avoid; }}
  .card img {{ width: 180px; height: 180px; margin: 10px auto; display: block; }}
  .tag {{ display: inline-block; color: #fff; font-size: 10px; font-weight: 700; padding: 4px 10px; border-radius: 999px; letter-spacing: .04em; }}
  .id {{ font-family: monospace; font-size: 20px; font-weight: 800; }}
  .label {{ font-size: 14px; font-weight: 600; }}
  .meta {{ font-size: 11px; color: #64748b; margin-top: 2px; }}
  .url {{ font-family: monospace; font-size: 9px; color: #64748b; margin-top: 8px; word-break: break-all; }}
  button {{ padding: 8px 14px; border: 0; border-radius: 8px; background: #0f172a; color: #fff; font-weight: 600; cursor: pointer; }}
  @media print {{ .bar button {{ display: none; }} body {{ margin: 8px; }} }}
</style></head>
<body>
  <div class="bar">
    <div><strong>WeAta — {len(tables)} Authenticated Table QR Codes</strong> <span class="origin">{esc_origin}</span></div>
    <button onclick="window.print()">Print Sheet</button>
  </div>
  <div class="grid">{''.join(cards)}
  </div>
</body></html>
"""
    index_path = target_dir / "index.html"
    index_path.write_text(index_html, encoding="utf-8")
    return {"origin": base_origin, "count": len(tables), "files": files, "index": str(index_path)}


@router.get("/api/tables")
def api_list_tables(
    zone: str | None = None,
    has_outlet: bool | None = None,
    floor: int | None = None,
    building: str | None = None,
    watcher_id: str | None = None,
):
    conn = get_conn()
    try:
        items = fetch_tables_with_state(conn, watcher_id=watcher_id)
        if zone in ("library", "campus"):
            items = [t for t in items if t["zone"] == zone]
        if has_outlet is not None:
            items = [t for t in items if bool(t["has_outlet"]) == has_outlet]
        if floor is not None:
            items = [t for t in items if t["floor"] == floor]
        if building:
            items = [t for t in items if t["building"].lower() == building.lower()]
        return {"tables": items, "ws_clients": hub.connection_count()}
    finally:
        conn.close()


@router.get("/api/tables/watch-alerts")
def api_watch_alerts(watcher_id: str):
    conn = get_conn()
    try:
        expire_stale_sessions(conn)
        rows = dict_rows(
            conn.execute(
                """
                SELECT w.id, w.table_id, t.label, t.building, t.zone
                FROM seat_watchers w
                JOIN tables t ON t.id = w.table_id
                WHERE LOWER(w.watcher_id) = LOWER(?) AND w.notified = 1
                ORDER BY w.id DESC
                """,
                (watcher_id,),
            ).fetchall()
        )
        if rows:
            ids = [r["id"] for r in rows]
            conn.execute(f"DELETE FROM seat_watchers WHERE id IN ({','.join('?' * len(ids))})", ids)
            conn.commit()
        return {"alerts": rows}
    finally:
        conn.close()


@router.get("/api/tables/{table_id}")
def api_get_table(
    table_id: str,
    watcher_id: str | None = None,
    x_session_token: str | None = Header(default=None),
):
    conn = get_conn()
    try:
        items = fetch_tables_with_state(conn, watcher_id=watcher_id)
        found = next((t for t in items if t["id"].lower() == table_id.lower()), None)
        if not found:
            raise HTTPException(404, "Table not found")
        is_owner = False
        if found["occupied"] and x_session_token:
            row = conn.execute(
                "SELECT session_token FROM table_sessions WHERE table_id=? AND status IN ('focus','break') ORDER BY id DESC LIMIT 1",
                (found["id"],),
            ).fetchone()
            is_owner = bool(row and _verify_token(x_session_token, row["session_token"]))
        found["is_owner"] = is_owner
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
async def api_table_checkin(table_id: str, body: CheckInBody):
    conn = get_conn()
    try:
        expire_stale_sessions(conn)
        table = conn.execute("SELECT * FROM tables WHERE UPPER(id)=UPPER(?)", (table_id,)).fetchone()
        if not table:
            raise HTTPException(404, "Table not found")
        if not _verify_token(body.qr_code, table["qr_code"]):
            raise HTTPException(403, "Invalid QR code — scan the physical desk QR to claim it.")
        tid = table["id"]
        existing = conn.execute(
            "SELECT id, ends_at FROM table_sessions WHERE table_id=? AND status IN ('focus','break') ORDER BY id DESC LIMIT 1",
            (tid,),
        ).fetchone()
        if existing:
            raise HTTPException(409, "Table is already occupied. Watch this seat or use reclaim if abandoned.")
        collab = 1 if (body.collab_enabled and table["zone"] == "campus") else 0
        collab_note = (body.collab_note or "").strip() if collab else None
        owner_alias = (body.owner_alias or "").strip()[:40] or None
        token = secrets.token_urlsafe(18)
        cur = conn.execute(
            """
            INSERT INTO table_sessions
                (table_id, status, duration_min, started_at, ends_at, break_until, collab_enabled, course_tag, collab_note, distraction_count, away_seconds, session_token, owner_alias)
            VALUES (?, 'focus', ?, ?, ?, NULL, ?, ?, ?, 0, 0, ?, ?)
            """,
            (tid, body.duration_min, iso_now(), iso_offset(minutes=body.duration_min), collab, (body.course_tag or "General Study").strip(), collab_note, token, owner_alias),
        )
        conn.commit()
        sess = dict_row(
            conn.execute(
                """
                SELECT id, table_id, status, duration_min, started_at, ends_at, break_until,
                       collab_enabled, course_tag, collab_note, distraction_count, away_seconds, owner_alias
                FROM table_sessions WHERE id=?
                """,
                (cur.lastrowid,),
            ).fetchone()
        )
    finally:
        conn.close()

    await hub.broadcast({
        "type": "table_updated",
        "action": "checkin",
        "table_id": tid,
        "label": table["label"],
        "by": owner_alias or "Someone",
    })
    return {
        "table_id": tid,
        "zone": table["zone"],
        "session_token": token,
        "session": {**sess, "collab_enabled": bool(collab), "minutes_left": body.duration_min, "break_minutes_left": 0},
    }


@router.post("/api/tables/{table_id}/action")
async def api_table_action(table_id: str, body: SessionActionBody):
    watchers_to_alert: list[str] = []
    table_meta: dict = {}
    conn = get_conn()
    try:
        table = conn.execute("SELECT * FROM tables WHERE UPPER(id)=UPPER(?)", (table_id,)).fetchone()
        if not table:
            raise HTTPException(404, "Table not found")
        tid = table["id"]
        table_meta = dict(table)
        sess = conn.execute(
            "SELECT * FROM table_sessions WHERE table_id=? AND status IN ('focus','break') ORDER BY id DESC LIMIT 1",
            (tid,),
        ).fetchone()
        if not sess:
            raise HTTPException(404, "No active session on this table")

        if not _verify_token(body.session_token, sess["session_token"]):
            raise HTTPException(403, "Invalid session token — only the student who checked in can control this desk.")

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
            watchers_to_alert = notify_seat_watchers(conn, tid)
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
    finally:
        conn.close()

    await hub.broadcast({
        "type": "table_updated",
        "action": body.action,
        "table_id": table_meta["id"],
        "label": table_meta["label"],
    })
    if watchers_to_alert:
        await hub.send_to_watchers(watchers_to_alert, {
            "type": "seat_opened",
            "table_id": table_meta["id"],
            "label": table_meta["label"],
            "building": table_meta["building"],
            "zone": table_meta["zone"],
        })
    return {"table": updated}


@router.post("/api/tables/{table_id}/reclaim")
async def api_reclaim_table(table_id: str, body: ReclaimBody):
    watchers_to_alert: list[str] = []
    conn = get_conn()
    try:
        table = conn.execute("SELECT * FROM tables WHERE UPPER(id)=UPPER(?)", (table_id,)).fetchone()
        if not table:
            raise HTTPException(404, "Table not found")
        if not _verify_token(body.qr_code, table["qr_code"]):
            raise HTTPException(403, "Invalid QR code — scan the physical desk QR to reclaim it.")
        if not body.confirm:
            raise HTTPException(400, "Explicit confirm=true is required to reclaim an occupied desk.")
        tid = table["id"]
        old_rows = conn.execute("SELECT * FROM table_sessions WHERE table_id=? AND status IN ('focus','break')", (tid,)).fetchall()
        for old in old_rows:
            conn.execute("UPDATE table_sessions SET status='ended' WHERE id=?", (old["id"],))
            started = parse_iso(old["started_at"]) or utc_now()
            elapsed = max(0, int((utc_now() - started).total_seconds() // 60))
            if elapsed >= 1:
                score = max(40, 100 - int(old["distraction_count"]) * 6 - int(old["away_seconds"]) // 20)
                conn.execute(
                    """
                    INSERT INTO study_logs (course, table_id, zone, minutes, distraction_count, away_seconds, focus_score, source, logged_at)
                    VALUES (?,?,?,?,?,?,?,?,?)
                    """,
                    (old["course_tag"] or "General Study", tid, table["zone"], min(elapsed, old["duration_min"]), old["distraction_count"], old["away_seconds"], score, "pomodoro", iso_now()),
                )
        watchers_to_alert = notify_seat_watchers(conn, tid)
        collab = 1 if (body.collab_enabled and table["zone"] == "campus") else 0
        collab_note = (body.collab_note or "").strip() if collab else None
        owner_alias = (body.owner_alias or "").strip()[:40] or None
        token = secrets.token_urlsafe(18)
        cur = conn.execute(
            """
            INSERT INTO table_sessions
                (table_id, status, duration_min, started_at, ends_at, break_until, collab_enabled, course_tag, collab_note, distraction_count, away_seconds, session_token, owner_alias)
            VALUES (?, 'focus', ?, ?, ?, NULL, ?, ?, ?, 0, 0, ?, ?)
            """,
            (tid, body.duration_min, iso_now(), iso_offset(minutes=body.duration_min), collab, (body.course_tag or "General Study").strip(), collab_note, token, owner_alias),
        )
        conn.commit()
        sess = dict_row(
            conn.execute(
                """
                SELECT id, table_id, status, duration_min, started_at, ends_at, break_until,
                       collab_enabled, course_tag, collab_note, distraction_count, away_seconds, owner_alias
                FROM table_sessions WHERE id=?
                """,
                (cur.lastrowid,),
            ).fetchone()
        )
    finally:
        conn.close()

    await hub.broadcast({
        "type": "table_updated",
        "action": "reclaim",
        "table_id": tid,
        "label": table["label"],
        "by": owner_alias or "Someone",
    })
    if watchers_to_alert:
        await hub.send_to_watchers(watchers_to_alert, {
            "type": "seat_opened",
            "table_id": tid,
            "label": table["label"],
            "building": table["building"],
            "zone": table["zone"],
        })
    return {
        "reclaimed": True,
        "table_id": tid,
        "zone": table["zone"],
        "session_token": token,
        "session": {**sess, "collab_enabled": bool(collab), "minutes_left": body.duration_min, "break_minutes_left": 0},
    }


@router.post("/api/tables/{table_id}/distraction")
async def api_record_distraction(table_id: str, body: DistractionBody):
    conn = get_conn()
    try:
        sess = conn.execute(
            "SELECT id, session_token FROM table_sessions WHERE UPPER(table_id)=UPPER(?) AND status='focus' ORDER BY id DESC LIMIT 1",
            (table_id,),
        ).fetchone()
        if not sess:
            return {"recorded": False}
        if not _verify_token(body.session_token, sess["session_token"]):
            raise HTTPException(403, "Invalid session token.")
        conn.execute(
            "UPDATE table_sessions SET distraction_count=distraction_count+1, away_seconds=away_seconds+? WHERE id=?",
            (body.away_seconds, sess["id"]),
        )
        conn.commit()
        row = dict_row(conn.execute("SELECT distraction_count, away_seconds FROM table_sessions WHERE id=?", (sess["id"],)).fetchone())
    finally:
        conn.close()
    await hub.broadcast({"type": "table_updated", "action": "distraction", "table_id": table_id.upper()})
    return {"recorded": True, **row}


@router.post("/api/tables/{table_id}/watch")
async def api_watch_seat(table_id: str, body: WatchSeatBody):
    wid = body.watcher_id.strip()[:80]
    conn = get_conn()
    try:
        table = conn.execute("SELECT id FROM tables WHERE UPPER(id)=UPPER(?)", (table_id,)).fetchone()
        if not table:
            raise HTTPException(404, "Table not found")
        tid = table["id"]
        conn.execute(
            """
            INSERT INTO seat_watchers (table_id, watcher_id, notified, created_at)
            VALUES (?, ?, 0, ?)
            ON CONFLICT(table_id, watcher_id) DO UPDATE SET notified=0, created_at=excluded.created_at
            """,
            (tid, wid, iso_now()),
        )
        conn.commit()
        cnt = conn.execute("SELECT COUNT(*) FROM seat_watchers WHERE table_id=? AND notified=0", (tid,)).fetchone()[0]
    finally:
        conn.close()
    await hub.broadcast({"type": "watch_updated", "table_id": tid, "watcher_count": cnt, "by": wid})
    return {"watching": True, "table_id": tid, "watcher_count": cnt}


@router.delete("/api/tables/{table_id}/watch")
async def api_unwatch_seat(table_id: str, watcher_id: str):
    conn = get_conn()
    try:
        conn.execute("DELETE FROM seat_watchers WHERE UPPER(table_id)=UPPER(?) AND LOWER(watcher_id)=LOWER(?)", (table_id, watcher_id.strip()))
        conn.commit()
    finally:
        conn.close()
    await hub.broadcast({"type": "watch_updated", "table_id": table_id.upper()})
    return {"watching": False}


@router.get("/api/collab/pings")
def api_list_pings():
    conn = get_conn()
    try:
        return {"pings": dict_rows(conn.execute("SELECT * FROM collab_pings ORDER BY id DESC LIMIT 20").fetchall())}
    finally:
        conn.close()


@router.post("/api/collab/ping")
async def api_send_ping(body: CollabPingBody):
    conn = get_conn()
    try:
        sender_sess = conn.execute(
            "SELECT table_id, session_token FROM table_sessions WHERE UPPER(table_id)=UPPER(?) AND status IN ('focus','break') ORDER BY id DESC LIMIT 1",
            (body.from_table_id,),
        ).fetchone()
        if not sender_sess or not _verify_token(body.from_session_token, sender_sess["session_token"]):
            raise HTTPException(403, "Invalid sender session token.")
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
            (sender_sess["table_id"], target["id"], body.message.strip()[:160], iso_now()),
        )
        conn.commit()
        ping = dict_row(conn.execute("SELECT * FROM collab_pings WHERE id=?", (cur.lastrowid,)).fetchone())
    finally:
        conn.close()
    await hub.broadcast({"type": "collab_ping", "ping": ping})
    return {"ping": ping}


@router.post("/api/collab/pings/{ping_id}/respond")
async def api_respond_ping(ping_id: int, body: PingRespondBody):
    if body.status not in ("accepted", "declined"):
        raise HTTPException(400, "Invalid status")
    conn = get_conn()
    try:
        ping = conn.execute("SELECT to_table_id FROM collab_pings WHERE id=?", (ping_id,)).fetchone()
        if not ping:
            raise HTTPException(404, "Ping not found")
        target_sess = conn.execute(
            "SELECT session_token FROM table_sessions WHERE table_id=? AND status IN ('focus','break') ORDER BY id DESC LIMIT 1",
            (ping["to_table_id"],),
        ).fetchone()
        if not target_sess or not _verify_token(body.session_token, target_sess["session_token"]):
            raise HTTPException(403, "Invalid session token — only the pinged desk owner can respond.")
        conn.execute("UPDATE collab_pings SET status=? WHERE id=?", (body.status, ping_id))
        conn.commit()
    finally:
        conn.close()
    await hub.broadcast({"type": "ping_updated", "ping_id": ping_id, "status": body.status})
    return {"ok": True}


@router.get("/api/qr/{table_id}")
def api_qr_code(table_id: str, request: Request):
    conn = get_conn()
    try:
        table = conn.execute("SELECT id, zone, qr_code FROM tables WHERE UPPER(id)=UPPER(?)", (table_id,)).fetchone()
        if not table:
            raise HTTPException(404, "Table not found")
        origin = _resolve_qr_origin(request)
        target_url = _build_qr_target_url(origin, table["id"], table["zone"], table["qr_code"])
        img = qrcode.make(target_url)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return Response(
            content=buf.getvalue(),
            media_type="image/png",
            headers={"Cache-Control": "no-store"},
        )
    finally:
        conn.close()


@router.get("/api/qr/{table_id}/info")
def api_qr_info(table_id: str, request: Request):
    conn = get_conn()
    try:
        table = conn.execute("SELECT id, zone, label, building, floor, qr_code FROM tables WHERE UPPER(id)=UPPER(?)", (table_id,)).fetchone()
        if not table:
            raise HTTPException(404, "Table not found")
        origin = _resolve_qr_origin(request)
        target_url = _build_qr_target_url(origin, table["id"], table["zone"], table["qr_code"])
        return {
            "table_id": table["id"],
            "zone": table["zone"],
            "label": table["label"],
            "building": table["building"],
            "floor": table["floor"],
            "origin": origin,
            "url": target_url,
        }
    finally:
        conn.close()


@router.get("/api/qr-sheet", response_class=HTMLResponse)
def api_qr_sheet(request: Request):
    conn = get_conn()
    try:
        tables = dict_rows(conn.execute("SELECT * FROM tables ORDER BY zone DESC, id ASC").fetchall())
    finally:
        conn.close()
    origin = _resolve_qr_origin(request)
    esc_origin = html_lib.escape(origin)
    cards = []
    for t in tables:
        badge_bg = "#312e81" if t["zone"] == "library" else "#0e7490"
        badge_txt = "LIBRARY · POMODORO ONLY" if t["zone"] == "library" else "CAMPUS · OPTIONAL COLLAB"
        target_url = _build_qr_target_url(origin, t["id"], t["zone"], t["qr_code"])
        tid = html_lib.escape(str(t["id"]))
        tlabel = html_lib.escape(str(t["label"]))
        tbld = html_lib.escape(str(t["building"]))
        tflr = html_lib.escape(str(t["floor"]))
        turl = html_lib.escape(target_url)
        cards.append(
            f"""
            <div class="card">
              <div class="tag" style="background:{badge_bg}">{badge_txt}</div>
              <img src="/api/qr/{tid}" alt="{tid}" />
              <div class="id">{tid}</div>
              <div class="label">{tlabel}</div>
              <div class="meta">{tbld} · Floor {tflr}</div>
              <div class="url">{turl}</div>
            </div>
            """
        )
    html = f"""<!doctype html>
    <html lang="en"><head><meta charset="utf-8"><title>WeAta QR Sticker Sheet</title>
    <style>
      body {{ font-family: system-ui, sans-serif; background: #fff; color: #0f172a; margin: 24px; }}
      .bar {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 18px; flex-wrap: wrap; }}
      .origin {{ font-family: monospace; font-size: 12px; color: #334155; background: #f1f5f9; padding: 4px 10px; border-radius: 8px; }}
      .grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; }}
      .card {{ border: 1.5px dashed #94a3b8; border-radius: 14px; padding: 14px; text-align: center; page-break-inside: avoid; }}
      .card img {{ width: 150px; height: 150px; margin: 8px auto; display: block; }}
      .tag {{ display: inline-block; color: #fff; font-size: 10px; font-weight: 700; padding: 4px 8px; border-radius: 999px; letter-spacing: .04em; }}
      .id {{ font-family: monospace; font-size: 18px; font-weight: 800; }}
      .label {{ font-size: 13px; font-weight: 600; }}
      .meta {{ font-size: 11px; color: #64748b; margin-top: 2px; }}
      .url {{ font-family: monospace; font-size: 9px; color: #64748b; margin-top: 6px; word-break: break-all; }}
      button {{ padding: 8px 14px; border: 0; border-radius: 8px; background: #0f172a; color: #fff; font-weight: 600; cursor: pointer; }}
      @media print {{ .bar button {{ display: none; }} body {{ margin: 8px; }} }}
    </style></head>
    <body>
      <div class="bar">
        <div><strong>WeAta Printable QR Sticker Sheet ({len(tables)} desks)</strong> <span class="origin">{esc_origin}</span></div>
        <button onclick="window.print()">Print Sheet</button>
      </div>
      <div class="grid">{''.join(cards)}</div>
    </body></html>"""
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})
