"""Run from backend/:  python -m unittest discover -s tests

Uses a temporary database and a scripted model, so no LLM server is needed.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date, timedelta
from itertools import combinations
from pathlib import Path
from random import Random
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402

_tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
db.DB_PATH = Path(_tmp.name) / "test.db"

from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402
from planning import best_course_plan, build_study_schedule, slots_overlap  # noqa: E402
from routers import agent  # noqa: E402


def course(code, credits, day, starts, ends, retake=False):
    return {"code": code, "credits": credits, "day": day, "starts": starts, "ends": ends, "retake": retake}


def call(name, **args):
    return {"content": "", "tool_calls": [{"id": f"c-{name}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


class ScriptedModel:
    def __init__(self, *steps):
        self.steps, self.seen = list(steps), []

    async def __call__(self, messages, tools):
        self.seen.append((list(messages), tools))
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


class PlanningTest(unittest.TestCase):
    def test_finds_the_plan_a_greedy_pick_misses(self):
        plan = best_course_plan([course("A", 6, "Monday", "09:00", "15:00"), course("B", 5, "Monday", "09:00", "12:00"), course("C", 5, "Monday", "12:00", "15:00")], 30)
        self.assertEqual({c["code"] for c in plan}, {"B", "C"})

    def test_retake_beats_more_credits(self):
        plan = best_course_plan([course("A", 9, "Monday", "09:00", "12:00"), course("B", 2, "Monday", "09:00", "12:00", True)], 30)
        self.assertEqual([c["code"] for c in plan], ["B"])

    def test_matches_brute_force(self):
        rnd = Random(7)
        for _ in range(150):
            pool = []
            for i in range(rnd.randint(0, 8)):
                h = rnd.randint(8, 15)
                pool.append(course(f"C{i}", rnd.randint(1, 6), rnd.choice(["Monday", "Tuesday"]), f"{h:02d}:00", f"{h + rnd.randint(1, 3):02d}:00", rnd.random() < 0.3))
            limit = rnd.randint(1, 20)

            def score(s):
                return (sum(c["retake"] for c in s), sum(c["credits"] for c in s), -len({c["day"] for c in s}))
            valid = [s for n in range(len(pool) + 1) for s in combinations(pool, n) if sum(c["credits"] for c in s) <= limit and not any(slots_overlap(a, b) for a, b in combinations(s, 2))]
            self.assertEqual(score(best_course_plan(pool, limit)), max(map(score, valid)))

    def test_schedule_respects_exam_dates_and_daily_time(self):
        today = date(2027, 1, 4)
        exams = [{"id": i, "course": f"C{i}", "exam_day": today + timedelta(days=d), "difficulty": 3, "confidence": c} for i, (d, c) in enumerate([(2, 2), (4, 3), (6, 4), (0, 1), (-3, 1)])]
        for minutes in (25, 49, 50, 125, 600):
            plan = build_study_schedule(exams, today, minutes)
            by_day = {}
            for s in plan:
                self.assertLess(date.fromisoformat(s["day"]), exams[s["final_id"]]["exam_day"])
                self.assertGreater(s["minutes"], 0)
                by_day.setdefault(s["day"], []).append(s)
            self.assertEqual(len(by_day), 6)
            self.assertTrue(all(sum(s["minutes"] for s in day) == minutes for day in by_day.values()))
            for e in exams[:3]:
                eve = (e["exam_day"] - timedelta(days=1)).isoformat()
                self.assertIn(e["id"], [s["final_id"] for s in by_day[eve]])
        self.assertEqual(build_study_schedule(exams[3:], today, 60), [])


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = TestClient(app)
        cls.api = cls.ctx.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.ctx.__exit__(None, None, None)
        _tmp.cleanup()

    def setUp(self):
        conn = agent._connect()
        for t in ("agent_retakes", "agent_course_plan", "agent_study_sessions", "agent_drafts"):
            conn.execute(f"DELETE FROM {t}")
        conn.commit()
        conn.close()

    def chat(self, *steps, message="hi"):
        model = ScriptedModel(*steps)
        with patch.object(agent, "_complete", model):
            return self.api.post("/api/agent/chat", json={"message": message}), model

    def test_course_plan_puts_the_retake_first_and_explains_the_rest(self):
        self.assertEqual(self.api.put("/api/agent/retakes", json={"codes": ["phys102", "MATH101"]}).status_code, 200)
        plan = self.api.post("/api/agent/course-plan", json={}).json()
        self.assertIn("PHYS102", [c["code"] for c in plan["courses"]])
        reasons = {x["code"]: x["reason"] for x in plan["left_out"]}
        self.assertEqual(reasons, {"MATH101": "offered in Fall", "CS204": "overlaps PHYS102"})
        self.assertFalse(plan["applied"])
        monday_free = self.api.post("/api/agent/course-plan", json={"free_day": "Monday"}).json()
        self.assertNotIn("Monday", [c["day"] for c in monday_free["courses"]])
        self.assertEqual(self.api.post("/api/agent/course-plan", json={"free_day": "Someday"}).status_code, 422)

    def test_apply_checks_the_rules_again(self):
        self.api.put("/api/agent/retakes", json={"codes": ["PHYS102"]})
        apply = lambda codes, **kw: self.api.post("/api/agent/course-plan/apply", json={"codes": codes, **kw})  # noqa: E731
        self.assertIn("overlaps", apply(["PHYS102", "CS204"]).json()["detail"])
        self.assertIn("exceed", apply(["CS202", "CS206"], max_credits=5).json()["detail"])
        self.assertIn("Not available", apply(["CS401"]).json()["detail"])
        self.assertEqual(apply(["cs202", "CS202", "CS206"]).json()["total_credits"], 7)

    def test_schedule_keeps_finished_sessions_when_rebuilt(self):
        first = self.api.post("/api/agent/study-schedule", json={"daily_minutes": 100}).json()
        done = first["today"][0]
        self.assertTrue(self.api.patch(f"/api/agent/study-schedule/{done['id']}").json()["today"][0]["done"])
        again = self.api.post("/api/agent/study-schedule", json={"daily_minutes": 50}).json()
        kept = [s for s in again["sessions"] if s["done"]]
        self.assertEqual([(s["id"], s["minutes"]) for s in kept], [(done["id"], done["minutes"])])
        self.assertEqual(self.api.patch("/api/agent/study-schedule/999999").status_code, 422)

    def test_bad_exam_date_is_reported_and_deleting_a_final_removes_its_sessions(self):
        good = self.api.post("/api/study/finals", json={"course": "Temp", "exam_date": (db.utc_now().date() + timedelta(days=9)).isoformat()}).json()["final"]["id"]
        bad = self.api.post("/api/study/finals", json={"course": "Odd", "exam_date": "next week"}).json()["final"]["id"]
        plan = self.api.post("/api/agent/study-schedule", json={}).json()
        self.assertEqual(plan["skipped"], [{"course": "Odd", "reason": "exam date is not YYYY-MM-DD"}])
        self.assertIn(good, [s["final_id"] for s in plan["sessions"]])
        for i in (good, bad):
            self.api.delete(f"/api/study/finals/{i}")
        self.assertNotIn(good, [s["final_id"] for s in self.api.get("/api/agent/study-schedule").json()["sessions"]])

    def test_draft_life_cycle(self):
        text = {"recipient": "Academic advisor", "subject": "Course selection", "body": "Dear Professor, may I visit you this week?"}
        self.assertIn("[Your Name]", self.api.post("/api/agent/drafts", json={**text, "body": "Regards, [Your Name] and thanks"}).json()["detail"])
        draft = self.api.post("/api/agent/drafts", json=text).json()
        self.assertEqual(draft["status"], "draft")
        url = f"/api/agent/drafts/{draft['id']}"
        self.api.put(url, json={**text, "body": "Dear Professor, may I visit you on Friday?"})
        sent = self.api.post(f"{url}/approve").json()
        self.assertEqual((sent["status"], sent["delivered"]), ("approved", False))
        self.assertIn("Friday", sent["body"])
        self.assertEqual(self.api.put(url, json=text).status_code, 422)
        self.assertEqual(self.api.delete(url).status_code, 200)
        self.assertEqual(self.api.delete(url).status_code, 404)

    def test_model_has_no_tool_that_approves_or_applies(self):
        self.assertFalse([n for n in agent.TOOLS if any(w in n for w in ("approve", "apply", "send", "enrol", "delete"))])
        reply, _ = self.chat(call("approve_draft", draft_id=1), {"content": "I cannot send it."})
        self.assertEqual(reply.json()["actions"][0]["result"], {"ok": False, "error": "Unknown tool: approve_draft"})

    def test_chat_runs_tools_and_reports_what_happened(self):
        reply, model = self.chat(call("create_study_schedule", daily_minutes=100), {"content": "Your schedule is ready."})
        body = reply.json()
        self.assertEqual((body["reply"], body["actions"][0]["ok"]), ("Your schedule is ready.", True))
        self.assertNotIn("sessions", body["actions"][0]["result"])
        self.assertTrue(self.api.get("/api/agent/study-schedule").json()["sessions"])
        self.assertEqual(model.seen[1][0][-1]["role"], "tool")

    def test_bad_tool_arguments_go_back_to_the_model(self):
        broken = {"content": "", "tool_calls": [{"id": "x", "function": {"name": "create_study_schedule", "arguments": "{oops"}}]}
        reply, _ = self.chat(call("create_study_schedule", daily_minutes=5), broken, {"content": "Sorry."})
        self.assertEqual([a["ok"] for a in reply.json()["actions"]], [False, False])
        self.assertEqual(self.api.get("/api/agent/study-schedule").json()["sessions"], [])

    def test_chat_stops_after_the_step_limit(self):
        reply, model = self.chat(*[call("academic_overview")] * agent.MAX_STEPS, {"content": "Done."})
        self.assertEqual((reply.json()["reply"], len(model.seen), model.seen[-1][1]), ("Done.", agent.MAX_STEPS + 1, []))

    def test_offline_model_gives_503_and_the_rest_still_works(self):
        reply, _ = self.chat(httpx.ConnectError("refused"))
        self.assertEqual(reply.status_code, 503)
        self.assertEqual(self.api.post("/api/agent/course-plan", json={}).status_code, 200)

    def test_existing_routes_still_answer(self):
        for path in ("/api/study/summary", "/api/curriculum", "/api/lost-found", "/openapi.json"):
            self.assertLess(self.api.get(path).status_code, 500, path)


if __name__ == "__main__":
    unittest.main()
