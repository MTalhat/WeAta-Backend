from __future__ import annotations

import os
import secrets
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
    conn = sqlite3.connect(DB_PATH, timeout=10.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db() -> None:
    conn = get_conn()
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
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
                pos_y INTEGER NOT NULL DEFAULT 0,
                qr_code TEXT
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
                session_token TEXT NOT NULL,
                owner_alias TEXT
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
                faculty TEXT NOT NULL DEFAULT 'Bilgisayar Mühendisliği',
                code TEXT NOT NULL,
                name TEXT NOT NULL,
                year INTEGER NOT NULL CHECK (year BETWEEN 1 AND 4),
                semester INTEGER NOT NULL CHECK (semester BETWEEN 1 AND 8),
                term TEXT NOT NULL CHECK (term IN ('Fall', 'Spring')),
                credits REAL NOT NULL DEFAULT 3.0,
                instructor TEXT,
                grade TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS seat_watchers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                table_id TEXT NOT NULL REFERENCES tables(id) ON DELETE CASCADE,
                watcher_id TEXT NOT NULL,
                notified INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                UNIQUE(table_id, watcher_id)
            );
            """
        )
        conn.commit()
        _migrate_curriculum_columns(conn)
        _seed_if_empty(conn)
        _seed_curriculum_if_empty(conn)
    finally:
        conn.close()


FACULTIES = [
    "Bilgisayar Mühendisliği",
    "Endüstri Mühendisliği",
    "Yazılım Mühendisliği",
    "Yapay Zeka Mühendisliği",
]


def _migrate_curriculum_columns(conn: sqlite3.Connection) -> None:
    """Safely upgrade existing SQLite DBs without touching Lost & Found or other user data."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(curriculum_courses)").fetchall()}
    if "faculty" not in cols:
        conn.execute("ALTER TABLE curriculum_courses ADD COLUMN faculty TEXT NOT NULL DEFAULT 'Bilgisayar Mühendisliği'")
    if "instructor" not in cols:
        conn.execute("ALTER TABLE curriculum_courses ADD COLUMN instructor TEXT")
    if "grade" not in cols:
        conn.execute("ALTER TABLE curriculum_courses ADD COLUMN grade TEXT")
    sess_cols = {r[1] for r in conn.execute("PRAGMA table_info(table_sessions)").fetchall()}
    if "owner_alias" not in sess_cols:
        conn.execute("ALTER TABLE table_sessions ADD COLUMN owner_alias TEXT")
    tbl_cols = {r[1] for r in conn.execute("PRAGMA table_info(tables)").fetchall()}
    if "qr_code" not in tbl_cols:
        conn.execute("ALTER TABLE tables ADD COLUMN qr_code TEXT")
    for row in conn.execute("SELECT id, qr_code FROM tables").fetchall():
        if not row[1]:
            conn.execute("UPDATE tables SET qr_code=? WHERE id=?", (secrets.token_urlsafe(8), row[0]))
    conn.commit()


