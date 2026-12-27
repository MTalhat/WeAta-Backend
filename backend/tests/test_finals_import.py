"""Live test for POST /api/study/finals/import with real .xlsx AND screenshot PNG via Qwen4 tool calls."""
from __future__ import annotations

import io
import sqlite3
from pathlib import Path

import httpx
import openpyxl
from PIL import Image, ImageDraw, ImageFont

BASE = "http://127.0.0.1:8000"
DB_PATH = Path(__file__).resolve().parent.parent / "campus_brain.db"


def make_xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Final Takvimi"
    ws.append(["Ders Kodu", "Ders Adı", "Tarih", "Saat", "Derslik", "Not"])
    ws.append(["END301", "Yöneylem Araştırması", "10.01.2027", "09:00", "E-101", "Other dept"])
    ws.append(["MBM203", "Veri Yapıları ve Algoritmalar", "12.01.2027", "10:00", "D-201", "Grup A"])
    ws.append(["MBM401", "Mobil Programlama", "13.01.2027", "11:00", "CS-105", "Year 4"])
    ws.append(["FMT171", "Diferansiyel Denklemler", "14.01.2027", "14:00", "Amfi-2", "Hesap makinesi serbest"])
    ws.append(["FKM123", "Kimya", "15.01.2027", "09:30", "F-104", "Year 1"])
    ws.append(["MBM201", "Sayısal Tasarım", "16.01.2027", "13:30", "Lab-B", "90 dk"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def make_screenshot_png() -> bytes:
    img = Image.new("RGB", (900, 260), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22)
        font_sm = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 20)
    except Exception:
        font = ImageFont.load_default()
        font_sm = font
    draw.rectangle([20, 20, 880, 70], fill=(15, 23, 42))
    draw.text((35, 33), "KOD       DERS                           TARIH        SAAT    SALON", fill=(255, 255, 255), font=font)
    draw.rectangle([20, 70, 880, 145], outline=(180, 180, 180), width=2)
    draw.text((35, 95), "MBM205    Gorsel Programlama             18.01.2027   13:30   D-204", fill=(15, 23, 42), font=font_sm)
    draw.rectangle([20, 145, 880, 220], outline=(180, 180, 180), width=2)
    draw.text((35, 170), "MBM301    Isletim Sistemleri             19.01.2027   09:00   C-102", fill=(15, 23, 42), font=font_sm)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def main() -> None:
    created_ids: list[int] = []
    with httpx.Client(base_url=BASE, timeout=180) as c:
        print("=== 1. Testing .xlsx import (filter_active_semester=true) ===")
        r = c.post(
            "/api/study/finals/import",
            files={"file": ("finals.xlsx", make_xlsx(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"filter_active_semester": "true"},
        )
        assert r.status_code == 200, r.text
        d = r.json()
        print(f"file_type={d['file_type']} | mode={d.get('parser_mode')} | added={d['added_count']} | updated={d['updated_count']} | latency={d['latency_ms']}ms")
        print("summary:", d["summary"])
        for t in d["tool_calls_log"]:
            print("  TOOL:", t["tool"], t["args"], "->", t["result"].get("status"))
        added_courses = [x["course"] for x in d["added"]]
        created_ids.extend(x["id"] for x in d["added"])
        assert any("MBM203" in x or "Veri" in x for x in added_courses), f"Missing MBM203 in {added_courses}"
        assert any("FMT171" in x or "Diferansiyel" in x for x in added_courses), f"Missing FMT171 in {added_courses}"
        assert any("MBM201" in x or "Say" in x for x in added_courses), f"Missing MBM201 in {added_courses}"
        assert not any("END301" in x or "FKM123" in x or "MBM401" in x for x in added_courses), f"Filter failed: {added_courses}"
        print("PASS: .xlsx filtered strictly to active 3. Yarıyıl courses via tool calls!\n")

        print("=== 2. Testing screenshot PNG import (Vision + tool calls) ===")
        r2 = c.post(
            "/api/study/finals/import",
            files={"file": ("finals_shot.png", make_screenshot_png(), "image/png")},
            data={"filter_active_semester": "true"},
        )
        assert r2.status_code == 200, r2.text
        d2 = r2.json()
        print(f"file_type={d2['file_type']} | added={d2['added_count']} | updated={d2['updated_count']} | latency={d2['latency_ms']}ms")
        print("summary:", d2["summary"])
        for t in d2["tool_calls_log"]:
            print("  TOOL:", t["tool"], t["args"], "->", t["result"].get("status"))
        added2 = [x["course"] for x in d2["added"]]
        created_ids.extend(x["id"] for x in d2["added"])
        assert any("MBM205" in x or "Gorsel" in x or "Görsel" in x for x in added2), f"Missing MBM205 in {added2}"
        print("PASS: Screenshot PNG parsed via Vision + tool call!\n")

    if created_ids:
        conn = sqlite3.connect(DB_PATH)
        conn.execute(f"DELETE FROM finals WHERE id IN ({','.join('?' * len(created_ids))})", created_ids)
        conn.commit()
        conn.close()
        print(f"Cleaned up {len(created_ids)} synthetic test finals rows.")


if __name__ == "__main__":
    main()
