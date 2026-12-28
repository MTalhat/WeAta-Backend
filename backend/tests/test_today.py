"""The "Today" screen: what it notices, what it prepares and which rules the student set."""
from __future__ import annotations

import unittest
from datetime import timedelta
from unittest.mock import patch

from test_personas import Base

from db import utc_now


class TodayBase(Base):
    def today(self, who="", **params):
        r = self.call(who, "GET", "/api/today", params=params)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def card(self, kind, who="", **params):
        return next((c for c in self.today(who, **params)["cards"] if c["kind"] == kind), None)

    def rule(self, who="", status=200, **body):
        r = self.call(who, "PUT", "/api/today/rules", json=body)
        self.assertEqual(r.status_code, status, r.text)
        return r

    def accept(self, card, who=""):
        return self.call(who, "POST", "/api/today/plan", json={"daily_minutes": card["daily_minutes"], "version": card["version"]})

    def day(self, offset):
        return (utc_now().date() + timedelta(days=offset)).isoformat()

    def courses(self, who="", **params):
        return [c["course"]["code"] for c in self.today(who, **params)["cards"] if c["kind"] == "attendance"]


class NoticeTest(TodayBase):
    def test_exam_facts_come_from_the_records(self):
        exams = {e["course"]: e for e in self.card("plan")["exams"]}
        stat = exams["Probability & Stats"]
        # 41 * 0.4 + 56 * 0.6 = 50
        self.assertEqual((stat["days_left"], stat["midterm"], stat["needed"]), (3, 41, 56))
        # Already passed: the exam is there to raise the grade, so nothing is "needed to pass".
        self.assertEqual((exams["Calc II"]["raising"], exams["Calc II"]["needed"]), ("CB", None))
        self.assertNotIn("Digital Logic", exams, "8 days away, outside the default week")

    def test_unreachable_final_is_not_a_number_above_100(self):
        self.today()
        self.sql("UPDATE agent_progress SET midterm=0 WHERE code='STAT201'")
        with patch("agent_records.PASS_MARK", 70):
            stat = next(e for e in self.card("plan")["exams"] if e["course"] == "Probability & Stats")
        self.assertEqual((stat["needed"], stat["reachable"]), (None, False))

    def test_attendance_lists_the_tightest_course_first(self):
        cards = [c for c in self.today()["cards"] if c["kind"] == "attendance"]
        self.assertEqual([(c["course"]["code"], c["hours_left"]) for c in cards], [("EE201", 1), ("STAT201", 3)])
        self.assertEqual((cards[0]["day"], cards[0]["starts"]), ("Wednesday", "13:00"))

    def test_looking_writes_nothing_and_needs_no_model(self):
        with patch("httpx.AsyncClient.send", side_effect=AssertionError("model called")):
            self.today()
            self.today(daily_minutes=90)
        self.assertEqual(self.sql("SELECT count(*) FROM agent_actions"), [(0,)])
        self.assertEqual(self.sql("SELECT count(*) FROM agent_sessions"), [(0,)])
        self.assertEqual(self.sql("SELECT count(*) FROM today_rules"), [(0,)])

    def test_no_exams_and_no_risk_leaves_an_empty_day(self):
        self.today()
        self.sql("DELETE FROM finals")
        self.sql("UPDATE agent_progress SET absent_hours=0")
        self.assertEqual(self.today()["cards"], [])

    def test_exam_today_is_listed_but_a_past_one_is_not(self):
        self.today()
        self.sql("UPDATE finals SET exam_date=? WHERE course='Calc II'", self.day(0))
        self.sql("UPDATE finals SET exam_date=? WHERE course='Data Structures'", self.day(-1))
        exams = {e["course"]: e["days_left"] for e in self.card("plan")["exams"]}
        self.assertEqual(exams["Calc II"], 0)
        self.assertNotIn("Data Structures", exams)

    def test_exam_card_shows_only_today_and_tomorrow(self):
        self.assertIsNone(self.card("exam"))
        self.sql("UPDATE finals SET exam_date=? WHERE course='Calc II'", self.day(1))
        exam = self.card("exam")
        self.assertEqual((exam["course"], exam["time"], exam["days_left"]), ("Calc II", "09:30", 1))
        self.rule(kind="hide", card=exam["id"])
        self.assertIsNone(self.card("exam"))

    def test_broken_exam_date_is_reported_not_fatal(self):
        self.today()
        self.sql("UPDATE finals SET exam_date='soon' WHERE course='Calc II'")
        self.assertEqual(self.today()["skipped"], ["Calc II"])


