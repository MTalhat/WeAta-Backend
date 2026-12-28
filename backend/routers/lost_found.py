from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from db import dict_row, dict_rows, get_conn, iso_now, iso_offset
from helpers import (
    SENSITIVE_CATEGORIES,
    auto_match_sensitive,
    parse_iso,
    public_lf_item,
    read_image_upload,
    sanitize_public_text,
    save_safe_image,
)
from llm import (
    _chat,
    analyze_found_item,
    bytes_to_data_url,
    extract_json,
    lost_found_model,
    model_for,
    roles_configured,
    resize_image_bytes,
)
from realtime import hub

router = APIRouter(tags=["Lost & Found (Privacy-Aware P2P)"])

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")
GEMINI_FALLBACK_MODELS: tuple[str, ...] = (
    "gemini-flash-lite-latest",
    "gemini-2.5-flash",
)
GEMINI_TIMEOUT = float(os.environ.get("GEMINI_TIMEOUT", "6"))

# ---------------------------------------------------------------------------
# Normalization Dictionaries (Turkish + English)
# ---------------------------------------------------------------------------

_TR_FOLD_TABLE = str.maketrans({
    "ç": "c",
    "ğ": "g",
    "ı": "i",
    "ö": "o",
    "ş": "s",
    "ü": "u",
})

CATEGORY_ALIASES: dict[str, str] = {
    # Sensitive ID / documents
    "id_card": "id_card",
    "student_id": "id_card",
    "ogrenci karti": "id_card",
    "ogrenci karti/cuzdan": "id_card",
    "kimlik": "id_card",
    "kimlik karti": "id_card",
    "kart": "id_card",
    "bank_card": "bank_card",
    "banka karti": "bank_card",
    "kredi karti": "bank_card",
    "passport": "passport",
    "pasaport": "passport",
    "license": "license",
    "drivers_license": "license",
    "ehliyet": "license",
    # Non-sensitive campus categories
    "wallet": "wallet",
    "cuzdan": "wallet",
    "kartlik": "wallet",
    "headphones": "headphones",
    "kulaklik": "headphones",
    "airpods": "headphones",
    "earbuds": "headphones",
    "earphones": "headphones",
    "headset": "headphones",
    "clothing": "clothing",
    "atki/giysi": "clothing",
    "atki": "clothing",
    "scarf": "clothing",
    "giysi": "clothing",
    "ceket": "clothing",
    "mont": "clothing",
    "jacket": "clothing",
    "hoodie": "clothing",
    "sweatshirt": "clothing",
    "kazak": "clothing",
    "hirka": "clothing",
    "bere": "clothing",
    "sapka": "clothing",
    "eldiven": "clothing",
    "keys": "keys",
    "key": "keys",
    "anahtar": "keys",
    "anahtarlik": "keys",
    "bottle": "bottle",
    "water_bottle": "bottle",
    "termos/matara": "bottle",
    "termos": "bottle",
    "matara": "bottle",
    "suluk": "bottle",
    "thermos": "bottle",
    "flask": "bottle",
    "mug": "bottle",
    "electronics": "electronics",
    "elektronik/sarj aleti": "electronics",
    "elektronik": "electronics",
    "sarj aleti": "charger",
    "sarj": "charger",
    "charger": "charger",
    "adapter": "charger",
    "adaptor": "charger",
    "powerbank": "electronics",
    "kablo": "charger",
    "cable": "charger",
    "mouse": "mouse",
    "fare": "mouse",
    "laptop": "electronics",
    "tablet": "electronics",
    "telefon": "electronics",
    "phone": "electronics",
    "usb": "electronics",
    "book": "book",
    "kitap/defter": "book",
    "kitap": "book",
    "defter": "book",
    "notebook": "book",
    "ajanda": "book",
    "dosya": "book",
    "glasses": "glasses",
    "gozluk": "glasses",
    "gunes gozlugu": "glasses",
    "sunglasses": "glasses",
    "bag": "bag",
    "canta": "bag",
    "sirt cantasi": "bag",
    "backpack": "bag",
    "kalemlik": "bag",
    "other": "other",
    "diger": "other",
    "semsiye": "other",
    "umbrella": "other",
}

CATEGORY_DISPLAY_TR: dict[str, str] = {
    "id_card": "Öğrenci Kartı/Kimlik",
    "bank_card": "Banka/Kredi Kartı",
    "passport": "Pasaport",
    "license": "Ehliyet",
    "wallet": "Cüzdan",
    "headphones": "Kulaklık",
    "clothing": "Atkı/Giysi",
    "keys": "Anahtar",
    "bottle": "Termos/Matara",
    "electronics": "Elektronik/Şarj Aleti",
    "charger": "Elektronik/Şarj Aleti",
    "mouse": "Elektronik/Mouse",
    "book": "Kitap/Defter",
    "glasses": "Gözlük",
    "bag": "Çanta",
    "other": "Diğer",
}

COMPATIBLE_CATEGORY_GROUPS: list[set[str]] = [
    {"electronics", "charger", "mouse"},
    {"id_card", "student_id", "wallet"},
]

COLOR_ALIASES: dict[str, str] = {
    "siyah": "siyah",
    "black": "siyah",
    "matte black": "siyah",
    "mat siyah": "siyah",
    "antrasit": "antrasit",
    "charcoal": "antrasit",
    "fume": "fume",
    "beyaz": "beyaz",
    "white": "beyaz",
    "krem": "krem",
    "cream": "krem",
    "ekru": "krem",
    "bej": "bej",
    "beige": "bej",
    "gri": "gri",
    "gray": "gri",
    "grey": "gri",
    "acik gri": "acik gri",
    "koyu gri": "koyu gri",
    "gumus": "gumus",
    "silver": "gumus",
    "mavi": "mavi",
    "blue": "mavi",
    "lacivert": "lacivert",
    "navy": "lacivert",
    "koyu mavi": "koyu mavi",
    "dark blue": "koyu mavi",
    "acik mavi": "acik mavi",
    "light blue": "acik mavi",
    "turkuaz": "turkuaz",
    "teal": "turkuaz",
    "cyan": "turkuaz",
    "kirmizi": "kirmizi",
    "red": "kirmizi",
    "bordo": "bordo",
    "burgundy": "bordo",
    "maroon": "bordo",
    "visne": "bordo",
    "koyu kirmizi": "bordo",
    "pembe": "pembe",
    "pink": "pembe",
    "fusya": "pembe",
    "yesil": "yesil",
    "green": "yesil",
    "koyu yesil": "koyu yesil",
    "acik yesil": "acik yesil",
    "haki": "haki",
    "khaki": "haki",
    "olive": "haki",
    "zeytin": "haki",
    "mint": "yesil",
    "sari": "sari",
    "yellow": "sari",
    "hardal": "hardal",
    "mustard": "hardal",
    "altin": "altin",
    "gold": "altin",
    "turuncu": "turuncu",
    "orange": "turuncu",
    "mor": "mor",
    "purple": "mor",
    "lila": "lila",
    "lilac": "lila",
    "eflatun": "lila",
    "murdum": "mor",
    "kahverengi": "kahverengi",
    "kahve": "kahverengi",
    "brown": "kahverengi",
    "taba": "kahverengi",
    "kamel": "bej",
    "seffaf": "seffaf",
    "transparent": "seffaf",
    "clear": "seffaf",
}

COLOR_GROUPS: list[set[str]] = [
    {"mavi", "lacivert", "koyu mavi", "acik mavi", "turkuaz"},
    {"kirmizi", "bordo", "pembe"},
    {"siyah", "antrasit", "koyu gri", "fume"},
    {"beyaz", "krem", "bej", "gumus", "acik gri"},
    {"gri", "gumus", "fume", "antrasit", "acik gri", "koyu gri"},
    {"yesil", "koyu yesil", "acik yesil", "haki", "turkuaz"},
    {"kahverengi", "bej"},
    {"sari", "hardal", "altin", "turuncu"},
    {"mor", "lila", "bordo"},
]

MATERIAL_ALIASES: dict[str, str] = {
    "orgu": "orgu",
    "knit": "orgu",
    "knitted": "orgu",
    "yun": "orgu",
    "wool": "orgu",
    "triko": "orgu",
    "kumas": "kumas",
    "fabric": "kumas",
    "bez": "kumas",
    "pamuk": "kumas",
    "cotton": "kumas",
    "deri": "deri",
    "leather": "deri",
    "suet": "deri",
    "metal": "metal",
    "celik": "metal",
    "steel": "metal",
    "aluminyum": "metal",
    "aluminum": "metal",
    "insulated": "metal",
    "plastik": "plastik",
    "plastic": "plastik",
    "silikon": "silikon",
    "silicone": "silikon",
    "kaucuk": "silikon",
    "rubber": "silikon",
    "cam": "cam",
    "glass": "cam",
    "ahsap": "ahsap",
    "wood": "ahsap",
    "kagit": "kagit",
    "paper": "kagit",
    "karton": "kagit",
}

MATERIAL_GROUPS: list[set[str]] = [
    {"orgu", "kumas"},
    {"plastik", "silikon"},
]

SIZE_ALIASES: dict[str, str] = {
    "kucuk": "kucuk",
    "small": "kucuk",
    "mini": "kucuk",
    "compact": "kucuk",
    "kompakt": "kucuk",
    "orta": "orta",
    "medium": "orta",
    "standart": "orta",
    "standard": "orta",
    "buyuk": "buyuk",
    "large": "buyuk",
    "big": "buyuk",
    "xl": "buyuk",
}

SIZE_ORDER: dict[str, int] = {"kucuk": 0, "orta": 1, "buyuk": 2}

ZONE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "muhendislik": ("muhendislik", "engineering", "eng hall", "muh"),
    "kutuphane": ("kutuphane", "library", "central library", "merkez kutuphane"),
    "yemekhane": ("yemekhane", "kantin", "cafeteria", "dining", "student union", "ogrenci merkezi"),
    "bilgisayar": ("cs building", "bilgisayar", "computer science", "bm binasi"),
    "ring_duragi": ("ring", "durak", "duragi", "otobus", "shuttle", "ana giris", "kapi"),
    "fen_edebiyat": ("fen", "edebiyat", "science", "amfi"),
    "spor_salonu": ("spor", "gym", "stadyum"),
    "yurt": ("yurt", "dorm", "kyk"),
}

ZONE_NEIGHBORS: dict[str, set[str]] = {
    "muhendislik": {"bilgisayar", "yemekhane", "ring_duragi"},
    "bilgisayar": {"muhendislik", "kutuphane"},
    "kutuphane": {"yemekhane", "bilgisayar", "fen_edebiyat", "ring_duragi"},
    "yemekhane": {"kutuphane", "muhendislik", "ring_duragi"},
    "ring_duragi": {"muhendislik", "kutuphane", "yemekhane", "yurt"},
    "fen_edebiyat": {"kutuphane", "yemekhane"},
    "spor_salonu": {"yurt", "ring_duragi"},
    "yurt": {"ring_duragi", "spor_salonu"},
}

GENERIC_ZONES = {"", "campus", "kampus", "bilinmiyor", "unknown", "belirsiz", "herhangi", "genel"}

KNOWN_BRANDS: tuple[str, ...] = (
    "apple", "airpods", "samsung", "sony", "jbl", "xiaomi", "huawei", "anker",
    "lenovo", "dell", "hp", "asus", "acer", "macbook", "logitech", "razer",
    "stanley", "contigo", "tupperware", "decathlon", "nike", "adidas", "puma",
    "zara", "mango", "mavi", "koton", "lcw", "rayban", "ray-ban", "casio",
    "baseus", "ugreen", "spigen", "bose", "sennheiser", "marshall", "beats",
    "philips", "monster", "msi", "eastpak", "herschel", "jansport",
)

STOPWORDS: set[str] = {
    "ve", "veya", "ile", "bir", "bu", "su", "o", "da", "de", "ki", "mi", "mu",
    "icin", "gibi", "kadar", "var", "yok", "olan", "oldu", "olmus", "unuttum",
    "kaybettim", "kayip", "buldum", "bulunan", "bulunmus", "esya", "esyam",
    "esyami", "kampus", "kampuste", "icerisinde", "icinde", "yaninda", "onunde",
    "yaklasik", "civari", "civarinda", "saat", "bugun", "dun", "sabah", "aksam",
    "ogle", "the", "and", "with", "for", "near", "found", "lost", "left",
    "item", "campus", "after", "has", "have", "from", "into", "that", "this",
    "benim", "bana", "biri", "kantininde", "kantin", "binasinda", "binasi",
    "masada", "sirada", "yerde", "ustunde", "altinda",
}


def _tr_lower(text: str | None) -> str:
    return (text or "").replace("İ", "i").replace("I", "ı").lower().replace("\u0307", "")


def _fold_tr(text: str | None) -> str:
    return _tr_lower(text).translate(_TR_FOLD_TABLE)


