"""Findings of the 27 December end-to-end test: records per student and wrong topics in the plan."""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import agent_records  # noqa: E402
import club_records  # noqa: E402
import db  # noqa: E402
import exam_records  # noqa: E402
import persona  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402
from routers import agent  # noqa: E402

CLUB = {"club_id": "KULUP-0003", "operation": "join"}
MAIL = {"recipient": "Danışman", "subject": "Görüşme", "body": "Merhaba, yarın görüşebilir miyiz?"}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "personas.db"
        self.enterContext(patch.object(db, "DB_PATH", self.path))
        db.init_db()
        self.api = TestClient(app)

    def call(self, who, method, url, **kwargs):
        headers = {"X-User-Id": quote(who)} if who else {}
        return self.api.request(method, url, headers=headers, **kwargs)

    def tool(self, who, name, **args):
        return self.call(who, "POST", "/api/agent/run", json={"tool": name, "args": args}).json()

    def decide(self, who, card, what="approve"):
        return self.call(who, "POST", f"/api/agent/actions/{card['id']}/{what}")

    def done(self, who, name, **args):
        r = self.decide(who, self.tool(who, name, **args)["action"])
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def sql(self, query, *values):
        with closing(agent_records.connect()) as conn:
            rows = [tuple(r) for r in conn.execute(query, values)]
            conn.commit()
            return rows

    def wrong_answer(self, who, topic="Circular queues", course="CS201"):
        self.assertEqual(self.call(who, "POST", f"/api/exam-prep/courses/{course}/sample").status_code, 200)
        with closing(exam_records.connect()) as conn, conn:
            file_id = conn.execute("SELECT max(id) FROM exam_files WHERE status='used'").fetchone()[0]
            q = conn.execute("""INSERT INTO exam_questions (file_id,page,topic,question,options,answer,explanation,quote,created_at)
                                VALUES (?,1,?,'Which one?','["a","b","c","d"]',0,'','','')""", (file_id, topic)).lastrowid
        r = self.call(who, "POST", f"/api/exam-prep/questions/{q}/answer", json={"choice": 1})
        self.assertFalse(r.json()["correct"])
        return q