REAL_MBM_COURSES = [
    # 1. Yarıyıl (Year 1, Fall)
    ("Bilgisayar Mühendisliği", "FKM123", "Kimya", 1, 1, "Fall", 6.0, "Prof.Dr. Osman Nuri ATA", "AA"),
    ("Bilgisayar Mühendisliği", "MBM101", "Bilgisayar Mühendisliğine Giriş", 1, 1, "Fall", 2.0, "Doç.Dr. Barış ÖZYER", "AA"),
    ("Bilgisayar Mühendisliği", "MBM103", "Programlamaya Giriş", 1, 1, "Fall", 6.0, "Dr. Öğr. Üyesi Esra ÇELİK", "AA"),
    ("Bilgisayar Mühendisliği", "MBM105", "Bilişim Teknolojilerine Giriş", 1, 1, "Fall", 2.0, "Doç.Dr. Ahmet COŞKUNÇAY", "AA"),
    ("Bilgisayar Mühendisliği", "YDZ101", "Yabancı Dil I", 1, 1, "Fall", 2.0, None, "BA"),
    ("Bilgisayar Mühendisliği", "FFZ121", "Fizik I", 1, 1, "Fall", 6.0, "Prof.Dr. Mutlu KUNDAKÇI", "BB"),
    ("Bilgisayar Mühendisliği", "FMT151", "Matematik I", 1, 1, "Fall", 6.0, "Prof.Dr. Halit ORHAN", "BB"),
    # 2. Yarıyıl (Year 1, Spring)
    ("Bilgisayar Mühendisliği", "MBM104", "Nesneye Yönelik Programlama", 1, 2, "Spring", 6.0, "Doç.Dr. Deniz DAL", "BA"),
    ("Bilgisayar Mühendisliği", "YDZ102", "Yabancı Dil II", 1, 2, "Spring", 2.0, None, "BA"),
    ("Bilgisayar Mühendisliği", "FFZ122", "Fizik II", 1, 2, "Spring", 6.0, "Prof.Dr. Mutlu KUNDAKÇI", "CB"),
    ("Bilgisayar Mühendisliği", "FMT162", "Lineer Cebir", 1, 2, "Spring", 5.0, "Doç.Dr. Sait TAŞ", "CB"),
    ("Bilgisayar Mühendisliği", "FMT170", "Ayrık Matematik", 1, 2, "Spring", 5.0, "Doç.Dr. Mesut KARABACAK", "CB"),
    ("Bilgisayar Mühendisliği", "FMT152", "Matematik II", 1, 2, "Spring", 6.0, "Prof.Dr. Halit ORHAN", "CC"),
    # 3. Yarıyıl (Year 2, Fall — Active)
    ("Bilgisayar Mühendisliği", "AIT101", "Atatürk İlkeleri ve İnkılap Tarihi I", 2, 3, "Fall", 2.0, "Prof.Dr. Tolga BAŞAK", None),
    ("Bilgisayar Mühendisliği", "FMT171", "Diferansiyel Denklemler", 2, 3, "Fall", 5.0, "Prof.Dr. Halit ORHAN", None),
    ("Bilgisayar Mühendisliği", "MBM201", "Sayısal Tasarım", 2, 3, "Fall", 6.0, "Dr. Öğr. Üyesi Bilal USANMAZ", None),
    ("Bilgisayar Mühendisliği", "MBM203", "Veri Yapıları ve Algoritmalar", 2, 3, "Fall", 5.0, "Dr. Öğr. Üyesi Esra ÇELİK", None),
    ("Bilgisayar Mühendisliği", "MBM205", "Görsel Programlama", 2, 3, "Fall", 5.0, "Doç.Dr. Gülşah TÜMÜKLÜ ÖZYER", None),
    ("Bilgisayar Mühendisliği", "MBM207", "Programlama Dilleri", 2, 3, "Fall", 5.0, "Doç.Dr. Önder ÇOBAN", None),
    ("Bilgisayar Mühendisliği", "TDZ101", "Türk Dili I", 2, 3, "Fall", 2.0, "Öğr.Gör. Ferit AYYILDIZ", None),
    # 4. Yarıyıl (Year 2, Spring)
    ("Bilgisayar Mühendisliği", "AIT102", "Atatürk İlkeleri ve İnkılap Tarihi II", 2, 4, "Spring", 2.0, None, None),
    ("Bilgisayar Mühendisliği", "FST102", "Olasılık ve İstatistik", 2, 4, "Spring", 4.0, None, None),
    ("Bilgisayar Mühendisliği", "MBM202", "Bilgisayar Organizasyonu ve Tasarımı", 2, 4, "Spring", 5.0, None, None),
    ("Bilgisayar Mühendisliği", "MBM204", "Otomata Teorisi", 2, 4, "Spring", 4.0, None, None),
    ("Bilgisayar Mühendisliği", "MBM206", "Web Programlama", 2, 4, "Spring", 4.0, None, None),
    ("Bilgisayar Mühendisliği", "MBM208", "Elektronik Devreler", 2, 4, "Spring", 5.0, None, None),
    ("Bilgisayar Mühendisliği", "MBM210", "Sinyaller ve Sistemler", 2, 4, "Spring", 4.0, None, None),
    ("Bilgisayar Mühendisliği", "TDZ102", "Türk Dili II", 2, 4, "Spring", 2.0, None, None),
    # 5. Yarıyıl (Year 3, Fall)
    ("Bilgisayar Mühendisliği", "MBM301", "İşletim Sistemleri", 3, 5, "Fall", 5.0, None, None),
    ("Bilgisayar Mühendisliği", "MBM303", "Yazılım Mühendisliği", 3, 5, "Fall", 5.0, None, None),
    ("Bilgisayar Mühendisliği", "MBM305", "Mikrodenetleyiciler", 3, 5, "Fall", 6.0, None, None),
    ("Bilgisayar Mühendisliği", "MBM307", "Veri Tabanı Yönetim Sistemleri", 3, 5, "Fall", 5.0, None, None),
    # 6. Yarıyıl (Year 3, Spring)
    ("Bilgisayar Mühendisliği", "MBM302", "Algoritmaların Tasarım ve Analizi", 3, 6, "Spring", 5.0, None, None),
    ("Bilgisayar Mühendisliği", "MBM304", "Bilgisayar Ağları", 3, 6, "Spring", 6.0, None, None),
    ("Bilgisayar Mühendisliği", "MBM306", "Paralel Programlamaya Giriş", 3, 6, "Spring", 5.0, None, None),
    ("Bilgisayar Mühendisliği", "MBM308", "Kontrol Sistemleri", 3, 6, "Spring", 5.0, None, None),
    # 7. Yarıyıl (Year 4, Fall)
    ("Bilgisayar Mühendisliği", "ISG101", "İş Sağlığı ve Güvenliği I", 4, 7, "Fall", 2.0, None, None),
    ("Bilgisayar Mühendisliği", "MBM401", "Mobil Programlama", 4, 7, "Fall", 6.0, None, None),
    ("Bilgisayar Mühendisliği", "MBM403", "Bilgisayar Grafiği", 4, 7, "Fall", 5.0, None, None),
    ("Bilgisayar Mühendisliği", "MUH106", "Mühendislik Ekonomisine Giriş", 4, 7, "Fall", 3.0, None, None),
    ("Bilgisayar Mühendisliği", "MUH107", "Seçmeli Tasarım I", 4, 7, "Fall", 5.0, None, None),
    # 8. Yarıyıl (Year 4, Spring)
    ("Bilgisayar Mühendisliği", "MBM402", "Bilgisayar Mühendisliği Laboratuvarı", 4, 8, "Spring", 3.0, None, None),
    ("Bilgisayar Mühendisliği", "MBM404", "Bilgisayar Mühendisliği Uygulamaları", 4, 8, "Spring", 6.0, None, None),
    ("Bilgisayar Mühendisliği", "MBM444", "İşletmede Mesleki Eğitim", 4, 8, "Spring", 30.0, None, None),
    ("Bilgisayar Mühendisliği", "MUH108", "Seçmeli Tasarım II", 4, 8, "Spring", 6.0, None, None),
    ("Bilgisayar Mühendisliği", "MUH109", "Staj", 4, 8, "Spring", 6.0, None, None),
]


