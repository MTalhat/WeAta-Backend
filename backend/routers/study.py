from __future__ import annotations

import csv
import io
import json
import re
import time
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from db import FACULTIES, dict_row, dict_rows, get_conn, iso_now, utc_now
from helpers import compute_study_summary, fetch_curriculum
from llm import LLMUnavailableError, generate_study_plan, run_finals_single_shot, stream_study_plan
from persona import student, use_student

router = APIRouter(tags=["Study Assistant & Curriculum"], dependencies=[Depends(use_student)])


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


class ProfileUpdateBody(BaseModel):
    student_name: str | None = None
    major: str | None = None
    current_year: int = Field(..., ge=1, le=4)
    current_semester: int = Field(..., ge=1, le=8)


class CourseCreateBody(BaseModel):
    faculty: str | None = None
    code: str
    name: str
    year: int = Field(..., ge=1, le=4)
    semester: int | None = Field(None, ge=1, le=8)
    term: str = "Fall"
    credits: float = Field(3.0, ge=0.5, le=35.0)
    instructor: str | None = None
    grade: str | None = None


class CourseBulkBody(BaseModel):
    faculty: str | None = None
    text: str | None = None
    courses: list[CourseCreateBody] | None = None


def _resolve_sem_term(year: int, semester: int | None, term: str) -> tuple[int, str]:
    clean_term = "Spring" if term.strip().lower().startswith("s") else "Fall"
    if semester is None:
        semester = (year - 1) * 2 + (1 if clean_term == "Fall" else 2)
    else:
        clean_term = "Fall" if semester % 2 == 1 else "Spring"
    return semester, clean_term


def _parse_transcript_text(text: str, faculty: str) -> list[tuple]:
    """Supports both pipe format ('Y2 S3 | MBM203 | Veri Yapilari | 5') AND Turkish OBS copy-paste tables."""
    rows: list[tuple] = []
    cur_sem = 1
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        sem_hdr = re.match(r"^([1-8])\.\s*Yar[ıi]y[ıi]l", line, flags=re.IGNORECASE)
        if sem_hdr:
            cur_sem = int(sem_hdr.group(1))
            continue
        if "D. KOD." in line.upper() or "DERSİN ADI" in line.upper():
            continue

        # Turkish OBS tab-separated row: [Z/S] \t CODE \t NAME \t INSTRUCTOR \t AKTS \t GRADE
        if "\t" in raw_line:
            parts = [p.strip() for p in raw_line.split("\t")]
            # Strip leading empty or Z/S marker
            while parts and parts[0] in ("", "Z", "S", "z", "s"):
                parts.pop(0)
            if len(parts) >= 2 and re.match(r"^[A-ZÇĞİÖŞÜ]{2,6}\d{3}$", parts[0], flags=re.IGNORECASE):
                code = parts[0].upper()
                name = parts[1]
                instr = parts[2] if len(parts) >= 3 and parts[2] else None
                creds = 3.0
                grade = None
                if len(parts) >= 4:
                    try:
                        creds = float(parts[3].replace(",", "."))
                    except Exception:
                        pass
                if len(parts) >= 5 and parts[4]:
                    grade = parts[4].upper()
                yr = (cur_sem + 1) // 2
                term = "Fall" if cur_sem % 2 == 1 else "Spring"
                rows.append((faculty, code, name, yr, cur_sem, term, creds, instr, grade, iso_now()))
                continue

        # Pipe/CSV fallback: Y2 S3 | CS201 | Data Structures | 4
        parts = [p.strip() for p in re.split(r"[|,;]+", line) if p.strip()]
        if len(parts) < 2:
            continue
        yr, sem, code, name, creds = (cur_sem + 1) // 2, cur_sem, "", "", 3.0
        m = re.match(r"^[Yy]?([1-4])\s*[Ss]?([1-8])$", parts[0])
        if m and len(parts) >= 3:
            yr, sem = int(m.group(1)), int(m.group(2))
            code, name = parts[1].upper(), parts[2]
            if len(parts) >= 4:
                try:
                    creds = float(parts[3].replace(",", "."))
                except Exception:
                    pass
        else:
            code, name = parts[0].upper(), parts[1]
        term = "Fall" if sem % 2 == 1 else "Spring"
        rows.append((faculty, code, name, yr, sem, term, creds, None, None, iso_now()))
    return rows


@router.get("/api/study/summary")
def api_study_summary():
    conn = get_conn()
    try:
        return compute_study_summary(conn)
    finally:
        conn.close()


@router.post("/api/study/finals")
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