class PersonaTest(Base):
    def directory(self, who):
        d = self.call(who, "GET", "/api/clubs").json()
        return {c["id"] for c in d["clubs"] if c["member"]}, {e["id"] for e in d["events"] if e["registered"]}

    def test_membership_and_event_belong_to_one_student(self):
        # The event list is fixed, so keep the clock before its last date.
        self.enterContext(patch.object(club_records, "utc_now", lambda: datetime(2026, 12, 27, 18, tzinfo=timezone.utc)))
        event = next(e for e in self.call("Çığ", "GET", "/api/clubs").json()["events"] if not e["needs_member"])["id"]
        self.done("Çığ", "prepare_membership", **CLUB)
        self.done("Çığ", "prepare_event", event_id=event)
        self.assertEqual(self.directory("Çığ"), ({CLUB["club_id"]}, {event}))
        self.assertEqual(self.directory("Öykü"), (set(), set()))
        self.assertEqual(self.directory(""), (set(), set()))
        # The second student can do the same, and leaving touches only their own record.
        self.done("Öykü", "prepare_membership", **CLUB)
        self.done("Öykü", "prepare_event", event_id=event)
        self.done("Öykü", "prepare_membership", **{**CLUB, "operation": "leave"})
        self.assertEqual(self.directory("Çığ"), ({CLUB["club_id"]}, {event}))
        self.assertEqual(self.directory("Öykü"), (set(), {event}))

    def test_same_name_is_the_same_student(self):
        self.done("Çığ", "prepare_membership", **CLUB)
        self.assertEqual(self.directory("  çığ ")[0], {CLUB["club_id"]})

    def test_turkish_capitals_and_long_names(self):
        for first, same in (("IŞIL", "ışıl"), ("İpek", "ipek"), ("Irmak", "ırmak")):
            self.done(first, "prepare_membership", **CLUB)
            self.assertEqual(self.directory(same)[0], {CLUB["club_id"]}, first)
        card = self.tool("a" * 80 + "x", "prepare_message", **MAIL)["action"]
        self.assertEqual(self.decide("a" * 80 + "y", card).status_code, 404)

    def test_named_cards_are_reported_even_when_they_are_old(self):
        first = self.done("Çığ", "prepare_message", **MAIL)
        foreign = self.tool("Öykü", "prepare_message", **MAIL)["action"]
        for _ in range(51):
            self.decide("Çığ", self.tool("Çığ", "prepare_message", **MAIL)["action"], "cancel")
        get = lambda q: {a["id"]: a["status"] for a in self.call("Çığ", "GET", f"/api/agent/actions{q}").json()["actions"]}  # noqa: E731
        self.assertNotIn(first["id"], get(""))
        found = get(f"?ids={first['id']},{foreign['id']},nope")
        self.assertEqual(found[first["id"]], "done")
        self.assertNotIn(foreign["id"], found)

    def test_cards_cannot_be_seen_or_decided_by_another_student(self):
        card = self.tool("Çığ", "prepare_message", **MAIL)["action"]
        self.assertEqual(self.call("Öykü", "GET", "/api/agent/actions").json()["actions"], [])
        for what in ("approve", "cancel"):
            self.assertEqual(self.decide("Öykü", card, what).status_code, 404)
        self.assertIn(self.call("Öykü", "PUT", f"/api/agent/actions/{card['id']}/message", json=MAIL).status_code, (404, 409))
        mine = self.call("Çığ", "GET", "/api/agent/actions").json()["actions"]
        self.assertEqual([(a["id"], a["status"]) for a in mine], [(card["id"], "pending")])

    def test_chat_status_ignores_other_students_cards(self):
        self.tool("Çığ", "prepare_message", **MAIL)

        async def model(messages, tools):
            return {"content": "Onay kartı hazır, onayını bekliyor."}
        with patch.object(agent, "_complete", model):
            reply = self.call("Öykü", "POST", "/api/agent/chat", json={"message": "Şu an durum ne?"}).json()["reply"]
            stream = self.call("Öykü", "POST", "/api/agent/chat/stream", json={"message": "Şu an durum ne?"}).text
        self.assertNotIn("Mesaj taslağı", reply)
        self.assertNotIn("Mesaj taslağı", stream)

    def test_model_context_and_history_never_include_another_student(self):
        self.done("Ali", "prepare_membership", **CLUB)
        self.tool("Ali", "prepare_message", **{**MAIL, "body": "Ali'nin gizli burs konusu var, görüşelim."})
        self.assertEqual(self.tool("Ayşe", "search_clubs")["changes"], [])
        self.assertEqual(len(self.tool("Ali", "search_clubs")["changes"]), 1)
        seen = []

        async def model(messages, tools):
            seen.append(str(messages))
            return {"content": "Merhaba."}
        with patch.object(agent, "_complete", model):
            for who in ("Ayşe", "Ali"):
                self.call(who, "POST", "/api/agent/chat", json={"message": "Bekleyen işim var mı?"})
        self.assertNotIn("gizli burs", seen[0])
        self.assertIn("gizli burs", seen[-1])

    def test_changing_the_club_leaves_another_students_card_alone(self):
        ali = self.tool("Ali", "prepare_membership", **CLUB)["action"]
        with closing(agent_records.connect()) as conn:
            token = persona._student.set(persona.normal("Ayşe"))
            try:
                r = agent.prepare_membership(conn, agent.MembershipArgs(club_id="KULUP-0004", operation="join"), previous=dict(CLUB))
            finally:
                persona._student.reset(token)
        self.assertEqual(r["superseded"], [])
        self.assertEqual(self.decide("Ali", ali).status_code, 200)

    def test_last_message_status_is_the_students_own(self):
        self.done("Ali", "prepare_message", **MAIL)
        status = {}
        for who in ("Ali", "Ayşe"):
            token = persona._student.set(persona.normal(who))
            try:
                status[who] = agent._last_status()
            finally:
                persona._student.reset(token)
        self.assertIn("demo kutusuna kaydedildi", status["Ali"])
        self.assertNotIn("kaydedildi", status["Ayşe"])

    def test_streamed_chat_writes_for_the_student_who_asked(self):
        steps = [{"content": "", "tool_calls": [{"id": "1", "function": {"name": "prepare_complaint",
                  "arguments": '{"location": "D Blok", "description": "Lamba yanmıyor"}'}}]}, {"content": "Kart hazır."}]

        async def model(messages, tools):
            return steps.pop(0)
        with patch.object(agent, "_complete", model):
            self.call("Çığ", "POST", "/api/agent/chat/stream", json={"message": "D Blok lambası bozuk, bildir."})
        self.assertEqual(len(self.call("Çığ", "GET", "/api/agent/actions").json()["actions"]), 1)
        self.assertEqual(self.call("Öykü", "GET", "/api/agent/actions").json()["actions"], [])

    def test_plans_and_registration_are_separate(self):
        self.done("Çığ", "prepare_study_schedule")
        self.done("Çığ", "prepare_registration")
        before = self.sql("SELECT * FROM agent_sessions WHERE student=? ORDER BY id", persona.normal("Çığ"))
        self.assertTrue(before)
        self.assertEqual(self.tool("Öykü", "study_progress")["note"], "No study schedule yet.")
        self.assertFalse(self.tool("Öykü", "prepare_session_done", session_id=before[0][0])["ok"])
        self.done("Öykü", "prepare_study_schedule", daily_minutes=60)
        self.done("Öykü", "prepare_registration")
        self.assertEqual(self.sql("SELECT * FROM agent_sessions WHERE student=? ORDER BY id", persona.normal("Çığ")), before)
        self.assertEqual(self.sql("SELECT count(DISTINCT student) FROM agent_registration"), [(2,)])

    def test_exam_files_and_answers_are_separate(self):
        q = self.wrong_answer("Çığ")
        base = "/api/exam-prep/courses/CS201"
        self.assertEqual(self.call("Çığ", "GET", base).json()["weak_topics"], ["Circular queues"])
        other = self.call("Öykü", "GET", base).json()
        self.assertEqual((other["weeks"], other["weak_topics"], other["answered"]), ([], [], 0))
        self.assertEqual(self.call("Öykü", "POST", f"/api/exam-prep/questions/{q}/answer", json={"choice": 0}).status_code, 404)
        self.assertEqual(self.call("Öykü", "POST", f"/api/exam-prep/questions/{q}/flag").status_code, 404)
        file_id = self.call("Çığ", "GET", base).json()["weeks"][0]["files"][0]["id"]
        self.assertEqual(self.call("Öykü", "DELETE", f"/api/exam-prep/files/{file_id}").status_code, 404)
        self.assertTrue(self.tool("Öykü", "exam_question", week=1)["data"].get("upload"))
        self.assertTrue(self.call("Öykü", "POST", f"{base}/sample").json()["weeks"])
        self.assertNotIn("Topics you got wrong", self.tool("Öykü", "prepare_study_schedule")["action"]["details"])

    def test_pending_cards_are_listed_even_behind_many_newer_ones(self):
        first = self.tool("Çığ", "prepare_message", **MAIL)["action"]
        for _ in range(55):
            self.decide("Çığ", self.tool("Çığ", "prepare_message", **MAIL)["action"], "cancel")
        self.assertIn(first["id"], [a["id"] for a in self.call("Çığ", "GET", "/api/agent/actions").json()["actions"]])

    def test_a_database_from_the_previous_version_keeps_its_records(self):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.executescript("""
                CREATE TABLE club_memberships (club_id TEXT PRIMARY KEY, joined_at TEXT NOT NULL);
                CREATE TABLE event_registrations (event_id TEXT PRIMARY KEY, registered_at TEXT NOT NULL);
                CREATE TABLE agent_registration (code TEXT PRIMARY KEY, semester INTEGER NOT NULL, registered_at TEXT NOT NULL);
                CREATE TABLE agent_sessions (id INTEGER PRIMARY KEY AUTOINCREMENT,
                    final_id INTEGER NOT NULL REFERENCES finals(id) ON DELETE CASCADE,
                    course TEXT NOT NULL, topic TEXT NOT NULL, day TEXT NOT NULL, minutes INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE agent_messages (id INTEGER PRIMARY KEY AUTOINCREMENT, recipient TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL, approved_at TEXT NOT NULL);
                CREATE TABLE agent_actions (id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, details TEXT NOT NULL, payload TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'cancelled')), result TEXT, created_at TEXT NOT NULL);
                CREATE TABLE exam_files (id INTEGER PRIMARY KEY AUTOINCREMENT, course TEXT NOT NULL, week INTEGER NOT NULL, name TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('used', 'skipped')), reason TEXT NOT NULL DEFAULT '',
                    fingerprint TEXT, pages INTEGER NOT NULL DEFAULT 0, thin_pages INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
                INSERT INTO club_memberships VALUES ('KULUP-0003', 'x');
                INSERT INTO finals (id, course, exam_date, exam_time, difficulty, confidence, location, notes, created_at)
                    VALUES (77, 'Physics II', '2099-01-01', '10:00', 3, 3, '', '', 'x');
                INSERT INTO agent_sessions (id, final_id, course, topic, day, minutes) VALUES (9, 77, 'Physics II', 't', '2098-12-31', 50);
                DELETE FROM agent_sessions;
                INSERT INTO agent_messages (recipient, subject, body, approved_at) VALUES ('a', 'b', 'c', 'd');
                INSERT INTO agent_actions (id, kind, title, details, payload, created_at) VALUES ('old', 'message', 't', '{}', '{}', 'x');
                INSERT INTO exam_files (course, week, name, status, created_at) VALUES ('CS201', 1, 'old.pdf', 'used', 'x');
            """)
        for _ in range(2):  # the second start must not migrate again
            self.assertEqual(self.directory("")[0], {"KULUP-0003"})
            self.assertEqual(self.directory("Çığ")[0], set())
            self.assertEqual([a["id"] for a in self.call("", "GET", "/api/agent/actions").json()["actions"]], ["old"])
            self.assertEqual(len(self.call("", "GET", "/api/exam-prep/courses/CS201").json()["weeks"]), 1)
            self.assertEqual(self.call("Çığ", "GET", "/api/exam-prep/courses/CS201").json()["weeks"], [])
        self.assertEqual(self.sql("SELECT count(*) FROM agent_messages"), [(1,)])
        self.assertEqual(self.sql("SELECT name FROM sqlite_master WHERE name LIKE '%_old'"), [])
        # An old card may still name session 9. That number must never go to another session.
        self.done("", "prepare_study_schedule")
        self.assertGreater(self.sql("SELECT min(id) FROM agent_sessions")[0][0], 9)
        self.done("Çığ", "prepare_membership", **CLUB)
        self.done("Çığ", "prepare_study_schedule")