def _seed_curriculum_if_empty(conn: sqlite3.Connection) -> None:
    prof_count = conn.execute("SELECT COUNT(*) FROM student_profile").fetchone()[0]
    if prof_count == 0:
        conn.execute(
            "INSERT INTO student_profile (id, student_name, major, current_year, current_semester, updated_at) VALUES (1, 'Student', 'Bilgisayar Mühendisliği', 2, 3, ?)",
            (iso_now(),),
        )
    else:
        conn.execute(
            "UPDATE student_profile SET major='Bilgisayar Mühendisliği', current_year=2, current_semester=3 WHERE id=1 AND major='Computer Engineering'"
        )

    has_real_mbm = conn.execute(
        "SELECT COUNT(*) FROM curriculum_courses WHERE code='MBM203' AND faculty='Bilgisayar Mühendisliği'"
    ).fetchone()[0]
    if has_real_mbm == 0:
        # Replace only the earlier synthetic placeholder courses with the real MBM curriculum.
        conn.execute("DELETE FROM curriculum_courses WHERE code IN ('MATH101','PHYS101','CS101','MATH102','PHYS102','CS102','CS201','MATH201','EE201','STAT201','CS202','CS204','CS206','CS301','CS303','CS305','CS302','CS304','CS306','CS401','CS403','CS491','CS402','CS492')")
        conn.executemany(
            """
            INSERT INTO curriculum_courses (faculty, code, name, year, semester, term, credits, instructor, grade, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            [(*c, iso_now()) for c in REAL_MBM_COURSES],
        )
    conn.commit()


def _seed_if_empty(conn: sqlite3.Connection) -> None:
    count = conn.execute("SELECT COUNT(*) FROM tables").fetchone()[0]
    if count > 0:
        return

    # 1. Exact 6 QR desks: 3 Library (strict Pomodoro) + 3 Campus (optional collab)
    tables_seed = [
        ("LIB-01", "Library Desk 1", "Central Library", 2, "library", 1, 1, 20, 30),
        ("LIB-02", "Library Desk 2", "Central Library", 2, "library", 1, 1, 50, 30),
        ("LIB-03", "Library Desk 3", "Central Library", 3, "library", 1, 2, 80, 30),
        ("CMP-01", "Campus Table 1", "Engineering Hall", 1, "campus", 1, 4, 20, 70),
        ("CMP-02", "Campus Table 2", "Student Union", 1, "campus", 1, 4, 50, 70),
        ("CMP-03", "Campus Table 3", "CS Building", 2, "campus", 1, 6, 80, 70),
    ]
    conn.executemany(
        "INSERT INTO tables (id, label, building, floor, zone, has_outlet, capacity, pos_x, pos_y, qr_code) VALUES (?,?,?,?,?,?,?,?,?,?)",
        [(*row, secrets.token_urlsafe(8)) for row in tables_seed],
    )

    # Start clean — no pre-occupied seed sessions so you can test scanning & claiming all 6 desks!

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

    # Finals & study logs start completely empty — 100% real dynamic data from imports & Pomodoro sessions.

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
