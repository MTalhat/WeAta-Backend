from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from db import dict_row, get_conn, iso_now, utc_now
from helpers import compute_study_summary, fetch_curriculum
from llm import generate_study_plan

router = APIRouter(tags=["Study Assistant & Curriculum"])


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


@router.post("/api/study/logs")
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
        f"Student Standing: Year {prof.get('current_year', '?')}, Semester {prof.get('current_semester', '?')} ({prof.get('major', 'N/A')})\n"
        f"Enrolled lectures this semester: {', '.join(curr_names) or 'None set yet'}\n"
        f"Weekly study total: {s['total_hours']}h across {s['session_count']} sessions | Streak: {s['streak_days']} days\n"
        f"Focus integrity: avg focus score {s['avg_focus_score']}/100 | tab/phone switches: {s['total_distractions']} ({s['total_away_seconds']}s away)\n\n"
        "UPCOMING FINALS:\n" + ("\n".join(finals_lines) if finals_lines else "- No finals added yet")
    )
    plan, ms = await generate_study_plan(body.question, ctx)
    return {"plan": plan, "latency_ms": ms}


@router.get("/api/curriculum")
def api_get_curriculum():
    conn = get_conn()
    try:
        return fetch_curriculum(conn)
    finally:
        conn.close()


@router.put("/api/curriculum/profile")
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
        return fetch_curriculum(conn)
    finally:
        conn.close()


@router.post("/api/curriculum/courses")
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


@router.post("/api/curriculum/bulk")
def api_bulk_courses(body: CourseBulkBody):
    """Import all 4 years via JSON list or lines like 'Y2 S3 | CS201 | Data Structures | 4'."""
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
        return {"added": len(to_insert), **fetch_curriculum(conn)}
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