class WrongTopicPlanTest(Base):
    def finals(self, *rows):
        self.sql("SELECT 1")  # seeds the demo calendar first
        self.sql("DELETE FROM finals")
        for course, days in rows:
            day = (db.utc_now().date() + timedelta(days=days)).isoformat()
            self.sql("""INSERT INTO finals (course, exam_date, exam_time, difficulty, confidence, location, notes, created_at)
                        VALUES (?,?,'10:00',3,3,'','','x')""", course, day)

    def test_final_saved_under_the_study_tabs_name_still_gets_the_topic(self):
        for name in ("MBM203 Veri Yapıları ve Algoritmalar", "CS201 Data Structures", "Veri Yapıları"):
            with self.subTest(name=name):
                self.setUp()
                self.finals((name, 5), ("Fizik II", 9))
                self.wrong_answer("Çığ")
                details = self.tool("Çığ", "prepare_study_schedule")["action"]["details"]
                self.assertEqual(details["Topics you got wrong"], [f"{name}: Circular queues"])
                self.assertNotIn("No final in the calendar", details)

    def test_department_course_reaches_the_plan_with_or_without_a_final(self):
        # Exam prep also accepts the department's own courses, which the sample catalogue does not know.
        name = "MBM203 Veri Yapıları ve Algoritmalar"
        for finals in ((), ((name, 5),), (("Veri Yapıları", 5),), (("Data Structures", 5),)):
            with self.subTest(finals=finals):
                self.setUp()
                self.finals(*finals)
                self.wrong_answer("Çığ", course="CS201")
                self.sql("UPDATE exam_files SET course='MBM203'")
                self.assertEqual(self.call("Çığ", "GET", "/api/exam-prep/courses/MBM203").json()["weak_topics"], ["Circular queues"])
                details = self.tool("Çığ", "prepare_study_schedule")["action"]["details"]
                self.assertEqual(details["Topics you got wrong"], [f"{finals[0][0] if finals else name}: Circular queues"])
                self.assertEqual("No final in the calendar" in details, not finals)

    def test_turkish_physics_finds_the_only_physics_course_and_asks_when_there_are_two(self):
        one = [{"code": "PHYS102", "name": "Physics II"}, {"code": "CS201", "name": "Data Structures"}]
        self.assertEqual(agent_records.find_course(one, "Fizik")["code"], "PHYS102")
        with self.assertRaisesRegex(ValueError, "Several courses match"):
            agent_records.find_course([*one, {"code": "PHYS101", "name": "Physics I"}], "fizik")

    def test_similar_course_names_do_not_match(self):
        self.finals(("Physics II", 5), ("Fizik II", 6))
        course = {"code": "PHYS101", "name": "Physics I"}
        self.assertFalse(any(agent_records.is_course(t, course) for t in ("Physics II", "Fizik II", "PHYS1011", "")))
        self.assertTrue(all(agent_records.is_course(t, course) for t in ("Physics I", "Fizik I", "PHYS101 Fizik")))

    def test_topic_without_a_final_comes_first_and_is_saved(self):
        self.finals(("Lineer Cebir", 6), ("Calc II", 8))
        self.wrong_answer("Çığ")
        card = self.tool("Çığ", "prepare_study_schedule")["action"]
        self.assertIn("CS201 Data Structures", card["details"]["First sessions"][0])
        self.assertIn("Circular queues", card["details"]["First sessions"][0])
        self.assertEqual(card["details"]["Topics you got wrong"], ["CS201 Data Structures: Circular queues"])
        self.assertEqual(card["details"]["No final in the calendar"], ["CS201 Data Structures"])
        for _ in range(2):  # saving again must replace the review, not repeat it
            self.done("Çığ", "prepare_study_schedule")
            rows = self.sql("SELECT day, final_id, topic FROM agent_sessions WHERE course='CS201 Data Structures'")
            self.assertEqual(rows, [(db.utc_now().date().isoformat(), None, "Review: Circular queues")])
        self.assertEqual(set(self.sql("SELECT sum(minutes) FROM agent_sessions GROUP BY day")), {(150,)})
        self.done("Çığ", "prepare_study_schedule", course="CS201")
        self.assertEqual(len(self.sql("SELECT 1 FROM agent_sessions WHERE course='CS201 Data Structures'")), 1)
        self.assertTrue(self.sql("SELECT 1 FROM agent_sessions WHERE course='Calc II'"))

    def test_topic_is_planned_even_with_an_empty_calendar(self):
        self.finals()
        self.assertFalse(self.tool("Çığ", "prepare_study_schedule")["ok"])
        self.wrong_answer("Çığ")
        self.assertIn("Circular queues", self.tool("Çığ", "prepare_study_schedule")["action"]["details"]["First sessions"][0])

    def test_review_never_takes_the_last_day_before_an_exam(self):
        self.finals(("Calc II", 1), ("Lineer Cebir", 1), ("Fizik II", 5))
        self.wrong_answer("Çığ")
        self.done("Çığ", "prepare_study_schedule")
        today, tomorrow = [(db.utc_now().date() + timedelta(days=d)).isoformat() for d in (0, 1)]
        self.assertEqual({c for c, in self.sql("SELECT course FROM agent_sessions WHERE day=?", today)}, {"Calc II", "Lineer Cebir"})
        self.assertIn(("CS201 Data Structures",), self.sql("SELECT course FROM agent_sessions WHERE day=?", tomorrow))

    def sessions(self, course="CS201 Data Structures"):
        return self.sql("SELECT day, topic, minutes, done FROM agent_sessions WHERE course=? ORDER BY day, id", course)

    def finish(self, who, course):
        self.done(who, "prepare_session_done", session_id=self.sql("SELECT id FROM agent_sessions WHERE course=? AND done=0 ORDER BY day", course)[0][0])

    def day(self, n):
        return (db.utc_now().date() + timedelta(days=n)).isoformat()

    def test_new_wrong_topic_is_saved_after_todays_review_is_finished(self):
        self.finals()
        self.wrong_answer("Çığ", "AVL")
        self.done("Çığ", "prepare_study_schedule")
        self.finish("Çığ", "CS201 Data Structures")
        self.assertFalse(self.tool("Çığ", "prepare_study_schedule")["ok"], "the finished topic is not planned twice on one day")
        self.wrong_answer("Çığ", "BFS")
        card = self.done("Çığ", "prepare_study_schedule")
        self.assertEqual(self.sessions(), [(self.day(0), "Review: AVL", 150, 1), (self.day(1), "Review: BFS", 150, 0)])
        self.assertIn("1 sessions", card["result"]["message"])
        self.assertEqual(len(card["details"]["First sessions"]), 1)

    def test_one_course_plan_repeats_a_review_only_once(self):
        self.finals(("Calc II", 1), ("Lineer Cebir", 1))
        self.wrong_answer("Çığ")
        self.done("Çığ", "prepare_study_schedule", course="CS201")
        self.assertEqual(self.sessions(), [(self.day(0), "Review: Circular queues", 150, 0)])

    def test_one_course_plan_finds_the_final_under_its_other_name(self):
        self.finals(("MBM203 Veri Yapıları ve Algoritmalar", 3), ("Calc II", 5))
        for name in ("CS201", "Data Structures", "Veri Yapıları", "MBM203"):
            self.assertEqual(list(self.tool("Çığ", "prepare_study_schedule", course=name)["action"]["details"]["Total per course"]),
                             ["MBM203 Veri Yapıları ve Algoritmalar: 450 min"], name)
        self.assertFalse(self.tool("Çığ", "prepare_study_schedule", course="Kimya")["ok"])

    def test_one_course_plan_replaces_the_same_course_under_another_name(self):
        self.finals(("Calc II", 6))
        self.wrong_answer("Çığ")
        self.done("Çığ", "prepare_study_schedule")
        calc = self.sessions("Calc II")
        self.sql("""INSERT INTO finals (course, exam_date, exam_time, difficulty, confidence, location, notes, created_at)
                    VALUES ('Data Structures',?,'10:00',3,3,'','','x')""", self.day(3))
        card = self.done("Çığ", "prepare_study_schedule", course="Data Structures")
        self.assertEqual(card["details"]["Also kept, on top of this daily time"], ["Calc II"])
        self.assertEqual(self.sessions(), [])
        self.assertEqual(len(self.sessions("Data Structures")), 3)
        self.assertEqual(self.sessions("Calc II"), calc)

    def test_finished_sessions_use_up_the_day(self):
        self.finals(("Calc II", 4))
        self.done("Çığ", "prepare_study_schedule", daily_minutes=25)
        self.finish("Çığ", "Calc II")
        self.wrong_answer("Çığ")
        self.done("Çığ", "prepare_study_schedule", daily_minutes=25)
        self.assertEqual({m for m, in self.sql("SELECT sum(minutes) FROM agent_sessions GROUP BY day")}, {25})
        self.assertEqual(self.sessions(), [(self.day(1), "Review: Circular queues", 25, 0)])
        # Half a day finished leaves the other half.
        self.done("Öykü", "prepare_study_schedule", daily_minutes=60)
        self.finish("Öykü", "Calc II")
        self.done("Öykü", "prepare_study_schedule", daily_minutes=100)
        self.assertLessEqual(max(m for m, in self.sql("SELECT sum(minutes) FROM agent_sessions WHERE student=? GROUP BY day", persona.normal("Öykü"))), 100)

    def test_card_names_an_exam_that_does_not_fit(self):
        self.finals(("Kimya", 1), ("Calc II", 1))
        details = self.tool("Çığ", "prepare_study_schedule", daily_minutes=25)["action"]["details"]
        self.assertEqual(len(details["Total per course"]), 1)
        self.assertEqual(len(details["No time left for"]), 1)
        self.assertNotIn("No time left for", self.tool("Çığ", "prepare_study_schedule")["action"]["details"])

    def test_every_wrong_topic_is_named_when_there_is_one_session(self):
        self.finals(("Data Structures", 1))
        for topic in ("AVL", "BFS", "DFS"):
            self.wrong_answer("Çığ", topic)
        self.done("Çığ", "prepare_study_schedule")
        self.assertEqual(self.sessions("Data Structures")[0][1], "Full review, start with DFS, BFS, AVL")

    def test_wrong_topics_are_read_once_per_plan(self):
        self.finals(("Calc II", 4), ("Fizik II", 5), ("Lineer Cebir", 6))
        self.wrong_answer("Çığ")
        with patch.object(exam_records, "wrong_questions", wraps=exam_records.wrong_questions) as read:
            self.tool("Çığ", "prepare_study_schedule")
        self.assertLessEqual(read.call_count, 2)

    def test_a_course_is_not_mistaken_for_one_with_a_longer_name(self):
        same = agent_records.same_course
        for a, b in (("CS204 Algorithms", "CS310 Advanced Algorithms"), ("Calc I", "Calc II"), ("MBM205", "MBM203"),
                     ("CS204 Algorithms", "MBM203 Veri Yapıları ve Algoritmalar"), ("Veri Yapıları Laboratuvarı", "Veri Yapıları")):
            self.assertFalse(same(a, b), (a, b))
        for a, b in (("MBM203", "CS201"), ("cs 201", "CS201 Data Structures"), ("MBM203 Veri Yapıları ve Algoritmalar", "Veri Yapıları"),
                     ("Data Structures", "veri yapıları"), ("MBM999 Kimya", "MBM999")):
            self.assertTrue(same(a, b), (a, b))
        self.finals(("CS310 Advanced Algorithms", 4), ("CS204 Algorithms", 6))
        self.done("Çığ", "prepare_study_schedule")
        other = self.sessions("CS310 Advanced Algorithms")
        self.assertTrue(other)
        self.done("Çığ", "prepare_study_schedule", course="CS204")
        self.assertEqual(self.sessions("CS310 Advanced Algorithms"), other)

    def test_review_happens_once_when_tomorrows_exam_is_already_studied(self):
        self.finals(("Calc II", 1), ("Lineer Cebir", 4))
        self.done("Çığ", "prepare_study_schedule", daily_minutes=100)
        self.finish("Çığ", "Calc II")
        self.wrong_answer("Çığ")
        self.done("Çığ", "prepare_study_schedule", daily_minutes=100)
        self.assertEqual(self.sessions(), [(self.day(0), "Review: Circular queues", 50, 0)])

    def test_two_codes_of_one_course_share_a_review(self):
        self.finals()
        self.wrong_answer("Çığ", "AVL")
        self.sql("UPDATE exam_files SET course='MBM203'")
        self.wrong_answer("Çığ", "BFS")
        page = lambda code: self.call("Çığ", "GET", f"/api/exam-prep/courses/{code}").json()  # noqa: E731
        self.assertEqual((page("CS201")["weak_topics"], page("MBM203")["weak_topics"]), (["BFS"], ["AVL"]))
        for args in ({}, {"course": "CS201"}, {"course": "MBM203"}):
            card = self.done("Çığ", "prepare_study_schedule", **args)
            topics = self.sql("SELECT topic FROM agent_sessions")
            self.assertEqual(len(topics), 1, args)
            for topic in ("AVL", "BFS"):
                self.assertIn(topic, topics[0][0])
                self.assertIn(topic, " ".join(card["details"]["Topics you got wrong"]))

    def test_replacing_a_long_plan_is_quick(self):
        self.finals(("Kimya", 90), ("Biyoloji", 90))
        self.done("Çığ", "prepare_study_schedule")
        start = time.perf_counter()
        self.done("Çığ", "prepare_study_schedule", course="Kimya")
        self.assertLess(time.perf_counter() - start, 2)

    def test_removed_final_takes_its_sessions_with_it(self):
        self.finals(("Calc II", 4))
        self.done("Çığ", "prepare_study_schedule")
        self.sql("DELETE FROM finals")
        self.assertEqual(self.sql("SELECT * FROM agent_sessions"), [])


if __name__ == "__main__":
    unittest.main()
