from __future__ import annotations

import re

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile

from db import dict_row, dict_rows, get_conn, iso_now, iso_offset
from helpers import (
    SENSITIVE_CATEGORIES,
    auto_match_sensitive,
    compute_study_summary,
    fetch_tables_with_state,
    make_cluster_id,
    public_lf_item,
    read_image_upload,
    sanitize_public_text,
    save_safe_image_async,
)
from llm import analyze_snap, check_llm_health, get_ai_status, model_for
from persona import use_student

router = APIRouter(tags=["Overview & Snap"], dependencies=[Depends(use_student)])


@router.get("/api/ai/status")
async def api_ai_status():
    healthy = await check_llm_health()
    return {**get_ai_status(), "online": healthy}


@router.get("/api/overview")
async def api_overview():
    conn = get_conn()
    try:
        tables = fetch_tables_with_state(conn)
        free_lib = sum(1 for t in tables if t["zone"] == "library" and not t["occupied"])
        free_cmp = sum(1 for t in tables if t["zone"] == "campus" and not t["occupied"])
        collab_active = sum(1 for t in tables if t["zone"] == "campus" and t["occupied"] and t["session"]["collab_enabled"])
        soon = [t["session"]["minutes_left"] for t in tables if t["occupied"]]

        meals = dict_rows(conn.execute(
            "SELECT * FROM meal_pulses WHERE id IN (SELECT MAX(id) FROM meal_pulses GROUP BY venue) ORDER BY id DESC"
        ).fetchall())
        latest_wait = meals[0]["est_wait_min"] if meals else 0
        best_meal = min(meals, key=lambda x: x["est_wait_min"], default=None)
        density_summary = {
            "latest_wait_min": latest_wait,
            "best_venue": best_meal["venue"] if best_meal else None,
            "best_wait_min": best_meal["est_wait_min"] if best_meal else 0,
            "best_crowd_level": best_meal["crowd_level"] if best_meal else "low",
        }

        lf_open = conn.execute("SELECT COUNT(*) FROM lost_found_items WHERE status != 'returned'").fetchone()[0]
        lf_sensitive = conn.execute("SELECT COUNT(*) FROM lost_found_items WHERE is_sensitive=1 AND status != 'returned'").fetchone()[0]
        comp_open = conn.execute("SELECT COUNT(*) FROM complaints WHERE status != 'resolved'").fetchone()[0]
        comp_urgent = conn.execute("SELECT COUNT(*) FROM complaints WHERE status != 'resolved' AND severity >= 3").fetchone()[0]

        study = compute_study_summary(conn)
        next_final = next((f for f in study["finals"] if f["days_left"] >= 0), None)

        return {
            "library": {"free_library": free_lib, "free_campus": free_cmp, "collab_active": collab_active, "next_free_min": min(soon) if soon else 0},
            "yogunluk": density_summary,
            "meal": density_summary,
            "lost_found": {"active": lf_open, "sensitive_redacted": lf_sensitive},
            "complaints": {"open": comp_open, "urgent": comp_urgent},
            "study": {"weekly_hours": study["total_hours"], "avg_focus": study["avg_focus_score"], "next_final": next_final["course"] if next_final else None, "next_final_days": next_final["days_left"] if next_final else None},
            "ai": {**get_ai_status(), "online": await check_llm_health()},
        }
    finally:
        conn.close()