def _clean_opt_str(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s or _fold_tr(s) in {"null", "none", "n/a", "yok", "bilinmiyor", "unknown", "-"}:
        return None
    return s


def _normalize_category(raw: str | None) -> str:
    folded = re.sub(r"\s+", " ", _fold_tr(raw)).strip()
    if not folded:
        return "other"
    if folded in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[folded]
    for alias, canonical in CATEGORY_ALIASES.items():
        if len(alias) >= 4 and alias in folded:
            return canonical
    return folded.replace(" ", "_")


def _normalize_color(raw: str | None) -> str | None:
    val = _clean_opt_str(raw)
    if not val:
        return None
    folded = re.sub(r"\s+", " ", _fold_tr(val)).strip()
    if folded in COLOR_ALIASES:
        return COLOR_ALIASES[folded]
    for alias, canonical in COLOR_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", folded):
            return canonical
    return folded


def _normalize_material(raw: str | None) -> str | None:
    val = _clean_opt_str(raw)
    if not val:
        return None
    folded = re.sub(r"\s+", " ", _fold_tr(val)).strip()
    if folded in MATERIAL_ALIASES:
        return MATERIAL_ALIASES[folded]
    for alias, canonical in MATERIAL_ALIASES.items():
        if alias in folded:
            return canonical
    return folded


def _normalize_size(raw: str | None) -> str | None:
    val = _clean_opt_str(raw)
    if not val:
        return None
    folded = re.sub(r"\s+", " ", _fold_tr(val)).strip()
    if folded in SIZE_ALIASES:
        return SIZE_ALIASES[folded]
    for alias, canonical in SIZE_ALIASES.items():
        if alias in folded:
            return canonical
    return None


def _normalize_zone(location_zone: str | None, building: str | None = None, location_text: str | None = None) -> tuple[str | None, str]:
    """Return (canonical_zone_or_none, raw_folded_text)."""
    combined_parts = [p.strip() for p in (location_zone, building, location_text) if p and p.strip()]
    raw_folded = re.sub(r"\s+", " ", _fold_tr(" ".join(combined_parts))).strip()
    if not raw_folded or raw_folded in GENERIC_ZONES:
        return None, raw_folded
    for zone, keywords in ZONE_KEYWORDS.items():
        for kw in keywords:
            if kw in raw_folded:
                return zone, raw_folded
    return raw_folded, raw_folded


def _normalize_tags(tags: list[Any] | str | None) -> list[str]:
    if not tags:
        return []
    if isinstance(tags, str):
        raw_items = re.split(r"[,;/|]+", tags)
    else:
        raw_items = [str(t) for t in tags if t is not None]
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        cleaned = re.sub(r"\s+", " ", item.strip())
        key = _fold_tr(cleaned)
        if not key or len(key) < 2 or key in STOPWORDS or key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
    return out[:12]


def _normalize_attributes(raw: dict[str, Any] | None) -> dict[str, Any]:
    raw = raw or {}
    return {
        "primary_color": _normalize_color(raw.get("primary_color")),
        "secondary_color": _normalize_color(raw.get("secondary_color")),
        "brand": _clean_opt_str(raw.get("brand")),
        "material": _normalize_material(raw.get("material")),
        "size": _normalize_size(raw.get("size")),
        "distinctive_tags": _normalize_tags(raw.get("distinctive_tags")),
    }


def _merge_attributes(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    b = _normalize_attributes(base)
    o = _normalize_attributes(override)
    merged_tags = _normalize_tags((o.get("distinctive_tags") or []) + (b.get("distinctive_tags") or []))
    return {
        "primary_color": o["primary_color"] or b["primary_color"],
        "secondary_color": o["secondary_color"] or b["secondary_color"],
        "brand": o["brand"] or b["brand"],
        "material": o["material"] or b["material"],
        "size": o["size"] or b["size"],
        "distinctive_tags": merged_tags,
    }


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------


class ItemAttributes(BaseModel):
    primary_color: str | None = None
    secondary_color: str | None = None
    brand: str | None = None
    material: str | None = None
    size: str | None = None
    distinctive_tags: list[str] = Field(default_factory=list)


class LostReportBody(BaseModel):
    category: str = "id_card"
    title: str = ""
    description: str = ""
    owner_name: str | None = None
    id_last4: str | None = None
    location_text: str = "Campus"
    building: str = "Central Library"
    reporter_alias: str = "Student"
    # Extended optional fields (100% backward-compatible defaults)
    free_text: str | None = None
    attributes: ItemAttributes | None = None
    location_zone: str | None = None
    event_time: str | None = None
    user_id: str | None = None
    use_ai: bool = True


class ExtractTextBody(BaseModel):
    text: str
    use_ai: bool = True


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


class SendMessageBody(BaseModel):
    sender_id: str = "anonymous"
    sender_role: str = "owner"  # "owner" | "finder"
    sender_alias: str | None = None
    content: str


class ResolveMatchBody(BaseModel):
    resolved_by: str | None = None
    note: str | None = None


# ---------------------------------------------------------------------------
# Auxiliary SQLite Tables (Module-Scoped, Zero Changes to db.py)
# ---------------------------------------------------------------------------


def _ensure_lf_tables(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS lf_item_meta (
            item_id INTEGER PRIMARY KEY REFERENCES lost_found_items(id) ON DELETE CASCADE,
            attributes_json TEXT NOT NULL DEFAULT '{}',
            event_time TEXT,
            custody_type TEXT CHECK (custody_type IS NULL OR custody_type IN ('DROPPED_OFF', 'WITH_FINDER')),
            dropoff_location TEXT,
            user_id TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS lf_item_matches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lost_item_id INTEGER NOT NULL REFERENCES lost_found_items(id) ON DELETE CASCADE,
            found_item_id INTEGER NOT NULL REFERENCES lost_found_items(id) ON DELETE CASCADE,
            score REAL NOT NULL,
            matched_fields_json TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'REJECTED', 'RESOLVED')),
            created_at TEXT NOT NULL,
            UNIQUE(lost_item_id, found_item_id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS lf_match_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL REFERENCES lf_item_matches(id) ON DELETE CASCADE,
            sender_id TEXT NOT NULL,
            sender_alias TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS lf_notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            match_id INTEGER NOT NULL REFERENCES lf_item_matches(id) ON DELETE CASCADE,
            message TEXT NOT NULL,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )


def _upsert_item_meta(
    conn,
    item_id: int,
    attributes: dict[str, Any],
    event_time: str | None,
    custody_type: str | None,
    dropoff_location: str | None,
    user_id: str | None,
) -> None:
    clean_attrs = _normalize_attributes(attributes)
    conn.execute(
        """
        INSERT INTO lf_item_meta (item_id, attributes_json, event_time, custody_type, dropoff_location, user_id)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(item_id) DO UPDATE SET
            attributes_json = excluded.attributes_json,
            event_time = excluded.event_time,
            custody_type = excluded.custody_type,
            dropoff_location = excluded.dropoff_location,
            user_id = excluded.user_id
        """,
        (
            item_id,
            json.dumps(clean_attrs, ensure_ascii=False),
            event_time,
            custody_type,
            dropoff_location,
            user_id,
        ),
    )


def _load_item_meta(conn, row: dict[str, Any]) -> dict[str, Any]:
    meta = dict_row(conn.execute("SELECT * FROM lf_item_meta WHERE item_id=?", (row["id"],)).fetchone())
    if meta:
        try:
            attrs = _normalize_attributes(json.loads(meta.get("attributes_json") or "{}"))
        except Exception:
            attrs = _normalize_attributes({})
        return {
            "attributes": attrs,
            "event_time": meta.get("event_time") or row.get("created_at"),
            "custody_type": meta.get("custody_type"),
            "dropoff_location": meta.get("dropoff_location"),
            "user_id": meta.get("user_id") or row.get("reporter_alias") or f"user-{row['id']}",
        }

    # Backfill attributes on the fly for pre-seeded rows from db.py
    inferred = _extract_from_text_fallback(
        f"{row.get('public_title') or ''} {row.get('public_description') or ''} {row.get('location_text') or ''} {row.get('building') or ''}",
        category_hint=row.get("category"),
    )
    default_custody = "WITH_FINDER" if row.get("entry_type") == "found" else None
    return {
        "attributes": inferred["attributes"],
        "event_time": row.get("created_at"),
        "custody_type": default_custody,
        "dropoff_location": None,
        "user_id": row.get("reporter_alias") or f"user-{row['id']}",
    }


# ---------------------------------------------------------------------------
# AI Extraction Layer: Gemini 2.5 Flash -> Local Qwen4 -> Deterministic Fallback
# ---------------------------------------------------------------------------


def _get_gemini_api_key() -> str:
    env_val = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_val:
        return env_val
    env_file = Path(__file__).resolve().parent.parent / ".env"
    if env_file.is_file():
        try:
            for line in env_file.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                k, v = stripped.split("=", 1)
                if k.strip() == "GEMINI_API_KEY":
                    return v.strip().strip('"').strip("'")
        except Exception:
            return ""
    return ""


async def _call_gemini_json(
    system_prompt: str,
    user_prompt: str,
    jpeg_bytes: bytes | None = None,
) -> tuple[dict[str, Any], int, str]:
    api_key = _get_gemini_api_key()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured")

    parts: list[dict[str, Any]] = []
    if jpeg_bytes is not None:
        parts.append({
            "inlineData": {
                "mimeType": "image/jpeg",
                "data": base64.b64encode(jpeg_bytes).decode("ascii"),
            }
        })
    parts.append({"text": user_prompt})

    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    models_to_try: list[str] = []
    for m in (GEMINI_MODEL, *GEMINI_FALLBACK_MODELS):
        if m and m not in models_to_try:
            models_to_try.append(m)

    last_err: Exception | None = None
    async with httpx.AsyncClient(timeout=GEMINI_TIMEOUT) as client:
        for model_name in models_to_try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
            t0 = time.perf_counter()
            try:
                resp = await client.post(
                    url,
                    headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                    json=payload,
                )
                resp.raise_for_status()
                body = resp.json()
                latency_ms = int((time.perf_counter() - t0) * 1000)
                candidates = body.get("candidates") or []
                if not candidates:
                    raise ValueError(f"Gemini ({model_name}) returned no candidates")
                resp_parts = (candidates[0].get("content") or {}).get("parts") or []
                text = "".join(p.get("text", "") for p in resp_parts if isinstance(p, dict)).strip()
                return extract_json(text), latency_ms, model_name
            except httpx.HTTPStatusError as exc:
                last_err = exc
                if exc.response.status_code in (400, 401, 403):
                    break
                continue
            except Exception as exc:
                last_err = exc
                continue
    raise last_err or RuntimeError("All Gemini models failed")


def _extract_from_text_fallback(text: str, category_hint: str | None = None) -> dict[str, Any]:
    folded = _fold_tr(text)
    tokens = re.findall(r"[a-z0-9]+", folded)

    # Category detection
    detected_cat = _normalize_category(category_hint) if category_hint else "other"
    if detected_cat == "other":
        for alias in sorted(CATEGORY_ALIASES.keys(), key=len, reverse=True):
            if len(alias) >= 3 and re.search(rf"(?:^|\W){re.escape(alias)}", folded):
                detected_cat = CATEGORY_ALIASES[alias]
                break

    # Color detection (primary + secondary)
    found_colors: list[str] = []
    for alias in sorted(COLOR_ALIASES.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\w*", folded):
            canon = COLOR_ALIASES[alias]
            if canon not in found_colors:
                found_colors.append(canon)
        if len(found_colors) >= 2:
            break

    # Brand detection
    detected_brand: str | None = None
    for brand in KNOWN_BRANDS:
        if re.search(rf"\b{re.escape(brand)}\b", folded):
            detected_brand = brand.upper() if len(brand) <= 3 else brand.title()
            break

    # Material detection
    detected_material: str | None = None
    for alias in sorted(MATERIAL_ALIASES.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\w*", folded):
            detected_material = MATERIAL_ALIASES[alias]
            break

    # Size detection
    detected_size: str | None = None
    for alias in sorted(SIZE_ALIASES.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\w*", folded):
            detected_size = SIZE_ALIASES[alias]
            break

    # Location zone detection
    detected_zone: str | None = None
    for zone, kws in ZONE_KEYWORDS.items():
        if any(kw in folded for kw in kws):
            detected_zone = zone
            break

    # Distinctive tags: meaningful remaining keywords
    skip_words = set(STOPWORDS)
    if detected_brand:
        skip_words.add(_fold_tr(detected_brand))
    for c in found_colors:
        skip_words.update(c.split())
    if detected_material:
        skip_words.add(detected_material)
    if detected_size:
        skip_words.add(detected_size)
    if detected_zone:
        for kw in ZONE_KEYWORDS.get(detected_zone, ()):
            skip_words.update(kw.split())

    tags: list[str] = []
    for tok in tokens:
        if len(tok) < 3 or tok in skip_words or tok.isdigit():
            continue
        if tok not in tags:
            tags.append(tok)
        if len(tags) >= 8:
            break

    zone_display = {
        "muhendislik": "Mühendislik",
        "kutuphane": "Kütüphane",
        "yemekhane": "Yemekhane",
        "bilgisayar": "Bilgisayar Mühendisliği",
        "ring_duragi": "Ring Durağı",
        "fen_edebiyat": "Fen Edebiyat",
        "spor_salonu": "Spor Salonu",
        "yurt": "Yurtlar",
    }.get(detected_zone or "", None)

    is_sens = detected_cat in SENSITIVE_CATEGORIES
    clean_title = (text or "").strip()
    if len(clean_title) > 64:
        clean_title = clean_title[:61].rstrip() + "..."
    if not clean_title:
        clean_title = CATEGORY_DISPLAY_TR.get(detected_cat, "Kayıp/Bulunan Eşya")

    return {
        "category": detected_cat,
        "is_sensitive": is_sens,
        "title": clean_title,
        "public_title": f"Sensitive {detected_cat.replace('_', ' ').title()} (Redacted)" if is_sens else clean_title,
        "public_description": "Personal document redacted for privacy." if is_sens else (text.strip() or "Found on campus."),
        "private_owner_name": None,
        "private_id_last4": None,
        "location_zone": zone_display,
        "building": zone_display,
        "attributes": _normalize_attributes({
            "primary_color": found_colors[0] if found_colors else None,
            "secondary_color": found_colors[1] if len(found_colors) > 1 else None,
            "brand": detected_brand,
            "material": detected_material,
            "size": detected_size,
            "distinctive_tags": tags,
        }),
    }


async def _validate_and_resize_image(raw_bytes: bytes, max_side: int = 512) -> bytes:
    """Decode and resize an uploaded image off the event loop; return HTTP 400 if corrupt."""
    try:
        return await asyncio.to_thread(resize_image_bytes, raw_bytes, max_side=max_side)
    except Exception as exc:
        raise HTTPException(400, f"Invalid or corrupt image file: {exc}") from exc


async def _analyze_found_image_structured(
    raw_bytes: bytes,
    hint: str = "",
    use_ai: bool = True,
    jpeg_bytes: bytes | None = None,
) -> tuple[dict[str, Any], int, str]:
    """Extract both privacy-safe summary and structured attributes from a found item photo."""
    fallback = _extract_from_text_fallback(hint)
    if not use_ai:
        return fallback, 0, "manual"

    if jpeg_bytes is None:
        jpeg_bytes = await _validate_and_resize_image(raw_bytes, max_side=512)

    system_prompt = (
        "You are a privacy-first campus Lost & Found vision extractor for the WeATA campus app. "
        "Output strict valid JSON only."
    )
    user_prompt = (
        "Analyze this found campus item photo.\n"
        "PRIVACY RULE: If it is an ID card, student card, passport, driver license, debit/credit card, "
        "or shows a person's name/ID digits, set is_sensitive=true, put owner name in private_owner_name and "
        "last 4 digits in private_id_last4, and keep public_title, public_description, and attributes completely "
        "free of ANY personal name, face details, or ID numbers.\n"
        "Allowed categories: id_card, bank_card, passport, license, wallet, headphones, clothing, keys, bottle, "
        "charger, mouse, electronics, book, glasses, bag, other.\n"
        "Use Turkish lowercase labels for colors (siyah, beyaz, gri, mavi, lacivert, turkuaz, kirmizi, bordo, "
        "yesil, haki, sari, turuncu, mor, pembe, kahverengi, bej), material (orgu, kumas, deri, metal, plastik, "
        "silikon, cam, ahsap, kagit), size (kucuk, orta, buyuk). Leave unknown fields null.\n"
        f"Finder hint: {hint or '(none)'}\n\n"
        "Return JSON ONLY matching this exact schema:\n"
        '{"category": "string", "is_sensitive": false, "public_title": "short safe title", '
        '"public_description": "short safe description", "private_owner_name": null, "private_id_last4": null, '
        '"attributes": {"primary_color": "string|null", "secondary_color": "string|null", "brand": "string|null", '
        '"material": "string|null", "size": "kucuk|orta|buyuk|null", "distinctive_tags": ["tag1", "tag2"]}}'
    )

    # 1. Use the configured vision role only for opted-in photos; default to LLM_MODEL.
    try:
        data_url = bytes_to_data_url(jpeg_bytes)
        text, ms = await _chat(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": [{"type": "image_url", "image_url": {"url": data_url}}, {"type": "text", "text": user_prompt}]},
            ],
            task_name="lost_found_vlm_structured", role="vision",
            max_tokens=380,
        )
        parsed = extract_json(text)
        parsed["attributes"] = _merge_attributes(fallback["attributes"], parsed.get("attributes") or {})
        return parsed, ms, lost_found_model() if roles_configured() else "local_qwen"
    except Exception:
        pass

    # 2. Secondary cloud fallback ONLY if local Qwen4 failed and GEMINI_API_KEY is configured
    if _get_gemini_api_key():
        try:
            parsed, ms, used_model = await _call_gemini_json(system_prompt, user_prompt, jpeg_bytes=jpeg_bytes)
            ai_cat = _normalize_category(parsed.get("category"))
            if ai_cat == "other" and fallback["category"] != "other":
                parsed["category"] = fallback["category"]
            else:
                parsed["category"] = ai_cat
            parsed["attributes"] = _merge_attributes(fallback["attributes"], parsed.get("attributes") or {})
            return parsed, ms, f"gemini:{used_model}"
        except Exception:
            pass

    # 3. Legacy helper fallback if structured local prompt failed
    try:
        parsed, ms = await analyze_found_item(raw_bytes, hint)
        inferred = _extract_from_text_fallback(
            f"{parsed.get('public_title') or ''} {parsed.get('public_description') or ''} {hint}",
            category_hint=parsed.get("category"),
        )
        parsed["attributes"] = inferred["attributes"]
        return parsed, ms, lost_found_model() if roles_configured() else "local_qwen_basic"
    except Exception:
        return fallback, 0, "fallback_rules"


async def _extract_lost_text_structured(
    free_text: str,
    use_ai: bool = True,
) -> tuple[dict[str, Any], int, str]:
    """Convert a free-text lost item sentence into the standard structured JSON schema."""
    fallback = _extract_from_text_fallback(free_text)
    if not use_ai or not free_text.strip():
        return fallback, 0, "fallback_rules"

    system_prompt = (
        "You convert a student's free-text lost item report into strict structured JSON for WeATA Lost & Found. "
        "Never invent attributes not implied by the text; leave unknown fields null."
    )
    user_prompt = (
        f"Student text: {free_text.strip()}\n\n"
        "Allowed categories: id_card, bank_card, passport, license, wallet, headphones, clothing, keys, bottle, "
        "charger, mouse, electronics, book, glasses, bag, other.\n"
        "Return JSON ONLY:\n"
        '{"category": "string", "title": "short clean title", "location_zone": "string|null", '
        '"building": "string|null", "attributes": {"primary_color": "string|null", '
        '"secondary_color": "string|null", "brand": "string|null", "material": "string|null", '
        '"size": "kucuk|orta|buyuk|null", "distinctive_tags": ["tag1", "tag2"]}}'
    )

    if not roles_configured() and _get_gemini_api_key():
        try:
            parsed, ms, used_model = await _call_gemini_json(system_prompt, user_prompt)
            parsed["attributes"] = _merge_attributes(fallback["attributes"], parsed.get("attributes") or {})
            ai_cat = _normalize_category(parsed.get("category"))
            parsed["category"] = fallback["category"] if (ai_cat == "other" and fallback["category"] != "other") else ai_cat
            parsed["location_zone"] = _clean_opt_str(parsed.get("location_zone")) or fallback.get("location_zone")
            parsed["building"] = _clean_opt_str(parsed.get("building")) or parsed.get("location_zone") or fallback.get("building")
            return parsed, ms, f"gemini:{used_model}"
        except Exception:
            pass

    try:
        text, ms = await _chat(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            task_name="lost_found_text_extract",
            max_tokens=280,
        )
        parsed = extract_json(text)
        parsed["attributes"] = _merge_attributes(fallback["attributes"], parsed.get("attributes") or {})
        parsed["category"] = _normalize_category(parsed.get("category") or fallback["category"])
        parsed["location_zone"] = _clean_opt_str(parsed.get("location_zone")) or fallback.get("location_zone")
        parsed["building"] = _clean_opt_str(parsed.get("building")) or parsed.get("location_zone") or fallback.get("building")
        return parsed, ms, model_for("chat") if roles_configured() else "local_qwen"
    except Exception:
        return fallback, 0, "fallback_rules"


# ---------------------------------------------------------------------------
# Missing-Data-Tolerant Dynamic Weighted Bidirectional Matching Engine
# ---------------------------------------------------------------------------


def _categories_compatible(cat_a: str, cat_b: str) -> tuple[bool, bool]:
    """Return (compatible, requires_tag_overlap)."""
    na = _normalize_category(cat_a)
    nb = _normalize_category(cat_b)
    if na == nb:
        return True, (na == "other")
    if na == "other" or nb == "other":
        return True, True
    for group in COMPATIBLE_CATEGORY_GROUPS:
        if na in group and nb in group:
            return True, False
    return False, False


def _color_similarity(color_a: str | None, color_b: str | None) -> float:
    na = _normalize_color(color_a)
    nb = _normalize_color(color_b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    for grp in COLOR_GROUPS:
        if na in grp and nb in grp:
            return 0.7
    return 0.0


def _material_similarity(mat_a: str | None, mat_b: str | None) -> float:
    na = _normalize_material(mat_a)
    nb = _normalize_material(mat_b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    for grp in MATERIAL_GROUPS:
        if na in grp and nb in grp:
            return 0.65
    return 0.0


def _size_similarity(size_a: str | None, size_b: str | None) -> float:
    na = _normalize_size(size_a)
    nb = _normalize_size(size_b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na in SIZE_ORDER and nb in SIZE_ORDER and abs(SIZE_ORDER[na] - SIZE_ORDER[nb]) == 1:
        return 0.5
    return 0.0


def _brand_similarity(brand_a: str | None, brand_b: str | None) -> float:
    a = re.sub(r"[^a-z0-9]", "", _fold_tr(brand_a))
    b = re.sub(r"[^a-z0-9]", "", _fold_tr(brand_b))
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if (len(a) >= 3 and a in b) or (len(b) >= 3 and b in a):
        return 0.8
    ratio = SequenceMatcher(None, a, b).ratio()
    return 0.7 if ratio >= 0.8 else 0.0


def _zone_similarity(
    loc_a: tuple[str | None, str],
    loc_b: tuple[str | None, str],
) -> tuple[bool, float]:
    """Return (comparable, similarity_0_to_1)."""
    zone_a, raw_a = loc_a
    zone_b, raw_b = loc_b
    if not zone_a and not zone_b:
        return False, 0.0
    if not zone_a or not zone_b:
        # One side is generic/uncertain ("Campus" / "Belirsiz") -> partial score per spec
        return True, 0.5
    if zone_a == zone_b:
        return True, 1.0
    if zone_b in ZONE_NEIGHBORS.get(zone_a, set()) or zone_a in ZONE_NEIGHBORS.get(zone_b, set()):
        return True, 0.5
    if raw_a and raw_b and (raw_a in raw_b or raw_b in raw_a):
        return True, 0.85
    return True, 0.0


def _tag_token_match(tok_a: str, tok_b: str) -> float:
    if tok_a == tok_b:
        return 1.0
    if min(len(tok_a), len(tok_b)) >= 4 and (tok_a.startswith(tok_b) or tok_b.startswith(tok_a)):
        return 0.9
    ratio = SequenceMatcher(None, tok_a, tok_b).ratio()
    return ratio if ratio >= 0.78 else 0.0


def _tag_tokens_from_record(record: dict[str, Any]) -> list[str]:
    attrs = record.get("attributes") or {}
    tags = list(attrs.get("distinctive_tags") or [])
    tokens: list[str] = []
    seen: set[str] = set()
    for t in tags:
        for w in re.findall(r"[a-z0-9]+", _fold_tr(str(t))):
            if len(w) >= 3 and w not in STOPWORDS and w not in seen:
                seen.add(w)
                tokens.append(w)
    if not tokens:
        # Fallback to meaningful words from safe public title/description
        text = f"{record.get('public_title') or ''} {record.get('public_description') or ''}"
        for w in re.findall(r"[a-z0-9]+", _fold_tr(text)):
            if len(w) >= 3 and w not in STOPWORDS and w not in seen:
                seen.add(w)
                tokens.append(w)
    return tokens


def _tags_similarity(tokens_a: list[str], tokens_b: list[str]) -> float:
    if not tokens_a or not tokens_b:
        return 0.0
    matches_a = sum(max((_tag_token_match(a, b) for b in tokens_b), default=0.0) for a in tokens_a)
    matches_b = sum(max((_tag_token_match(b, a) for a in tokens_a), default=0.0) for b in tokens_b)
    avg_matched = (matches_a + matches_b) / 2.0
    min_len = min(len(tokens_a), len(tokens_b))
    union_len = max(1.0, len(tokens_a) + len(tokens_b) - avg_matched)
    jaccard = avg_matched / union_len
    overlap_coeff = min(1.0, avg_matched / float(min_len))
    # Resilient to excess tags on one side (e.g. AI photo tags vs 1-2 tags remembered by loser)
    return min(1.0, 0.4 * jaccard + 0.6 * overlap_coeff)


def compute_match_score(
    lost_rec: dict[str, Any],
    found_rec: dict[str, Any],
) -> tuple[float, list[str]] | None:
    """Compute missing-data-tolerant weighted match score (0-100) + matched field labels."""
    if lost_rec.get("status") != "open" or found_rec.get("status") != "open":
        return None
    if lost_rec.get("id") == found_rec.get("id"):
        return None

    compatible, requires_tag_overlap = _categories_compatible(
        lost_rec.get("category") or "other",
        found_rec.get("category") or "other",
    )
    if not compatible:
        return None

    # Time logic: found_time cannot be more than 2 hours older than lost_time
    lost_dt = parse_iso(lost_rec.get("event_time") or lost_rec.get("created_at"))
    found_dt = parse_iso(found_rec.get("event_time") or found_rec.get("created_at"))
    if lost_dt and found_dt:
        if (lost_dt - found_dt) > timedelta(hours=2):
            return None

    lost_attrs = _normalize_attributes(lost_rec.get("attributes"))
    found_attrs = _normalize_attributes(found_rec.get("attributes"))

    lost_tokens = _tag_tokens_from_record(lost_rec)
    found_tokens = _tag_tokens_from_record(found_rec)
    tag_sim = _tags_similarity(lost_tokens, found_tokens) if (lost_tokens and found_tokens) else 0.0

    if requires_tag_overlap and tag_sim < 0.25:
        return None

    earned = 0.0
    max_weight = 0.0
    matched_fields: list[str] = []

    if not requires_tag_overlap:
        matched_fields.append("Kategori ✓")

    # 1. primary_color (weight 25)
    if lost_attrs["primary_color"] and found_attrs["primary_color"]:
        max_weight += 25.0
        sim = _color_similarity(lost_attrs["primary_color"], found_attrs["primary_color"])
        earned += 25.0 * sim
        if sim >= 0.99:
            matched_fields.append("Renk ✓")
        elif sim > 0:
            matched_fields.append("Renk (~)")

    # 2. brand (weight 20 — only in denominator when BOTH sides specify brand)
    if lost_attrs["brand"] and found_attrs["brand"]:
        max_weight += 20.0
        sim = _brand_similarity(lost_attrs["brand"], found_attrs["brand"])
        earned += 20.0 * sim
        if sim >= 0.99:
            matched_fields.append("Marka ✓")
        elif sim > 0:
            matched_fields.append("Marka (~)")

    # 3. location_zone (weight 20)
    loc_l = _normalize_zone(lost_rec.get("location_zone"), lost_rec.get("building"), lost_rec.get("location_text"))
    loc_f = _normalize_zone(found_rec.get("location_zone"), found_rec.get("building"), found_rec.get("location_text"))
    loc_comparable, loc_sim = _zone_similarity(loc_l, loc_f)
    if loc_comparable:
        max_weight += 20.0
        earned += 20.0 * loc_sim
        if loc_sim >= 0.85:
            matched_fields.append("Konum ✓")
        elif loc_sim > 0:
            matched_fields.append("Konum (~)")

    # 4. distinctive_tags (weight 20)
    if lost_tokens and found_tokens:
        max_weight += 20.0
        earned += 20.0 * tag_sim
        if tag_sim >= 0.55:
            matched_fields.append("Etiketler ✓")
        elif tag_sim >= 0.25:
            matched_fields.append("Etiketler (~)")

    # 5. material (6) + secondary_color (5) + size (4) = 15 pts (dynamic denominator per sub-field)
    if lost_attrs["material"] and found_attrs["material"]:
        max_weight += 6.0
        sim = _material_similarity(lost_attrs["material"], found_attrs["material"])
        earned += 6.0 * sim
        if sim >= 0.65:
            matched_fields.append("Materyal ✓")

    if lost_attrs["secondary_color"] and found_attrs["secondary_color"]:
        max_weight += 5.0
        sim = _color_similarity(lost_attrs["secondary_color"], found_attrs["secondary_color"])
        earned += 5.0 * sim
        if sim > 0:
            matched_fields.append("İkincil Renk ✓")

    if lost_attrs["size"] and found_attrs["size"]:
        max_weight += 4.0
        sim = _size_similarity(lost_attrs["size"], found_attrs["size"])
        earned += 4.0 * sim
        if sim >= 0.5:
            matched_fields.append("Boyut ✓")

    # Optional private ID verification boost (strictly never leaks PII)
    if bool(lost_rec.get("is_sensitive")) and bool(found_rec.get("is_sensitive")):
        l_last4 = (lost_rec.get("private_id_last4") or "").strip()
        f_last4 = (found_rec.get("private_id_last4") or "").strip()
        if l_last4 and f_last4:
            max_weight += 40.0
            if secrets.compare_digest(l_last4, f_last4):
                earned += 40.0
                matched_fields.append("Kimlik Son 4 Hane ✓")
        l_name = _fold_tr(lost_rec.get("private_owner_name"))
        f_name = _fold_tr(found_rec.get("private_owner_name"))
        if l_name and f_name:
            max_weight += 25.0
            if l_name == f_name:
                earned += 25.0
                matched_fields.append("İsim Eşleşmesi ✓")
            elif any(p in f_name for p in l_name.split() if len(p) >= 3):
                earned += 15.0
                matched_fields.append("İsim Eşleşmesi (~)")

    if max_weight <= 0:
        score = 50.0 if not requires_tag_overlap else 0.0
    else:
        score = (earned / max_weight) * 100.0

    # Time proximity bonus (+5 if within 24 hours, capped at 100)
    if lost_dt and found_dt and abs((found_dt - lost_dt).total_seconds()) <= 24 * 3600:
        score = min(100.0, score + 5.0)
        matched_fields.append("Zaman ✓")

    return round(min(100.0, max(0.0, score)), 1), matched_fields


def _build_match_record(conn, row: dict[str, Any]) -> dict[str, Any]:
    meta = _load_item_meta(conn, row)
    rec = dict(row)
    rec.update(meta)
    return rec


def find_matches(
    conn,
    item_id: int,
    min_score: float = 60.0,
    persist: bool = True,
) -> list[dict[str, Any]]:
    """Bidirectional matching: FOUND scans open LOST; LOST scans open FOUND."""
    _ensure_lf_tables(conn)
    source_row = dict_row(conn.execute("SELECT * FROM lost_found_items WHERE id=?", (item_id,)).fetchone())
    if not source_row or source_row.get("status") != "open":
        return []

    source = _build_match_record(conn, source_row)
    target_type = "lost" if source["entry_type"] == "found" else "found"
    candidates = dict_rows(
        conn.execute(
            "SELECT * FROM lost_found_items WHERE entry_type=? AND status='open' ORDER BY id DESC LIMIT 150",
            (target_type,),
        ).fetchall()
    )

    results: list[dict[str, Any]] = []
    now = iso_now()

    for cand_row in candidates:
        cand = _build_match_record(conn, cand_row)
        lost_rec, found_rec = (source, cand) if source["entry_type"] == "lost" else (cand, source)
        scored = compute_match_score(lost_rec, found_rec)
        if not scored:
            continue
        score, matched_fields = scored
        if score < min_score:
            continue

        existing = dict_row(
            conn.execute(
                "SELECT * FROM lf_item_matches WHERE lost_item_id=? AND found_item_id=?",
                (lost_rec["id"], found_rec["id"]),
            ).fetchone()
        )
        if existing and existing["status"] in ("REJECTED", "RESOLVED"):
            continue

        match_id: int | None = existing["id"] if existing else None
        if persist:
            if existing:
                conn.execute(
                    "UPDATE lf_item_matches SET score=?, matched_fields_json=? WHERE id=?",
                    (score, json.dumps(matched_fields, ensure_ascii=False), existing["id"]),
                )
                match_id = existing["id"]
            else:
                cur = conn.execute(
                    """
                    INSERT INTO lf_item_matches (lost_item_id, found_item_id, score, matched_fields_json, status, created_at)
                    VALUES (?, ?, ?, ?, 'ACTIVE', ?)
                    """,
                    (
                        lost_rec["id"],
                        found_rec["id"],
                        score,
                        json.dumps(matched_fields, ensure_ascii=False),
                        now,
                    ),
                )
                match_id = cur.lastrowid

                # Notify the lost-item owner when a matching FOUND item arrives (or notify both sides cleanly)
                lost_owner_uid = lost_rec.get("user_id") or lost_rec.get("reporter_alias") or f"user-{lost_rec['id']}"
                found_title = public_lf_item(found_rec)["public_title"]
                if found_rec.get("custody_type") == "DROPPED_OFF" and found_rec.get("dropoff_location"):
                    notif_msg = (
                        f"%{int(round(score))} eşleşme bulundu: '{found_title}'. "
                        f"Bırakılan yer: {found_rec['dropoff_location']}."
                    )
                else:
                    notif_msg = (
                        f"%{int(round(score))} eşleşme bulundu: '{found_title}'. "
                        "Anonim sohbet başlatarak teslim alabilirsin."
                    )
                conn.execute(
                    """
                    INSERT INTO lf_notifications (user_id, match_id, message, is_read, created_at)
                    VALUES (?, ?, ?, 0, ?)
                    """,
                    (lost_owner_uid, match_id, notif_msg, now),
                )

                if source["entry_type"] == "lost" and found_rec.get("custody_type") != "DROPPED_OFF":
                    finder_uid = found_rec.get("user_id") or found_rec.get("reporter_alias") or f"user-{found_rec['id']}"
                    if finder_uid != lost_owner_uid:
                        conn.execute(
                            """
                            INSERT INTO lf_notifications (user_id, match_id, message, is_read, created_at)
                            VALUES (?, ?, ?, 0, ?)
                            """,
                            (
                                finder_uid,
                                match_id,
                                f"Bulduğun '{found_title}' için %{int(round(score))} oranında bir kayıp bildirimi eşleşti.",
                                now,
                            ),
                        )

        match_row = (
            dict_row(conn.execute("SELECT * FROM lf_item_matches WHERE id=?", (match_id,)).fetchone())
            if match_id
            else {
                "id": None,
                "lost_item_id": lost_rec["id"],
                "found_item_id": found_rec["id"],
                "score": score,
                "matched_fields_json": json.dumps(matched_fields, ensure_ascii=False),
                "status": "ACTIVE",
                "created_at": now,
            }
        )
        results.append(_serialize_match(conn, match_row, lost_row=lost_rec, found_row=found_rec))

    results.sort(key=lambda m: m["score"], reverse=True)
    return results


# ---------------------------------------------------------------------------
# Public Formatters (Strict PII Firewall)
# ---------------------------------------------------------------------------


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


def _enrich_public_item(conn, row: dict[str, Any]) -> dict[str, Any]:
    base = public_lf_item(row)
    meta = _load_item_meta(conn, row)
    base["category_label"] = CATEGORY_DISPLAY_TR.get(_normalize_category(row.get("category")), row.get("category"))
    base["attributes"] = meta["attributes"]
    base["event_time"] = meta["event_time"]
    base["custody_type"] = meta["custody_type"]
    base["dropoff_location"] = meta["dropoff_location"]
    base["user_id"] = "REDACTED" if base["is_sensitive"] else meta["user_id"]
    base["lifecycle_status"] = "RESOLVED" if base["status"] == "returned" else "OPEN"
    return base


def _serialize_match(
    conn,
    match_row: dict[str, Any],
    lost_row: dict[str, Any] | None = None,
    found_row: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if lost_row is None:
        lost_row = dict_row(conn.execute("SELECT * FROM lost_found_items WHERE id=?", (match_row["lost_item_id"],)).fetchone())
    if found_row is None:
        found_row = dict_row(conn.execute("SELECT * FROM lost_found_items WHERE id=?", (match_row["found_item_id"],)).fetchone())

    try:
        matched_fields = json.loads(match_row.get("matched_fields_json") or "[]")
    except Exception:
        matched_fields = []

    pub_lost = _enrich_public_item(conn, lost_row) if lost_row else None
    pub_found = _enrich_public_item(conn, found_row) if found_row else None
    custody_type = pub_found.get("custody_type") if pub_found else None
    dropoff_location = pub_found.get("dropoff_location") if pub_found else None

    return {
        "id": match_row["id"],
        "lost_item_id": match_row["lost_item_id"],
        "found_item_id": match_row["found_item_id"],
        "score": float(match_row["score"]),
        "matched_fields": matched_fields,
        "status": match_row["status"],
        "created_at": match_row["created_at"],
        "custody_type": custody_type,
        "dropoff_location": dropoff_location,
        "chat_available": custody_type != "DROPPED_OFF" and match_row["status"] != "REJECTED",
        "chat_locked": match_row["status"] == "RESOLVED",
        "lost_item": pub_lost,
        "found_item": pub_found,
    }


# ---------------------------------------------------------------------------
# Private Match-Only Visibility & Access Control
# ---------------------------------------------------------------------------


def _norm_uid(value: str | None) -> str | None:
    if not value:
        return None
    from urllib.parse import unquote
    s = unquote(value).strip()
    return s if s else None


def _resolve_viewer_id(
    user_id: str | None = None,
    x_user_id: str | None = None,
) -> str | None:
    return _norm_uid(user_id) or _norm_uid(x_user_id)


def _uid_key(value: str | None) -> str:
    return _fold_tr(value).strip()


def _item_owner_id(conn, item_id: int, row: dict[str, Any] | None = None) -> str | None:
    meta = dict_row(conn.execute("SELECT user_id FROM lf_item_meta WHERE item_id=?", (item_id,)).fetchone())
    if meta and meta.get("user_id"):
        return str(meta["user_id"]).strip()
    if row is None:
        row = dict_row(conn.execute("SELECT reporter_alias FROM lost_found_items WHERE id=?", (item_id,)).fetchone())
    if row and row.get("reporter_alias"):
        return str(row["reporter_alias"]).strip()
    return None


def _is_item_owner(conn, item_id: int, viewer_id: str | None, row: dict[str, Any] | None = None) -> bool:
    v = _uid_key(viewer_id)
    if not v:
        return False
    owner = _item_owner_id(conn, item_id, row)
    if owner and _uid_key(owner) == v:
        return True
    if row is None:
        row = dict_row(conn.execute("SELECT reporter_alias FROM lost_found_items WHERE id=?", (item_id,)).fetchone())
    return bool(row and row.get("reporter_alias") and _uid_key(row["reporter_alias"]) == v)


def _viewer_role_in_match(conn, match_row: dict[str, Any], viewer_id: str | None) -> str | None:
    """Return 'owner' (lost reporter), 'finder' (found reporter), or None if unauthorized."""
    if not _uid_key(viewer_id):
        return None
    if _is_item_owner(conn, match_row["lost_item_id"], viewer_id):
        return "owner"
    if _is_item_owner(conn, match_row["found_item_id"], viewer_id):
        return "finder"
    return None


def _can_view_item(conn, item_id: int, viewer_id: str | None, row: dict[str, Any] | None = None) -> bool:
    if not _uid_key(viewer_id):
        return False
    if _is_item_owner(conn, item_id, viewer_id, row):
        return True
    match_rows = dict_rows(
        conn.execute(
            """
            SELECT lost_item_id, found_item_id
            FROM lf_item_matches
            WHERE status != 'REJECTED' AND (lost_item_id=? OR found_item_id=?)
            """,
            (item_id, item_id),
        ).fetchall()
    )
    for m in match_rows:
        other_id = m["found_item_id"] if m["lost_item_id"] == item_id else m["lost_item_id"]
        if _is_item_owner(conn, other_id, viewer_id):
            return True
    return False


def _private_pool_stats(conn) -> dict[str, int]:
    open_found = conn.execute("SELECT COUNT(*) FROM lost_found_items WHERE entry_type='found' AND status='open'").fetchone()[0]
    open_lost = conn.execute("SELECT COUNT(*) FROM lost_found_items WHERE entry_type='lost' AND status='open'").fetchone()[0]
    active_matches = conn.execute("SELECT COUNT(*) FROM lf_item_matches WHERE status='ACTIVE'").fetchone()[0]
    resolved = conn.execute("SELECT COUNT(*) FROM lost_found_items WHERE status='returned'").fetchone()[0]
    return {
        "open_found_count": int(open_found),
        "open_lost_count": int(open_lost),
        "active_matches_count": int(active_matches),
        "resolved_count": int(resolved),
    }


# ---------------------------------------------------------------------------
# Routes (Static / Nested Paths FIRST so /{item_id} never shadows them)
# ---------------------------------------------------------------------------

_DEMO_UI_HTML = r"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>WeATA — Kayıp Eşya (Demo & Test)</title>
<style>
  :root {
    --bg: #0f172a;
    --surface: #1e293b;
    --surface2: #273549;
    --border: #334155;
    --text: #f1f5f9;
    --muted: #94a3b8;
    --primary: #6366f1;
    --primary-hover: #4f46e5;
    --teal: #14b8a6;
    --green: #22c55e;
    --amber: #f59e0b;
    --red: #ef4444;
    --radius: 14px;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg); color: var(--text); line-height: 1.45;
  }
  header {
    position: sticky; top: 0; z-index: 20;
    background: rgba(15, 23, 42, 0.92); backdrop-filter: blur(10px);
    border-bottom: 1px solid var(--border);
    padding: 12px 18px; display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
  }
  .brand { display: flex; align-items: center; gap: 10px; }
  .brand-logo {
    width: 36px; height: 36px; border-radius: 10px;
    background: linear-gradient(135deg, var(--primary), var(--teal));
    display: grid; place-items: center; font-weight: 800; font-size: 16px;
  }
  .brand h1 { margin: 0; font-size: 17px; }
  .brand small { color: var(--muted); font-size: 12px; display: block; }
  .header-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .user-pill {
    display: flex; align-items: center; gap: 6px; background: var(--surface);
    border: 1px solid var(--border); border-radius: 999px; padding: 4px 10px; font-size: 12px;
  }
  .user-pill input {
    background: transparent; border: none; color: var(--text); width: 105px; font-size: 12px; outline: none;
  }
  .btn {
    border: none; border-radius: 10px; padding: 9px 14px; font-size: 13px; font-weight: 600;
    cursor: pointer; display: inline-flex; align-items: center; gap: 6px; transition: .15s;
    color: var(--text); background: var(--surface2); border: 1px solid var(--border);
  }
  .btn:hover { filter: brightness(1.12); }
  .btn:disabled { opacity: .55; cursor: not-allowed; }
  .btn-primary { background: var(--primary); border-color: var(--primary); color: #fff; }
  .btn-primary:hover { background: var(--primary-hover); }
  .btn-teal { background: #0f766e; border-color: var(--teal); color: #fff; }
  .btn-green { background: #15803d; border-color: var(--green); color: #fff; }
  .btn-danger { background: rgba(239,68,68,.15); border-color: var(--red); color: #fca5a5; }
  .btn-sm { padding: 6px 10px; font-size: 12px; border-radius: 8px; }
  .badge {
    display: inline-flex; align-items: center; gap: 4px; padding: 3px 8px;
    border-radius: 999px; font-size: 11px; font-weight: 600;
    background: var(--surface2); border: 1px solid var(--border); color: var(--text);
  }
  .badge-green { background: rgba(34,197,94,.16); border-color: rgba(34,197,94,.45); color: #86efac; }
  .badge-amber { background: rgba(245,158,11,.16); border-color: rgba(245,158,11,.45); color: #fde68a; }
  .badge-red { background: rgba(239,68,68,.16); border-color: rgba(239,68,68,.45); color: #fca5a5; }
  .badge-indigo { background: rgba(99,102,241,.2); border-color: rgba(99,102,241,.5); color: #c7d2fe; }
  .notif-dot {
    background: var(--red); color: #fff; border-radius: 999px; padding: 1px 6px; font-size: 11px; font-weight: 700;
  }
  main { max-width: 980px; margin: 18px auto 60px; padding: 0 16px; }
  .tabs {
    display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 18px;
    background: var(--surface); padding: 6px; border-radius: var(--radius); border: 1px solid var(--border);
  }
  @media (max-width: 680px) { .tabs { grid-template-columns: repeat(2, 1fr); } }
  .tab {
    background: transparent; border: none; color: var(--muted); padding: 10px 8px; border-radius: 10px;
    font-weight: 600; font-size: 13px; cursor: pointer; transition: .15s;
  }
  .tab.active { background: var(--primary); color: #fff; }
  .panel { display: none; }
  .panel.active { display: block; }
  .card {
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    padding: 18px; margin-bottom: 16px;
  }
  .card h2 { margin: 0 0 6px; font-size: 16px; }
  .card p.sub { margin: 0 0 14px; color: var(--muted); font-size: 13px; }
  .ai-box {
    background: linear-gradient(135deg, rgba(99,102,241,.14), rgba(20,184,166,.1));
    border: 1px solid rgba(99,102,241,.45); border-radius: 12px; padding: 14px; margin-bottom: 16px;
  }
  .grid-2 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; }
  .grid-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
  @media (max-width: 680px) { .grid-2, .grid-3 { grid-template-columns: 1fr; } }
  label { display: block; font-size: 12px; color: var(--muted); margin-bottom: 4px; font-weight: 600; }
  input[type="text"], input[type="datetime-local"], select, textarea {
    width: 100%; background: var(--bg); color: var(--text); border: 1px solid var(--border);
    border-radius: 9px; padding: 9px 11px; font-size: 13px; outline: none;
  }
  input:focus, select:focus, textarea:focus { border-color: var(--primary); }
  textarea { resize: vertical; min-height: 66px; }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
  .chip {
    display: inline-flex; align-items: center; gap: 5px; background: rgba(99,102,241,.2);
    border: 1px solid rgba(99,102,241,.45); color: #e0e7ff; padding: 4px 9px; border-radius: 999px; font-size: 12px;
  }
  .chip button { background: none; border: none; color: #fca5a5; cursor: pointer; padding: 0; font-size: 14px; line-height: 1; }
  .tag-row { display: flex; gap: 8px; }
  .radio-row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 6px; }
  .radio-card {
    border: 1px solid var(--border); border-radius: 11px; padding: 11px; cursor: pointer;
    background: var(--bg); display: flex; gap: 8px; align-items: flex-start;
  }
  .radio-card.selected { border-color: var(--teal); background: rgba(20,184,166,.12); }
  .preview-img {
    max-width: 100%; max-height: 200px; border-radius: 10px; margin-top: 10px; border: 1px solid var(--border);
    display: none; object-fit: cover;
  }
  .match-card {
    background: var(--bg); border: 1px solid var(--border); border-radius: 12px; padding: 14px; margin-top: 12px;
  }
  .match-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
  .dropoff-box {
    background: rgba(34,197,94,.12); border: 1px solid rgba(34,197,94,.4); border-radius: 10px;
    padding: 10px 12px; margin: 10px 0; font-size: 13px; color: #bbf7d0;
  }
  .feed-item {
    background: var(--bg); border: 1px solid var(--border); border-radius: 12px; padding: 13px; margin-bottom: 10px;
    display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap;
  }
  .feed-thumb { width: 72px; height: 72px; border-radius: 9px; object-fit: cover; border: 1px solid var(--border); }
  .toast {
    position: fixed; bottom: 18px; right: 18px; z-index: 60; max-width: 360px;
    background: var(--surface2); border: 1px solid var(--teal); color: var(--text);
    padding: 12px 15px; border-radius: 12px; font-size: 13px; box-shadow: 0 10px 25px rgba(0,0,0,.45);
    display: none;
  }
  .modal-bg {
    position: fixed; inset: 0; background: rgba(0,0,0,.68); z-index: 50;
    display: none; align-items: center; justify-content: center; padding: 16px;
  }
  .modal-bg.open { display: flex; }
  .modal {
    background: var(--surface); border: 1px solid var(--border); border-radius: 16px;
    width: 100%; max-width: 540px; max-height: 85vh; display: flex; flex-direction: column; overflow: hidden;
  }
  .modal-head {
    padding: 14px 16px; border-bottom: 1px solid var(--border);
    display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap;
  }
  .modal-body { padding: 14px 16px; overflow-y: auto; flex: 1; }
  .modal-foot { padding: 12px 16px; border-top: 1px solid var(--border); background: var(--bg); }
  .msg {
    max-width: 84%; padding: 9px 12px; border-radius: 12px; margin-bottom: 9px; font-size: 13px;
    background: var(--surface2); border: 1px solid var(--border);
  }
  .msg.owner { margin-left: auto; background: rgba(99,102,241,.28); border-color: rgba(99,102,241,.55); }
  .msg.system { max-width: 100%; text-align: center; background: rgba(34,197,94,.14); border-color: rgba(34,197,94,.4); color: #bbf7d0; font-size: 12px; }
  .msg-meta { font-size: 11px; color: var(--muted); margin-bottom: 3px; }
  .muted { color: var(--muted); font-size: 12px; }
  .ai-status { margin-top: 8px; font-size: 12px; color: #a5f3fc; min-height: 18px; }
</style>
</head>
<body>
<header>
  <div class="brand">
    <div class="brand-logo">W</div>
    <div>
      <h1>WeATA — Kayıp Eşya</h1>
      <small>Gizli Havuz: İlanlar herkese açık yayınlanmaz, yalnızca sahibi ve eşleşen kişi görür</small>
    </div>
  </div>
  <div class="header-actions">
    <div class="user-pill" title="Aktif kullanıcı — yalnızca bu kişinin ilanları ve eşleşmeleri görünür">
      <span>👤</span>
      <input id="activeUser" value="Elif (Arayan)" onchange="refreshAll()" onkeydown="if(event.key==='Enter')refreshAll()" />
    </div>
    <button class="btn btn-sm" onclick="switchPersona('Elif (Arayan)')">Elif</button>
    <button class="btn btn-sm" onclick="switchPersona('Mert (Bulan)')">Mert</button>
    <button class="btn btn-sm" onclick="switchPersona('Ayşe (Bulan)')">Ayşe</button>
    <button class="btn btn-sm" onclick="switchPersona('Mehmet (3. Kişi)')">Mehmet (3. Kişi)</button>
    <button class="btn btn-teal btn-sm" onclick="seedDemo()">⚡ Demo Yükle</button>
    <button class="btn btn-sm" onclick="openNotifications()">
      🔔 <span id="notifBadge" class="notif-dot" style="display:none">0</span>
    </button>
    <a class="btn btn-sm" href="/docs" target="_blank" style="text-decoration:none">📄 Swagger</a>
  </div>
</header>

<main>
  <div id="privacyBanner" class="dropoff-box" style="margin-top:0; margin-bottom:14px; background:rgba(99,102,241,.13); border-color:rgba(99,102,241,.42); color:#e0e7ff;">
    🔒 <strong>Gizli Eşleştirme Havuzu:</strong> Bulunan ve kayıp ilanlar veritabanında gizli tutulur; yalnızca ilanı açan kişi kendi ilanını ve eşleşme çıkarsa karşı tarafı görebilir.
  </div>
  <div class="tabs">
    <button class="tab active" data-tab="lost" onclick="switchTab('lost')">🔍 Eşyamı Kaybettim</button>
    <button class="tab" data-tab="found" onclick="switchTab('found')">📸 Eşya Buldum</button>
    <button class="tab" data-tab="matches" onclick="switchTab('matches')">🎯 Eşleşmelerim (<span id="matchCount">0</span>)</button>
    <button class="tab" data-tab="feed" onclick="switchTab('feed')">👤 Benim İlanlarım (<span id="feedCount">0</span>)</button>
  </div>

  <!-- TAB 1: LOST -->
  <section id="panel-lost" class="panel active">
    <div class="card">
      <h2>🔍 Eşyamı Kaybettim (LOST)</h2>
      <p class="sub">Tek cümle yazıp Gemini ile otomatik etiketle ya da hatırladığın alanları manuel doldur. Boş alanlar skoru düşürmez.</p>

      <div class="ai-box">
        <label for="lostFreeText">Serbest Cümle (Gemini AI Otomatik Doldur)</label>
        <textarea id="lostFreeText" placeholder="Örn: Mühendislik kantininde bordo püsküllü örgü atkımı unuttum"></textarea>
        <div style="margin-top:10px; display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
          <button id="btnExtractText" class="btn btn-primary btn-sm" onclick="extractLostText()">✨ Gemini ile Otomatik Doldur</button>
          <button class="btn btn-sm" onclick="fillExampleLost()">Örnek Cümle Yaz</button>
        </div>
        <div id="lostAiStatus" class="ai-status"></div>
      </div>

      <div class="grid-3">
        <div>
          <label>Kategori (Zorunlu)</label>
          <select id="lostCategory" onchange="toggleLostSensitive()">
            <option value="clothing">Atkı/Giysi</option>
            <option value="headphones">Kulaklık</option>
            <option value="bottle">Termos/Matara</option>
            <option value="electronics">Elektronik/Şarj Aleti</option>
            <option value="keys">Anahtar</option>
            <option value="book">Kitap/Defter</option>
            <option value="glasses">Gözlük</option>
            <option value="bag">Çanta</option>
            <option value="wallet">Cüzdan</option>
            <option value="id_card">Öğrenci Kartı/Kimlik (Gizli PII)</option>
            <option value="other">Diğer</option>
          </select>
        </div>
        <div>
          <label>Başlık</label>
          <input type="text" id="lostTitle" placeholder="Örn: Bordo Püsküllü Atkı" />
        </div>
        <div>
          <label>Konum Bölgesi</label>
          <select id="lostZone">
            <option value="Mühendislik">Mühendislik</option>
            <option value="Kütüphane">Kütüphane</option>
            <option value="Yemekhane">Yemekhane</option>
            <option value="Bilgisayar Mühendisliği">Bilgisayar Mühendisliği</option>
            <option value="Ring Durağı">Ring Durağı</option>
            <option value="Fen Edebiyat">Fen Edebiyat</option>
            <option value="Spor Salonu">Spor Salonu</option>
            <option value="Yurtlar">Yurtlar</option>
            <option value="Kampüs">Belirsiz / Kampüs Geneli</option>
          </select>
        </div>
      </div>

      <div class="grid-3" style="margin-top:12px;">
        <div>
          <label>Ana Renk (Opsiyonel)</label>
          <input type="text" id="lostColor1" placeholder="bordo, siyah, lacivert..." />
        </div>
        <div>
          <label>İkincil Renk (Opsiyonel)</label>
          <input type="text" id="lostColor2" placeholder="gri, gümüş..." />
        </div>
        <div>
          <label>Marka (Opsiyonel — boş kalabilir)</label>
          <input type="text" id="lostBrand" placeholder="JBL, Stanley..." />
        </div>
      </div>

      <div class="grid-3" style="margin-top:12px;">
        <div>
          <label>Materyal (Opsiyonel)</label>
          <input type="text" id="lostMaterial" placeholder="örgü, metal, deri, plastik..." />
        </div>
        <div>
          <label>Boyut (Opsiyonel)</label>
          <select id="lostSize">
            <option value="">Belirtilmedi</option>
            <option value="kucuk">Küçük</option>
            <option value="orta">Orta</option>
            <option value="buyuk">Büyük</option>
          </select>
        </div>
        <div>
          <label>Yaklaşık Kaybolma Zamanı</label>
          <input type="datetime-local" id="lostTime" />
        </div>
      </div>

      <div id="lostSensitiveBox" class="grid-2" style="margin-top:12px; display:none; padding:10px; border-radius:10px; background:rgba(245,158,11,.1); border:1px solid rgba(245,158,11,.4);">
        <div>
          <label>Kart Üzerindeki İsim (Gizli — Feed'de Yayınlanmaz)</label>
          <input type="text" id="lostOwnerName" placeholder="Örn: Alex Morgan" />
        </div>
        <div>
          <label>Kimlik/Kart Son 4 Hane (Gizli)</label>
          <input type="text" id="lostLast4" placeholder="Örn: 4821" maxlength="4" />
        </div>
      </div>

      <div style="margin-top:12px;">
        <label>Ayırt Edici Etiketler (püsküllü, stickerlı, çizik, kılıflı...)</label>
        <div class="tag-row">
          <input type="text" id="lostTagInput" placeholder="Etiket yazıp Enter'a bas" onkeydown="if(event.key==='Enter'){event.preventDefault();addTag('lost');}" />
          <button class="btn btn-sm" onclick="addTag('lost')">+ Ekle</button>
        </div>
        <div id="lostTags" class="chips"></div>
      </div>

      <div style="margin-top:16px; display:flex; gap:10px; align-items:center;">
        <button id="btnSubmitLost" class="btn btn-primary" onclick="submitLost()">🔍 Kayıp İlanı Kaydet & Eşleştir</button>
      </div>
    </div>

    <div id="lostResultBox"></div>
  </section>

  <!-- TAB 2: FOUND -->
  <section id="panel-found" class="panel">
    <div class="card">
      <h2>📸 Eşya Buldum (FOUND)</h2>
      <p class="sub">Fotoğraf yükleyip Gemini Vision ile nitelikleri otomatik çıkar; kaydettiğinde açık kayıp ilanlarıyla anında tersine eşleşir.</p>

      <div class="ai-box">
        <div class="grid-2">
          <div>
            <label>Eşya Fotoğrafı (Kamera / Galeri)</label>
            <input type="file" id="foundFile" accept="image/*" onchange="previewFoundImage()" style="font-size:12px; color:var(--muted);" />
            <img id="foundPreview" class="preview-img" alt="Önizleme" />
          </div>
          <div>
            <label>Kısa İpucu / Not (Opsiyonel)</label>
            <textarea id="foundHint" placeholder="Örn: Siyah JBL bluetooth kulaklık, kılıflı"></textarea>
            <button id="btnExtractImg" class="btn btn-primary btn-sm" style="margin-top:8px;" onclick="extractFoundImage()">✨ Gemini Vision ile Otomatik Doldur</button>
          </div>
        </div>
        <div id="foundAiStatus" class="ai-status"></div>
      </div>

      <div class="grid-3">
        <div>
          <label>Kategori (Zorunlu)</label>
          <select id="foundCategory">
            <option value="headphones">Kulaklık</option>
            <option value="clothing">Atkı/Giysi</option>
            <option value="bottle">Termos/Matara</option>
            <option value="electronics">Elektronik/Şarj Aleti</option>
            <option value="keys">Anahtar</option>
            <option value="book">Kitap/Defter</option>
            <option value="glasses">Gözlük</option>
            <option value="bag">Çanta</option>
            <option value="wallet">Cüzdan</option>
            <option value="id_card">Öğrenci Kartı/Kimlik (PII Korumalı)</option>
            <option value="other">Diğer</option>
          </select>
        </div>
        <div>
          <label>Konum Bölgesi</label>
          <select id="foundZone">
            <option value="Mühendislik">Mühendislik</option>
            <option value="Kütüphane">Kütüphane</option>
            <option value="Yemekhane">Yemekhane</option>
            <option value="Bilgisayar Mühendisliği">Bilgisayar Mühendisliği</option>
            <option value="Ring Durağı">Ring Durağı</option>
            <option value="Fen Edebiyat">Fen Edebiyat</option>
            <option value="Spor Salonu">Spor Salonu</option>
            <option value="Yurtlar">Yurtlar</option>
          </select>
        </div>
        <div>
          <label>Bulunma Zamanı</label>
          <input type="datetime-local" id="foundTime" />
        </div>
      </div>

      <div class="grid-3" style="margin-top:12px;">
        <div>
          <label>Ana Renk</label>
          <input type="text" id="foundColor1" placeholder="siyah, bordo, lacivert..." />
        </div>
        <div>
          <label>İkincil Renk</label>
          <input type="text" id="foundColor2" placeholder="opsiyonel" />
        </div>
        <div>
          <label>Marka (Opsiyonel)</label>
          <input type="text" id="foundBrand" placeholder="JBL, Stanley..." />
        </div>
      </div>

      <div class="grid-2" style="margin-top:12px;">
        <div>
          <label>Materyal</label>
          <input type="text" id="foundMaterial" placeholder="örgü, metal, plastik..." />
        </div>
        <div>
          <label>Boyut</label>
          <select id="foundSize">
            <option value="">Belirtilmedi</option>
            <option value="kucuk">Küçük</option>
            <option value="orta">Orta</option>
            <option value="buyuk">Büyük</option>
          </select>
        </div>
      </div>

      <div style="margin-top:12px;">
        <label>Ayırt Edici Etiketler</label>
        <div class="tag-row">
          <input type="text" id="foundTagInput" placeholder="Etiket yazıp Enter'a bas" onkeydown="if(event.key==='Enter'){event.preventDefault();addTag('found');}" />
          <button class="btn btn-sm" onclick="addTag('found')">+ Ekle</button>
        </div>
        <div id="foundTags" class="chips"></div>
      </div>

      <div style="margin-top:14px;">
        <label>Teslim Durumu (Zorunlu)</label>
        <div class="radio-row">
          <div id="custWithFinder" class="radio-card selected" onclick="setCustody('WITH_FINDER')">
            <span>🤝</span>
            <div><strong>Yanıma Aldım (WITH_FINDER)</strong><div class="muted">Eşleşen kişiyle anonim sohbet açılır</div></div>
          </div>
          <div id="custDroppedOff" class="radio-card" onclick="setCustody('DROPPED_OFF')">
            <span>📍</span>
            <div><strong>Bir Yere Bıraktım (DROPPED_OFF)</strong><div class="muted">Bırakılan güvenlik/danışma direkt gösterilir</div></div>
          </div>
        </div>
        <div id="dropoffWrap" style="margin-top:10px; display:none;">
          <label>Bırakılan Yer (Zorunlu)</label>
          <input type="text" id="foundDropoff" placeholder="Örn: Mühendislik B Kapısı Güvenlik" />
        </div>
      </div>

      <div style="margin-top:16px;">
        <button id="btnSubmitFound" class="btn btn-teal" onclick="submitFound()">📸 Bulunan Eşyayı Kaydet & Tersine Eşleştir</button>
      </div>
    </div>

    <div id="foundResultBox"></div>
  </section>

  <!-- TAB 3: MATCHES -->
  <section id="panel-matches" class="panel">
    <div class="card">
      <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
        <div>
          <h2>🎯 Eşleşmeler & Anonim Sohbet</h2>
          <p class="sub" style="margin-bottom:0;">Skor, tutan nitelikler, bırakılan yer kutusu ve teslim kapatma akışı.</p>
        </div>
        <button class="btn btn-sm" onclick="refreshAll()">↻ Yenile</button>
      </div>
      <div id="matchesList" style="margin-top:12px;"></div>
    </div>
  </section>

  <!-- TAB 4: FEED & SENSITIVE ID VERIFY -->
  <section id="panel-feed" class="panel">
    <div class="card">
      <h2>🔒 Hassas Kimlik Kartı Doğrula (PII Firewall)</h2>
      <p class="sub">Bulunan öğrenci kartları feed'de gizlenir. Demo verisindeki <code>Alex Morgan</code> / <code>4821</code> ile test edebilirsin.</p>
      <div class="grid-3">
        <div><label>Ad Soyad</label><input type="text" id="verifyName" placeholder="Alex Morgan" /></div>
        <div><label>Kart Son 4 Hane</label><input type="text" id="verifyLast4" placeholder="4821" maxlength="4" /></div>
        <div style="display:flex; align-items:flex-end;">
          <button class="btn btn-primary" style="width:100%;" onclick="verifySensitiveId()">🔒 Kimlik Eşleşmesini Kontrol Et</button>
        </div>
      </div>
      <div id="verifyResult" style="margin-top:10px;"></div>
    </div>

    <div class="card">
      <div style="display:flex; justify-content:space-between; align-items:center;">
        <div>
          <h2>👤 Benim İlanlarım (Sadece Sana Görünür)</h2>
          <p class="sub" style="margin-bottom:0;">Başka kullanıcıların açık ilanları burada asla listelenmez; eşleşme çıkana kadar gizli bekler.</p>
        </div>
        <button class="btn btn-sm" onclick="refreshAll()">↻ Yenile</button>
      </div>
      <div id="feedList" style="margin-top:12px;"></div>
    </div>
  </section>
</main>

<!-- CHAT MODAL -->
<div id="chatModal" class="modal-bg" onclick="if(event.target===this)closeChat()">
  <div class="modal">
    <div class="modal-head">
      <div>
        <strong id="chatTitle">Anonim Sohbet</strong>
        <div id="chatSub" class="muted">Gerçek isim ve telefon paylaşılmaz</div>
      </div>
      <div style="display:flex; gap:6px; align-items:center;">
        <button id="btnResolveChat" class="btn btn-green btn-sm" onclick="resolveCurrentMatch()">✅ Teslim Aldım / Kapat</button>
        <button class="btn btn-sm" onclick="closeChat()">✕</button>
      </div>
    </div>
    <div id="chatMessages" class="modal-body"></div>
    <div id="chatFoot" class="modal-foot">
      <div id="chatRoleHint" class="muted" style="margin-bottom:8px;">Rol otomatik belirlenir (Eşyayı Arayan / Eşyayı Bulan)</div>
      <div style="display:flex; gap:8px;">
        <input type="text" id="chatInput" placeholder="Örn: Saat 14:00'te kütüphane önünde buluşalım" onkeydown="if(event.key==='Enter')sendChatMessage()" />
        <button class="btn btn-primary btn-sm" onclick="sendChatMessage()">Gönder</button>
      </div>
    </div>
  </div>
</div>

<!-- NOTIFICATIONS MODAL -->
<div id="notifModal" class="modal-bg" onclick="if(event.target===this)closeNotifications()">
  <div class="modal">
    <div class="modal-head">
      <strong>🔔 Bildirimler</strong>
      <div style="display:flex; gap:6px;">
        <button class="btn btn-sm" onclick="markAllRead()">Tümünü Okundu Yap</button>
        <button class="btn btn-sm" onclick="closeNotifications()">✕</button>
      </div>
    </div>
    <div id="notifList" class="modal-body"></div>
  </div>
</div>

<div id="toast" class="toast"></div>

<script>
const state = {
  lostTags: [],
  foundTags: [],
  custody: 'WITH_FINDER',
  matches: [],
  items: [],
  activeMatchId: null,
  activeMatchLocked: false,
};

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function showToast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.style.display = 'block';
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => { el.style.display = 'none'; }, 4000);
}

function toLocalDatetimeInput(offsetMinutes) {
  const d = new Date(Date.now() + offsetMinutes * 60000);
  const pad = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function localInputToIso(val) {
  if (!val) return new Date().toISOString();
  const d = new Date(val);
  return isNaN(d.getTime()) ? new Date().toISOString() : d.toISOString();
}

function switchTab(name) {
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('active', t.dataset.tab === name));
  document.querySelectorAll('.panel').forEach(p => p.classList.toggle('active', p.id === 'panel-' + name));
}

function renderTags(kind) {
  const arr = kind === 'lost' ? state.lostTags : state.foundTags;
  const wrap = document.getElementById(kind + 'Tags');
  wrap.innerHTML = arr.map((t, i) => `<span class="chip">${esc(t)} <button onclick="removeTag('${kind}',${i})">×</button></span>`).join('');
}

function setTags(kind, tags) {
  const clean = [...new Set((tags || []).map(t => String(t).trim()).filter(Boolean))];
  if (kind === 'lost') state.lostTags = clean; else state.foundTags = clean;
  renderTags(kind);
}

function addTag(kind) {
  const inp = document.getElementById(kind + 'TagInput');
  const val = inp.value.trim();
  if (!val) return;
  const arr = kind === 'lost' ? state.lostTags : state.foundTags;
  if (!arr.includes(val)) arr.push(val);
  inp.value = '';
  renderTags(kind);
}

function removeTag(kind, idx) {
  const arr = kind === 'lost' ? state.lostTags : state.foundTags;
  arr.splice(idx, 1);
  renderTags(kind);
}

function toggleLostSensitive() {
  const cat = document.getElementById('lostCategory').value;
  document.getElementById('lostSensitiveBox').style.display = cat === 'id_card' ? 'grid' : 'none';
}

function setCustody(type) {
  state.custody = type;
  document.getElementById('custWithFinder').classList.toggle('selected', type === 'WITH_FINDER');
  document.getElementById('custDroppedOff').classList.toggle('selected', type === 'DROPPED_OFF');
  document.getElementById('dropoffWrap').style.display = type === 'DROPPED_OFF' ? 'block' : 'none';
}

function previewFoundImage() {
  const file = document.getElementById('foundFile').files[0];
  const img = document.getElementById('foundPreview');
  if (!file) { img.style.display = 'none'; return; }
  img.src = URL.createObjectURL(file);
  img.style.display = 'block';
}

function fillExampleLost() {
  document.getElementById('lostFreeText').value = 'Mühendislik kantininde bordo püsküllü örgü atkımı unuttum';
}

function setSelectSafe(id, val) {
  if (!val) return;
  const sel = document.getElementById(id);
  for (const opt of sel.options) {
    if (opt.value.toLowerCase() === String(val).toLowerCase()) { sel.value = opt.value; return; }
  }
}

async function extractLostText() {
  const text = document.getElementById('lostFreeText').value.trim();
  if (!text) return showToast('Önce bir cümle yaz.');
  const btn = document.getElementById('btnExtractText');
  const st = document.getElementById('lostAiStatus');
  btn.disabled = true; st.textContent = '⏳ Gemini analiz ediyor...';
  try {
    const r = await fetch('/api/lost-found/extract-text', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ text, use_ai: true }),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || 'Hata');
    setSelectSafe('lostCategory', d.category);
    toggleLostSensitive();
    document.getElementById('lostTitle').value = d.title || '';
    setSelectSafe('lostZone', d.location_zone || d.building);
    const a = d.attributes || {};
    document.getElementById('lostColor1').value = a.primary_color || '';
    document.getElementById('lostColor2').value = a.secondary_color || '';
    document.getElementById('lostBrand').value = a.brand || '';
    document.getElementById('lostMaterial').value = a.material || '';
    setSelectSafe('lostSize', a.size || '');
    setTags('lost', a.distinctive_tags || []);
    st.textContent = `✅ Form dolduruldu (${d.ai_provider} · ${d.latency_ms}ms)`;
  } catch (e) {
    st.textContent = '⚠️ AI hatası — alanları manuel doldurabilirsin: ' + e.message;
  } finally {
    btn.disabled = false;
  }
}

async function extractFoundImage() {
  const file = document.getElementById('foundFile').files[0];
  if (!file) return showToast('Önce bir fotoğraf seç.');
  const btn = document.getElementById('btnExtractImg');
  const st = document.getElementById('foundAiStatus');
  btn.disabled = true; st.textContent = '⏳ Gemini Vision fotoğrafı analiz ediyor...';
  try {
    const fd = new FormData();
    fd.append('image', file);
    fd.append('hint', document.getElementById('foundHint').value.trim());
    fd.append('use_ai', 'true');
    const r = await fetch('/api/lost-found/extract-image', { method: 'POST', body: fd });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || 'Hata');
    setSelectSafe('foundCategory', d.category);
    const a = d.attributes || {};
    document.getElementById('foundColor1').value = a.primary_color || '';
    document.getElementById('foundColor2').value = a.secondary_color || '';
    document.getElementById('foundBrand').value = a.brand || '';
    document.getElementById('foundMaterial').value = a.material || '';
    setSelectSafe('foundSize', a.size || '');
    setTags('found', a.distinctive_tags || []);
    if (!document.getElementById('foundHint').value.trim() && d.public_title) {
      document.getElementById('foundHint').value = d.public_title;
    }
    st.textContent = d.is_sensitive
      ? `🔒 Hassas kimlik tespit edildi! İsim/numara ve fotoğraf gizlenecek (${d.ai_provider} · ${d.latency_ms}ms)`
      : `✅ Fotoğraf analiz edildi (${d.ai_provider} · ${d.latency_ms}ms)`;
  } catch (e) {
    st.textContent = '⚠️ Vision hatası — alanları manuel doldurabilirsin: ' + e.message;
  } finally {
    btn.disabled = false;
  }
}

async function submitLost() {
  const btn = document.getElementById('btnSubmitLost');
  btn.disabled = true;
  try {
    const user = document.getElementById('activeUser').value.trim() || 'Öğrenci';
    const zone = document.getElementById('lostZone').value;
    const payload = {
      category: document.getElementById('lostCategory').value,
      title: document.getElementById('lostTitle').value.trim(),
      free_text: document.getElementById('lostFreeText').value.trim() || null,
      location_text: zone,
      location_zone: zone,
      building: zone,
      reporter_alias: user,
      user_id: user,
      event_time: localInputToIso(document.getElementById('lostTime').value),
      owner_name: document.getElementById('lostOwnerName').value.trim() || null,
      id_last4: document.getElementById('lostLast4').value.trim() || null,
      attributes: {
        primary_color: document.getElementById('lostColor1').value.trim() || null,
        secondary_color: document.getElementById('lostColor2').value.trim() || null,
        brand: document.getElementById('lostBrand').value.trim() || null,
        material: document.getElementById('lostMaterial').value.trim() || null,
        size: document.getElementById('lostSize').value || null,
        distinctive_tags: state.lostTags,
      },
      use_ai: Boolean(document.getElementById('lostFreeText').value.trim() && !document.getElementById('lostColor1').value.trim()),
    };
    const r = await fetch('/api/lost-found/lost', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || 'Kayıt başarısız');
    showToast(d.matches.length ? `🎯 ${d.matches.length} eşleşme bulundu!` : '📌 Kayıp ilanı OPEN kaydedildi — eşleşme gelince bildirim düşecek.');
    document.getElementById('lostResultBox').innerHTML = d.matches.length
      ? `<div class="card"><h2>🎯 Bulunan Eşleşmeler (${d.matches.length})</h2>${d.matches.map(renderMatchCard).join('')}</div>`
      : `<div class="card"><h2>📌 İlan Kaydedildi (OPEN)</h2><p class="sub">Şu an %60 üzeri açık eşleşme yok. Uygun bir eşya bulunduğunda bildirim kutuna düşecek.</p></div>`;
    await refreshAll();
  } catch (e) {
    showToast('Hata: ' + e.message);
  } finally {
    btn.disabled = false;
  }
}

async function submitFound() {
  const btn = document.getElementById('btnSubmitFound');
  const dropoff = document.getElementById('foundDropoff').value.trim();
  if (state.custody === 'DROPPED_OFF' && !dropoff) {
    return showToast('Lütfen eşyayı bıraktığın yeri yaz (örn. Mühendislik B Kapısı Güvenlik).');
  }
  btn.disabled = true;
  try {
    const user = document.getElementById('activeUser').value.trim() || 'Bulan';
    const zone = document.getElementById('foundZone').value;
    const fd = new FormData();
    const file = document.getElementById('foundFile').files[0];
    if (file) fd.append('image', file);
    fd.append('category', document.getElementById('foundCategory').value);
    fd.append('hint', document.getElementById('foundHint').value.trim());
    fd.append('location_text', zone);
    fd.append('location_zone', zone);
    fd.append('building', zone);
    fd.append('reporter_alias', user);
    fd.append('user_id', user);
    fd.append('event_time', localInputToIso(document.getElementById('foundTime').value));
    fd.append('custody_type', state.custody);
    if (dropoff) fd.append('dropoff_location', dropoff);
    fd.append('attributes_json', JSON.stringify({
      primary_color: document.getElementById('foundColor1').value.trim() || null,
      secondary_color: document.getElementById('foundColor2').value.trim() || null,
      brand: document.getElementById('foundBrand').value.trim() || null,
      material: document.getElementById('foundMaterial').value.trim() || null,
      size: document.getElementById('foundSize').value || null,
      distinctive_tags: state.foundTags,
    }));
    fd.append('use_ai', file && !document.getElementById('foundColor1').value.trim() ? 'true' : 'false');

    const r = await fetch('/api/lost-found/found', { method: 'POST', body: fd });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || 'Kayıt başarısız');
    showToast(d.matches.length ? `🎯 Tersine eşleştirme: ${d.matches.length} kayıp ilanıyla eşleşti!` : '✅ Bulunan eşya kaydedildi.');
    document.getElementById('foundResultBox').innerHTML = `
      <div class="card">
        <h2>✅ Kayıt Oluşturuldu</h2>
        <p class="sub">${esc(d.privacy_action)} (${esc(d.ai_provider)})</p>
        ${d.matches.length ? d.matches.map(renderMatchCard).join('') : '<div class="muted">Henüz açık kayıp ilanıyla eşleşmedi; yeni kayıp ilanı girildiğinde otomatik eşleşecek.</div>'}
      </div>`;
    await refreshAll();
  } catch (e) {
    showToast('Hata: ' + e.message);
  } finally {
    btn.disabled = false;
  }
}

function renderMatchCard(m) {
  const f = m.found_item || {};
  const l = m.lost_item || {};
  const scoreClass = m.score >= 80 ? 'badge-green' : 'badge-amber';
  const isResolved = m.status === 'RESOLVED';
  const fieldsHtml = (m.matched_fields || []).map(x => `<span class="badge badge-indigo">${esc(x)}</span>`).join(' ');
  const custodyHtml = m.custody_type === 'DROPPED_OFF'
    ? `<div class="dropoff-box">📍 <strong>Bırakılan Yer:</strong> ${esc(m.dropoff_location || f.location_text)} <span class="muted">(${esc((f.event_time||'').slice(0,16).replace('T',' '))})</span></div>`
    : `<div class="muted" style="margin:8px 0;">🤝 Eşya bulan kişide — gerçek isim/telefon paylaşılmadan anonim sohbet açılabilir.</div>`;

  const actionsHtml = isResolved
    ? `<span class="badge badge-green">✅ Teslim Alındı / Kapalı</span>
       <button class="btn btn-sm" onclick="openChat(${m.id})">🔒 Sohbet Geçmişi</button>`
    : `<div style="display:flex; gap:8px; flex-wrap:wrap; margin-top:10px;">
         ${m.custody_type !== 'DROPPED_OFF' ? `<button class="btn btn-primary btn-sm" onclick="openChat(${m.id})">💬 Anonim Sohbete Başla</button>` : `<button class="btn btn-sm" onclick="openChat(${m.id})">💬 Soru Sor / Sohbet</button>`}
         <button class="btn btn-green btn-sm" onclick="resolveMatch(${m.id})">✅ Teslim Aldım / Konuyu Kapat</button>
         <button class="btn btn-danger btn-sm" onclick="rejectMatch(${m.id})">✕ Benim Eşyam Değil</button>
       </div>`;

  return `
    <div class="match-card">
      <div class="match-head">
        <div>
          <span class="badge ${scoreClass}">%${Math.round(m.score)} Eşleşme</span>
          <span class="badge">${esc(f.category_label || f.category || '')}</span>
          ${isResolved ? '<span class="badge badge-green">RESOLVED</span>' : '<span class="badge badge-indigo">ACTIVE</span>'}
        </div>
        <span class="muted">Match #${m.id}</span>
      </div>
      <div class="grid-2" style="margin:8px 0; font-size:13px;">
        <div><span class="muted">Bulunan:</span> <strong>${esc(f.public_title)}</strong><div class="muted">📍 ${esc(f.location_text)}</div></div>
        <div><span class="muted">Kayıp İlanı:</span> <strong>${esc(l.public_title)}</strong><div class="muted">📍 ${esc(l.location_text)}</div></div>
      </div>
      <div class="chips" style="margin-bottom:8px;">${fieldsHtml}</div>
      ${custodyHtml}
      ${actionsHtml}
    </div>`;
}

function renderFeedItem(it) {
  const attrs = it.attributes || {};
  const attrBadges = [
    attrs.primary_color && `Renk: ${attrs.primary_color}`,
    attrs.brand && `Marka: ${attrs.brand}`,
    attrs.material && `Materyal: ${attrs.material}`,
    attrs.size && `Boyut: ${attrs.size}`,
    ...(attrs.distinctive_tags || []).map(t => `#${t}`),
  ].filter(Boolean).map(x => `<span class="badge">${esc(x)}</span>`).join(' ');

  return `
    <div class="feed-item">
      <div style="flex:1; min-width:220px;">
        <div style="display:flex; gap:6px; flex-wrap:wrap; margin-bottom:5px;">
          <span class="badge ${it.entry_type === 'found' ? 'badge-green' : 'badge-amber'}">${it.entry_type === 'found' ? 'BULDUM' : 'KAYBETTİM'}</span>
          <span class="badge">${esc(it.category_label || it.category)}</span>
          <span class="badge ${it.lifecycle_status === 'RESOLVED' ? 'badge-green' : 'badge-indigo'}">${esc(it.lifecycle_status)}</span>
          ${it.is_sensitive ? '<span class="badge badge-red">🔒 PII Gizli</span>' : ''}
          ${it.custody_type === 'DROPPED_OFF' ? `<span class="badge badge-green">📍 ${esc(it.dropoff_location || 'Bırakıldı')}</span>` : ''}
        </div>
        <strong>${esc(it.public_title)}</strong>
        <div class="muted" style="margin:3px 0;">${esc(it.public_description)}</div>
        <div class="muted">📍 ${esc(it.location_text)} · 👤 ${esc(it.reporter_alias)}</div>
        <div class="chips">${attrBadges}</div>
      </div>
      ${it.image_path ? `<img class="feed-thumb" src="${esc(it.image_path)}" alt="" />` : ''}
    </div>`;
}

function currentUser() {
  return document.getElementById('activeUser').value.trim() || 'Öğrenci';
}

function userHeaders(extra = {}) {
  return { ...extra, 'X-User-Id': currentUser() };
}

function switchPersona(name) {
  document.getElementById('activeUser').value = name;
  showToast(`👤 Aktif kullanıcı: ${name}`);
  refreshAll();
}

async function refreshAll() {
  const uid = currentUser();
  const r = await fetch(`/api/lost-found?user_id=${encodeURIComponent(uid)}`, { headers: userHeaders() });
  const d = await r.json();
  state.items = d.items || [];
  state.matches = d.matches || [];
  document.getElementById('matchCount').textContent = state.matches.length;
  document.getElementById('feedCount').textContent = state.items.length;

  const st = d.stats || {};
  document.getElementById('privacyBanner').innerHTML =
    `🔒 <strong>Gizli Havuz (${esc(uid)}):</strong> Veritabanında <strong>${st.open_found_count ?? 0}</strong> gizli bulunan ve <strong>${st.open_lost_count ?? 0}</strong> bekleyen kayıp kaydı var — ancak sen yalnızca kendi <strong>${state.items.length}</strong> ilanını ve <strong>${state.matches.length}</strong> eşleşmeni görebiliyorsun.`;

  const ml = document.getElementById('matchesList');
  ml.innerHTML = state.matches.length
    ? state.matches.map(renderMatchCard).join('')
    : `<div class="muted">👤 <strong>${esc(uid)}</strong> için şu an eşleşme yok. İlanların eşleşme çıkana kadar gizli olarak bekler.</div>`;

  const fl = document.getElementById('feedList');
  fl.innerHTML = state.items.length
    ? state.items.map(renderFeedItem).join('')
    : `<div class="muted">👤 <strong>${esc(uid)}</strong> adına kayıtlı ilan yok. Başka kullanıcıların ilanları gizlilik gereği gösterilmez.</div>`;

  const badge = document.getElementById('notifBadge');
  const n = d.unread_notifications || 0;
  badge.textContent = n;
  badge.style.display = n > 0 ? 'inline-block' : 'none';
}

async function seedDemo() {
  const r = await fetch('/api/lost-found/demo-seed', { method: 'POST' });
  const d = await r.json();
  showToast(d.seeded ? `⚡ ${d.seeded} gizli kampüs örneği ve ${d.matches_created} eşleşme yüklendi!` : 'Demo verileri zaten yüklü.');
  await refreshAll();
}

async function openChat(matchId) {
  state.activeMatchId = matchId;
  document.getElementById('chatModal').classList.add('open');
  await loadChatMessages();
}

function closeChat() {
  document.getElementById('chatModal').classList.remove('open');
  state.activeMatchId = null;
}

async function loadChatMessages() {
  if (!state.activeMatchId) return;
  const uid = currentUser();
  const r = await fetch(`/api/lost-found/matches/${state.activeMatchId}/messages?user_id=${encodeURIComponent(uid)}`, { headers: userHeaders() });
  const d = await r.json();
  if (!r.ok) { showToast(d.detail || 'Bu sohbete erişim yetkin yok.'); closeChat(); return; }
  state.activeMatchLocked = Boolean(d.is_locked);
  document.getElementById('chatTitle').textContent = `Anonim Sohbet — Match #${state.activeMatchId}`;
  document.getElementById('chatRoleHint').textContent = `Şu an '${uid}' olarak (${d.viewer_alias || 'Katılımcı'}) yazıyorsun — diğer tarafı denemek için üstten kullanıcı değiştir.`;
  document.getElementById('btnResolveChat').style.display = d.is_locked ? 'none' : 'inline-flex';
  document.getElementById('chatFoot').style.display = d.is_locked ? 'none' : 'block';

  const box = document.getElementById('chatMessages');
  const msgs = d.messages || [];
  box.innerHTML = msgs.length
    ? msgs.map(m => {
        const cls = m.sender_id === 'system' ? 'system' : (m.sender_alias === 'Eşyayı Arayan' ? 'owner' : '');
        return `<div class="msg ${cls}"><div class="msg-meta">${esc(m.sender_alias)} · ${esc((m.created_at||'').slice(11,16))}</div>${esc(m.content)}</div>`;
      }).join('')
    : '<div class="muted" style="text-align:center; padding:24px 0;">İlk mesajı göndererek buluşma yeri ve saatini belirle.</div>';
  if (d.is_locked) {
    box.innerHTML += '<div class="msg system">🔒 Bu konu kapatıldığı için sohbet salt-okunur (kilitli).</div>';
  }
  box.scrollTop = box.scrollHeight;
}

async function sendChatMessage() {
  if (!state.activeMatchId || state.activeMatchLocked) return;
  const inp = document.getElementById('chatInput');
  const content = inp.value.trim();
  if (!content) return;
  const user = currentUser();
  const r = await fetch(`/api/lost-found/matches/${state.activeMatchId}/messages`, {
    method: 'POST', headers: userHeaders({'Content-Type': 'application/json'}),
    body: JSON.stringify({ sender_id: user, content }),
  });
  const d = await r.json();
  if (!r.ok) return showToast(d.detail || 'Gönderilemedi');
  inp.value = '';
  await loadChatMessages();
}

async function resolveMatch(matchId) {
  if (!confirm('Eşyayı teslim aldığını onaylıyor musun? İlanlar RESOLVED olarak kapanacak ve sohbet kilitlenecek.')) return;
  const user = currentUser();
  const r = await fetch(`/api/lost-found/matches/${matchId}/resolve?user_id=${encodeURIComponent(user)}`, {
    method: 'POST', headers: userHeaders({'Content-Type': 'application/json'}),
    body: JSON.stringify({ resolved_by: user }),
  });
  const d = await r.json();
  if (!r.ok) return showToast(d.detail || 'Kapatılamadı');
  showToast('✅ Konu kapatıldı, ilanlar artık aramalarda görünmeyecek ve sohbet kilitlendi.');
  await refreshAll();
  if (state.activeMatchId === matchId) await loadChatMessages();
}

function resolveCurrentMatch() {
  if (state.activeMatchId) resolveMatch(state.activeMatchId);
}

async function rejectMatch(matchId) {
  const user = currentUser();
  const r = await fetch(`/api/lost-found/matches/${matchId}/reject?user_id=${encodeURIComponent(user)}`, {
    method: 'POST', headers: userHeaders(),
  });
  const d = await r.json();
  if (!r.ok) return showToast(d.detail || 'Reddedilemedi');
  showToast('Eşleşme reddedildi, ilanın gizli olarak açık kalmaya devam ediyor.');
  await refreshAll();
}

async function openNotifications() {
  document.getElementById('notifModal').classList.add('open');
  const uid = currentUser();
  const r = await fetch(`/api/lost-found/notifications?user_id=${encodeURIComponent(uid)}`, { headers: userHeaders() });
  const d = await r.json();
  const list = document.getElementById('notifList');
  list.innerHTML = (d.notifications || []).length
    ? d.notifications.map(n => `
        <div class="match-card" style="margin-top:0; margin-bottom:10px; opacity:${n.is_read ? '.65' : '1'};">
          <div style="display:flex; justify-content:space-between; gap:8px; align-items:center;">
            <span class="badge ${n.is_read ? '' : 'badge-indigo'}">${n.is_read ? 'Okundu' : 'Yeni'}</span>
            <span class="muted">👤 ${esc(n.user_id)}</span>
          </div>
          <div style="margin:6px 0; font-size:13px;">${esc(n.message)}</div>
          <div style="display:flex; gap:6px;">
            <button class="btn btn-sm" onclick="closeNotifications(); switchTab('matches'); openChat(${n.match_id});">Eşleşmeyi Aç</button>
            ${!n.is_read ? `<button class="btn btn-sm" onclick="markNotifRead(${n.id})">Okundu</button>` : ''}
          </div>
        </div>`).join('')
    : `<div class="muted" style="text-align:center; padding:24px 0;">${esc(uid)} için bildirim yok.</div>`;
}

function closeNotifications() { document.getElementById('notifModal').classList.remove('open'); }
async function markNotifRead(id) {
  const uid = currentUser();
  await fetch(`/api/lost-found/notifications/${id}/read?user_id=${encodeURIComponent(uid)}`, { method: 'PATCH', headers: userHeaders() });
  await openNotifications(); await refreshAll();
}
async function markAllRead() {
  const uid = currentUser();
  await fetch(`/api/lost-found/notifications/read-all?user_id=${encodeURIComponent(uid)}`, { method: 'POST', headers: userHeaders() });
  await openNotifications(); await refreshAll();
}

async function verifySensitiveId() {
  const r = await fetch('/api/lost-found/check-match', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      owner_name: document.getElementById('verifyName').value.trim(),
      id_last4: document.getElementById('verifyLast4').value.trim(),
      claimant_alias: document.getElementById('activeUser').value.trim() || 'Owner',
    }),
  });
  const d = await r.json();
  const box = document.getElementById('verifyResult');
  if (!r.ok) { box.innerHTML = `<span class="badge badge-red">${esc(d.detail)}</span>`; return; }
  box.innerHTML = d.matched
    ? d.matches.map(m => `<div class="dropoff-box">✅ Doğrulandı (%${m.confidence})! Teslim Kodu: <strong>${esc(m.claim_code)}</strong> · Bulan: ${esc(m.finder_alias)} (${esc(m.location_text)})</div>`).join('')
    : '<span class="badge badge-amber">Eşleşen gizli kimlik kaydı bulunamadı.</span>';
  await refreshAll();
}

document.getElementById('lostTime').value = toLocalDatetimeInput(-60);
document.getElementById('foundTime').value = toLocalDatetimeInput(0);
refreshAll();
</script>
</body>
</html>
"""


def _create_direct_match(
    conn,
    found_row: Any,
    lost_item_id: int | None,
    owner_alias: str,
    score: float,
    reason: str,
    owner_uid_override: str | None = None,
) -> dict[str, Any]:
    """Ensure a chat-ready lf_item_matches row, notifications for both sides, and welcome message exist."""
    _ensure_lf_tables(conn)
    found = dict(found_row) if not isinstance(found_row, dict) else found_row
    now_iso = iso_now()
    clean_owner = (owner_alias or "").strip() or "Owner"
    resolved_owner_uid = _norm_uid(owner_uid_override) or clean_owner
    finder_alias = (found.get("reporter_alias") or "").strip() or "Finder"
    safe_title = found.get("public_title") or "Found Item"

    found_meta = dict_row(conn.execute("SELECT user_id FROM lf_item_meta WHERE item_id=?", (found["id"],)).fetchone())
    finder_uid = (found_meta["user_id"] if found_meta and found_meta.get("user_id") else None) or finder_alias

    if lost_item_id is None:
        is_sens = 1 if found.get("is_sensitive") else 0
        lost_title = f"Claim for {safe_title}"
        cur = conn.execute(
            """
            INSERT INTO lost_found_items
                (entry_type, category, is_sensitive, public_title, public_description, private_owner_name, private_id_last4, image_path, location_text, building, status, reporter_alias, created_at)
            VALUES ('lost', ?, ?, ?, ?, NULL, NULL, NULL, ?, ?, 'matched', ?, ?)
            """,
            (
                found.get("category") or "other",
                is_sens,
                lost_title,
                "Direct match / claim initiated by owner.",
                found.get("location_text") or "Campus",
                found.get("building") or "Campus",
                clean_owner,
                now_iso,
            ),
        )
        lost_item_id = cur.lastrowid
        _upsert_item_meta(conn, lost_item_id, {}, now_iso, None, None, resolved_owner_uid)
        owner_uid = resolved_owner_uid
    else:
        lost_meta = dict_row(conn.execute("SELECT user_id FROM lf_item_meta WHERE item_id=?", (lost_item_id,)).fetchone())
        owner_uid = (lost_meta["user_id"] if lost_meta and lost_meta.get("user_id") else None) or resolved_owner_uid

    existing_match = conn.execute(
        "SELECT id, status FROM lf_item_matches WHERE lost_item_id=? AND found_item_id=?",
        (lost_item_id, found["id"]),
    ).fetchone()
    if existing_match:
        match_id = existing_match["id"]
        if existing_match["status"] != "RESOLVED":
            conn.execute(
                "UPDATE lf_item_matches SET score=MAX(score, ?), status='ACTIVE' WHERE id=?",
                (float(score), match_id),
            )
    else:
        cur = conn.execute(
            """
            INSERT INTO lf_item_matches (lost_item_id, found_item_id, score, matched_fields_json, status, created_at)
            VALUES (?, ?, ?, ?, 'ACTIVE', ?)
            """,
            (lost_item_id, found["id"], float(score), json.dumps([reason], ensure_ascii=False), now_iso),
        )
        match_id = cur.lastrowid

    finder_msg = f"Owner ({clean_owner}) matched '{safe_title}' — open chat to coordinate meetup."
    owner_msg = f"Matched with {finder_alias} for '{safe_title}' — open chat to arrange pickup."
    for uid, msg_txt in ((finder_uid, finder_msg), (owner_uid, owner_msg)):
        already = conn.execute(
            "SELECT 1 FROM lf_notifications WHERE user_id=? AND match_id=? AND message=? LIMIT 1",
            (uid, match_id, msg_txt),
        ).fetchone()
        if not already:
            conn.execute(
                "INSERT INTO lf_notifications (user_id, match_id, message, is_read, created_at) VALUES (?, ?, ?, 0, ?)",
                (uid, match_id, msg_txt, now_iso),
            )

    msg_count = conn.execute("SELECT COUNT(*) FROM lf_match_messages WHERE match_id=?", (match_id,)).fetchone()[0]
    if msg_count == 0:
        conn.execute(
            """
            INSERT INTO lf_match_messages (match_id, sender_id, sender_alias, content, created_at)
            VALUES (?, 'system', 'System', ?, ?)
            """,
            (match_id, "Match verified! Coordinate your meetup spot and time here.", now_iso),
        )

    return {
        "match_id": match_id,
        "finder_uid": finder_uid,
        "owner_uid": owner_uid,
        "title": safe_title,
    }


@router.get("/api/lost-found/ui", response_class=HTMLResponse)
def api_lost_found_demo_ui():
    """Self-contained interactive demo & test UI for the Lost & Found module."""
    return HTMLResponse(content=_DEMO_UI_HTML)


@router.get("/api/lost-found")
def api_list_lost_found(
    user_id: str | None = Query(default=None),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    """Private match-only feed: NEVER exposes other users' FOUND or LOST items publicly."""
    viewer_id = _resolve_viewer_id(user_id, x_user_id)
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        stats = _private_pool_stats(conn)
        if not viewer_id:
            return {
                "visibility": "private_match_only",
                "items": [],
                "claims": [],
                "matches": [],
                "notifications": [],
                "unread_notifications": 0,
                "stats": stats,
            }

        v_key = _uid_key(viewer_id)
        rows = dict_rows(conn.execute("SELECT * FROM lost_found_items ORDER BY id DESC LIMIT 200").fetchall())
        items = [_enrich_public_item(conn, r) for r in rows if _is_item_owner(conn, r["id"], viewer_id, r)]

        all_claims = dict_rows(
            conn.execute(
                """
                SELECT c.id, c.found_item_id, c.claimant_alias, c.claim_code, c.match_confidence, c.handoff_note, c.status, c.created_at,
                       l.public_title, l.is_sensitive, l.location_text
                FROM p2p_claims c
                JOIN lost_found_items l ON l.id = c.found_item_id
                ORDER BY c.id DESC LIMIT 50
                """
            ).fetchall()
        )
        all_match_rows = dict_rows(
            conn.execute("SELECT * FROM lf_item_matches WHERE status != 'REJECTED' ORDER BY score DESC, id DESC LIMIT 100").fetchall()
        )
        my_match_rows = [m for m in all_match_rows if _viewer_role_in_match(conn, m, viewer_id) is not None]
        matches = [_serialize_match(conn, m) for m in my_match_rows]

        match_by_found: dict[int, int] = {}
        for m in my_match_rows:
            fid = m["found_item_id"]
            if fid not in match_by_found:
                match_by_found[fid] = m["id"]

        public_claims = []
        for c in all_claims:
            if not (_is_item_owner(conn, c["found_item_id"], viewer_id) or _uid_key(c.get("claimant_alias")) == v_key):
                continue
            pc = _public_claim(c)
            pc["match_id"] = match_by_found.get(c["found_item_id"])
            public_claims.append(pc)

        all_notifs = dict_rows(conn.execute("SELECT * FROM lf_notifications ORDER BY id DESC LIMIT 150").fetchall())
        notif_rows = []
        for n in all_notifs:
            if _uid_key(n.get("user_id")) != v_key:
                continue
            n["is_read"] = bool(n["is_read"])
            notif_rows.append(n)
        unread = sum(1 for n in notif_rows if not n["is_read"])

        return {
            "visibility": "private_match_only",
            "viewer_id": viewer_id,
            "items": items,
            "claims": public_claims,
            "matches": matches,
            "notifications": notif_rows[:20],
            "unread_notifications": int(unread),
            "stats": stats,
        }
    finally:
        conn.close()


@router.get("/api/lost-found/admin")
def api_admin_lost_found(x_staff_code: str | None = Header(default=None, alias="X-Staff-Code")):
    """Staff view: every listing, read only. No ID details, user ids or chat content."""
    expected = os.environ.get("LOST_FOUND_STAFF_CODE", "1")
    if not secrets.compare_digest((x_staff_code or "").encode(), expected.encode()):
        raise HTTPException(403, "Staff code is wrong.")
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        rows = dict_rows(conn.execute("SELECT * FROM lost_found_items ORDER BY id DESC").fetchall())
        items = [{k: v for k, v in _enrich_public_item(conn, r).items() if k != "user_id"} for r in rows]
        matches = dict_rows(
            conn.execute(
                """
                SELECT m.id, m.lost_item_id, m.found_item_id, m.score, m.status, m.created_at,
                       (SELECT COUNT(*) FROM lf_match_messages x WHERE x.match_id = m.id AND x.sender_id != 'system') AS message_count
                FROM lf_item_matches m ORDER BY m.id DESC
                """
            ).fetchall()
        )
        return {"items": items, "matches": matches, "stats": _private_pool_stats(conn)}
    finally:
        conn.close()


@router.get("/api/lost-found/my-items")
def api_get_my_items(
    user_id: str | None = Query(default=None),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    """Return strictly the caller's own LOST & FOUND records."""
    viewer_id = _resolve_viewer_id(user_id, x_user_id)
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        if not viewer_id:
            return {"visibility": "private_match_only", "items": [], "stats": _private_pool_stats(conn)}
        rows = dict_rows(conn.execute("SELECT * FROM lost_found_items ORDER BY id DESC LIMIT 200").fetchall())
        items = [_enrich_public_item(conn, r) for r in rows if _is_item_owner(conn, r["id"], viewer_id, r)]
        return {"visibility": "private_match_only", "viewer_id": viewer_id, "items": items}
    finally:
        conn.close()


@router.post("/api/lost-found/extract-image")
async def api_lf_extract_image(
    image: UploadFile = File(...),
    hint: str = Form(""),
    use_ai: bool = Form(True),
):
    """Preview AI attribute extraction from a photo without saving to disk or DB."""
    raw = await read_image_upload(image)
    jpeg_bytes = await _validate_and_resize_image(raw, max_side=512)
    parsed, ms, provider = await _analyze_found_image_structured(
        raw, hint, use_ai=use_ai, jpeg_bytes=jpeg_bytes
    )
    cat = _normalize_category(parsed.get("category"))
    is_sens = bool(parsed.get("is_sensitive") or cat in SENSITIVE_CATEGORIES)
    owner_name = (parsed.get("private_owner_name") or "").strip() or None if is_sens else None
    raw_last4 = str(parsed.get("private_id_last4") or "").strip()
    last4 = re.sub(r"\D", "", raw_last4)[-4:] if (is_sens and raw_last4) else None

    pub_title = sanitize_public_text(
        parsed.get("public_title") or ("Sensitive ID Card Found" if is_sens else "Found Item"),
        owner_name,
        last4,
    )
    pub_desc = sanitize_public_text(
        parsed.get("public_description") or ("Personal document redacted for privacy." if is_sens else "Found on campus."),
        owner_name,
        last4,
    )
    attrs = _normalize_attributes(parsed.get("attributes"))
    if is_sens:
        attrs["distinctive_tags"] = [
            t for t in attrs["distinctive_tags"]
            if sanitize_public_text(t, owner_name, last4) == t
        ]
        if attrs.get("brand") and sanitize_public_text(attrs["brand"], owner_name, last4) != attrs["brand"]:
            attrs["brand"] = None
    return {
        "category": cat,
        "category_label": CATEGORY_DISPLAY_TR.get(cat, cat),
        "is_sensitive": is_sens,
        "public_title": pub_title,
        "public_description": pub_desc,
        "attributes": attrs,
        "ai_provider": provider,
        "latency_ms": ms,
    }


@router.post("/api/lost-found/extract-text")
async def api_lf_extract_text(body: ExtractTextBody):
    """Convert a free-text Turkish/English lost item sentence into structured JSON attributes."""
    if not body.text.strip():
        raise HTTPException(400, "Text cannot be empty.")
    parsed, ms, provider = await _extract_lost_text_structured(body.text, use_ai=body.use_ai)
    cat = _normalize_category(parsed.get("category"))
    return {
        "category": cat,
        "category_label": CATEGORY_DISPLAY_TR.get(cat, cat),
        "title": parsed.get("title") or body.text.strip()[:64],
        "location_zone": parsed.get("location_zone"),
        "building": parsed.get("building") or parsed.get("location_zone"),
        "attributes": _normalize_attributes(parsed.get("attributes")),
        "ai_provider": provider,
        "latency_ms": ms,
    }


@router.post("/api/lost-found/found")
async def api_lf_found(
    image: UploadFile | None = File(default=None),
    location_text: str = Form("Campus"),
    building: str = Form("Engineering Hall"),
    reporter_alias: str = Form("Finder"),
    hint: str = Form(""),
    category: str | None = Form(default=None),
    attributes_json: str | None = Form(default=None),
    description: str | None = Form(default=None),
    location_zone: str | None = Form(default=None),
    event_time: str | None = Form(default=None),
    custody_type: str = Form("WITH_FINDER"),
    dropoff_location: str | None = Form(default=None),
    user_id: str | None = Form(default=None),
    use_ai: bool = Form(True),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    raw = await read_image_upload(image) if image is not None else b""
    if not raw and not (category or hint or description):
        raise HTTPException(400, "Upload an image or provide item category/details.")

    norm_custody = (custody_type or "WITH_FINDER").strip().upper()
    if norm_custody not in ("DROPPED_OFF", "WITH_FINDER"):
        raise HTTPException(400, "custody_type must be DROPPED_OFF or WITH_FINDER.")
    clean_dropoff = (dropoff_location or "").strip() or None
    if norm_custody == "DROPPED_OFF" and not clean_dropoff:
        raise HTTPException(400, "dropoff_location is required when custody_type is DROPPED_OFF.")

    user_attrs: dict[str, Any] = {}
    if attributes_json:
        try:
            parsed_attr_obj = json.loads(attributes_json)
            if isinstance(parsed_attr_obj, dict):
                user_attrs = parsed_attr_obj
        except Exception as exc:
            raise HTTPException(400, f"Invalid attributes_json: {exc}") from exc

    if raw:
        jpeg_bytes = await _validate_and_resize_image(raw, max_side=512)
        parsed, ms, provider = await _analyze_found_image_structured(
            raw, hint or description or "", use_ai=use_ai, jpeg_bytes=jpeg_bytes
        )
        if use_ai and provider == "fallback_rules":
            raise HTTPException(
                503,
                "Vision model is unavailable — photo rejected to prevent accidental ID/PII leak. Enable Vision (--mmproj) and retry.",
            )
    else:
        parsed = _extract_from_text_fallback(f"{hint} {description or ''}", category_hint=category)
        ms, provider = 0, "manual"

    cat = _normalize_category(category or parsed.get("category") or "other")
    is_sens = 1 if (parsed.get("is_sensitive") or cat in SENSITIVE_CATEGORIES) else 0
    owner_name = (parsed.get("private_owner_name") or "").strip() or None if is_sens else None
    raw_last4 = str(parsed.get("private_id_last4") or "").strip()
    last4 = re.sub(r"\D", "", raw_last4)[-4:] if (is_sens and raw_last4) else None

    pub_title = sanitize_public_text(
        parsed.get("public_title") or (hint.strip()[:64] if hint.strip() else "") or ("Sensitive ID Card Found" if is_sens else "Found Item"),
        owner_name,
        last4,
    )
    pub_desc = sanitize_public_text(
        (description or "").strip()
        or parsed.get("public_description")
        or ("Personal document redacted for privacy." if is_sens else "Found on campus."),
        owner_name,
        last4,
    )
    if is_sens and "redacted" not in pub_title.lower():
        pub_title = f"Sensitive {cat.replace('_', ' ').title()} (Redacted)"

    # Hard privacy firewall: NEVER save sensitive ID photo to disk
    if is_sens or not raw:
        img_path = None
    else:
        try:
            img_path = await asyncio.to_thread(save_safe_image, raw, "lf")
        except Exception as exc:
            raise HTTPException(400, f"Invalid or corrupt image file: {exc}") from exc

    merged_attrs = _merge_attributes(parsed.get("attributes") or {}, user_attrs)
    if is_sens:
        # Never store PII inside attributes tags
        merged_attrs["distinctive_tags"] = [
            t for t in merged_attrs["distinctive_tags"]
            if sanitize_public_text(t, owner_name, last4) == t
        ]

    final_location_text = (location_zone or "").strip() or location_text
    final_building = building or (location_zone or "Campus")
    now_iso = iso_now()
    final_event_time = event_time or now_iso
    owner_uid = _resolve_viewer_id(user_id, x_user_id) or reporter_alias

    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        cur = conn.execute(
            """
            INSERT INTO lost_found_items
                (entry_type, category, is_sensitive, public_title, public_description, private_owner_name, private_id_last4, image_path, location_text, building, status, reporter_alias, created_at)
            VALUES ('found',?,?,?,?,?,?,?,?,?,'open',?,?)
            """,
            (cat, is_sens, pub_title, pub_desc, owner_name, last4, img_path, final_location_text, final_building, reporter_alias, now_iso),
        )
        new_id = cur.lastrowid
        _upsert_item_meta(conn, new_id, merged_attrs, final_event_time, norm_custody, clean_dropoff, owner_uid)

        sens_matches = auto_match_sensitive(conn, new_id, owner_name, last4) if is_sens else 0
        created_events: list[dict[str, Any]] = []
        found_row = dict_row(conn.execute("SELECT * FROM lost_found_items WHERE id=?", (new_id,)).fetchone())
        if sens_matches > 0 and found_row:
            claim_rows = conn.execute(
                "SELECT lost_report_id, claimant_alias, match_confidence FROM p2p_claims WHERE found_item_id=?",
                (new_id,),
            ).fetchall()
            for cr in claim_rows:
                ev = _create_direct_match(
                    conn,
                    found_row,
                    cr["lost_report_id"],
                    cr["claimant_alias"] or "Owner",
                    float(cr["match_confidence"] or 90),
                    "private_id_match",
                )
                created_events.append(ev)
        weighted_matches = find_matches(conn, new_id, min_score=60.0, persist=True)
        for wm in weighted_matches:
            if not any(e["match_id"] == wm.get("id") for e in created_events):
                created_events.append({
                    "match_id": wm.get("id"),
                    "title": found_row["public_title"] if found_row else pub_title,
                    "finder_uid": owner_uid,
                    "owner_uid": ((wm.get("lost_item") or {}).get("reporter_alias") or "Owner"),
                })
        conn.commit()

        row = dict_row(conn.execute("SELECT * FROM lost_found_items WHERE id=?", (new_id,)).fetchone())
        payload = {
            "item": _enrich_public_item(conn, row),
            "latency_ms": ms,
            "ai_provider": provider,
            "extracted_attributes": merged_attrs,
            "auto_matches_created": max(sens_matches, len(weighted_matches)),
            "matches": weighted_matches,
            "privacy_action": (
                "Hassas kimlik tespit edildi — isim, numara, fotoğraf ve ilan gizli havuzda korunuyor."
                if is_sens
                else "Eşya gizli havuza kaydedildi — yalnızca sen ve eşleşen sahibi görebilir."
            ),
        }
    finally:
        conn.close()
    for ev in created_events:
        targets = [u for u in (ev.get("owner_uid"), ev.get("finder_uid")) if u]
        await hub.send_to_watchers(targets, {"type": "lf_match", **ev})
    return payload


@router.post("/api/lost-found/lost")
async def api_lf_lost(
    body: LostReportBody,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    extracted: dict[str, Any] = {}
    ai_provider = "manual"
    latency_ms = 0

    source_text = (body.free_text or "").strip()
    if source_text:
        extracted, latency_ms, ai_provider = await _extract_lost_text_structured(source_text, use_ai=body.use_ai)
    elif body.title or body.description:
        extracted = _extract_from_text_fallback(
            f"{body.title} {body.description}",
            category_hint=None if body.category == "id_card" and not (body.owner_name or body.id_last4) else body.category,
        )

    # Determine category: explicit non-default wins; if free_text was used with default 'id_card', trust extracted category
    raw_cat = body.category
    if source_text and raw_cat == "id_card" and not body.owner_name and not body.id_last4:
        raw_cat = extracted.get("category") or "other"
    cat = _normalize_category(raw_cat)

    is_sens = 1 if cat in SENSITIVE_CATEGORIES else 0
    owner_name = (body.owner_name or "").strip() or None if is_sens else None
    last4 = re.sub(r"\D", "", body.id_last4 or "")[-4:] or None if is_sens else None

    raw_title = body.title.strip() or (extracted.get("title") or source_text[:64] or CATEGORY_DISPLAY_TR.get(cat, "Lost Item"))
    pub_title = sanitize_public_text(raw_title, owner_name, last4) if is_sens else raw_title
    if is_sens and "redacted" not in pub_title.lower():
        pub_title = f"Lost {cat.replace('_', ' ').title()} (Private Match)"

    raw_desc = (body.description or "").strip() or source_text or ("Reported missing — contact via private claim." if is_sens else "Reported missing.")
    pub_desc = sanitize_public_text(raw_desc, owner_name, last4) if is_sens else raw_desc

    user_attrs = body.attributes.model_dump() if body.attributes else {}
    merged_attrs = _merge_attributes(extracted.get("attributes") or {}, user_attrs)
    if is_sens:
        merged_attrs["distinctive_tags"] = [
            t for t in merged_attrs["distinctive_tags"]
            if sanitize_public_text(t, owner_name, last4) == t
        ]

    final_location = (body.location_zone or "").strip() or (
        body.location_text if body.location_text != "Campus" else (extracted.get("location_zone") or "Campus")
    )
    final_building = (
        body.building
        if body.building != "Central Library" or not (body.location_zone or extracted.get("building"))
        else (body.location_zone or extracted.get("building") or body.building)
    )
    now_iso = iso_now()
    final_event_time = body.event_time or now_iso
    owner_uid = _resolve_viewer_id(body.user_id, x_user_id) or body.reporter_alias

    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        cur = conn.execute(
            """
            INSERT INTO lost_found_items
                (entry_type, category, is_sensitive, public_title, public_description, private_owner_name, private_id_last4, image_path, location_text, building, status, reporter_alias, created_at)
            VALUES ('lost',?,?,?,?,?,?,NULL,?,?,'open',?,?)
            """,
            (cat, is_sens, pub_title, pub_desc, owner_name, last4, final_location, final_building, body.reporter_alias, now_iso),
        )
        lost_id = cur.lastrowid
        _upsert_item_meta(conn, lost_id, merged_attrs, final_event_time, None, None, owner_uid)

        # Weighted bidirectional matching against open FOUND items
        weighted_matches = find_matches(conn, lost_id, min_score=60.0, persist=True)

        # Preserve existing sensitive ID auto-claim creation
        sens_matched = 0
        created_events: list[dict[str, Any]] = []
        if is_sens and (owner_name or last4):
            found_rows = conn.execute("SELECT * FROM lost_found_items WHERE entry_type='found' AND is_sensitive=1 AND status='open'").fetchall()
            for fr in found_rows:
                score = 0
                stored_last4 = str(fr["private_id_last4"] or "").strip()
                if last4 and len(last4) == 4 and stored_last4 and secrets.compare_digest(last4, stored_last4):
                    score += 65
                if owner_name and fr["private_owner_name"]:
                    a = re.sub(r"\s+", " ", _fold_tr(owner_name)).strip()
                    b = re.sub(r"\s+", " ", _fold_tr(fr["private_owner_name"])).strip()
                    if a and b and a == b:
                        score += 35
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
                    ev = _create_direct_match(conn, fr, lost_id, body.reporter_alias, float(min(99, score)), "private_id_match")
                    created_events.append(ev)
                    sens_matched += 1

        for wm in weighted_matches:
            if not any(e["match_id"] == wm.get("id") for e in created_events):
                f_item = wm.get("found_item") or {}
                created_events.append({
                    "match_id": wm.get("id"),
                    "title": f_item.get("public_title") or pub_title,
                    "finder_uid": f_item.get("reporter_alias") or "Finder",
                    "owner_uid": owner_uid,
                })

        conn.commit()
        row = dict_row(conn.execute("SELECT * FROM lost_found_items WHERE id=?", (lost_id,)).fetchone())
        payload = {
            "item": _enrich_public_item(conn, row),
            "auto_matches_created": max(sens_matched, len(weighted_matches)),
            "matches": weighted_matches,
            "extracted_attributes": merged_attrs,
            "ai_provider": ai_provider,
            "latency_ms": latency_ms,
        }
    finally:
        conn.close()
    for ev in created_events:
        targets = [u for u in (ev.get("owner_uid"), ev.get("finder_uid")) if u]
        await hub.send_to_watchers(targets, {"type": "lf_match", **ev})
    return payload


@router.get("/api/lost-found/matches")
def api_list_matches(
    user_id: str | None = Query(default=None),
    item_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
    min_score: float = Query(default=0.0),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    viewer_id = _resolve_viewer_id(user_id, x_user_id)
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        if not viewer_id:
            return {"visibility": "private_match_only", "matches": []}
        clauses = ["score >= ?"]
        params: list[Any] = [min_score]
        if item_id is not None:
            clauses.append("(lost_item_id = ? OR found_item_id = ?)")
            params.extend([item_id, item_id])
        if status:
            clauses.append("status = ?")
            params.append(status.strip().upper())
        else:
            clauses.append("status != 'REJECTED'")

        rows = dict_rows(
            conn.execute(
                f"SELECT * FROM lf_item_matches WHERE {' AND '.join(clauses)} ORDER BY score DESC, id DESC LIMIT 100",
                params,
            ).fetchall()
        )
        serialized = [
            _serialize_match(conn, r)
            for r in rows
            if _viewer_role_in_match(conn, r, viewer_id) is not None
        ]
        return {"visibility": "private_match_only", "viewer_id": viewer_id, "matches": serialized}
    finally:
        conn.close()


@router.get("/api/lost-found/matches/{match_id}")
def api_get_match(
    match_id: int,
    user_id: str | None = Query(default=None),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    viewer_id = _resolve_viewer_id(user_id, x_user_id)
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        row = dict_row(conn.execute("SELECT * FROM lf_item_matches WHERE id=?", (match_id,)).fetchone())
        if not row:
            raise HTTPException(404, "Match not found")
        if _viewer_role_in_match(conn, row, viewer_id) is None:
            raise HTTPException(403, "Bu eşleşme gizlidir — yalnızca eşleşen iki taraf görüntüleyebilir.")
        return {"match": _serialize_match(conn, row)}
    finally:
        conn.close()


@router.get("/api/lost-found/matches/{match_id}/messages")
def api_get_match_messages(
    match_id: int,
    user_id: str | None = Query(default=None),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    viewer_id = _resolve_viewer_id(user_id, x_user_id)
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        match = dict_row(conn.execute("SELECT * FROM lf_item_matches WHERE id=?", (match_id,)).fetchone())
        if not match:
            raise HTTPException(404, "Match not found")
        role = _viewer_role_in_match(conn, match, viewer_id)
        if role is None:
            raise HTTPException(403, "Bu anonim sohbet yalnızca eşleşen iki tarafa açıktır.")
        msgs = dict_rows(
            conn.execute(
                "SELECT id, match_id, sender_id, sender_alias, content, created_at FROM lf_match_messages WHERE match_id=? ORDER BY id ASC",
                (match_id,),
            ).fetchall()
        )
        return {
            "match_id": match_id,
            "match_status": match["status"],
            "is_locked": match["status"] == "RESOLVED",
            "viewer_role": role,
            "viewer_alias": "Eşyayı Bulan" if role == "finder" else "Eşyayı Arayan",
            "messages": msgs,
        }
    finally:
        conn.close()


@router.post("/api/lost-found/matches/{match_id}/messages")
async def api_send_match_message(
    match_id: int,
    body: SendMessageBody,
    user_id: str | None = Query(default=None),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    content = body.content.strip()
    if not content:
        raise HTTPException(400, "Message content cannot be empty.")
    sender_candidate = _resolve_viewer_id(
        user_id or (body.sender_id if body.sender_id and body.sender_id.strip().lower() != "anonymous" else None),
        x_user_id,
    )
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        match = dict_row(conn.execute("SELECT * FROM lf_item_matches WHERE id=?", (match_id,)).fetchone())
        if not match:
            raise HTTPException(404, "Match not found")
        role = _viewer_role_in_match(conn, match, sender_candidate)
        if role is None:
            raise HTTPException(403, "Bu eşleşmeye yalnızca eşleşen iki taraf mesaj gönderebilir.")
        if match["status"] == "RESOLVED":
            raise HTTPException(409, "Bu eşleşme kapatıldığı için sohbet salt-okunur (kilitli).")
        if match["status"] == "REJECTED":
            raise HTTPException(409, "Reddedilen eşleşmeye mesaj gönderilemez.")

        default_alias = "Eşyayı Bulan" if role == "finder" else "Eşyayı Arayan"
        alias = (body.sender_alias or "").strip() or default_alias
        now_iso = iso_now()

        cur = conn.execute(
            """
            INSERT INTO lf_match_messages (match_id, sender_id, sender_alias, content, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (match_id, sender_candidate or "anonymous", alias, content, now_iso),
        )
        msg_id = cur.lastrowid
        conn.commit()
        msg = dict_row(conn.execute("SELECT * FROM lf_match_messages WHERE id=?", (msg_id,)).fetchone())
        lost_owner = _item_owner_id(conn, match["lost_item_id"])
        found_owner = _item_owner_id(conn, match["found_item_id"])
    finally:
        conn.close()
    targets = [u for u in (lost_owner, found_owner) if u]
    await hub.send_to_watchers(targets, {
        "type": "lf_message",
        "match_id": match_id,
        "owner_uid": lost_owner,
        "finder_uid": found_owner,
        "message": msg,
    })
    return {"message": msg, "is_locked": False}


@router.post("/api/lost-found/matches/{match_id}/resolve")
async def api_resolve_match(
    match_id: int,
    body: ResolveMatchBody | None = None,
    user_id: str | None = Query(default=None),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    """'Teslim Aldım / Konuyu Kapat': marks match RESOLVED, items returned, and locks chat."""
    actor_id = _resolve_viewer_id(user_id or (body.resolved_by if body else None), x_user_id)
    resolved_now = False
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        match = dict_row(conn.execute("SELECT * FROM lf_item_matches WHERE id=?", (match_id,)).fetchone())
        if not match:
            raise HTTPException(404, "Match not found")
        if _viewer_role_in_match(conn, match, actor_id) is None:
            raise HTTPException(403, "Bu eşleşmeyi yalnızca eşleşen taraflar kapatabilir.")
        if match["status"] == "RESOLVED":
            return {"ok": True, "match": _serialize_match(conn, match), "chat_locked": True}

        now_iso = iso_now()
        conn.execute("UPDATE lf_item_matches SET status='RESOLVED' WHERE id=?", (match_id,))
        conn.execute(
            "UPDATE lost_found_items SET status='returned' WHERE id IN (?, ?)",
            (match["lost_item_id"], match["found_item_id"]),
        )
        conn.execute(
            """
            UPDATE lf_item_matches
            SET status='REJECTED'
            WHERE id != ? AND status='ACTIVE' AND (lost_item_id IN (?, ?) OR found_item_id IN (?, ?))
            """,
            (match_id, match["lost_item_id"], match["found_item_id"], match["lost_item_id"], match["found_item_id"]),
        )
        closing_note = (body.note.strip() if body and body.note else None) or "Eşya teslim alındı — konu kapatıldı, sohbet salt-okunur."
        conn.execute(
            """
            INSERT INTO lf_match_messages (match_id, sender_id, sender_alias, content, created_at)
            VALUES (?, 'system', 'Sistem', ?, ?)
            """,
            (match_id, closing_note, now_iso),
        )
        conn.commit()
        resolved_now = True
        updated = dict_row(conn.execute("SELECT * FROM lf_item_matches WHERE id=?", (match_id,)).fetchone())
        serialized = _serialize_match(conn, updated)
    finally:
        conn.close()
    if resolved_now:
        await hub.broadcast({"type": "lf_resolved", "match_id": match_id})
    return {"ok": True, "match": serialized, "chat_locked": True}


@router.post("/api/lost-found/matches/{match_id}/reject")
def api_reject_match(
    match_id: int,
    user_id: str | None = Query(default=None),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    actor_id = _resolve_viewer_id(user_id, x_user_id)
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        match = dict_row(conn.execute("SELECT * FROM lf_item_matches WHERE id=?", (match_id,)).fetchone())
        if not match:
            raise HTTPException(404, "Match not found")
        if _viewer_role_in_match(conn, match, actor_id) is None:
            raise HTTPException(403, "Bu eşleşmeyi yalnızca eşleşen taraflar reddedebilir.")
        if match["status"] == "RESOLVED":
            raise HTTPException(409, "Resolved match cannot be rejected.")
        conn.execute("UPDATE lf_item_matches SET status='REJECTED' WHERE id=?", (match_id,))
        conn.commit()
        return {"ok": True, "match_id": match_id, "status": "REJECTED"}
    finally:
        conn.close()


@router.get("/api/lost-found/notifications")
def api_get_notifications(
    user_id: str | None = Query(default=None),
    unread_only: bool = Query(default=False),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    viewer_id = _resolve_viewer_id(user_id, x_user_id)
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        if not viewer_id:
            return {"visibility": "private_match_only", "notifications": [], "unread_count": 0}
        v_key = _uid_key(viewer_id)
        rows = dict_rows(conn.execute("SELECT * FROM lf_notifications ORDER BY id DESC LIMIT 150").fetchall())
        filtered: list[dict[str, Any]] = []
        for r in rows:
            if _uid_key(r.get("user_id")) != v_key:
                continue
            r["is_read"] = bool(r["is_read"])
            if unread_only and r["is_read"]:
                continue
            filtered.append(r)
        unread_count = sum(1 for r in filtered if not r["is_read"]) if not unread_only else len(filtered)
        return {"notifications": filtered[:50], "unread_count": unread_count}
    finally:
        conn.close()


@router.patch("/api/lost-found/notifications/{notif_id}/read")
def api_mark_notification_read(
    notif_id: int,
    user_id: str | None = Query(default=None),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    viewer_id = _resolve_viewer_id(user_id, x_user_id)
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        notif = dict_row(conn.execute("SELECT * FROM lf_notifications WHERE id=?", (notif_id,)).fetchone())
        if not notif:
            raise HTTPException(404, "Notification not found")
        if not viewer_id or _uid_key(notif.get("user_id")) != _uid_key(viewer_id):
            raise HTTPException(403, "Başka bir kullanıcının bildirimine erişilemez.")
        conn.execute("UPDATE lf_notifications SET is_read=1 WHERE id=?", (notif_id,))
        conn.commit()
        return {"ok": True, "id": notif_id, "is_read": True}
    finally:
        conn.close()


@router.post("/api/lost-found/notifications/read-all")
def api_mark_all_notifications_read(
    user_id: str | None = Query(default=None),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    viewer_id = _resolve_viewer_id(user_id, x_user_id)
    if not viewer_id:
        return {"ok": True}
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        v_key = _uid_key(viewer_id)
        rows = dict_rows(conn.execute("SELECT id, user_id FROM lf_notifications WHERE is_read=0").fetchall())
        ids = [r["id"] for r in rows if _uid_key(r.get("user_id")) == v_key]
        for nid in ids:
            conn.execute("UPDATE lf_notifications SET is_read=1 WHERE id=?", (nid,))
        conn.commit()
        return {"ok": True, "updated": len(ids)}
    finally:
        conn.close()


@router.post("/api/lost-found/demo-seed")
def api_seed_demo_items():
    """Idempotently load realistic Turkish campus Lost & Found demo items for jury presentation."""
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        existing_demo = conn.execute(
            "SELECT COUNT(*) FROM lf_item_meta WHERE user_id IN ('Ayşe (Bulan)', 'Mert (Bulan)', 'Elif (Arayan)', 'demo-finder-1')"
        ).fetchone()[0]
        if existing_demo >= 3:
            return {"ok": True, "seeded": 0, "message": "Demo items already loaded."}

        samples = [
            {
                "entry_type": "found",
                "category": "headphones",
                "is_sensitive": 0,
                "public_title": "Siyah JBL Bluetooth Kulaklık",
                "public_description": "Kütüphane 2. kat sessiz çalışma masasında silikon kılıflı kutusuyla bulundu.",
                "location_text": "Kütüphane 2. Kat",
                "building": "Kütüphane",
                "reporter_alias": "Ayşe (Bulan)",
                "user_id": "Ayşe (Bulan)",
                "custody_type": "WITH_FINDER",
                "dropoff_location": None,
                "event_time": iso_offset(hours=-2),
                "attributes": {
                    "primary_color": "siyah",
                    "secondary_color": None,
                    "brand": "JBL",
                    "material": "plastik",
                    "size": "kucuk",
                    "distinctive_tags": ["bluetooth", "kilifli", "kulaklik"],
                },
            },
            {
                "entry_type": "found",
                "category": "clothing",
                "is_sensitive": 0,
                "public_title": "Bordo Püsküllü Örgü Atkı",
                "public_description": "Mühendislik kantininde sandalyede unutulmuş markasız bordo örgü atkı.",
                "location_text": "Mühendislik Kantini",
                "building": "Mühendislik",
                "reporter_alias": "Mert (Bulan)",
                "user_id": "Mert (Bulan)",
                "custody_type": "DROPPED_OFF",
                "dropoff_location": "Mühendislik B Kapısı Güvenlik",
                "event_time": iso_offset(hours=-1),
                "attributes": {
                    "primary_color": "bordo",
                    "secondary_color": None,
                    "brand": None,
                    "material": "orgu",
                    "size": "orta",
                    "distinctive_tags": ["puskullu", "atki", "orgu"],
                },
            },
            {
                "entry_type": "found",
                "category": "bottle",
                "is_sensitive": 0,
                "public_title": "Lacivert Metal Termos",
                "public_description": "Yemekhane önünde üzerinde kamp stickerları olan çelik termos.",
                "location_text": "Yemekhane Önü",
                "building": "Yemekhane",
                "reporter_alias": "Zeynep (Bulan)",
                "user_id": "Zeynep (Bulan)",
                "custody_type": "WITH_FINDER",
                "dropoff_location": None,
                "event_time": iso_offset(hours=-3),
                "attributes": {
                    "primary_color": "lacivert",
                    "secondary_color": "gumus",
                    "brand": "Stanley",
                    "material": "metal",
                    "size": "orta",
                    "distinctive_tags": ["stickerli", "termos", "cizik"],
                },
            },
            {
                "entry_type": "found",
                "category": "glasses",
                "is_sensitive": 0,
                "public_title": "Siyah Çerçeveli Gözlük ve Gri Kılıf",
                "public_description": "Ring durağı bankında sert kılıfı içinde numaralı gözlük bulundu.",
                "location_text": "Ana Ring Durağı",
                "building": "Ring Durağı",
                "reporter_alias": "Kerem (Bulan)",
                "user_id": "Kerem (Bulan)",
                "custody_type": "DROPPED_OFF",
                "dropoff_location": "Merkez Kütüphane Danışma",
                "event_time": iso_offset(hours=-4),
                "attributes": {
                    "primary_color": "siyah",
                    "secondary_color": "gri",
                    "brand": None,
                    "material": "plastik",
                    "size": "kucuk",
                    "distinctive_tags": ["kilifli", "numarali", "gozluk"],
                },
            },
            {
                "entry_type": "found",
                "category": "keys",
                "is_sensitive": 0,
                "public_title": "Kırmızı İpli Yurt Anahtarlığı",
                "public_description": "Üzerinde 3 anahtar ve mini kedi figürü bulunan anahtarlık.",
                "location_text": "Yemekhane Girişi",
                "building": "Yemekhane",
                "reporter_alias": "Selin (Bulan)",
                "user_id": "Selin (Bulan)",
                "custody_type": "WITH_FINDER",
                "dropoff_location": None,
                "event_time": iso_offset(hours=-2),
                "attributes": {
                    "primary_color": "kirmizi",
                    "secondary_color": "gumus",
                    "brand": None,
                    "material": "metal",
                    "size": "kucuk",
                    "distinctive_tags": ["kedi", "anahtarlik", "yurt"],
                },
            },
            {
                "entry_type": "lost",
                "category": "clothing",
                "is_sensitive": 0,
                "public_title": "Bordo Püsküllü Atkım Kayboldu",
                "public_description": "Mühendislik kantininde bordo püsküllü atkımı unuttum.",
                "location_text": "Mühendislik Kantini",
                "building": "Mühendislik",
                "reporter_alias": "Elif (Arayan)",
                "user_id": "Elif (Arayan)",
                "custody_type": None,
                "dropoff_location": None,
                "event_time": iso_offset(hours=-2),
                "attributes": {
                    "primary_color": "bordo",
                    "secondary_color": None,
                    "brand": None,
                    "material": None,
                    "size": None,
                    "distinctive_tags": ["puskullu", "atki"],
                },
            },
        ]

        created_ids: list[int] = []
        for s in samples:
            cur = conn.execute(
                """
                INSERT INTO lost_found_items
                    (entry_type, category, is_sensitive, public_title, public_description, private_owner_name, private_id_last4, image_path, location_text, building, status, reporter_alias, created_at)
                VALUES (?,?,?,?,?,NULL,NULL,NULL,?,?,'open',?,?)
                """,
                (
                    s["entry_type"],
                    s["category"],
                    s["is_sensitive"],
                    s["public_title"],
                    s["public_description"],
                    s["location_text"],
                    s["building"],
                    s["reporter_alias"],
                    s["event_time"],
                ),
            )
            iid = cur.lastrowid
            created_ids.append(iid)
            _upsert_item_meta(
                conn,
                iid,
                s["attributes"],
                s["event_time"],
                s["custody_type"],
                s["dropoff_location"],
                s["user_id"],
            )

        demo_matches = []
        for iid in created_ids:
            demo_matches.extend(find_matches(conn, iid, min_score=60.0, persist=True))
        conn.commit()
        return {"ok": True, "seeded": len(created_ids), "item_ids": created_ids, "matches_created": len(demo_matches)}
    finally:
        conn.close()


@router.post("/api/lost-found/check-match")
async def api_lf_check_match(
    body: CheckMatchBody,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    q_name = re.sub(r"\s+", " ", _fold_tr(body.owner_name)).strip()
    q_last4 = re.sub(r"\D", "", body.id_last4 or "")[-4:]
    if not q_name and not q_last4:
        raise HTTPException(400, "Enter your name or last 4 digits of the ID.")
    created_events: list[dict[str, Any]] = []
    conn = get_conn()
    try:
        found_rows = conn.execute("SELECT * FROM lost_found_items WHERE entry_type='found' AND is_sensitive=1 AND status != 'returned'").fetchall()
        matches = []
        for fr in found_rows:
            score = 0
            stored_last4 = str(fr["private_id_last4"] or "").strip()
            if q_last4 and len(q_last4) == 4 and stored_last4 and secrets.compare_digest(q_last4, stored_last4):
                score += 65
            if q_name and fr["private_owner_name"]:
                stored = re.sub(r"\s+", " ", _fold_tr(fr["private_owner_name"])).strip()
                if stored and q_name == stored:
                    score += 35
            if score >= 35:
                code = f"ID-{secrets.randbelow(9000) + 1000}"
                claim_alias = (body.claimant_alias or "").strip() or "Verified Owner"
                cur = conn.execute(
                    """
                    INSERT INTO p2p_claims (found_item_id, lost_report_id, claimant_alias, verify_last4, claim_code, match_confidence, handoff_note, status, created_at)
                    VALUES (?,NULL,?,?,?,?,?,'verified',?)
                    """,
                    (fr["id"], claim_alias, q_last4 or None, code, min(99, score), f"Show code {code} to {fr['reporter_alias'] or 'finder'} near {fr['location_text']}.", iso_now()),
                )
                conn.execute("UPDATE lost_found_items SET status='matched' WHERE id=?", (fr["id"],))
                ev = _create_direct_match(
                    conn,
                    fr,
                    None,
                    claim_alias,
                    float(min(99, score)),
                    "verified_id_match",
                    owner_uid_override=x_user_id,
                )
                created_events.append(ev)
                matches.append({
                    "claim_id": cur.lastrowid,
                    "match_id": ev["match_id"],
                    "found_item_id": fr["id"],
                    "location_text": fr["location_text"],
                    "building": fr["building"],
                    "finder_alias": fr["reporter_alias"] or "Finder",
                    "claim_code": code,
                    "confidence": min(99, score),
                })
        conn.commit()
    finally:
        conn.close()
    for ev in created_events:
        targets = [u for u in (ev.get("owner_uid"), ev.get("finder_uid")) if u]
        await hub.send_to_watchers(targets, {"type": "lf_match", **ev})
    return {"matched": len(matches) > 0, "matches": matches}


@router.post("/api/lost-found/claims")
async def api_create_claim(
    body: CreateClaimBody,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    conn = get_conn()
    try:
        item = conn.execute("SELECT * FROM lost_found_items WHERE id=?", (body.found_item_id,)).fetchone()
        if not item:
            raise HTTPException(404, "Item not found")
        if item["is_sensitive"]:
            raise HTTPException(403, "Sensitive ID cards must be claimed through private Verify Match.")
        code = f"P2P-{secrets.randbelow(9000) + 1000}"
        claim_alias = body.claimant_alias.strip() or "Student"
        cur = conn.execute(
            """
            INSERT INTO p2p_claims (found_item_id, lost_report_id, claimant_alias, verify_last4, claim_code, match_confidence, handoff_note, status, created_at)
            VALUES (?,NULL,?,NULL,?,100,?,'pending',?)
            """,
            (item["id"], claim_alias, code, body.handoff_note.strip(), iso_now()),
        )
        conn.execute("UPDATE lost_found_items SET status='matched' WHERE id=?", (item["id"],))
        ev = _create_direct_match(conn, item, None, claim_alias, 100.0, "direct_claim", owner_uid_override=x_user_id)
        conn.commit()
        claim = dict_row(conn.execute("SELECT * FROM p2p_claims WHERE id=?", (cur.lastrowid,)).fetchone())
    finally:
        conn.close()
    targets = [u for u in (ev.get("owner_uid"), ev.get("finder_uid")) if u]
    await hub.send_to_watchers(targets, {"type": "lf_match", **ev})
    return {"claim": claim, "match_id": ev["match_id"]}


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


@router.get("/api/lost-found/{item_id}")
def api_get_lost_found_item(
    item_id: int,
    user_id: str | None = Query(default=None),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    viewer_id = _resolve_viewer_id(user_id, x_user_id)
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        row = dict_row(conn.execute("SELECT * FROM lost_found_items WHERE id=?", (item_id,)).fetchone())
        if not row:
            raise HTTPException(404, "Item not found")
        if not _can_view_item(conn, item_id, viewer_id, row):
            raise HTTPException(403, "Bu ilan gizlidir — yalnızca ilan sahibi ve eşleşen kişi görüntüleyebilir.")
        match_rows = dict_rows(
            conn.execute(
                "SELECT * FROM lf_item_matches WHERE (lost_item_id=? OR found_item_id=?) AND status != 'REJECTED' ORDER BY score DESC",
                (item_id, item_id),
            ).fetchall()
        )
        visible_matches = [
            _serialize_match(conn, m)
            for m in match_rows
            if _viewer_role_in_match(conn, m, viewer_id) is not None
        ]
        return {
            "item": _enrich_public_item(conn, row),
            "matches": visible_matches,
        }
    finally:
        conn.close()


@router.delete("/api/lost-found/{item_id}")
def api_delete_lost_found_item(
    item_id: int,
    user_id: str | None = Query(default=None),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    viewer_id = _resolve_viewer_id(user_id, x_user_id)
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        row = dict_row(conn.execute("SELECT * FROM lost_found_items WHERE id=?", (item_id,)).fetchone())
        if not row:
            raise HTTPException(404, "Item not found")
        if not _is_item_owner(conn, item_id, viewer_id, row):
            raise HTTPException(403, "Yalnızca kendi ilanını silebilirsin.")
        conn.execute("DELETE FROM lost_found_items WHERE id=?", (item_id,))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@router.patch("/api/lost-found/{item_id}/status")
def api_lf_status(
    item_id: int,
    body: StatusBody,
    user_id: str | None = Query(default=None),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    mapped = {"open": "open", "matched": "matched", "returned": "returned", "resolved": "returned"}.get(
        (body.status or "").strip().lower()
    )
    if not mapped:
        raise HTTPException(400, "Invalid status")
    viewer_id = _resolve_viewer_id(user_id, x_user_id)
    conn = get_conn()
    try:
        _ensure_lf_tables(conn)
        row = dict_row(conn.execute("SELECT * FROM lost_found_items WHERE id=?", (item_id,)).fetchone())
        if not row:
            raise HTTPException(404, "Item not found")
        if not _can_view_item(conn, item_id, viewer_id, row):
            raise HTTPException(403, "Bu ilanın durumunu yalnızca ilan sahibi veya eşleşen kişi güncelleyebilir.")
        conn.execute("UPDATE lost_found_items SET status=? WHERE id=?", (mapped, item_id))
        conn.commit()
        return {"ok": True, "status": mapped}
    finally:
        conn.close()
