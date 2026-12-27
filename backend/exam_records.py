"""Stored course texts, practice questions and answers behind routers/exam_prep.py.

Tables are prefixed with exam_ and owned by this module, so db.py stays untouched.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

import exam_sources as sources
from agent_records import fetch_curriculum
from db import dict_row, dict_rows, get_conn, iso_now

MIN_TEXT = 80  # shorter slides are mostly titles

SCHEMA = """
CREATE TABLE IF NOT EXISTS exam_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT, course TEXT NOT NULL, week INTEGER NOT NULL, name TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('used', 'skipped')), reason TEXT NOT NULL DEFAULT '',
    fingerprint TEXT, pages INTEGER NOT NULL DEFAULT 0, thin_pages INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exam_units (
    file_id INTEGER NOT NULL REFERENCES exam_files(id) ON DELETE CASCADE,
    page INTEGER NOT NULL, text TEXT NOT NULL, tries INTEGER NOT NULL DEFAULT 0,
    left_out INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (file_id, page)
);
CREATE TABLE IF NOT EXISTS exam_questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, file_id INTEGER NOT NULL REFERENCES exam_files(id) ON DELETE CASCADE,
    page INTEGER NOT NULL, topic TEXT NOT NULL, question TEXT NOT NULL, options TEXT NOT NULL, answer INTEGER NOT NULL,
    explanation TEXT NOT NULL, quote TEXT NOT NULL, flagged INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exam_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, question_id INTEGER NOT NULL REFERENCES exam_questions(id) ON DELETE CASCADE,
    choice INTEGER NOT NULL, correct INTEGER NOT NULL, created_at TEXT NOT NULL
);
"""

# Questions whose latest answer was wrong, most recent first. Flagged questions never count.
_WRONG = """
    SELECT q.*, f.course, f.week, f.name FROM exam_questions q
    JOIN exam_files f ON f.id = q.file_id
    JOIN exam_attempts a ON a.id = (SELECT max(id) FROM exam_attempts WHERE question_id = q.id)
    WHERE a.correct = 0 AND q.flagged = 0 AND f.course = ? ORDER BY a.id DESC