@router.post("/api/snap")
async def api_universal_snap(
    image: UploadFile = File(...),
    location: str = Form("Central Campus"),
    building: str = Form("Engineering Hall"),
    note: str = Form(""),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    from urllib.parse import unquote
    from routers import yogunluk as yog_mod
    from routers import lost_found as lf_mod

    raw = await read_image_upload(image)
    viewer_id = unquote(x_user_id).strip() if x_user_id else None
    parsed, ms = await analyze_snap(raw, note)
    route = (parsed.get("route") or "complaint").lower()
    conn = get_conn()
    try:
        if route == "meal":
            known_venues = {"Main Dining Hall", "Engineering Cafe", "North Bistro"}
            venue = building if building in known_venues else (parsed.get("venue") or "Main Dining Hall")
            est_people = max(0, int(parsed.get("est_people") or 10))
            est_wait = max(0, int(parsed.get("est_wait_min") or max(1, est_people // 3)))
            crowd = parsed.get("crowd_level") if parsed.get("crowd_level") in ("low", "medium", "high") else ("low" if est_wait <= 4 else "medium" if est_wait <= 10 else "high")
            cur = conn.execute(
                "INSERT INTO meal_pulses (venue, est_people, est_wait_min, crowd_level, note, created_at, expires_at) VALUES (?,?,?,?,?,?,?)",
                (venue, est_people, est_wait, crowd, parsed.get("description") or "Live queue snapshot (photo discarded).", iso_now(), iso_offset(minutes=45)),
            )
            pulse_id = cur.lastrowid
            yog_mod._ensure_density_table(conn)
            pct = yog_mod._estimate_density_percent(crowd, est_people, est_wait)
            conn.execute(
                "INSERT OR REPLACE INTO density_meta (pulse_id, density_percent, media_type, frames_analyzed, trend, model_used) VALUES (?,?,?,?,?,?)",
                (pulse_id, pct, "image", 1, "steady", model_for("vision")),
            )
            conn.commit()
            return {"route": "meal", "latency_ms": ms, "privacy_note": "Raw image discarded immediately in RAM.", "record": dict_row(conn.execute("SELECT * FROM meal_pulses WHERE id=?", (pulse_id,)).fetchone())}

        if route == "lost_found":
            lf_mod._ensure_lf_tables(conn)
            cat = (parsed.get("category") or "other").lower()
            is_sens = 1 if (parsed.get("is_sensitive") or cat in SENSITIVE_CATEGORIES) else 0
            owner_name = parsed.get("private_owner_name") if is_sens else None
            raw_last4 = str(parsed.get("private_id_last4") or "")
            last4 = re.sub(r"\D", "", raw_last4)[-4:] if (is_sens and raw_last4) else None
            pub_title = sanitize_public_text(parsed.get("title") or ("Sensitive ID Card Found" if is_sens else "Found Item"), owner_name, last4)
            pub_desc = sanitize_public_text(
                parsed.get("description") or ("Personal document redacted for privacy. Owner can verify privately." if is_sens else "Found on campus."),
                owner_name,
                last4,
            )
            if is_sens and "redacted" not in pub_title.lower():
                pub_title = f"Sensitive {cat.replace('_', ' ').title()} (Redacted)"
            img_path = None if is_sens else await save_safe_image_async(raw, "lf")
            cur = conn.execute(
                """
                INSERT INTO lost_found_items
                    (entry_type, category, is_sensitive, public_title, public_description, private_owner_name, private_id_last4, image_path, location_text, building, status, reporter_alias, created_at)
                VALUES ('found',?,?,?,?,?,?,?,?,?,'open',?,?)
                """,
                (cat, is_sens, pub_title, pub_desc, owner_name, last4, img_path, location, building, viewer_id or "Campus Snap", iso_now()),
            )
            new_id = cur.lastrowid
            if viewer_id:
                conn.execute(
                    "INSERT OR REPLACE INTO lf_item_meta (item_id, user_id) VALUES (?, ?)",
                    (new_id, viewer_id),
                )
            matches = auto_match_sensitive(conn, new_id, owner_name, last4) if is_sens else len(lf_mod.find_matches(conn, new_id, min_score=60.0, persist=True))
            conn.commit()
            row = dict_row(conn.execute("SELECT * FROM lost_found_items WHERE id=?", (new_id,)).fetchone())
            return {
                "route": "lost_found",
                "latency_ms": ms,
                "auto_matches_created": matches,
                "privacy_note": "Sensitive ID detected — photo dropped and owner name hidden from public feed." if is_sens else "Safe item saved privately — only you and a match can see it.",
                "record": public_lf_item(row),
            }

        title = parsed.get("title") or "Campus Issue Report"
        cat = parsed.get("category") or "facility"
        sev = max(1, min(4, int(parsed.get("severity") or 2)))
        summary = parsed.get("description") or note or "Reported via Campus Snap."
        team = parsed.get("suggested_team") or "Campus Facilities"
        cluster = make_cluster_id(building, cat, title)
        now = iso_now()
        existing = conn.execute(
            "SELECT * FROM complaints WHERE cluster_id=? AND status != 'resolved' ORDER BY id DESC LIMIT 1",
            (cluster,),
        ).fetchone()
        if existing:
            comp_id = existing["id"]
            conn.execute(
                "UPDATE complaints SET report_count=report_count+1, severity=MAX(severity, ?) WHERE id=?",
                (sev, comp_id),
            )
            dedup = True
            status_val = existing["status"]
        else:
            img_path = await save_safe_image_async(raw, "cmp")
            comp_id = conn.execute(
                """
                INSERT INTO complaints (title, category, severity, summary, suggested_team, image_path, building, location_text, cluster_id, report_count, status, created_at)
                VALUES (?,?,?,?,?,?,?,?,?,1,'open',?)
                """,
                (title, cat, sev, summary, team, img_path, building, location, cluster, now),
            ).lastrowid
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='complaint_events'").fetchone():
                conn.execute(
                    "INSERT INTO complaint_events (complaint_id, status, actor, note, created_at) VALUES (?,?,?,?,?)",
                    (comp_id, "open", "system", None, now),
                )
            dedup = False
            status_val = "open"
        if viewer_id and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='complaint_reports'").fetchone():
            joined = conn.execute("SELECT COALESCE(MAX(id), 0) FROM complaint_events").fetchone()[0] if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='complaint_events'").fetchone() else 0
            rec_img = conn.execute("SELECT image_path FROM complaints WHERE id=?", (comp_id,)).fetchone()[0]
            conn.execute(
                """INSERT INTO complaint_reports
                   (complaint_id, user_id, note, image_path, title, summary, category, severity, priority, building, location_text, ai_status, needs_review, initial_status, joined_event_id, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (comp_id, viewer_id, note or summary, rec_img, title, summary, cat, sev, min(10, sev * 2), building, location, "ok", 0, status_val, joined, now),
            )
        conn.commit()
        return {"route": "complaint", "deduplicated": dedup, "latency_ms": ms, "record": dict_row(conn.execute("SELECT * FROM complaints WHERE id=?", (comp_id,)).fetchone())}
    finally:
        conn.close()
