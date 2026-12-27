"""Student records behind the campus agent: timetable, grades, attendance and documents.

All seeded records are invented sample data. Tables are prefixed with agent_ and owned by
the agent module, so db.py stays untouched.
"""
from __future__ import annotations

import re
import secrets
from datetime import timedelta
from functools import lru_cache
import sqlite3

import club_records
from html import escape
from typing import Any

from db import dict_rows, get_conn, iso_now, iso_offset, utc_now


DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
POINTS = {"AA": 4.0, "BA": 3.5, "BB": 3.0, "CB": 2.5, "CC": 2.0, "DC": 1.5, "DD": 1.0, "FF": 0.0}
# Sample grading rule: 40% midterm, 60% final, 50 to pass and at least 45 in the final.
MIDTERM, FINAL, PASS_MARK, MIN_FINAL = 40, 60, 50, 45
LETTERS = (("AA", 88), ("BA", 81), ("BB", 74), ("CB", 67), ("CC", 60), ("DC", 53), ("DD", PASS_MARK))

_TIMETABLE = {
    "MATH101": (0, 9), "PHYS101": (1, 9), "CS101": (2, 9), "MATH102": (0, 9), "PHYS102": (1, 9), "CS102": (2, 9),
    "CS201": (0, 13), "MATH201": (1, 13), "EE201": (2, 13), "STAT201": (3, 13), "CS202": (0, 13), "CS204": (1, 9), "CS206": (3, 13),
    "CS301": (0, 9), "CS303": (1, 9), "CS305": (3, 9), "CS302": (0, 13), "CS304": (2, 13), "CS306": (4, 9),
    "CS401": (0, 13), "CS403": (2, 13), "CS491": (4, 13), "CS402": (1, 13), "CS492": (4, 13),
}
# Letter, midterm and final of each finished course. The letters follow LETTERS below.
_RESULTS = {
    "MATH101": ("BB", 72, 76), "PHYS101": ("CC", 55, 66), "CS101": ("AA", 90, 92),
    "CHEM101": ("BB", 78, 73), "ENG101": ("BB", 80, 72), "TUR101": ("CC", 60, 65),
    "MATH102": ("CB", 61, 72), "PHYS102": ("FF", 38, 41), "CS102": ("BA", 84, 81),
    "ENG102": ("CB", 74, 66), "TUR102": ("CC", 65, 62), "HIST101": ("CC", 70, 57),
}
_CURRENT = {"CS201": (62, 6, 12), "MATH201": (78, 3, 12), "EE201": (48, 11, 12), "STAT201": (41, 9, 12)}

# This synthetic student has CS courses, independent of the department catalogue
# used by the team’s finals importer. Never replace the shared curriculum.
# This list seeds agent_courses. Read courses from the database.
_CATALOG = [
    # Year 1
    ("MATH101", "Calc I", 1, 1, "Fall", 4),
    ("PHYS101", "Physics I", 1, 1, "Fall", 4),
    ("CS101", "Intro to Programming", 1, 1, "Fall", 4),
    ("CHEM101", "General Chemistry", 1, 1, "Fall", 3),
    ("ENG101", "English I", 1, 1, "Fall", 2),
    ("TUR101", "Turkish Language I", 1, 1, "Fall", 2),
    ("MATH102", "Calc II", 1, 2, "Spring", 4),
    ("PHYS102", "Physics II", 1, 2, "Spring", 4),
    ("CS102", "OOP & Design", 1, 2, "Spring", 3),
    ("ENG102", "English II", 1, 2, "Spring", 2),
    ("TUR102", "Turkish Language II", 1, 2, "Spring", 2),
    ("HIST101", "History of the Turkish Republic", 1, 2, "Spring", 2),
    # Year 2 (Default Active: Year 2, Semester 3 Fall)
    ("CS201", "Data Structures", 2, 3, "Fall", 4),
    ("MATH201", "Linear Algebra", 2, 3, "Fall", 3),
    ("EE201", "Digital Logic", 2, 3, "Fall", 3),
    ("STAT201", "Probability & Stats", 2, 3, "Fall", 3),
    ("CS202", "Computer Architecture", 2, 4, "Spring", 4),
    ("CS204", "Algorithms", 2, 4, "Spring", 4),
    ("CS206", "Database Systems", 2, 4, "Spring", 3),
    # Year 3
    ("CS301", "Operating Systems", 3, 5, "Fall", 4),
    ("CS303", "Computer Networks", 3, 5, "Fall", 3),
    ("CS305", "Software Engineering", 3, 5, "Fall", 3),
    ("CS302", "Machine Learning", 3, 6, "Spring", 4),
    ("CS304", "Compilers", 3, 6, "Spring", 3),
    ("CS306", "Distributed Systems", 3, 6, "Spring", 3),
    # Year 4
    ("CS401", "AI & Vision Systems", 4, 7, "Fall", 3),
    ("CS403", "Cybersecurity", 4, 7, "Fall", 3),
    ("CS491", "Senior Capstone I", 4, 7, "Fall", 4),
    ("CS402", "Cloud & Edge Ops", 4, 8, "Spring", 3),
    ("CS492", "Senior Capstone II", 4, 8, "Spring", 4),
]


