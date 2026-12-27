from __future__ import annotations

import re
import secrets

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from db import dict_row, dict_rows, get_conn, iso_now
from helpers import (
    SENSITIVE_CATEGORIES,
    auto_match_sensitive,
    public_lf_item,
    sanitize_public_text,
    save_safe_image,
)
from llm import analyze_found_item

router = APIRouter(tags=["Lost & Found (Privacy-Aware P2P)"])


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
    claim_code: str = ""
    handoff_note: str | None = None


class StatusBody(BaseModel):
    status: str


def _public_claim(row: dict) -> dict:
    """Mask sensitive claim details so codes and owner aliases cannot leak on public feeds."""
    is_sens = bool(row.get("is_sensitive"))
    return {
        "id": row["id"],
        "found_item_id": row["found_item_id"],
        "claimant_alias": "Verified Owner" if is_sens else row["claimant_alias"],
        "claim_code": "REDACTED" if is_sens else row["claim_code"],
        "match_confidence": row["match_confidence"],
        "handoff_note": "Private verified handoff — owner shows code or last 4 digits." if is_sens else row["handoff_note"],
        "status": row["status"],
        "created_at": row["created_at"],
        "public_title": row["public_title"],
        "is_sensitive": is_sens,
        "location_text": row["location_text"],
    }


@router.get("/api/lost-found")
def api_list_lost_found():
    conn = get_conn()
    try:
        rows = dict_rows(conn.execute("SELECT * FROM lost_found_items ORDER BY id DESC LIMIT 50").fetchall())
        items = [public_lf_item(r) for r in rows]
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
        return {"items": items, "claims": [_public_claim(c) for c in claims]}
    finally:
        conn.close()


@router.get("/api/lost-found/{item_id}")
def api_get_lost_found_item(item_id: int):
    conn = get_conn()
    try:
        row = dict_row(conn.execute("SELECT * FROM lost_found_items WHERE id=?", (item_id,)).fetchone())
        if not row:
            raise HTTPException(404, "Item not found")
        return {"item": public_lf_item(row)}
    finally:
        conn.close()


@router.delete("/api/lost-found/{item_id}")
def api_delete_lost_found_item(item_id: int):
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM lost_found_items WHERE id=?", (item_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(404, "Item not found")
        return {"ok": True}
    finally:
        conn.close()


@router.post("/api/lost-found/found")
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

    pub_title = sanitize_public_text(parsed.get("public_title") or ("Sensitive ID Card Found" if is_sens else "Found Item"), owner_name, last4)
    pub_desc = sanitize_public_text(
        parsed.get("public_description") or ("Personal document redacted for privacy." if is_sens else "Found on campus."),
        owner_name,
        last4,
    )
    if is_sens and "redacted" not in pub_title.lower():
        pub_title = f"Sensitive {cat.replace('_', ' ').title()} (Redacted)"

    # Hard privacy firewall: NEVER save sensitive ID photo to disk
    img_path = None if is_sens else save_safe_image(raw, "lf")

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
        matches = auto_match_sensitive(conn, new_id, owner_name, last4) if is_sens else 0
        conn.commit()
        row = dict_row(conn.execute("SELECT * FROM lost_found_items WHERE id=?", (new_id,)).fetchone())
        return {
            "item": public_lf_item(row),
            "latency_ms": ms,
            "auto_matches_created": matches,
            "privacy_action": "ID detected locally — name, digits & photo hidden from public feed." if is_sens else "Safe item — displayed publicly for P2P claim.",
        }
    finally:
        conn.close()


@router.post("/api/lost-found/lost")
def api_lf_lost(body: LostReportBody):
    cat = (body.category or "other").lower()
    is_sens = 1 if cat in SENSITIVE_CATEGORIES else 0
    owner_name = (body.owner_name or "").strip() or None if is_sens else None
    last4 = re.sub(r"\D", "", body.id_last4 or "")[-4:] or None if is_sens else None
    pub_title = sanitize_public_text(body.title, owner_name, last4) if is_sens else body.title.strip()
    if is_sens and "redacted" not in pub_title.lower():
        pub_title = f"Lost {cat.replace('_', ' ').title()} (Private Match)"
    pub_desc = sanitize_public_text(body.description or "Reported missing — contact via private claim.", owner_name, last4) if is_sens else (body.description or "Reported missing.")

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
        return {"item": public_lf_item(row), "auto_matches_created": matched}
    finally:
        conn.close()


@router.post("/api/lost-found/check-match")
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


@router.post("/api/lost-found/claims")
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


@router.post("/api/lost-found/claims/{claim_id}/verify")
def api_verify_claim(claim_id: int, body: VerifyClaimBody):
    conn = get_conn()
    try:
        claim = conn.execute("SELECT * FROM p2p_claims WHERE id=?", (claim_id,)).fetchone()
        if not claim:
            raise HTTPException(404, "Claim not found")
        found = conn.execute("SELECT * FROM lost_found_items WHERE id=?", (claim["found_item_id"],)).fetchone()
        if found and found["is_sensitive"]:
            provided_code = body.claim_code.strip().upper()
            provided_last4 = re.sub(r"\D", "", body.last4 or "")[-4:]
            code_ok = bool(provided_code) and secrets.compare_digest(provided_code, (claim["claim_code"] or "").upper())
            stored_last4 = (found["private_id_last4"] or "").strip()
            last4_ok = bool(stored_last4 and provided_last4) and secrets.compare_digest(provided_last4, stored_last4)
            if not code_ok and not last4_ok:
                raise HTTPException(403, "Verification failed — provide the matching claim code or last 4 digits of the ID.")
        note = body.handoff_note or claim["handoff_note"]
        conn.execute("UPDATE p2p_claims SET status='completed', handoff_note=? WHERE id=?", (note, claim_id))
        conn.execute("UPDATE lost_found_items SET status='returned' WHERE id=?", (claim["found_item_id"],))
        if claim["lost_report_id"]:
            conn.execute("UPDATE lost_found_items SET status='returned' WHERE id=?", (claim["lost_report_id"],))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@router.patch("/api/lost-found/{item_id}/status")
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