class PlanTest(TodayBase):
    def test_one_approval_saves_exactly_the_shown_plan(self):
        card = self.card("plan")
        r = self.accept(card)
        self.assertEqual((r.status_code, r.json()["status"]), (200, "done"), r.text)
        self.assertEqual(r.json()["details"], card["details"])
        self.assertIsNone(self.card("plan"), "a saved plan must not be offered again")
        sessions = self.card("sessions")["sessions"]
        self.assertEqual({s["day"] for s in sessions}, {self.day(0)})
        self.assertEqual(sum(s["minutes"] for s in sessions), 150)

    def test_changed_plan_is_not_saved(self):
        card = self.card("plan")
        self.sql("UPDATE finals SET exam_date=? WHERE course='Calc II'", self.day(5))
        self.assertEqual(self.accept(card).status_code, 409)
        self.assertEqual(self.sql("SELECT count(*) FROM agent_sessions"), [(0,)])
        self.assertEqual(self.sql("SELECT count(*) FROM agent_actions WHERE status='pending'"), [(0,)])

    def test_second_click_does_not_save_twice(self):
        card = self.card("plan")
        self.accept(card)
        before = self.sql("SELECT id FROM agent_sessions")
        self.assertEqual(self.accept(card).status_code, 409)
        self.assertEqual(self.sql("SELECT id FROM agent_sessions"), before)

    def test_edited_daily_time_is_saved_and_remembered_as_a_visible_rule(self):
        card = self.card("plan", daily_minutes=60)
        self.assertEqual(card["daily_minutes"], 60)
        self.accept(card)
        self.assertEqual(sum(s["minutes"] for s in self.card("sessions")["sessions"]), 60)
        self.assertEqual([(r["kind"], r["value"]) for r in self.today()["rules"]], [("daily_minutes", 60)])

    def test_keeping_the_suggested_time_adds_no_rule(self):
        self.accept(self.card("plan"))
        self.assertEqual(self.today()["rules"], [])

    def test_finished_session_leaves_the_card(self):
        self.accept(self.card("plan"))
        first, *rest = self.card("sessions")["sessions"]
        r = self.call("", "POST", f"/api/today/sessions/{first['id']}/done")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([s["id"] for s in self.card("sessions")["sessions"]], [s["id"] for s in rest])
        self.assertIsNone(self.card("plan"))

    def test_missed_session_brings_a_new_plan(self):
        self.accept(self.card("plan"))
        missed = self.card("sessions")["sessions"][0]
        self.sql("UPDATE agent_sessions SET day=? WHERE id=?", self.day(-1), missed["id"])
        card = self.card("plan")
        self.assertEqual(card["missed"], 1)
        self.assertEqual(self.accept(card).status_code, 200)
        self.assertIsNone(self.card("plan"))

    def test_waiting_chat_card_survives_looking(self):
        waiting = self.tool("", "prepare_study_schedule")["action"]
        self.today()
        self.assertEqual(self.sql("SELECT status FROM agent_actions WHERE id=?", waiting["id"]), [("pending",)])


class RuleTest(TodayBase):
    def test_attendance_limit_follows_the_student(self):
        self.rule(kind="attendance_hours", value=1)
        self.assertEqual(self.courses(), ["EE201"])

    def test_exam_window_follows_the_student(self):
        self.rule(kind="exam_days", value=3)
        self.assertEqual([e["course"] for e in self.card("plan")["exams"]], ["Calc II", "Probability & Stats"])
        self.rule(kind="exam_days", value=1)
        self.assertIsNone(self.card("plan"))

    def test_hidden_card_stays_away_until_the_rule_is_deleted(self):
        self.rule(kind="hide", card="attendance:EE201")
        self.assertEqual(self.courses(), ["STAT201"])
        rule = self.today()["rules"][0]
        self.assertEqual((rule["kind"], rule["card"], rule["course"]["name"]), ("hide", "attendance:EE201", "Digital Logic"))
        self.assertEqual(self.call("", "DELETE", f"/api/today/rules/{rule['id']}").status_code, 200)
        self.assertEqual(self.courses(), ["EE201", "STAT201"])

    def test_same_rule_is_replaced_not_stacked(self):
        self.rule(kind="attendance_hours", value=1)
        self.rule(kind="attendance_hours", value=2)
        self.assertEqual([r["value"] for r in self.today()["rules"]], [2])

    def test_nonsense_rules_are_refused(self):
        for body in ({"kind": "attendance_hours"}, {"kind": "attendance_hours", "value": -1}, {"kind": "exam_days", "value": 400},
                     {"kind": "daily_minutes", "value": 5}, {"kind": "hide"}, {"kind": "hide", "card": "attendance:NOPE1"},
                     {"kind": "hide", "card": "x"}, {"kind": "other", "value": 1}):
            with self.subTest(body):
                self.rule(status=422, **body)

    def test_students_do_not_share_rules_or_plans(self):
        self.rule("Çığ", kind="hide", card="attendance:EE201")
        self.accept(self.card("plan", "Çığ"), "Çığ")
        other = self.today("Öykü")
        self.assertEqual(other["rules"], [])
        self.assertIn("plan", [c["kind"] for c in other["cards"]])
        mine = self.today("Çığ")["rules"][0]["id"]
        self.assertEqual(self.call("Öykü", "DELETE", f"/api/today/rules/{mine}").status_code, 404)
        session = self.card("sessions", "Çığ")["sessions"][0]["id"]
        self.assertGreaterEqual(self.call("Öykü", "POST", f"/api/today/sessions/{session}/done").status_code, 400)


if __name__ == "__main__":
    unittest.main()