"""


def connect() -> sqlite3.Connection:
    conn = get_conn()
    conn.executescript(SCHEMA)
    return conn


def public(q: dict[str, Any]) -> dict[str, Any]:
    """What the student sees before answering."""
    return {"id": q["id"], "topic": q["topic"], "question": q["question"], "options": json.loads(q["options"]), "week": q["week"]}


def add_file(conn, course: str, name: str, data: bytes, week: int | None = None) -> dict[str, Any]:
    """Read and screen one file. Skipped files keep a name and a reason, never their text."""
    reason, units = sources.name_problem(name), []
    if not reason:
        try:
            units = sources.read_units(name, data)
        except sources.Refused as err:
            reason = str(err)
    mark = None
    if units and sources.has_student_list(units):
        reason = "It contains a list of student numbers, so it was not stored."
    elif not reason and not any(u.text for u in units):
        reason = "No text was found. It may be a scan or images only."
    elif not reason:
        units = [sources.Unit(u.page, sources.clean(u.text)) for u in sources.drop_repeated(units)]
        mark = sources.fingerprint(units)
        twin = conn.execute("SELECT name FROM exam_files WHERE course=? AND fingerprint=?", (course, mark)).fetchone()
        if twin:
            reason, mark = f"Same content as {twin['name']}.", None
    if reason:
        units = []
    thin = sum(len(u.text) < MIN_TEXT for u in units)
    with conn:
        file_id = conn.execute(
            "INSERT INTO exam_files (course, week, name, status, reason, fingerprint, pages, thin_pages, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (course, sources.guess_week(name) if week is None else week, name, "skipped" if reason else "used", reason, mark, len(units), thin, iso_now()),
        ).lastrowid
        conn.executemany("INSERT INTO exam_units (file_id, page, text) VALUES (?,?,?)", [(file_id, u.page, u.text) for u in units])
    return dict_row(conn.execute("SELECT id, week, name, status, reason, pages, thin_pages FROM exam_files WHERE id=?", (file_id,)).fetchone())


def next_unit(conn, course: str, weeks: list[int], used: set[tuple[int, int]]) -> dict[str, Any] | None:
    """The least used slide in the chosen weeks, so questions spread over the material."""
    rows = conn.execute(
        f"""SELECT u.file_id, u.page, u.text FROM exam_units u JOIN exam_files f ON f.id = u.file_id
            WHERE f.course = ? AND f.week IN ({','.join('?' * len(weeks))}) AND length(u.text) >= ? AND u.left_out = 0
            ORDER BY u.tries, random()""", (course, *weeks, MIN_TEXT)).fetchall()
    unit = next((dict(r) for r in rows if (r["file_id"], r["page"]) not in used), None)
    if unit:
        with conn:
            conn.execute("UPDATE exam_units SET tries = tries + 1 WHERE file_id=? AND page=?", (unit["file_id"], unit["page"]))
    return unit


def leave_out(conn, file_id: int, page: int) -> None:
    with conn:
        conn.execute("UPDATE exam_units SET left_out = 1 WHERE file_id=? AND page=?", (file_id, page))


def asked(conn, file_id: int, page: int) -> list[str]:
    return [r["question"] for r in conn.execute("SELECT question FROM exam_questions WHERE file_id=? AND page=? ORDER BY id", (file_id, page))]


def question(conn, question_id: int) -> dict[str, Any] | None:
    return dict_row(conn.execute("SELECT q.*, f.course, f.week, f.name FROM exam_questions q JOIN exam_files f ON f.id = q.file_id WHERE q.id=?", (question_id,)).fetchone())


def flag(conn, question_id: int) -> None:
    """The row stays, so the writer still sees the question and does not repeat it."""
    with conn:
        conn.execute("UPDATE exam_questions SET flagged = 1 WHERE id=?", (question_id,))


def wrong_questions(conn, course: str) -> list[dict[str, Any]]:
    return dict_rows(conn.execute(_WRONG, (course,)).fetchall())


def weak_topics(conn, course: str) -> list[str]:
    """Topics of questions still answered wrong. `course` is a code or a name."""
    # The agent calls this inside its own transaction, so it must not create tables here.
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='exam_attempts'").fetchone():
        return []
    wanted = course.casefold()
    codes = {r["code"] for r in fetch_curriculum(conn)["courses"] if wanted in (r["code"].casefold(), r["name"].casefold())}
    topics: dict[str, str] = {}
    for code in sorted(codes):
        for q in wrong_questions(conn, code):
            topics.setdefault(q["topic"].casefold(), q["topic"])
    return list(topics.values())


def course_page(conn, course: dict[str, Any]) -> dict[str, Any]:
    files = dict_rows(conn.execute("SELECT id, week, name, status, reason, pages, thin_pages FROM exam_files WHERE course=? ORDER BY week, id", (course["code"],)).fetchall())
    weeks: dict[int, list[dict[str, Any]]] = {}
    for f in files:
        weeks.setdefault(f.pop("week"), []).append(f)
    score = conn.execute(
        """SELECT count(*), coalesce(sum(a.correct), 0) FROM exam_attempts a JOIN exam_questions q ON q.id = a.question_id
           JOIN exam_files f ON f.id = q.file_id WHERE q.flagged = 0 AND f.course=?""", (course["code"],)).fetchone()
    return {
        "course": {"code": course["code"], "name": course["name"]},
        "weeks": [{"week": w, "files": fs} for w, fs in weeks.items()],
        "weak_topics": weak_topics(conn, course["code"]),
        "repeat": [public(q) for q in wrong_questions(conn, course["code"])],
        "answered": score[0], "correct": score[1],
    }
