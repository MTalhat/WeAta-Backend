from __future__ import annotations

import asyncio
import io
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, UploadFile
from PIL import Image

from db import UPLOADS_DIR, dict_row, dict_rows, iso_now, utc_now
from llm import resize_image_bytes
from persona import student

SENSITIVE_CATEGORIES = {"id_card", "bank_card", "passport", "license", "student_id", "drivers_license"}
MAX_IMAGE_BYTES = 12 * 1024 * 1024
CLUSTER_STOP_WORDS = {"broken", "missing", "issue", "problem", "large", "small", "needs", "damaged", "faulty", "near", "very", "with", "from", "this", "that", "there"}


def _verify_image(data: bytes) -> None:
    with Image.open(io.BytesIO(data)) as img:
        img.verify()


async def read_image_upload(file: UploadFile, max_bytes: int = MAX_IMAGE_BYTES) -> bytes:
    """Validate content type, size, and image bytes before processing uploaded images."""
    ctype = (file.content_type or "").split(";")[0].strip().lower()
    if ctype and not ctype.startswith("image/") and ctype != "application/octet-stream":
        raise HTTPException(400, f"Expected an image upload, got {file.content_type}.")
    raw = await file.read()
    if not raw:
        raise HTTPException(400, "Empty image upload.")
    if len(raw) > max_bytes:
        raise HTTPException(413, f"Image too large (max {max_bytes // (1024 * 1024)} MB).")
    try:
        await asyncio.to_thread(_verify_image, raw)
    except Exception:
        raise HTTPException(400, "Uploaded file is not a valid image.") from None
    return raw


def parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def minutes_until(ts: str | None) -> int:
    dt = parse_iso(ts)
    if not dt:
        return 0
    diff = (dt - utc_now()).total_seconds()
    return max(0, int((diff + 59) // 60))


def sanitize_public_text(text: str, owner_name: str | None, last4: str | None) -> str:
    cleaned = text or ""
    if owner_name:
        for part in re.split(r"\s+", owner_name.strip()):
            if len(part) >= 2:
                cleaned = re.sub(re.escape(part), "[REDACTED]", cleaned, flags=re.IGNORECASE)
    if last4 and len(last4.strip()) >= 3:
        cleaned = cleaned.replace(last4.strip(), "****")
    return cleaned.strip()


def save_safe_image(raw_bytes: bytes, prefix: str) -> str:
    jpeg_bytes = resize_image_bytes(raw_bytes, max_side=768)
    filename = f"{prefix}-{uuid.uuid4().hex[:10]}.jpg"
    path = UPLOADS_DIR / filename
    path.write_bytes(jpeg_bytes)
    return f"/uploads/{filename}"


async def save_safe_image_async(raw_bytes: bytes, prefix: str) -> str:
    """Offload CPU-bound PIL image resizing off the asyncio event loop."""
    jpeg_bytes = await asyncio.to_thread(resize_image_bytes, raw_bytes, 768)
    filename = f"{prefix}-{uuid.uuid4().hex[:10]}.jpg"
    path = UPLOADS_DIR / filename
    await asyncio.to_thread(path.write_bytes, jpeg_bytes)
    return f"/uploads/{filename}"


def make_cluster_id(building: str, category: str, title: str) -> str:
    b = re.sub(r"[^a-z0-9]+", "-", (building or "campus").lower()).strip("-")
    c = re.sub(r"[^a-z0-9]+", "-", (category or "other").lower()).strip("-")
    words = [w for w in re.findall(r"[a-z0-9]+", (title or "").lower()) if len(w) >= 4 and w not in CLUSTER_STOP_WORDS]
    key = words[0] if words else "issue"
    return f"{b}-{c}-{key}"


def notify_seat_watchers(conn, table_id: str) -> list[str]:
    rows = conn.execute(
        "SELECT watcher_id FROM seat_watchers WHERE UPPER(table_id)=UPPER(?) AND notified=0",
        (table_id,),
    ).fetchall()
    watcher_ids = [r[0] for r in rows]
    if watcher_ids:
        conn.execute(
            "UPDATE seat_watchers SET notified=1 WHERE UPPER(table_id)=UPPER(?) AND notified=0",
            (table_id,),
        )
    return watcher_ids


def expire_stale_sessions(conn) -> list[dict[str, Any]]:
    now_iso = iso_now()
    rows = conn.execute(
        """
        SELECT id, table_id, duration_min, course_tag, distraction_count, away_seconds, status, started_at, student
        FROM table_sessions
        WHERE status IN ('focus', 'break') AND ends_at <= ?
        """,
        (now_iso,),
    ).fetchall()
    expired_events: list[dict[str, Any]] = []
    for r in rows:
        conn.execute("UPDATE table_sessions SET status='ended' WHERE id=?", (r["id"],))
        watchers = notify_seat_watchers(conn, r["table_id"])
        table = conn.execute("SELECT id, label, building, zone FROM tables WHERE id=?", (r["table_id"],)).fetchone()
        zone = table["zone"] if table else "library"
        if r["duration_min"] >= 5:
            score = max(40, 100 - int(r["distraction_count"]) * 6 - int(r["away_seconds"]) // 20)
            conn.execute(
                """
                INSERT INTO study_logs (student, course, table_id, zone, minutes, distraction_count, away_seconds, focus_score, source, logged_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (r["student"] or "", r["course_tag"] or "General Study", r["table_id"], zone, r["duration_min"], r["distraction_count"], r["away_seconds"], score, "pomodoro", now_iso),
            )
        if table:
            expired_events.append({
                "table_id": table["id"],
                "label": table["label"],
                "building": table["building"],
                "zone": table["zone"],
                "watchers": watchers,
            })
    if rows:
        conn.commit()
    return expired_events


def fetch_tables_with_state(conn, watcher_id: str | None = None) -> list[dict[str, Any]]:
    expire_stale_sessions(conn)
    tables = dict_rows(
        conn.execute(
            "SELECT id, label, building, floor, zone, has_outlet, capacity, pos_x, pos_y FROM tables ORDER BY zone DESC, id ASC"
        ).fetchall()
    )
    result = []
    for t in tables:
        sess = dict_row(
            conn.execute(
                """
                SELECT id, status, duration_min, started_at, ends_at, break_until,
                       collab_enabled, course_tag, collab_note, distraction_count, away_seconds, owner_alias
                FROM table_sessions
                WHERE table_id = ? AND status IN ('focus', 'break')
                ORDER BY id DESC LIMIT 1
                """,
                (t["id"],),
            ).fetchone()
        )
        watcher_count = conn.execute(
            "SELECT COUNT(*) FROM seat_watchers WHERE table_id = ? AND notified = 0",
            (t["id"],),
        ).fetchone()[0]
        is_watching = False
        if watcher_id:
            w = conn.execute(
                "SELECT id FROM seat_watchers WHERE table_id = ? AND watcher_id = ? AND notified = 0",
                (t["id"], watcher_id),
            ).fetchone()
            is_watching = w is not None
        t["watcher_count"] = watcher_count
        t["is_watching"] = is_watching
        if sess:
            mins_left = minutes_until(sess["ends_at"])
            break_left = minutes_until(sess["break_until"]) if sess["status"] == "break" else 0
            # Strict zone rule: library tables never advertise collaborative mode.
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


def public_lf_item(row: dict[str, Any]) -> dict[str, Any]:
    """Never expose private_owner_name, private_id_last4, or sensitive image paths."""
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


def auto_match_sensitive(conn, found_id: int, owner_name: str | None, last4: str | None) -> int:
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


def fetch_curriculum(conn, faculty: str | None = None, student_id: str | None = None) -> dict[str, Any]:
    from db import FACULTIES

    sid = student_id if student_id is not None else student()
    prof = dict_row(conn.execute("SELECT * FROM student_profiles WHERE student = ?", (sid,)).fetchone())
    if not prof and sid == "":
        prof = dict_row(conn.execute("SELECT * FROM student_profile WHERE id = 1").fetchone())
    if not prof:
        prof = {
            "id": 1,
            "student": sid,
            "student_name": "Student",
            "major": "Bilgisayar Mühendisliği",
            "current_year": 2,
            "current_semester": 3,
        }
    prof.setdefault("id", 1)
    active_faculty = faculty or prof.get("major") or "Bilgisayar Mühendisliği"
    courses = dict_rows(
        conn.execute(
            "SELECT * FROM curriculum_courses WHERE faculty = ? ORDER BY year ASC, semester ASC, code ASC",
            (active_faculty,),
        ).fetchall()
    )
    current_courses = [c for c in courses if c["semester"] == prof["current_semester"]]
    return {
        "profile": prof,
        "faculties": FACULTIES,
        "active_faculty": active_faculty,
        "courses": courses,
        "current_courses": current_courses,
    }


def compute_study_summary(conn, student_id: str | None = None) -> dict[str, Any]:
    sid = student_id if student_id is not None else student()
    now = utc_now()
    seven_days_ago = (now - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
    logs = dict_rows(
        conn.execute(
            "SELECT * FROM study_logs WHERE student = ? AND logged_at >= ? ORDER BY logged_at DESC",
            (sid, seven_days_ago.isoformat()),
        ).fetchall()
    )
    daily: dict[str, dict[str, Any]] = {}
    for i in range(6, -1, -1):
        d = now.date() - timedelta(days=i)
        daily[d.isoformat()] = {"date": d.isoformat(), "label": d.strftime("%a"), "minutes": 0, "distractions": 0}

    by_course: dict[str, dict[str, Any]] = {}
    total_min = 0
    total_dist = 0
    total_away = 0
    score_sum = 0
    for log in logs:
        dt = parse_iso(log["logged_at"])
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

    curr = fetch_curriculum(conn, student_id=sid)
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