@router.delete("/api/study/finals/{final_id}")
def api_delete_final(final_id: int):
    conn = get_conn()
    try:
        conn.execute("DELETE FROM finals WHERE id=?", (final_id,))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


def _extract_schedule_text(filename: str, raw: bytes) -> tuple[str, str]:
    ext = Path(filename or "").suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
        lines: list[str] = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            lines.append(f"--- SHEET: {sheet_name} ---")
            for row in ws.iter_rows(values_only=True):
                vals = [str(v).strip() for v in row if v is not None and str(v).strip()]
                if vals:
                    lines.append(" | ".join(vals))
        wb.close()
        return "xlsx", "\n".join(lines)[:20000]
    if ext == ".csv":
        text = raw.decode("utf-8", errors="replace")
        reader = csv.reader(io.StringIO(text))
        lines = [" | ".join(c.strip() for c in r if c.strip()) for r in reader if any(c.strip() for c in r)]
        return "csv", "\n".join(lines)[:20000]
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw))
        pages = [f"--- PAGE {i + 1} ---\n{(p.extract_text() or '').strip()}" for i, p in enumerate(reader.pages)]
        return "pdf", "\n".join(pages)[:20000]
    return "text", raw.decode("utf-8", errors="replace")[:20000]


def _prefilter_schedule_lines(text: str, active_course_objs: list[dict]) -> str:
    """For huge faculty-wide spreadsheets/PDFs, keep header/date lines + rows matching active courses."""
    if len(text) <= 3500 or not active_course_objs:
        return text
    codes = {c["code"].strip().upper() for c in active_course_objs if c.get("code")}
    code_compact = {re.sub(r"\s+", "", code) for code in codes}
    name_tokens = set()
    for c in active_course_objs:
        for w in re.findall(r"[A-Za-zÇĞİÖŞÜçğıöşü]{5,}", c.get("name") or ""):
            wl = w.lower()
            if wl not in {"giriş", "tarihi", "temel", "uygulama", "teorisi", "tasarım", "sistemleri"}:
                name_tokens.add(wl)

    lines = text.splitlines()
    kept: list[str] = []
    # Always keep sheet/page markers, header rows, and date lines for context
    for i, line in enumerate(lines):
        up = line.upper()
        up_compact = re.sub(r"\s+", "", up)
        low = line.lower()
        has_any_code = bool(re.search(r"\b[A-ZÇĞİÖŞÜ]{2,5}\s*\d{3}\b", up))
        is_meta = line.startswith("---") or i < 3 or (not has_any_code and any(k in up for k in ("DERS KOD", "D. KOD", "TARİH", "TARIH", "SAAT", "SALON", "DERSLİK", "DERSLIK")))
        has_date_only = (not has_any_code) and bool(re.search(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b", line)) and len(line) < 45
        has_code = any(cc in up_compact for cc in code_compact)
        has_name = any(tok in low for tok in name_tokens)
        if is_meta or has_date_only or has_code or has_name:
            kept.append(line)
            # Also grab next 1 line in case a merged Excel/PDF row wraps room/time
            if (has_code or has_name) and i + 1 < len(lines):
                kept.append(lines[i + 1])

    # Deduplicate while preserving order
    seen: set[str] = set()
    out: list[str] = []
    for l in kept:
        if l not in seen:
            seen.add(l)
            out.append(l)
    # Fall back to original if pre-filter caught nothing meaningful
    return "\n".join(out)[:18000] if len(out) >= 3 else text[:18000]


def _fast_parse_schedule_rows(text: str, active_course_objs: list[dict], filter_active: bool, default_year: int) -> list[dict]:
    """Deterministic sub-second parser for clean .xlsx / .csv / text schedules before invoking LLM."""
    code_map = {re.sub(r"\s+", "", c["code"].upper()): f"{c['code']} {c['name']}" for c in active_course_objs if c.get("code")}
    results: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("---"):
            continue
        date_m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", line)
        iso_date = None
        if date_m:
            iso_date = f"{date_m.group(1)}-{date_m.group(2)}-{date_m.group(3)}"
        else:
            dmy = re.search(r"\b(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2,4}))?\b", line)
            if dmy:
                day, mon = int(dmy.group(1)), int(dmy.group(2))
                yr_raw = dmy.group(3)
                yr = int(yr_raw) if yr_raw else default_year
                if yr < 100:
                    yr += 2000
                if 1 <= mon <= 12 and 1 <= day <= 31:
                    iso_date = f"{yr:04d}-{mon:02d}-{day:02d}"
        if not iso_date:
            continue

        code_m = re.search(r"\b([A-ZÇĞİÖŞÜ]{2,5})\s*(\d{3})\b", line.upper())
        if not code_m:
            continue
        compact = f"{code_m.group(1)}{code_m.group(2)}"
        if filter_active and code_map and compact not in code_map:
            continue

        parts = [p.strip() for p in line.split("|") if p.strip()]
        time_m = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", line)
        exam_time = f"{int(time_m.group(1)):02d}:{time_m.group(2)}" if time_m else "09:00"

        course_label = code_map.get(compact) or f"{compact} {parts[1] if len(parts) > 1 else ''}".strip()
        location = ""
        notes = ""
        for p in parts:
            if p == course_label or compact in re.sub(r"\s+", "", p.upper()):
                continue
            if re.search(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b", p):
                continue
            if re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", p):
                continue
            if re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d\s*[–-]\s*([01]?\d|2[0-3]):[0-5]\d", p):
                continue
            if not location and len(p) <= 24:
                location = p
            elif not notes:
                notes = p[:80]

        key = (course_label.upper(), iso_date)
        if key in seen:
            continue
        seen.add(key)
        results.append({
            "course": course_label,
            "exam_date": iso_date,
            "exam_time": exam_time,
            "location": location,
            "notes": notes,
            "difficulty": 3,
        })
    return results


@router.post("/api/study/finals/import")
async def api_import_finals(
    file: UploadFile = File(...),
    filter_active_semester: bool = Form(True),
):
    """Parse a finals calendar (.xlsx, .csv, .pdf, .txt, or screenshot image) — fast path < 0.2s, LLM single-shot fallback."""
    t_start = time.perf_counter()
    filename = file.filename or ""
    ctype = (file.content_type or "").lower()
    ext = Path(filename).suffix.lower()
    raw = await file.read()
    if not raw:
        raise HTTPException(400, "Empty file upload.")
    if len(raw) > 15 * 1024 * 1024:
        raise HTTPException(413, "File too large (max 15 MB).")

    is_image = ctype.startswith("image/") or ext in (".png", ".jpg", ".jpeg", ".webp")
    extracted_text: str | None = None
    file_type = "image"
    if not is_image:
        try:
            file_type, extracted_text = _extract_schedule_text(filename, raw)
        except Exception as exc:
            raise HTTPException(400, f"Could not parse {ext or 'file'}: {exc}")
        if not extracted_text.strip():
            raise HTTPException(400, "No readable exam rows found in file.")

    conn = get_conn()
    try:
        curr = fetch_curriculum(conn)
        active_courses = [f"{c['code']} {c['name']}" for c in curr["current_courses"]]
        default_year = utc_now().year + (1 if utc_now().month == 12 else 0)
        added: list[dict] = []
        updated: list[dict] = []

        def execute_tool(name: str, args: dict):
            if name == "list_my_courses":
                return {"semester": curr["profile"]["current_semester"], "courses": active_courses}
            if name == "list_existing_finals":
                rows = dict_rows(conn.execute("SELECT id, course, exam_date, exam_time, location FROM finals ORDER BY exam_date ASC").fetchall())
                return {"finals": rows}
            if name == "add_final_exam":
                course = str(args.get("course") or "").strip()
                exam_date = str(args.get("exam_date") or "").strip()
                exam_time = str(args.get("exam_time") or "09:00").strip()[:5]
                location = str(args.get("location") or "").strip()
                notes = str(args.get("notes") or "").strip()
                diff = max(1, min(5, int(args.get("difficulty") or 3)))
                if not course or not re.match(r"^\d{4}-\d{2}-\d{2}$", exam_date):
                    return {"status": "error", "message": f"Invalid course/date: {course} / {exam_date}"}

                existing = conn.execute(
                    "SELECT id FROM finals WHERE UPPER(course)=UPPER(?) AND exam_date=?",
                    (course, exam_date),
                ).fetchone()
                if existing:
                    conn.execute(
                        "UPDATE finals SET exam_time=?, location=?, notes=?, difficulty=? WHERE id=?",
                        (exam_time, location, notes, diff, existing["id"]),
                    )
                    conn.commit()
                    row = dict_row(conn.execute("SELECT * FROM finals WHERE id=?", (existing["id"],)).fetchone())
                    updated.append(row)
                    return {"status": "updated", "final": row}
                cur = conn.execute(
                    "INSERT INTO finals (course, exam_date, exam_time, difficulty, confidence, location, notes, created_at) VALUES (?,?,?,?,3,?,?,?)",
                    (course, exam_date, exam_time, diff, location, notes, iso_now()),
                )
                conn.commit()
                row = dict_row(conn.execute("SELECT * FROM finals WHERE id=?", (cur.lastrowid,)).fetchone())
                added.append(row)
                return {"status": "added", "final": row}
            return {"status": "error", "message": f"Unknown tool: {name}"}

        # 1. Fast path for clean .xlsx / .csv / .txt (instant sub-second import!)
        tool_log: list[dict] = []
        parser_mode = "fast_python"
        if not is_image and extracted_text:
            fast_rows = _fast_parse_schedule_rows(extracted_text, curr["current_courses"], filter_active_semester, default_year)
            if fast_rows:
                for row in fast_rows:
                    res = execute_tool("add_final_exam", row)
                    tool_log.append({"tool": "add_final_exam", "args": row, "result": res})
                ms = int((time.perf_counter() - t_start) * 1000)
                summary = f"Instant parse: saved {len(added)} new and {len(updated)} updated exam(s) directly from {file_type.upper()}."
                return {
                    "file_type": file_type,
                    "parser_mode": parser_mode,
                    "filter_active_semester": filter_active_semester,
                    "added_count": len(added),
                    "updated_count": len(updated),
                    "added": added,
                    "updated": updated,
                    "tool_calls_log": tool_log,
                    "summary": summary,
                    "latency_ms": ms,
                }
            # Fallback to single-shot Qwen4 on prefiltered text
            extracted_text = _prefilter_schedule_lines(extracted_text, curr["current_courses"]) if filter_active_semester else extracted_text

        parser_mode = "qwen4_single_shot"
        summary, tool_log, ms = await run_finals_single_shot(
            tool_executor=execute_tool,
            extracted_text=extracted_text,
            image_bytes=raw if is_image else None,
            filter_active_semester=filter_active_semester,
            active_courses_hint=active_courses,
            default_year=default_year,
        )
    finally:
        conn.close()

    return {
        "file_type": file_type,
        "parser_mode": parser_mode,
        "filter_active_semester": filter_active_semester,
        "added_count": len(added),
        "updated_count": len(updated),
        "added": added,
        "updated": updated,
        "tool_calls_log": tool_log,
        "summary": summary,
        "latency_ms": ms,
    }


@router.post("/api/study/logs")
def api_add_study_log(body: StudyLogBody):
    score = max(40, 100 - body.distraction_count * 6 - body.away_seconds // 20)
    conn = get_conn()
    try:
        cur = conn.execute(
            """
            INSERT INTO study_logs (student, course, table_id, zone, minutes, distraction_count, away_seconds, focus_score, source, logged_at)
            VALUES (?,?,NULL,NULL,?,?,?,?,'manual',?)
            """,
            (student(), body.course.strip(), body.minutes, body.distraction_count, body.away_seconds, score, iso_now()),
        )
        conn.commit()
        return {"log": dict_row(conn.execute("SELECT * FROM study_logs WHERE id=?", (cur.lastrowid,)).fetchone())}
    finally:
        conn.close()


@router.post("/api/study/plan")
async def api_study_plan(body: StudyPlanBody):
    conn = get_conn()
    try:
        s = compute_study_summary(conn)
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
        f"Faculty / Major: {prof.get('major', 'Bilgisayar Mühendisliği')}\n"
        f"Student Standing: Year {prof.get('current_year', '?')}, Semester {prof.get('current_semester', '?')}\n"
        f"Enrolled lectures this semester: {', '.join(curr_names) or 'None set yet'}\n"
        f"Weekly study total: {s['total_hours']}h across {s['session_count']} sessions | Streak: {s['streak_days']} days\n"
        f"Focus integrity: avg focus score {s['avg_focus_score']}/100 | tab/phone switches: {s['total_distractions']} ({s['total_away_seconds']}s away)\n\n"
        "UPCOMING FINALS:\n" + ("\n".join(finals_lines) if finals_lines else "- No finals added yet")
    )
    plan, ms = await generate_study_plan(body.question, ctx)
    return {"plan": plan, "latency_ms": ms}


@router.post("/api/study/plan/stream")
async def api_study_plan_stream(body: StudyPlanBody):
    conn = get_conn()
    try:
        s = compute_study_summary(conn)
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
        f"Faculty / Major: {prof.get('major', 'Bilgisayar Mühendisliği')}\n"
        f"Student Standing: Year {prof.get('current_year', '?')}, Semester {prof.get('current_semester', '?')}\n"
        f"Enrolled lectures this semester: {', '.join(curr_names) or 'None set yet'}\n"
        f"Weekly study total: {s['total_hours']}h across {s['session_count']} sessions | Streak: {s['streak_days']} days\n"
        f"Focus integrity: avg focus score {s['avg_focus_score']}/100 | tab/phone switches: {s['total_distractions']} ({s['total_away_seconds']}s away)\n\n"
        "UPCOMING FINALS:\n" + ("\n".join(finals_lines) if finals_lines else "- No finals added yet")
    )

    async def gen():
        try:
            async for tok in stream_study_plan(body.question, ctx):
                yield f"data: {json.dumps({'token': tok}, ensure_ascii=False)}\n\n"
        except LLMUnavailableError as exc:
            yield f"data: {json.dumps({'error': str(exc)}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@router.get("/api/curriculum")
def api_get_curriculum(faculty: str | None = None):
    conn = get_conn()
    try:
        return fetch_curriculum(conn, faculty=faculty)
    finally:
        conn.close()


@router.get("/api/curriculum/faculties")
def api_list_faculties():
    return {"faculties": FACULTIES}


@router.put("/api/curriculum/profile")
def api_update_profile(body: ProfileUpdateBody):
    sid = student()
    conn = get_conn()
    try:
        existing = dict_row(conn.execute("SELECT * FROM student_profiles WHERE student=?", (sid,)).fetchone())
        if not existing and sid == "":
            existing = dict_row(conn.execute("SELECT * FROM student_profile WHERE id=1").fetchone())
        existing = existing or {}
        name = (body.student_name or existing.get("student_name") or "Student").strip()
        major = (body.major or existing.get("major") or "Bilgisayar Mühendisliği").strip()
        now = iso_now()
        conn.execute(
            """
            INSERT INTO student_profiles (student, student_name, major, current_year, current_semester, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(student) DO UPDATE SET
                student_name=excluded.student_name,
                major=excluded.major,
                current_year=excluded.current_year,
                current_semester=excluded.current_semester,
                updated_at=excluded.updated_at
            """,
            (sid, name, major, body.current_year, body.current_semester, now),
        )
        if sid == "":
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
                (name, major, body.current_year, body.current_semester, now),
            )
        conn.commit()
        return fetch_curriculum(conn, faculty=major, student_id=sid)
    finally:
        conn.close()


@router.post("/api/curriculum/courses")
def api_add_course(body: CourseCreateBody):
    sem, term = _resolve_sem_term(body.year, body.semester, body.term)
    conn = get_conn()
    try:
        prof = fetch_curriculum(conn)["profile"]
        faculty = (body.faculty or prof.get("major") or "Bilgisayar Mühendisliği").strip()
        cur = conn.execute(
            """
            INSERT INTO curriculum_courses (faculty, code, name, year, semester, term, credits, instructor, grade, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (faculty, body.code.strip().upper(), body.name.strip(), body.year, sem, term, body.credits, body.instructor, body.grade, iso_now()),
        )
        conn.commit()
        return {"course": dict_row(conn.execute("SELECT * FROM curriculum_courses WHERE id=?", (cur.lastrowid,)).fetchone())}
    finally:
        conn.close()


@router.post("/api/curriculum/bulk")
def api_bulk_courses(body: CourseBulkBody):
    conn = get_conn()
    try:
        prof = fetch_curriculum(conn)["profile"]
        faculty = (body.faculty or prof.get("major") or "Bilgisayar Mühendisliği").strip()
        to_insert: list[tuple] = []
        if body.courses:
            for c in body.courses:
                sem, term = _resolve_sem_term(c.year, c.semester, c.term)
                to_insert.append((c.faculty or faculty, c.code.strip().upper(), c.name.strip(), c.year, sem, term, c.credits, c.instructor, c.grade, iso_now()))
        elif body.text:
            to_insert = _parse_transcript_text(body.text, faculty)
        if not to_insert:
            raise HTTPException(400, "No valid courses parsed.")
        conn.executemany(
            """
            INSERT INTO curriculum_courses (faculty, code, name, year, semester, term, credits, instructor, grade, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            to_insert,
        )
        conn.commit()
        return {"added": len(to_insert), **fetch_curriculum(conn, faculty=faculty)}
    finally:
        conn.close()


@router.delete("/api/curriculum/courses/{course_id}")
def api_delete_course(course_id: int):
    conn = get_conn()
    try:
        conn.execute("DELETE FROM curriculum_courses WHERE id=?", (course_id,))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()
