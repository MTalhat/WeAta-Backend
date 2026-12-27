from __future__ import annotations

import io
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import qrcode
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from db import UPLOADS_DIR, dict_row, dict_rows, get_conn, init_db, iso_now, iso_offset, utc_now
from llm import (
    analyze_complaint,
    analyze_found_item,
    analyze_meal_line,
    analyze_snap,
    answer_rag,
    check_llm_health,
    generate_ops_briefing,
    generate_study_plan,
    get_ai_status,
    resize_image_bytes,
)

app = FastAPI(title="CampusBrain API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


@app.on_event("startup")
def on_startup() -> None:
    init_db()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

SENSITIVE_CATEGORIES = {"id_card", "bank_card", "passport", "license", "student_id", "drivers_license"}


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _minutes_until(ts: str | None) -> int:
    dt = _parse_iso(ts)
    if not dt:
        return 0
    diff = (dt - utc_now()).total_seconds()
    return max(0, int((diff + 59) // 60))


def _sanitize_public_text(text: str, owner_name: str | None, last4: str | None) -> str:
    cleaned = text or ""
    if owner_name:
        for part in re.split(r"\s+", owner_name.strip()):
            if len(part) >= 2:
                cleaned = re.sub(re.escape(part), "[REDACTED]", cleaned, flags=re.IGNORECASE)
    if last4 and len(last4.strip()) >= 3:
        cleaned = cleaned.replace(last4.strip(), "****")
    return cleaned.strip()


def _save_safe_image(raw_bytes: bytes, prefix: str) -> str:
    jpeg_bytes = resize_image_bytes(raw_bytes, max_side=768)
    filename = f"{prefix}-{uuid.uuid4().hex[:10]}.jpg"
    path = UPLOADS_DIR / filename
    path.write_bytes(jpeg_bytes)
    return f"/uploads/{filename}"


def _expire_stale_sessions(conn) -> None:
    now_iso = iso_now()
    rows = conn.execute(
        """
        SELECT id, table_id, duration_min, course_tag, distraction_count, away_seconds, status, started_at
        FROM table_sessions
        WHERE status IN ('focus', 'break') AND ends_at <= ?
        """,
        (now_iso,),
    ).fetchall()
    for r in rows:
        conn.execute("UPDATE table_sessions SET status='ended' WHERE id=?", (r["id"],))
        # Log completed focus session automatically
        if r["duration_min"] >= 5:
            table = conn.execute("SELECT zone FROM tables WHERE id=?", (r["table_id"],)).fetchone()
            zone = table["zone"] if table else "library"
            score = max(40, 100 - int(r["distraction_count"]) * 6 - int(r["away_seconds"]) // 20)
            conn.execute(
                """
                INSERT INTO study_logs (course, table_id, zone, minutes, distraction_count, away_seconds, focus_score, source, logged_at)
                VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (r["course_tag"] or "General Study", r["table_id"], zone, r["duration_min"], r["distraction_count"], r["away_seconds"], score, "pomodoro", now_iso),
            )
    if rows:
        conn.commit()


def _fetch_tables_with_state(conn) -> list[dict[str, Any]]:
    _expire_stale_sessions(conn)
    tables = dict_rows(conn.execute("SELECT * FROM tables ORDER BY zone DESC, id ASC").fetchall())
    result = []
    for t in tables:
        sess = dict_row(
            conn.execute(
                """
                SELECT id, status, duration_min, started_at, ends_at, break_until,
                       collab_enabled, course_tag, collab_note, distraction_count, away_seconds
                FROM table_sessions
                WHERE table_id = ? AND status IN ('focus', 'break')
                ORDER BY id DESC LIMIT 1
                """,
                (t["id"],),
            ).fetchone()
        )
        if sess:
            mins_left = _minutes_until(sess["ends_at"])
            break_left = _minutes_until(sess["break_until"]) if sess["status"] == "break" else 0
            # Strict privacy/focus rule: library zone can never advertise collab mode
            collab_active = bool(sess["collab_enabled"]) and t["zone"] == "campus"
            t["occupied"] = True
            t["session"] = {
                **sess,
                "collab_enabled": collab_active,
                "minutes_left": mins_left,
                "break_minutes_left": break_left,
            }
        else:
            t["occupied"] = False
            t["session"] = None
        result.append(t)
    return result


def _public_lf_item(row: dict[str, Any]) -> dict[str, Any]:
    """Never expose private_owner_name or private_id_last4 or sensitive image paths."""
    is_sens = bool(row.get("is_sensitive"))
    return {
        "id": row["id"],
        "entry_type": row["entry_type"],
        "category": row["category"],
        "is_sensitive": is_sens,
        "public_title": row["public_title"],
        "public_description": row["public_description"],
        "image_path": None if is_sens else row.get("image_path"),
        "location_text": row["location_text"],
        "building": row["building"],
        "status": row["status"],
        "reporter_alias": row.get("reporter_alias") or "Anonymous Student",
        "created_at": row["created_at"],
        "has_private_owner_record": bool(is_sens and (row.get("private_owner_name") or row.get("private_id_last4"))),
    }


def _auto_match_sensitive(conn, found_id: int, owner_name: str | None, last4: str | None) -> int:
    if not owner_name and not last4:
        return 0
    lost_rows = conn.execute(
        """
        SELECT id, private_owner_name, private_id_last4, reporter_alias
        FROM lost_found_items
        WHERE entry_type='lost' AND status='open' AND is_sensitive=1
        """
    ).fetchall()
    created = 0
    for lr in lost_rows:
        score = 0
        if last4 and lr["private_id_last4"] and last4.strip() == lr["private_id_last4"].strip():
            score += 65
        if owner_name and lr["private_owner_name"]:
            a = owner_name.strip().lower()
            b = lr["private_owner_name"].strip().lower()
            if a == b:
                score += 35
            elif any(p in b for p in a.split() if len(p) >= 3):
                score += 20
        if score >= 35:
            code = f"ID-{secrets.randbelow(9000) + 1000}"
            conn.execute(
                """
                INSERT INTO p2p_claims (found_item_id, lost_report_id, claimant_alias, verify_last4, claim_code, match_confidence, handoff_note, status, created_at)
                VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (found_id, lr["id"], lr["reporter_alias"] or "Owner", last4, code, min(99, score), "Private match detected automatically — coordinate safe pickup.", "pending", iso_now()),
            )
            conn.execute("UPDATE lost_found_items SET status='matched' WHERE id IN (?, ?)", (found_id, lr["id"]))
            created += 1
    return created


def _make_cluster_id(building: str, category: str, title: str) -> str:
    b = re.sub(r"[^a-z0-9]+", "-", (building or "campus").lower()).strip("-")
    c = re.sub(r"[^a-z0-9]+", "-", (category or "other").lower()).strip("-")
    words = [w for w in re.findall(r"[a-z0-9]+", (title or "").lower()) if len(w) >= 4]
    key = words[0] if words else "issue"
    return f"{b}-{c}-{key}"


def _build_rag_context(conn) -> tuple[str, list[str]]:
    tables = _fetch_tables_with_state(conn)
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
        pub = _public_lf_item(row)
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
        "=== LIVE DINING WAIT TIMES ===",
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
    sources = ["Library/Campus QR Tables", "Live Meal Pulses", "Lost & Found (Privacy-Safe)", "Complaints", "Campus Hours"]
    return "\n".join(lines), sources


def _fetch_curriculum(conn) -> dict[str, Any]:
    prof = dict_row(conn.execute("SELECT * FROM student_profile WHERE id = 1").fetchone()) or {
        "id": 1,
        "student_name": "Student",
        "major": "Computer Engineering",
        "current_year": 2,
        "current_semester": 3,
    }
    courses = dict_rows(
        conn.execute("SELECT * FROM curriculum_courses ORDER BY year ASC, semester ASC, code ASC").fetchall()
    )
    current_courses = [c for c in courses if c["semester"] == prof["current_semester"]]
    return {"profile": prof, "courses": courses, "current_courses": current_courses}


def _compute_study_summary(conn) -> dict[str, Any]:
    now = utc_now()
    seven_days_ago = (now - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
    logs = dict_rows(
        conn.execute(
            "SELECT * FROM study_logs WHERE logged_at >= ? ORDER BY logged_at DESC",
            (seven_days_ago.isoformat(),),
        ).fetchall()
    )
    daily: dict[str, dict[str, Any]] = {}
    for i in range(6, -1, -1):
        d = (now.date() - timedelta(days=i))
        daily[d.isoformat()] = {"date": d.isoformat(), "label": d.strftime("%a"), "minutes": 0, "distractions": 0}

    by_course: dict[str, dict[str, Any]] = {}
    total_min = 0
    total_dist = 0
    total_away = 0
    score_sum = 0
    for log in logs:
        dt = _parse_iso(log["logged_at"])
        key = dt.date().isoformat() if dt else now.date().isoformat()
        if key in daily:
            daily[key]["minutes"] += int(log["minutes"])
            daily[key]["distractions"] += int(log["distraction_count"])
        course = log["course"] or "General Study"
        if course not in by_course:
            by_course[course] = {"course": course, "minutes": 0, "sessions": 0, "distractions": 0}
        by_course[course]["minutes"] += int(log["minutes"])
        by_course[course]["sessions"] += 1
        by_course[course]["distractions"] += int(log["distraction_count"])
        total_min += int(log["minutes"])
        total_dist += int(log["distraction_count"])
        total_away += int(log["away_seconds"])
        score_sum += int(log["focus_score"])

    finals = dict_rows(conn.execute("SELECT * FROM finals ORDER BY exam_date ASC, exam_time ASC").fetchall())
    for f in finals:
        try:
            d = datetime.strptime(f["exam_date"], "%Y-%m-%d").date()
            f["days_left"] = (d - now.date()).days
        except Exception:
            f["days_left"] = 0
        f["hours_logged_week"] = round((by_course.get(f["course"], {}).get("minutes", 0)) / 60.0, 1)

    avg_focus = int(round(score_sum / len(logs))) if logs else 100
    streak = 0
    for day in reversed(list(daily.values())):
        if day["minutes"] > 0:
            streak += 1
        else:
            break

    curr = _fetch_curriculum(conn)
    return {
        "total_minutes": total_min,
        "total_hours": round(total_min / 60.0, 1),
        "session_count": len(logs),
        "total_distractions": total_dist,
        "total_away_seconds": total_away,
        "avg_focus_score": avg_focus,
        "streak_days": streak,
        "daily": list(daily.values()),
        "by_course": sorted(by_course.values(), key=lambda x: x["minutes"], reverse=True),
        "finals": finals,
        "recent_logs": logs[:10],
        "profile": curr["profile"],
        "current_courses": curr["current_courses"],
    }


# ---------------------------------------------------------------------------
# Health & Overview
# ---------------------------------------------------------------------------

@app.get("/api/ai/status")
async def api_ai_status():
    healthy = await check_llm_health()
    return {**get_ai_status(), "online": healthy}


@app.get("/api/overview")
async def api_overview():
    conn = get_conn()
    try:
        tables = _fetch_tables_with_state(conn)
        free_lib = sum(1 for t in tables if t["zone"] == "library" and not t["occupied"])
        free_cmp = sum(1 for t in tables if t["zone"] == "campus" and not t["occupied"])
        collab_active = sum(1 for t in tables if t["zone"] == "campus" and t["occupied"] and t["session"]["collab_enabled"])
        soon = [t["session"]["minutes_left"] for t in tables if t["occupied"]]

        meals = dict_rows(conn.execute("SELECT * FROM meal_pulses ORDER BY id DESC").fetchall())
        latest_wait = meals[0]["est_wait_min"] if meals else 0
        best_meal = min((m for m in meals[:3]), key=lambda x: x["est_wait_min"], default=None)

        lf_open = conn.execute("SELECT COUNT(*) FROM lost_found_items WHERE status != 'returned'").fetchone()[0]
        lf_sensitive = conn.execute("SELECT COUNT(*) FROM lost_found_items WHERE is_sensitive=1 AND status != 'returned'").fetchone()[0]
        comp_open = conn.execute("SELECT COUNT(*) FROM complaints WHERE status != 'resolved'").fetchone()[0]
        comp_urgent = conn.execute("SELECT COUNT(*) FROM complaints WHERE status != 'resolved' AND severity >= 3").fetchone()[0]

        study = _compute_study_summary(conn)
        next_final = next((f for f in study["finals"] if f["days_left"] >= 0), None)

        return {
            "library": {"free_library": free_lib, "free_campus": free_cmp, "collab_active": collab_active, "next_free_min": min(soon) if soon else 0},
            "meal": {"latest_wait_min": latest_wait, "best_venue": best_meal["venue"] if best_meal else None, "best_wait_min": best_meal["est_wait_min"] if best_meal else 0},
            "lost_found": {"active": lf_open, "sensitive_redacted": lf_sensitive},
            "complaints": {"open": comp_open, "urgent": comp_urgent},
            "study": {"weekly_hours": study["total_hours"], "avg_focus": study["avg_focus_score"], "next_final": next_final["course"] if next_final else None, "next_final_days": next_final["days_left"] if next_final else None},
            "ai": {**get_ai_status(), "online": await check_llm_health()},
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Universal Snap Auto-Router
# ---------------------------------------------------------------------------

@app.post("/api/snap")
async def api_universal_snap(
    image: UploadFile = File(...),
    location: str = Form("Central Campus"),
    building: str = Form("Engineering Hall"),
    note: str = Form(""),
):
    raw = await image.read()
    if not raw:
        raise HTTPException(400, "Empty image upload.")
    parsed, ms = await analyze_snap(raw, note)
    route = (parsed.get("route") or "complaint").lower()
    conn = get_conn()
    try:
        if route == "meal":
            venue = parsed.get("venue") or "Main Dining Hall"
            est_people = max(0, int(parsed.get("est_people") or 10))
            est_wait = max(0, int(parsed.get("est_wait_min") or max(1, est_people // 3)))
            crowd = parsed.get("crowd_level") if parsed.get("crowd_level") in ("low", "medium", "high") else ("low" if est_wait <= 4 else "medium" if est_wait <= 10 else "high")
            cur = conn.execute(
                "INSERT INTO meal_pulses (venue, est_people, est_wait_min, crowd_level, note, created_at, expires_at) VALUES (?,?,?,?,?,?,?)",
                (venue, est_people, est_wait, crowd, parsed.get("description") or "Live queue snapshot (photo discarded).", iso_now(), iso_offset(minutes=45)),
            )
            conn.commit()
            return {"route": "meal", "latency_ms": ms, "privacy_note": "Raw image discarded immediately in RAM.", "record": dict_row(conn.execute("SELECT * FROM meal_pulses WHERE id=?", (cur.lastrowid,)).fetchone())}

        if route == "lost_found":
            cat = (parsed.get("category") or "other").lower()
            is_sens = 1 if (parsed.get("is_sensitive") or cat in SENSITIVE_CATEGORIES) else 0
            owner_name = parsed.get("private_owner_name") if is_sens else None
            last4 = str(parsed.get("private_id_last4") or "")[-4:] if (is_sens and parsed.get("private_id_last4")) else None
            pub_title = _sanitize_public_text(parsed.get("title") or ("Sensitive ID Card Found" if is_sens else "Found Item"), owner_name, last4)
            pub_desc = _sanitize_public_text(
                parsed.get("description") or ("Personal document redacted for privacy. Owner can verify privately." if is_sens else "Found on campus."),
                owner_name,
                last4,
            )
            if is_sens and "redacted" not in pub_title.lower():
                pub_title = f"Sensitive {cat.replace('_', ' ').title()} (Redacted)"
            # Never store image on disk for sensitive IDs!
            img_path = None if is_sens else _save_safe_image(raw, "lf")
            cur = conn.execute(
                """
                INSERT INTO lost_found_items
                    (entry_type, category, is_sensitive, public_title, public_description, private_owner_name, private_id_last4, image_path, location_text, building, status, reporter_alias, created_at)
                VALUES ('found',?,?,?,?,?,?,?,?,?,'open','Campus Snap',?)
                """,
                (cat, is_sens, pub_title, pub_desc, owner_name, last4, img_path, location, building, iso_now()),
            )
            new_id = cur.lastrowid
            matches = _auto_match_sensitive(conn, new_id, owner_name, last4) if is_sens else 0
            conn.commit()
            row = dict_row(conn.execute("SELECT * FROM lost_found_items WHERE id=?", (new_id,)).fetchone())
            return {
                "route": "lost_found",
                "latency_ms": ms,
                "auto_matches_created": matches,
                "privacy_note": "Sensitive ID detected — photo dropped and owner name hidden from public feed." if is_sens else "Safe item published openly for peer-to-peer claim.",
                "record": _public_lf_item(row),
            }

        # Default: complaint
        title = parsed.get("title") or "Campus Issue Report"
        cat = parsed.get("category") or "facility"
        sev = max(1, min(4, int(parsed.get("severity") or 2)))
        summary = parsed.get("description") or note or "Reported via Campus Snap."
        team = parsed.get("suggested_team") or "Campus Facilities"
        cluster = _make_cluster_id(building, cat, title)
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
            return {"route": "complaint", "deduplicated": True, "latency_ms": ms, "record": dict_row(conn.execute("SELECT * FROM complaints WHERE id=?", (existing["id"],)).fetchone())}
        img_path = _save_safe_image(raw, "cmp")
        cur = conn.execute(
            """
            INSERT INTO complaints (title, category, severity, summary, suggested_team, image_path, building, location_text, cluster_id, report_count, status, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,1,'open',?)
            """,
            (title, cat, sev, summary, team, img_path, building, location, cluster, iso_now()),
        )
        conn.commit()
        return {"route": "complaint", "deduplicated": False, "latency_ms": ms, "record": dict_row(conn.execute("SELECT * FROM complaints WHERE id=?", (cur.lastrowid,)).fetchone())}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Library & Campus QR Tables (Zone-Tagged Selective Collab)
# ---------------------------------------------------------------------------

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


@app.get("/api/tables")
def api_list_tables(zone: str | None = None):
    conn = get_conn()
    try:
        items = _fetch_tables_with_state(conn)
        if zone in ("library", "campus"):
            items = [t for t in items if t["zone"] == zone]
        return {"tables": items}
    finally:
        conn.close()


@app.get("/api/tables/{table_id}")
def api_get_table(table_id: str):
    conn = get_conn()
    try:
        items = _fetch_tables_with_state(conn)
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


@app.post("/api/tables/{table_id}/checkin")
def api_table_checkin(table_id: str, body: CheckInBody):
    conn = get_conn()
    try:
        _expire_stale_sessions(conn)
        table = conn.execute("SELECT * FROM tables WHERE UPPER(id)=UPPER(?)", (table_id,)).fetchone()
        if not table:
            raise HTTPException(404, "Table not found")
        tid = table["id"]
        # Enforce zone rule server-side: library = Pomodoro ONLY
        collab = 1 if (body.collab_enabled and table["zone"] == "campus") else 0
        collab_note = (body.collab_note or "").strip() if collab else None
        # Close any previous active session on this seat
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


@app.post("/api/tables/{table_id}/action")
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
            ends = (_parse_iso(sess["ends_at"]) or utc_now()) + timedelta(minutes=10)
            conn.execute("UPDATE table_sessions SET status='break', break_until=?, ends_at=? WHERE id=?", (iso_offset(minutes=10), ends.replace(microsecond=0).isoformat(), sess["id"]))
        elif body.action == "resume":
            conn.execute("UPDATE table_sessions SET status='focus', break_until=NULL WHERE id=?", (sess["id"],))
        elif body.action == "extend":
            ends = (_parse_iso(sess["ends_at"]) or utc_now()) + timedelta(minutes=25)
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
            started = _parse_iso(sess["started_at"]) or utc_now()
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
        items = _fetch_tables_with_state(conn)
        updated = next((t for t in items if t["id"] == tid), None)
        return {"table": updated}
    finally:
        conn.close()


@app.post("/api/tables/{table_id}/distraction")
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


@app.get("/api/collab/pings")
def api_list_pings():
    conn = get_conn()
    try:
        return {"pings": dict_rows(conn.execute("SELECT * FROM collab_pings ORDER BY id DESC LIMIT 20").fetchall())}
    finally:
        conn.close()


@app.post("/api/collab/ping")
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


@app.post("/api/collab/pings/{ping_id}/respond")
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


@app.get("/api/qr/{table_id}")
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


# ---------------------------------------------------------------------------
# Meal (Live Queue Pulses — raw photos discarded in RAM)
# ---------------------------------------------------------------------------

@app.get("/api/meal")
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


@app.post("/api/meal/snap")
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


# ---------------------------------------------------------------------------
# Lost & Found (Peer-to-Peer Privacy-Aware Firewall)
# ---------------------------------------------------------------------------

class LostReportBody(BaseModel):
    category: str = "id_card"
    title: str
    description: str = ""
    owner_name: str | None = None
    id_last4: str | None = None
    location_text: str = "Campus"
    building: str = "Central Library"
    reporter_alias: str = "Student"


class CheckMatchBody(BaseModel):
    owner_name: str = ""
    id_last4: str = ""
    claimant_alias: str = "Owner"


class CreateClaimBody(BaseModel):
    found_item_id: int
    claimant_alias: str
    handoff_note: str = "Meet at Student Union lobby"


class VerifyClaimBody(BaseModel):
    last4: str = ""
    handoff_note: str | None = None


class StatusBody(BaseModel):
    status: str


@app.get("/api/lost-found")
def api_list_lost_found():
    conn = get_conn()
    try:
        rows = dict_rows(conn.execute("SELECT * FROM lost_found_items ORDER BY id DESC LIMIT 50").fetchall())
        items = [_public_lf_item(r) for r in rows]
        claims = dict_rows(
            conn.execute(
                """
                SELECT c.id, c.found_item_id, c.claimant_alias, c.claim_code, c.match_confidence, c.handoff_note, c.status, c.created_at,
                       l.public_title, l.is_sensitive, l.location_text
                FROM p2p_claims c
                JOIN lost_found_items l ON l.id = c.found_item_id
                ORDER BY c.id DESC LIMIT 20
                """
            ).fetchall()
        )
        return {"items": items, "claims": claims}
    finally:
        conn.close()


@app.post("/api/lost-found/found")
async def api_lf_found(
    image: UploadFile = File(...),
    location_text: str = Form("Campus"),
    building: str = Form("Engineering Hall"),
    reporter_alias: str = Form("Finder"),
    hint: str = Form(""),
):
    raw = await image.read()
    if not raw:
        raise HTTPException(400, "Empty image upload.")
    parsed, ms = await analyze_found_item(raw, hint)
    cat = (parsed.get("category") or "other").lower()
    is_sens = 1 if (parsed.get("is_sensitive") or cat in SENSITIVE_CATEGORIES) else 0
    owner_name = (parsed.get("private_owner_name") or "").strip() or None if is_sens else None
    raw_last4 = str(parsed.get("private_id_last4") or "").strip()
    last4 = re.sub(r"\D", "", raw_last4)[-4:] if (is_sens and raw_last4) else None

    pub_title = _sanitize_public_text(parsed.get("public_title") or ("Sensitive ID Card Found" if is_sens else "Found Item"), owner_name, last4)
    pub_desc = _sanitize_public_text(
        parsed.get("public_description") or ("Personal document redacted for privacy." if is_sens else "Found on campus."),
        owner_name,
        last4,
    )
    if is_sens and "redacted" not in pub_title.lower():
        pub_title = f"Sensitive {cat.replace('_', ' ').title()} (Redacted)"

    # Hard privacy firewall: NEVER save sensitive ID photo to disk
    img_path = None if is_sens else _save_safe_image(raw, "lf")

    conn = get_conn()
    try:
        cur = conn.execute(
            """
            INSERT INTO lost_found_items
                (entry_type, category, is_sensitive, public_title, public_description, private_owner_name, private_id_last4, image_path, location_text, building, status, reporter_alias, created_at)
            VALUES ('found',?,?,?,?,?,?,?,?,?,'open',?,?)
            """,
            (cat, is_sens, pub_title, pub_desc, owner_name, last4, img_path, location_text, building, reporter_alias, iso_now()),
        )
        new_id = cur.lastrowid
        matches = _auto_match_sensitive(conn, new_id, owner_name, last4) if is_sens else 0
        conn.commit()
        row = dict_row(conn.execute("SELECT * FROM lost_found_items WHERE id=?", (new_id,)).fetchone())
        return {
            "item": _public_lf_item(row),
            "latency_ms": ms,
            "auto_matches_created": matches,
            "privacy_action": "ID detected locally — name, digits & photo hidden from public feed." if is_sens else "Safe item — displayed publicly for P2P claim.",
        }
    finally:
        conn.close()


@app.post("/api/lost-found/lost")
def api_lf_lost(body: LostReportBody):
    cat = (body.category or "other").lower()
    is_sens = 1 if cat in SENSITIVE_CATEGORIES else 0
    owner_name = (body.owner_name or "").strip() or None if is_sens else None
    last4 = re.sub(r"\D", "", body.id_last4 or "")[-4:] or None if is_sens else None
    pub_title = _sanitize_public_text(body.title, owner_name, last4) if is_sens else body.title.strip()
    if is_sens and "redacted" not in pub_title.lower():
        pub_title = f"Lost {cat.replace('_', ' ').title()} (Private Match)"
    pub_desc = _sanitize_public_text(body.description or "Reported missing — contact via private claim.", owner_name, last4) if is_sens else (body.description or "Reported missing.")

    conn = get_conn()
    try:
        cur = conn.execute(
            """
            INSERT INTO lost_found_items
                (entry_type, category, is_sensitive, public_title, public_description, private_owner_name, private_id_last4, image_path, location_text, building, status, reporter_alias, created_at)
            VALUES ('lost',?,?,?,?,?,?,NULL,?,?,'open',?,?)
            """,
            (cat, is_sens, pub_title, pub_desc, owner_name, last4, body.location_text, body.building, body.reporter_alias, iso_now()),
        )
        lost_id = cur.lastrowid
        # Check existing sensitive found items for instant match!
        matched = 0
        if is_sens and (owner_name or last4):
            found_rows = conn.execute("SELECT * FROM lost_found_items WHERE entry_type='found' AND is_sensitive=1 AND status='open'").fetchall()
            for fr in found_rows:
                score = 0
                if last4 and fr["private_id_last4"] and last4 == fr["private_id_last4"]:
                    score += 65
                if owner_name and fr["private_owner_name"]:
                    a, b = owner_name.lower(), fr["private_owner_name"].lower()
                    if a == b:
                        score += 35
                    elif any(p in b for p in a.split() if len(p) >= 3):
                        score += 20
                if score >= 35:
                    code = f"ID-{secrets.randbelow(9000) + 1000}"
                    conn.execute(
                        """
                        INSERT INTO p2p_claims (found_item_id, lost_report_id, claimant_alias, verify_last4, claim_code, match_confidence, handoff_note, status, created_at)
                        VALUES (?,?,?,?,?,?,?,?,?)
                        """,
                        (fr["id"], lost_id, body.reporter_alias, last4, code, min(99, score), "Auto-matched against a redacted ID card found on campus.", "pending", iso_now()),
                    )
                    conn.execute("UPDATE lost_found_items SET status='matched' WHERE id IN (?, ?)", (fr["id"], lost_id))
                    matched += 1
        conn.commit()
        row = dict_row(conn.execute("SELECT * FROM lost_found_items WHERE id=?", (lost_id,)).fetchone())
        return {"item": _public_lf_item(row), "auto_matches_created": matched}
    finally:
        conn.close()


@app.post("/api/lost-found/check-match")
def api_lf_check_match(body: CheckMatchBody):
    q_name = body.owner_name.strip().lower()
    q_last4 = re.sub(r"\D", "", body.id_last4 or "")[-4:]
    if not q_name and not q_last4:
        raise HTTPException(400, "Enter your name or last 4 digits of the ID.")
    conn = get_conn()
    try:
        found_rows = conn.execute("SELECT * FROM lost_found_items WHERE entry_type='found' AND is_sensitive=1 AND status != 'returned'").fetchall()
        matches = []
        for fr in found_rows:
            score = 0
            if q_last4 and fr["private_id_last4"] and q_last4 == fr["private_id_last4"]:
                score += 65
            if q_name and fr["private_owner_name"]:
                stored = fr["private_owner_name"].strip().lower()
                if q_name == stored:
                    score += 35
                elif q_name in stored or any(p in stored for p in q_name.split() if len(p) >= 3):
                    score += 20
            if score >= 20:
                code = f"ID-{secrets.randbelow(9000) + 1000}"
                cur = conn.execute(
                    """
                    INSERT INTO p2p_claims (found_item_id, lost_report_id, claimant_alias, verify_last4, claim_code, match_confidence, handoff_note, status, created_at)
                    VALUES (?,NULL,?,?,?,?,?,'verified',?)
                    """,
                    (fr["id"], body.claimant_alias or "Verified Owner", q_last4 or None, code, min(99, score), f"Show code {code} to {fr['reporter_alias'] or 'finder'} near {fr['location_text']}.", iso_now()),
                )
                conn.execute("UPDATE lost_found_items SET status='matched' WHERE id=?", (fr["id"],))
                matches.append({
                    "claim_id": cur.lastrowid,
                    "found_item_id": fr["id"],
                    "location_text": fr["location_text"],
                    "building": fr["building"],
                    "finder_alias": fr["reporter_alias"] or "Finder",
                    "claim_code": code,
                    "confidence": min(99, score),
                })
        conn.commit()
        return {"matched": len(matches) > 0, "matches": matches}
    finally:
        conn.close()


@app.post("/api/lost-found/claims")
def api_create_claim(body: CreateClaimBody):
    conn = get_conn()
    try:
        item = conn.execute("SELECT * FROM lost_found_items WHERE id=?", (body.found_item_id,)).fetchone()
        if not item:
            raise HTTPException(404, "Item not found")
        if item["is_sensitive"]:
            raise HTTPException(403, "Sensitive ID cards must be claimed through private Verify Match.")
        code = f"P2P-{secrets.randbelow(9000) + 1000}"
        cur = conn.execute(
            """
            INSERT INTO p2p_claims (found_item_id, lost_report_id, claimant_alias, verify_last4, claim_code, match_confidence, handoff_note, status, created_at)
            VALUES (?,NULL,?,NULL,?,100,?,'pending',?)
            """,
            (item["id"], body.claimant_alias.strip() or "Student", code, body.handoff_note.strip(), iso_now()),
        )
        conn.execute("UPDATE lost_found_items SET status='matched' WHERE id=?", (item["id"],))
        conn.commit()
        return {"claim": dict_row(conn.execute("SELECT * FROM p2p_claims WHERE id=?", (cur.lastrowid,)).fetchone())}
    finally:
        conn.close()


@app.post("/api/lost-found/claims/{claim_id}/verify")
def api_verify_claim(claim_id: int, body: VerifyClaimBody):
    conn = get_conn()
    try:
        claim = conn.execute("SELECT * FROM p2p_claims WHERE id=?", (claim_id,)).fetchone()
        if not claim:
            raise HTTPException(404, "Claim not found")
        note = body.handoff_note or claim["handoff_note"]
        conn.execute("UPDATE p2p_claims SET status='completed', handoff_note=? WHERE id=?", (note, claim_id))
        conn.execute("UPDATE lost_found_items SET status='returned' WHERE id=?", (claim["found_item_id"],))
        if claim["lost_report_id"]:
            conn.execute("UPDATE lost_found_items SET status='returned' WHERE id=?", (claim["lost_report_id"],))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@app.patch("/api/lost-found/{item_id}/status")
def api_lf_status(item_id: int, body: StatusBody):
    if body.status not in ("open", "matched", "returned"):
        raise HTTPException(400, "Invalid status")
    conn = get_conn()
    try:
        conn.execute("UPDATE lost_found_items SET status=? WHERE id=?", (body.status, item_id))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Complaints (VLM + Spatial Dedup + Dean/Ops Dispatch)
# ---------------------------------------------------------------------------

class ComplaintPatchBody(BaseModel):
    status: str


@app.get("/api/complaints")
def api_list_complaints():
    conn = get_conn()
    try:
        rows = dict_rows(conn.execute("SELECT * FROM complaints ORDER BY CASE status WHEN 'open' THEN 0 WHEN 'assigned' THEN 1 ELSE 2 END, severity DESC, report_count DESC, id DESC").fetchall())
        return {"complaints": rows}
    finally:
        conn.close()


@app.post("/api/complaints/snap")
async def api_complaint_snap(
    image: UploadFile | None = File(None),
    note: str = Form(""),
    building: str = Form("Engineering Hall"),
    location_text: str = Form("Main Corridor"),
):
    raw = await image.read() if image else None
    if not raw and not note.strip():
        raise HTTPException(400, "Provide a photo or a short description.")
    parsed, ms = await analyze_complaint(raw, note, building)
    title = (parsed.get("title") or note or "Campus Issue")[:90]
    cat = (parsed.get("category") or "facility").lower()
    sev = max(1, min(4, int(parsed.get("severity") or 2)))
    summary = (parsed.get("summary") or note or "Submitted for review.")[:220]
    team = (parsed.get("suggested_team") or "Campus Facilities")[:60]

    cluster = _make_cluster_id(building, cat, title)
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
        img_path = _save_safe_image(raw, "cmp") if raw else None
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


@app.post("/api/complaints/{complaint_id}/upvote")
def api_complaint_upvote(complaint_id: int):
    conn = get_conn()
    try:
        conn.execute("UPDATE complaints SET report_count=report_count+1 WHERE id=?", (complaint_id,))
        conn.commit()
        return {"complaint": dict_row(conn.execute("SELECT * FROM complaints WHERE id=?", (complaint_id,)).fetchone())}
    finally:
        conn.close()


@app.patch("/api/complaints/{complaint_id}")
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


@app.post("/api/complaints/briefing")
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


# ---------------------------------------------------------------------------
# Study Assistant (Weekly Log + Focus Stats + Finals Calendar + AI Planner)
# Note: Notes upload / knowledge-testing quiz intentionally excluded for now.
# ---------------------------------------------------------------------------

class FinalCreateBody(BaseModel):
    course: str
    exam_date: str
    exam_time: str = "09:00"
    difficulty: int = Field(3, ge=1, le=5)
    confidence: int = Field(3, ge=1, le=5)
    location: str = ""
    notes: str = ""


class StudyLogBody(BaseModel):
    course: str
    minutes: int = Field(25, ge=5, le=240)
    distraction_count: int = Field(0, ge=0, le=50)
    away_seconds: int = Field(0, ge=0, le=7200)


class StudyPlanBody(BaseModel):
    question: str = "I have finals starting soon. Where should I start today?"


@app.get("/api/study/summary")
def api_study_summary():
    conn = get_conn()
    try:
        return _compute_study_summary(conn)
    finally:
        conn.close()


@app.post("/api/study/finals")
def api_add_final(body: FinalCreateBody):
    conn = get_conn()
    try:
        cur = conn.execute(
            "INSERT INTO finals (course, exam_date, exam_time, difficulty, confidence, location, notes, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (body.course.strip(), body.exam_date, body.exam_time, body.difficulty, body.confidence, body.location.strip(), body.notes.strip(), iso_now()),
        )
        conn.commit()
        return {"final": dict_row(conn.execute("SELECT * FROM finals WHERE id=?", (cur.lastrowid,)).fetchone())}
    finally:
        conn.close()


@app.delete("/api/study/finals/{final_id}")
def api_delete_final(final_id: int):
    conn = get_conn()
    try:
        conn.execute("DELETE FROM finals WHERE id=?", (final_id,))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@app.post("/api/study/logs")
def api_add_study_log(body: StudyLogBody):
    score = max(40, 100 - body.distraction_count * 6 - body.away_seconds // 20)
    conn = get_conn()
    try:
        cur = conn.execute(
            """
            INSERT INTO study_logs (course, table_id, zone, minutes, distraction_count, away_seconds, focus_score, source, logged_at)
            VALUES (?,NULL,NULL,?,?,?,?,'manual',?)
            """,
            (body.course.strip(), body.minutes, body.distraction_count, body.away_seconds, score, iso_now()),
        )
        conn.commit()
        return {"log": dict_row(conn.execute("SELECT * FROM study_logs WHERE id=?", (cur.lastrowid,)).fetchone())}
    finally:
        conn.close()


@app.post("/api/study/plan")
async def api_study_plan(body: StudyPlanBody):
    conn = get_conn()
    try:
        s = _compute_study_summary(conn)
    finally:
        conn.close()
    finals_lines = [
        f"- {f['course']}: in {f['days_left']} days ({f['exam_date']} {f['exam_time']}), difficulty {f['difficulty']}/5, confidence {f['confidence']}/5, studied {f['hours_logged_week']}h this week. Topics: {f.get('notes') or 'TBD'}"
        for f in s["finals"]
    ]
    prof = s.get("profile") or {}
    curr_names = [f"{c['code']} {c['name']}" for c in (s.get("current_courses") or [])]
    ctx = (
        f"Today: {utc_now().date().isoformat()}\n"
        f"Student Standing: Year {prof.get('current_year', '?')}, Semester {prof.get('current_semester', '?')} ({prof.get('major', 'N/A')})\n"
        f"Enrolled lectures this semester: {', '.join(curr_names) or 'None set yet'}\n"
        f"Weekly study total: {s['total_hours']}h across {s['session_count']} sessions | Streak: {s['streak_days']} days\n"
        f"Focus integrity: avg focus score {s['avg_focus_score']}/100 | tab/phone switches: {s['total_distractions']} ({s['total_away_seconds']}s away)\n\n"
        "UPCOMING FINALS:\n" + ("\n".join(finals_lines) if finals_lines else "- No finals added yet")
    )
    plan, ms = await generate_study_plan(body.question, ctx)
    return {"plan": plan, "latency_ms": ms}


# ---------------------------------------------------------------------------
# 4-Year Curriculum & Active Semester Profile (Mobile API Ready)
# ---------------------------------------------------------------------------

class ProfileUpdateBody(BaseModel):
    student_name: str | None = None
    major: str | None = None
    current_year: int = Field(..., ge=1, le=4)
    current_semester: int = Field(..., ge=1, le=8)


class CourseCreateBody(BaseModel):
    code: str
    name: str
    year: int = Field(..., ge=1, le=4)
    semester: int | None = Field(None, ge=1, le=8)
    term: str = "Fall"
    credits: int = Field(3, ge=1, le=10)


class CourseBulkBody(BaseModel):
    text: str | None = None
    courses: list[CourseCreateBody] | None = None


def _resolve_sem_term(year: int, semester: int | None, term: str) -> tuple[int, str]:
    clean_term = "Spring" if term.strip().lower().startswith("s") else "Fall"
    if semester is None:
        semester = (year - 1) * 2 + (1 if clean_term == "Fall" else 2)
    else:
        clean_term = "Fall" if semester % 2 == 1 else "Spring"
    return semester, clean_term


@app.get("/api/curriculum")
def api_get_curriculum():
    conn = get_conn()
    try:
        return _fetch_curriculum(conn)
    finally:
        conn.close()


@app.put("/api/curriculum/profile")
def api_update_profile(body: ProfileUpdateBody):
    conn = get_conn()
    try:
        existing = dict_row(conn.execute("SELECT * FROM student_profile WHERE id=1").fetchone()) or {}
        name = (body.student_name or existing.get("student_name") or "Student").strip()
        major = (body.major or existing.get("major") or "Computer Engineering").strip()
        conn.execute(
            """
            INSERT INTO student_profile (id, student_name, major, current_year, current_semester, updated_at)
            VALUES (1, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                student_name=excluded.student_name,
                major=excluded.major,
                current_year=excluded.current_year,
                current_semester=excluded.current_semester,
                updated_at=excluded.updated_at
            """,
            (name, major, body.current_year, body.current_semester, iso_now()),
        )
        conn.commit()
        return _fetch_curriculum(conn)
    finally:
        conn.close()


@app.post("/api/curriculum/courses")
def api_add_course(body: CourseCreateBody):
    sem, term = _resolve_sem_term(body.year, body.semester, body.term)
    conn = get_conn()
    try:
        cur = conn.execute(
            "INSERT INTO curriculum_courses (code, name, year, semester, term, credits, created_at) VALUES (?,?,?,?,?,?,?)",
            (body.code.strip().upper(), body.name.strip(), body.year, sem, term, body.credits, iso_now()),
        )
        conn.commit()
        return {"course": dict_row(conn.execute("SELECT * FROM curriculum_courses WHERE id=?", (cur.lastrowid,)).fetchone())}
    finally:
        conn.close()


@app.post("/api/curriculum/bulk")
def api_bulk_courses(body: CourseBulkBody):
    """Import all 4 years of courses via structured JSON list OR simple lines: 'Y1 S1 | CS101 | Intro to CS | 4'."""
    to_insert: list[tuple[str, str, int, int, str, int, str]] = []
    if body.courses:
        for c in body.courses:
            sem, term = _resolve_sem_term(c.year, c.semester, c.term)
            to_insert.append((c.code.strip().upper(), c.name.strip(), c.year, sem, term, c.credits, iso_now()))
    elif body.text:
        for raw_line in body.text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            parts = [p.strip() for p in re.split(r"[|,;\t]+", line) if p.strip()]
            if len(parts) < 2:
                continue
            # Support "Y2 S3 | CS201 | Data Structures | 4" OR "2 | 3 | CS201 | Data Structures"
            yr, sem, code, name, creds = 1, 1, "", "", 3
            m = re.match(r"^[Yy]?([1-4])\s*[Ss]?([1-8])$", parts[0])
            if m and len(parts) >= 3:
                yr, sem = int(m.group(1)), int(m.group(2))
                code, name = parts[1].upper(), parts[2]
                if len(parts) >= 4 and parts[3].isdigit():
                    creds = max(1, min(10, int(parts[3])))
            elif parts[0].isdigit() and len(parts) >= 4 and parts[1].isdigit():
                yr, sem = max(1, min(4, int(parts[0]))), max(1, min(8, int(parts[1])))
                code, name = parts[2].upper(), parts[3]
                if len(parts) >= 5 and parts[4].isdigit():
                    creds = max(1, min(10, int(parts[4])))
            else:
                code, name = parts[0].upper(), parts[1]
            term = "Fall" if sem % 2 == 1 else "Spring"
            to_insert.append((code, name, yr, sem, term, creds, iso_now()))
    if not to_insert:
        raise HTTPException(400, "No valid courses parsed.")
    conn = get_conn()
    try:
        conn.executemany(
            "INSERT INTO curriculum_courses (code, name, year, semester, term, credits, created_at) VALUES (?,?,?,?,?,?,?)",
            to_insert,
        )
        conn.commit()
        return {"added": len(to_insert), **_fetch_curriculum(conn)}
    finally:
        conn.close()


@app.delete("/api/curriculum/courses/{course_id}")
def api_delete_course(course_id: int):
    conn = get_conn()
    try:
        conn.execute("DELETE FROM curriculum_courses WHERE id=?", (course_id,))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# RAG (Ask Campus — live public DB only, ZERO PII leak)
# ---------------------------------------------------------------------------

class RagAskBody(BaseModel):
    question: str


@app.post("/api/rag/ask")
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


# ---------------------------------------------------------------------------
# Static Uploads & Built React SPA
# ---------------------------------------------------------------------------

app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(404, "API route not found")
    if FRONTEND_DIST.exists():
        candidate = (FRONTEND_DIST / full_path).resolve()
        if full_path and candidate.is_file() and str(candidate).startswith(str(FRONTEND_DIST.resolve())):
            return FileResponse(candidate)
        index = FRONTEND_DIST / "index.html"
        if index.is_file():
            return FileResponse(index)
    return {"status": "CampusBrain API running", "hint": "Build frontend to serve UI from this port."}
