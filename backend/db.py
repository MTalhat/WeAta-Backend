from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "campus_brain.db"
UPLOADS_DIR = BASE_DIR / "uploads"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().replace(microsecond=0).isoformat()


def iso_offset(minutes: int = 0, hours: int = 0, days: int = 0) -> str:
    return (utc_now() + timedelta(minutes=minutes, hours=hours, days=days)).replace(microsecond=0).isoformat()


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db() -> None:
    conn = get_conn()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS tables (
                id TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                building TEXT NOT NULL,
                floor INTEGER NOT NULL DEFAULT 1,
                zone TEXT NOT NULL CHECK (zone IN ('library', 'campus')),
                has_outlet INTEGER NOT NULL DEFAULT 1,
                capacity INTEGER NOT NULL DEFAULT 4,
                pos_x INTEGER NOT NULL DEFAULT 0,
                pos_y INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS table_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                table_id TEXT NOT NULL REFERENCES tables(id) ON DELETE CASCADE,
                status TEXT NOT NULL CHECK (status IN ('focus', 'break', 'ended')),
                duration_min INTEGER NOT NULL DEFAULT 25,
                started_at TEXT NOT NULL,
                ends_at TEXT NOT NULL,
                break_until TEXT,
                collab_enabled INTEGER NOT NULL DEFAULT 0,
                course_tag TEXT,
                collab_note TEXT,
                distraction_count INTEGER NOT NULL DEFAULT 0,
                away_seconds INTEGER NOT NULL DEFAULT 0,
                session_token TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS collab_pings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                from_table_id TEXT NOT NULL REFERENCES tables(id) ON DELETE CASCADE,
                to_table_id TEXT NOT NULL REFERENCES tables(id) ON DELETE CASCADE,
                message TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS meal_pulses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                venue TEXT NOT NULL,
                est_people INTEGER NOT NULL,
                est_wait_min INTEGER NOT NULL,
                crowd_level TEXT NOT NULL CHECK (crowd_level IN ('low', 'medium', 'high')),
                note TEXT,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS lost_found_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entry_type TEXT NOT NULL CHECK (entry_type IN ('found', 'lost')),
                category TEXT NOT NULL,
                is_sensitive INTEGER NOT NULL DEFAULT 0,
                public_title TEXT NOT NULL,
                public_description TEXT NOT NULL,
                private_owner_name TEXT,
                private_id_last4 TEXT,
                image_path TEXT,
                location_text TEXT NOT NULL,
                building TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'matched', 'returned')),
                reporter_alias TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS p2p_claims (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                found_item_id INTEGER NOT NULL REFERENCES lost_found_items(id) ON DELETE CASCADE,
                lost_report_id INTEGER REFERENCES lost_found_items(id) ON DELETE SET NULL,
                claimant_alias TEXT NOT NULL,
                verify_last4 TEXT,
                claim_code TEXT NOT NULL,
                match_confidence INTEGER NOT NULL DEFAULT 80,
                handoff_note TEXT,
                status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'verified', 'completed')),
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS complaints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                severity INTEGER NOT NULL CHECK (severity BETWEEN 1 AND 4),
                summary TEXT NOT NULL,
                suggested_team TEXT NOT NULL,
                image_path TEXT,
                building TEXT NOT NULL,
                location_text TEXT NOT NULL,
                cluster_id TEXT NOT NULL,
                report_count INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'assigned', 'resolved')),
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS finals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                course TEXT NOT NULL,
                exam_date TEXT NOT NULL,
                exam_time TEXT NOT NULL,
                difficulty INTEGER NOT NULL DEFAULT 3,
                confidence INTEGER NOT NULL DEFAULT 3,
                location TEXT,
                notes TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS study_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                course TEXT NOT NULL,
                table_id TEXT,
                zone TEXT,
                minutes INTEGER NOT NULL,
                distraction_count INTEGER NOT NULL DEFAULT 0,
                away_seconds INTEGER NOT NULL DEFAULT 0,
                focus_score INTEGER NOT NULL DEFAULT 100,
                source TEXT NOT NULL DEFAULT 'pomodoro',
                logged_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS campus_info (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity TEXT NOT NULL,
                category TEXT NOT NULL,
                hours TEXT NOT NULL,
                location TEXT NOT NULL,
                notes TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS student_profile (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                student_name TEXT NOT NULL DEFAULT 'Student',
                major TEXT NOT NULL DEFAULT 'Computer Engineering',
                current_year INTEGER NOT NULL DEFAULT 2 CHECK (current_year BETWEEN 1 AND 4),
                current_semester INTEGER NOT NULL DEFAULT 3 CHECK (current_semester BETWEEN 1 AND 8),
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS curriculum_courses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL,
                name TEXT NOT NULL,
                year INTEGER NOT NULL CHECK (year BETWEEN 1 AND 4),
                semester INTEGER NOT NULL CHECK (semester BETWEEN 1 AND 8),
                term TEXT NOT NULL CHECK (term IN ('Fall', 'Spring')),
                credits INTEGER NOT NULL DEFAULT 3,
                created_at TEXT NOT NULL
            );
            """
        )
        conn.commit()
        _seed_if_empty(conn)
        _seed_curriculum_if_empty(conn)
    finally:
        conn.close()


def _seed_curriculum_if_empty(conn: sqlite3.Connection) -> None:
    prof_count = conn.execute("SELECT COUNT(*) FROM student_profile").fetchone()[0]
    if prof_count == 0:
        conn.execute(
            "INSERT INTO student_profile (id, student_name, major, current_year, current_semester, updated_at) VALUES (1, 'Talha', 'Computer Engineering', 2, 3, ?)",
            (iso_now(),),
        )

    course_count = conn.execute("SELECT COUNT(*) FROM curriculum_courses").fetchone()[0]
    if course_count == 0:
        courses = [
            # Year 1
            ("MATH101", "Calc I", 1, 1, "Fall", 4),
            ("PHYS101", "Physics I", 1, 1, "Fall", 4),
            ("CS101", "Intro to Programming", 1, 1, "Fall", 4),
            ("MATH102", "Calc II", 1, 2, "Spring", 4),
            ("PHYS102", "Physics II", 1, 2, "Spring", 4),
            ("CS102", "OOP & Design", 1, 2, "Spring", 3),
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
        conn.executemany(
            "INSERT INTO curriculum_courses (code, name, year, semester, term, credits, created_at) VALUES (?,?,?,?,?,?,?)",
            [(*c, iso_now()) for c in courses],
        )
    conn.commit()


def _seed_if_empty(conn: sqlite3.Connection) -> None:
    count = conn.execute("SELECT COUNT(*) FROM tables").fetchone()[0]
    if count > 0:
        return

    # 1. QR Tables (library = strict pomodoro only, campus = selective collaborative)
    tables_seed = [
        ("LIB-01", "Quiet Pod A1", "Central Library", 2, "library", 1, 1, 15, 25),
        ("LIB-02", "Window Desk A2", "Central Library", 2, "library", 1, 2, 38, 25),
        ("LIB-03", "Silent Desk B1", "Central Library", 3, "library", 1, 1, 62, 25),
        ("LIB-04", "Carrel B2", "Central Library", 3, "library", 0, 1, 84, 25),
        ("LIB-05", "Reading Table C1", "Central Library", 1, "library", 1, 4, 28, 70),
        ("LIB-06", "Corner Pod C2", "Central Library", 1, "library", 1, 2, 72, 70),
        ("CMP-01", "Atrium Table 1", "Engineering Hall", 1, "campus", 1, 4, 18, 28),
        ("CMP-02", "Atrium Table 2", "Engineering Hall", 1, "campus", 1, 4, 50, 28),
        ("CMP-03", "Cafe Booth 3", "Student Union", 1, "campus", 1, 6, 82, 28),
        ("CMP-04", "Courtyard Bench 1", "North Lawn", 0, "campus", 0, 4, 22, 72),
        ("CMP-05", "Lounge Sofa 2", "CS Building", 2, "campus", 1, 5, 52, 72),
        ("CMP-06", "Maker Table 4", "Innovation Lab", 1, "campus", 1, 6, 82, 72),
    ]
    conn.executemany(
        "INSERT INTO tables (id, label, building, floor, zone, has_outlet, capacity, pos_x, pos_y) VALUES (?,?,?,?,?,?,?,?,?)",
        tables_seed,
    )

    # 2. Sample active sessions
    sessions_seed = [
        ("LIB-02", "focus", 25, iso_offset(minutes=-13), iso_offset(minutes=12), None, 0, "Calc II", None, 0, 0, "seed-lib-02"),
        ("LIB-05", "break", 25, iso_offset(minutes=-28), iso_offset(minutes=22), iso_offset(minutes=7), 0, "Physics II", None, 1, 18, "seed-lib-05"),
        ("CMP-01", "focus", 50, iso_offset(minutes=-20), iso_offset(minutes=30), None, 1, "Data Structures", "Reviewing graph algos — open to quick questions", 0, 0, "seed-cmp-01"),
        ("CMP-03", "focus", 25, iso_offset(minutes=-9), iso_offset(minutes=16), None, 1, "Linear Algebra", "Coffee break in ~15m, join us!", 1, 24, "seed-cmp-03"),
    ]
    conn.executemany(
        """
        INSERT INTO table_sessions
            (table_id, status, duration_min, started_at, ends_at, break_until, collab_enabled, course_tag, collab_note, distraction_count, away_seconds, session_token)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        sessions_seed,
    )

    # 3. Sample meal pulses (zero images stored!)
    meal_seed = [
        ("Main Dining Hall", 21, 8, "medium", "Steady lunch queue, salad bar wide open.", iso_offset(minutes=-11), iso_offset(minutes=34)),
        ("Engineering Cafe", 6, 2, "low", "Fast espresso and sandwiches right now.", iso_offset(minutes=-6), iso_offset(minutes=39)),
        ("North Bistro", 34, 14, "high", "Peak rush near the pasta counter.", iso_offset(minutes=-14), iso_offset(minutes=31)),
    ]
    conn.executemany(
        "INSERT INTO meal_pulses (venue, est_people, est_wait_min, crowd_level, note, created_at, expires_at) VALUES (?,?,?,?,?,?,?)",
        meal_seed,
    )

    # 4. Sample Lost & Found (1 redacted sensitive ID + safe public items)
    lf_seed = [
        (
            "found", "id_card", 1,
            "Sensitive Student ID Found (Redacted)",
            "Student ID card recovered near Engineering Hall entrance. Full name, photo, and ID number are hidden for privacy. Use Verify Match to claim.",
            "Alex Morgan", "4821", None,
            "Engineering Hall Lobby", "Engineering Hall", "open", "Maya (Finder)", iso_offset(hours=-2),
        ),
        (
            "found", "charger", 0,
            "White 65W USB-C Laptop Charger",
            "Braided white USB-C cable with 65W brick found under a desk.",
            None, None, None,
            "Central Library 2F Desk Area", "Central Library", "open", "Desk Staff", iso_offset(hours=-4),
        ),
        (
            "found", "mouse", 0,
            "Matte Black Wireless Mouse",
            "Compact Bluetooth mouse left near the power strip at Atrium Table 2.",
            None, None, None,
            "Engineering Hall Atrium", "Engineering Hall", "open", "Sam K.", iso_offset(hours=-7),
        ),
        (
            "lost", "bottle", 0,
            "Teal Insulated Water Bottle",
            "Has a small mountain sticker near the bottom. Lost after afternoon lecture.",
            None, None, None,
            "CS Building Room 204", "CS Building", "open", "Deniz", iso_offset(hours=-5),
        ),
    ]
    conn.executemany(
        """
        INSERT INTO lost_found_items
            (entry_type, category, is_sensitive, public_title, public_description, private_owner_name, private_id_last4, image_path, location_text, building, status, reporter_alias, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        lf_seed,
    )

    # 5. Sample complaints (with spatial dedup example)
    complaints_seed = [
        (
            "Flickering hallway lights on 3F",
            "facility", 2,
            "Overhead LED strips near silent desks keep flickering intermittently.",
            "Electrical & Maintenance", None,
            "Central Library", "3rd Floor West Corridor",
            "central-library-facility-flickering", 2, "open", iso_offset(hours=-6),
        ),
        (
            "North ramp door opener unresponsive",
            "accessibility", 4,
            "Automatic wheelchair push-button at the north entrance is not triggering the door.",
            "Facilities Urgent / Accessibility", None,
            "Engineering Hall", "North Entrance Ramp",
            "engineering-hall-accessibility-door", 3, "assigned", iso_offset(hours=-3),
        ),
        (
            "Power strip loose at Lounge Sofa 2",
            "it", 2,
            "Two outlets on the floor power strip are dead; students sharing remaining plugs.",
            "Campus IT / Facilities", None,
            "CS Building", "2F Lounge",
            "cs-building-it-outlet", 1, "open", iso_offset(hours=-10),
        ),
    ]
    conn.executemany(
        """
        INSERT INTO complaints
            (title, category, severity, summary, suggested_team, image_path, building, location_text, cluster_id, report_count, status, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        complaints_seed,
    )

    # 6. Upcoming Finals Calendar (seeded relative to today!)
    today = utc_now().date()
    finals_seed = [
        ("Calc II", (today + timedelta(days=2)).isoformat(), "09:30", 5, 2, "Hall A-101", "Series convergence, polar integrals, Taylor polynomials"),
        ("Data Structures", (today + timedelta(days=4)).isoformat(), "13:00", 4, 3, "CS-204", "Graphs, Dijkstra, dynamic programming, AVL trees"),
        ("Linear Algebra", (today + timedelta(days=6)).isoformat(), "10:00", 3, 4, "Eng-B202", "Eigenvalues, SVD, orthogonality proofs"),
        ("Physics II", (today + timedelta(days=8)).isoformat(), "14:30", 4, 2, "Sci-110", "Maxwell equations, induction, optics"),
    ]
    conn.executemany(
        "INSERT INTO finals (course, exam_date, exam_time, difficulty, confidence, location, notes, created_at) VALUES (?,?,?,?,?,?,?,?)",
        [(*row, iso_now()) for row in finals_seed],
    )

    # 7. Past 7 days of study logs
    logs_seed = [
        ("Data Structures", "LIB-01", "library", 75, 0, 0, 100, "pomodoro", iso_offset(days=-6, hours=-2)),
        ("Calc II", "LIB-03", "library", 50, 2, 48, 86, "pomodoro", iso_offset(days=-5, hours=-3)),
        ("Linear Algebra", "CMP-01", "campus", 60, 1, 22, 92, "pomodoro", iso_offset(days=-4, hours=-1)),
        ("Data Structures", "LIB-02", "library", 90, 0, 0, 100, "pomodoro", iso_offset(days=-3, hours=-4)),
        ("Physics II", "CMP-03", "campus", 35, 3, 95, 72, "pomodoro", iso_offset(days=-2, hours=-2)),
        ("Calc II", "LIB-04", "library", 50, 1, 19, 93, "pomodoro", iso_offset(days=-1, hours=-3)),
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

    # 8. Static campus knowledge for RAG
    info_seed = [
        ("Central Library", "library", "08:00–23:00 (24h during finals week)", "Center Quad", "Floors 2–3 are strict quiet Pomodoro zones. Outlets at pods A1–A2, B1, C1–C2."),
        ("Main Dining Hall", "dining", "07:30–20:30", "South Plaza", "Hot meals, salad bar, vegetarian station. Peak rush usually 12:15–13:15."),
        ("Engineering Cafe", "dining", "08:00–18:00", "Engineering Hall 1F", "Quick coffee, paninis, grab-and-go wraps."),
        ("North Bistro", "dining", "11:00–21:00", "North Lawn", "Pasta bar and grill. Busiest around 12:30 and 18:30."),
        ("Lost & Found Desk", "services", "09:00–17:00 weekdays", "Student Union Room 104", "For sensitive ID cards, verify student name and last 4 digits privately before pickup."),
        ("IT & Facilities Helpdesk", "services", "08:30–19:00", "CS Building 1F", "Handles outlets, Wi-Fi, projectors, and accessibility hardware."),
    ]
    conn.executemany(
        "INSERT INTO campus_info (entity, category, hours, location, notes) VALUES (?,?,?,?,?)",
        info_seed,
    )
    conn.commit()


def dict_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def dict_rows(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def env_flag(name: str, default: str = "") -> str:
    return os.environ.get(name, default)