def fetch_curriculum(conn):
    profile = dict(conn.execute("SELECT * FROM student_profile WHERE id=1").fetchone())
    courses = dict_rows(conn.execute("SELECT * FROM agent_courses ORDER BY rowid").fetchall())
    return {"profile": profile, "courses": courses,
            "current_courses": [c for c in courses if c["semester"] == profile["current_semester"]]}


def _seed_demo_exams(conn):
    """Seed the empty demo calendar once, without re-adding removed or imported exams."""
    if conn.execute("SELECT 1 FROM finals LIMIT 1").fetchone():
        return
    today = utc_now().date()
    # One final for every course of this semester. Calc II is already passed with CB; the student
    # sits its exam again to raise the grade, so it has no classes or attendance this semester.
    finals_seed = [
        ("Calc II", (today + timedelta(days=2)).isoformat(), "09:30", 5, 2, "Hall A-101", "Series convergence, polar integrals, Taylor polynomials"),
        ("Probability & Stats", (today + timedelta(days=3)).isoformat(), "10:00", 4, 2, "Eng-B104", "Conditional probability, random variables, normal distribution"),
        ("Data Structures", (today + timedelta(days=4)).isoformat(), "13:00", 4, 3, "CS-204", "Graphs, Dijkstra, dynamic programming, AVL trees"),
        ("Linear Algebra", (today + timedelta(days=6)).isoformat(), "10:00", 3, 4, "Eng-B202", "Eigenvalues, SVD, orthogonality proofs"),
        ("Digital Logic", (today + timedelta(days=8)).isoformat(), "14:30", 4, 2, "Eng-A110", "Karnaugh maps, flip-flops, finite state machines"),
    ]
    conn.executemany(
        "INSERT INTO finals (course, exam_date, exam_time, difficulty, confidence, location, notes, created_at) VALUES (?,?,?,?,?,?,?,?)",
        [(*row, iso_now()) for row in finals_seed],
    )


    if conn.execute("SELECT 1 FROM study_logs LIMIT 1").fetchone():
        return
    # 7. Past 7 days of study logs
    logs_seed = [
        ("Data Structures", "LIB-01", "library", 75, 0, 0, 100, "pomodoro", iso_offset(days=-6, hours=-2)),
        ("Calc II", "LIB-03", "library", 50, 2, 48, 86, "pomodoro", iso_offset(days=-5, hours=-3)),
        ("Linear Algebra", "CMP-01", "campus", 60, 1, 22, 92, "pomodoro", iso_offset(days=-4, hours=-1)),
        ("Data Structures", "LIB-02", "library", 90, 0, 0, 100, "pomodoro", iso_offset(days=-3, hours=-4)),
        ("Digital Logic", "CMP-03", "campus", 35, 3, 95, 72, "pomodoro", iso_offset(days=-2, hours=-2)),
        ("Calc II", "LIB-03", "library", 50, 1, 19, 93, "pomodoro", iso_offset(days=-1, hours=-3)),
        ("Data Structures", "LIB-02", "library", 25, 0, 0, 100, "pomodoro", iso_offset(hours=-3)),
    ]
    conn.executemany(
        """
        INSERT INTO study_logs
            (course, table_id, zone, minutes, distraction_count, away_seconds, focus_score, source, logged_at)
        VALUES (?,?,?,?,?,?,?,?,?)
        """,
        logs_seed,
    )


SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_timetable (code TEXT PRIMARY KEY, day TEXT NOT NULL, starts TEXT NOT NULL, ends TEXT NOT NULL, room TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS agent_courses (code TEXT PRIMARY KEY, name TEXT NOT NULL, year INTEGER NOT NULL, semester INTEGER NOT NULL, term TEXT NOT NULL, credits INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS agent_results (code TEXT PRIMARY KEY, grade TEXT NOT NULL, midterm INTEGER, final INTEGER);
CREATE TABLE IF NOT EXISTS agent_progress (code TEXT PRIMARY KEY, midterm INTEGER NOT NULL, absent_hours INTEGER NOT NULL, absence_limit INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS agent_registration (
    code TEXT NOT NULL, semester INTEGER NOT NULL, registered_at TEXT NOT NULL,
    student TEXT NOT NULL DEFAULT '', PRIMARY KEY (student, code)
);
CREATE TABLE IF NOT EXISTS agent_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    final_id INTEGER REFERENCES finals(id) ON DELETE CASCADE, -- empty for a review of a course with no final yet
    course TEXT NOT NULL, topic TEXT NOT NULL, day TEXT NOT NULL, minutes INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0,
    student TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS agent_messages (id INTEGER PRIMARY KEY AUTOINCREMENT, recipient TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL, approved_at TEXT NOT NULL, student TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS agent_documents (token TEXT PRIMARY KEY, title TEXT NOT NULL, html TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS agent_actions (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, details TEXT NOT NULL, payload TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'cancelled')),
    result TEXT, created_at TEXT NOT NULL, student TEXT NOT NULL DEFAULT ''
);
"""


def split_by_student(conn) -> None:
    """Bring tables written before records belonged to a student up to date. Old rows go to the "" student."""
    columns = lambda name: [r["name"] for r in conn.execute(f"PRAGMA table_info({name})")]  # noqa: E731
    for statement in (SCHEMA + club_records.SCHEMA).split(";"):
        name = re.search(r"EXISTS (\w+)", statement)
        if not name or "student TEXT" not in statement:
            continue
        name = name[1]
        old = columns(name)
        if old and "student" not in old:
            last_id = conn.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (name,)).fetchone()
            conn.execute(f"ALTER TABLE {name} RENAME TO {name}_old")
            conn.execute(statement)
            conn.execute(f"INSERT INTO {name} ({', '.join(old)}) SELECT {', '.join(old)} FROM {name}_old ORDER BY rowid")
            conn.execute(f"DROP TABLE {name}_old")
            if last_id:  # a waiting card may name a deleted row, so its number must not be used again
                conn.execute("DELETE FROM sqlite_sequence WHERE name=?", (name,))
                conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?,?)", (name, last_id[0]))
    # Other exam_ tables refer to this one, so it only gets the column.
    files = columns("exam_files")
    if files and "student" not in files:
        conn.execute("ALTER TABLE exam_files ADD COLUMN student TEXT NOT NULL DEFAULT ''")


def connect() -> sqlite3.Connection:
    conn = get_conn()
    conn.executescript(SCHEMA + club_records.SCHEMA)
    conn.execute("BEGIN IMMEDIATE")
    split_by_student(conn)
    if "midterm" not in [r["name"] for r in conn.execute("PRAGMA table_info(agent_results)")]:
        conn.execute("ALTER TABLE agent_results ADD COLUMN midterm INTEGER")
        conn.execute("ALTER TABLE agent_results ADD COLUMN final INTEGER")
    if not conn.execute("SELECT 1 FROM agent_timetable LIMIT 1").fetchone():
        _seed_demo_exams(conn)
        conn.executemany("INSERT OR IGNORE INTO agent_timetable VALUES (?,?,?,?,?)", [(c, DAYS[d], f"{h:02d}:00", f"{h + 3:02d}:00", f"Room {101 + i}") for i, (c, (d, h)) in enumerate(_TIMETABLE.items())])
        conn.executemany("INSERT OR IGNORE INTO agent_progress VALUES (?,?,?,?)", [(c, *v) for c, v in _CURRENT.items()])
    if not conn.execute("SELECT 1 FROM agent_courses LIMIT 1").fetchone():
        conn.executemany("INSERT INTO agent_courses VALUES (?,?,?,?,?,?)", _CATALOG)
        # An older database has some of these letters already. Marks only join the letter they explain.
        conn.executemany("""INSERT INTO agent_results (code, grade, midterm, final) VALUES (?,?,?,?)
                            ON CONFLICT(code) DO UPDATE SET midterm=excluded.midterm, final=excluded.final
                            WHERE grade=excluded.grade""", [(c, *v) for c, v in _RESULTS.items()])
    conn.commit()
    return conn


def table(title: str, columns: list[str], rows: list[list[Any]], note: str = "", **extra: Any) -> dict[str, Any]:
    """Shared result shape: the UI can draw it and the model can read it."""
    return {"title": title, "columns": columns, "rows": rows, "note": note, **extra}


ALIASES = {"olasilik": "Probability & Stats", "istatistik": "Probability & Stats",
           "veri yapilari": "Data Structures", "veri yapilari ve algoritmalar": "Data Structures",
           "olasilik ve istatistik": "Probability & Stats", "lineer cebir": "Linear Algebra",
           "dogrusal cebir": "Linear Algebra", "sayisal mantik": "Digital Logic",
           "fizik": "Physics", "fizik ii": "Physics II", "fizik 2": "Physics II", "fizik i": "Physics I",
           "matematik ii": "Calc II", "matematik 2": "Calc II", "matematik i": "Calc I", "matematik 1": "Calc I"}


# The department's codes for courses the sample student also has.
SAME_CODE = {"mbm203": "cs201", "fmt162": "math201", "fst102": "stat201", "ffz121": "phys101", "ffz122": "phys102"}


@lru_cache(maxsize=512)
def course_key(text: str) -> str:
    """One key per course. Exams are typed or imported, so "CS201", "Data Structures", "Veri Yapıları"
    and "MBM203 Veri Yapıları ve Algoritmalar" are the same course. Similar titles are not."""
    title = " ".join(club_records.fold(text).split())
    code = re.search(r"\b([^\W\d_]{2,6}) ?(\d{3})\b", title)
    if code:
        found = code[1] + code[2]
        return SAME_CODE.get(found, found)
    names = {club_records.fold(name): code.lower() for code, name, *_ in _CATALOG}
    english = ALIASES.get(title)
    return names.get(club_records.fold(english) if english else title, title)


def same_course(a: str, b: str) -> bool:
    return course_key(a) == course_key(b)


def is_course(text: str, course: dict[str, Any]) -> bool:
    return course_key(text) == course_key(course["code"])


def find_course(courses: list[dict[str, Any]], text: str) -> dict[str, Any]:
    raw_q = " ".join(text.casefold().split())
    raw_fold = club_records.fold(raw_q)

    def _match(q: str, folded: str | None = None) -> list[dict[str, Any]]:
        exact = [c for c in courses if q in (c["code"].casefold(), c["name"].casefold(), f"{c['code']} {c['name']}".casefold())]
        if exact:
            return exact
        sub = [c for c in courses if q and (q in c["name"].casefold() or q in c["code"].casefold())]
        if sub or not folded:
            return sub
        return [c for c in courses if folded and (folded in club_records.fold(c["name"]) or folded in club_records.fold(c["code"]))]

    found = _match(raw_q, raw_fold)
    if not found and raw_fold in ALIASES:
        alias_q = ALIASES[raw_fold].casefold()
        found = _match(alias_q, club_records.fold(alias_q))
    if len({c["code"] for c in found}) == 1:
        return found[0]
    names = ", ".join(f"{c['code']} {c['name']}" for c in (found or courses)) or "none"
    raise ValueError(f"{'Several courses match' if found else 'No course matches'} '{text}'. Options: {names}")


def results(conn) -> list[dict[str, Any]]:
    marks = {r["code"]: r for r in dict_rows(conn.execute("SELECT * FROM agent_results").fetchall())}
    return [{**c, **marks[c["code"]]} for c in fetch_curriculum(conn)["courses"] if c["code"] in marks]


def gpa(rows: list[dict[str, Any]]) -> float | None:
    credits = sum(r["credits"] for r in rows)
    return round(sum(POINTS[r["grade"]] * r["credits"] for r in rows) / credits + 1e-9, 2) if credits else None


def average(midterm: int, final: int) -> float:
    return (midterm * MIDTERM + final * FINAL) / 100


def current_courses(conn) -> list[dict[str, Any]]:
    progress = {r["code"]: r for r in dict_rows(conn.execute("SELECT * FROM agent_progress").fetchall())}
    return [{**c, **progress[c["code"]]} for c in fetch_curriculum(conn)["current_courses"] if c["code"] in progress]


# --- Documents -----------------------------------------------------------------------

_TEXT = {
    "en": {
        "student_certificate": "Student Certificate", "transcript": "Transcript", "course_result": "Course Result",
        "body": "{name} is enrolled in the {major} programme, year {year}, semester {semester}.",
        "cols": ["Semester", "Code", "Course", "Credits", "Grade"], "marks": ["Midterm", "Final", "Average"], "gpa": "GPA", "date": "Date",
        "sample": "SAMPLE from the WeAta demo. Not an official document.",
    },
    "tr": {
        "student_certificate": "Öğrenci Belgesi", "transcript": "Transkript", "course_result": "Ders Sonuç Belgesi",
        "body": "{name}, {major} programında {year}. sınıf, {semester}. yarıyıl öğrencisidir.",
        "cols": ["Yarıyıl", "Kod", "Ders", "Kredi", "Not"], "marks": ["Vize", "Final", "Ortalama"], "gpa": "AGNO", "date": "Tarih",
        "sample": "ÖRNEKTİR. WeAta demosunda üretildi, resmî belge değildir.",
    },
}


def document_rows(conn, kind: str, course: str | None) -> list[dict[str, Any]]:
    if kind == "student_certificate":
        return []
    rows = results(conn)
    if kind == "course_result":
        if not course:
            raise ValueError("Which course should the document cover?")
        rows = [find_course(rows, course)]
    if not rows:
        raise ValueError("There is no completed course to list yet.")
    return rows


def issue_document(conn, kind: str, language: str, course: str | None) -> dict[str, Any]:
    t, rows, profile = _TEXT[language], document_rows(conn, kind, course), fetch_curriculum(conn)["profile"]
    text = t["body"].format(name=profile["student_name"], major=profile["major"], year=profile["current_year"], semester=profile["current_semester"])
    listing = ""
    if rows:
        # A course result also shows the marks behind the letter.
        marks = kind == "course_result" and rows[0]["midterm"] is not None
        if marks:
            r = rows[0]
            rows = [{**r, "marks": (r["midterm"], r["final"], f"{average(r['midterm'], r['final']):.1f}")}]
        head = "".join(f"<th>{escape(c)}</th>" for c in (*t["cols"], *(t["marks"] if marks else ())))
        body = "".join(f"<tr>{''.join(f'<td>{escape(str(v))}</td>' for v in (r['semester'], r['code'], r['name'], r['credits'], r['grade'], *r.get('marks', ())))}</tr>" for r in rows)
        listing = f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>" + (f"<p><b>{t['gpa']}: {gpa(rows):.2f}</b></p>" if kind == "transcript" else "")
    title = t[kind] + (f": {rows[0]['code']}" if kind == "course_result" else "")
    html = (
        f'<!doctype html><html lang="{language}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(title)}</title>'
        "<style>body{max-width:760px;margin:40px auto;padding:0 24px;font:16px/1.6 system-ui,sans-serif;color:#17202a;background:#fff}h1{margin:0 0 24px}table{width:100%;border-collapse:collapse;margin:24px 0}"
        "th,td{padding:8px;text-align:left;border-bottom:1px solid #ccd3da}.sample{padding:10px 14px;margin-bottom:32px;border:2px solid #a33;color:#a33;font-weight:700}</style></head>"
        f'<body><p class="sample">{escape(t["sample"])}</p><h1>{escape(title)}</h1><p>{escape(text)}</p>{listing}<p>{t["date"]}: {utc_now().date().isoformat()}</p></body></html>'
    )
    token = secrets.token_urlsafe(24)
    conn.execute("INSERT INTO agent_documents VALUES (?,?,?,?)", (token, title, html, iso_now()))
    return {"message": f"{title} is ready.", "url": f"/api/agent/documents/{token}"}
