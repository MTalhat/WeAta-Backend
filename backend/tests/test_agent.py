"""Run from backend/:  python -m unittest discover -s tests

Uses a temporary database and a scripted model, so no LLM server is needed.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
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

import agent_records as records  # noqa: E402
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
    def test_model_selects_tools_and_recovery_requires_a_call(self):
        schemas = agent.tool_schemas()
        for question in ("Bugünkü Physics II çalışmamı bitirdim, işaretle.", "Finalden kaç almalıyım?",
                         "İlk finalim ne zaman?", "Finale kaç gün kaldı?"):
            messages = [{"role": "user", "content": question}]
            normal = agent.completion_payload(messages, schemas)
            self.assertEqual(normal["tool_choice"], "required")
            self.assertEqual({t["function"]["name"] for t in normal["tools"]}, {*agent.TOOLS, "conversation"})
            self.assertNotIn("tools", agent.completion_payload(messages, []))
            retry = agent.completion_payload(messages + [{"role": "system", "content": "Retry"}], schemas)
            self.assertEqual(retry["tool_choice"], "required")
            self.assertEqual({t["function"]["name"] for t in retry["tools"]}, set(agent.TOOLS))

    def test_actions_must_declare_intent_and_cannot_self_approve(self):
        for tool in agent.tool_schemas():
            name = tool["function"]["name"]
            params = tool["function"]["parameters"]
            if name.startswith("prepare_"):
                self.assertIn("intent", params["required"])
            self.assertNotIn("approve", params["properties"])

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
        conn = records.connect()
        for t in ("agent_registration", "agent_sessions", "agent_messages", "agent_documents", "agent_actions"):
            conn.execute(f"DELETE FROM {t}")
        conn.commit()
        conn.close()

    def run_tool(self, tool, **args):
        return self.api.post("/api/agent/run", json={"tool": tool, "args": args}).json()

    def prepare(self, tool, **args):
        result = self.run_tool(tool, **args)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["action"]["status"], "pending")
        return result["action"]

    def decide(self, action, what="approve"):
        return self.api.post(f"/api/agent/actions/{action['id']}/{what}")

    def count(self, table):
        conn = records.connect()
        try:
            return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        finally:
            conn.close()

    def chat(self, *steps, message="hi", language="tr"):
        model = ScriptedModel(*steps)
        with patch.object(agent, "_complete", model):
            return self.api.post("/api/agent/chat", json={"message": message, "language": language}), model

    MESSAGE = {"recipient": "Academic advisor", "subject": "Course selection", "body": "Dear Professor, may I visit you this week?"}

    # --- looking things up ---

    def test_lookups_answer_at_once(self):
        week = self.run_tool("my_timetable")
        self.assertEqual([r[0] for r in week["rows"]], ["Monday", "Tuesday", "Wednesday", "Thursday"])
        self.assertEqual(self.run_tool("my_timetable", day="Friday")["note"], "No classes.")
        self.assertEqual(len(self.run_tool("my_grades", course="data structures")["rows"]), 1)
        self.assertIn("EE201, STAT201", self.run_tool("my_attendance")["note"])
        self.assertTrue(self.run_tool("exam_calendar")["rows"])
        self.assertEqual(self.count("agent_actions"), 0)

    def test_transcript_and_gpa(self):
        everything = self.run_tool("my_transcript")
        # 3.0*4 + 2.0*4 + 4.0*4 + 2.5*4 + 0*4 + 3.5*3 = 56.5 over 23 credits
        self.assertEqual(everything["note"], "GPA 2.46. To retake: PHYS102.")
        self.assertEqual(self.run_tool("my_transcript", course="CS101")["rows"], [[1, "CS101 Intro to Programming", 4, "AA"]])

    def test_final_needed(self):
        need = lambda **a: self.run_tool("final_needed", **a)["rows"][0][2]  # noqa: E731
        self.assertEqual(need(course="CS201"), 45)  # 42 by the maths, but 45 is the minimum
        self.assertEqual(need(course="STAT201", target=70), 90)
        self.assertEqual(need(course="STAT201", target=95), "not reachable")

    def test_unclear_course_is_not_guessed(self):
        self.assertIn("Several courses match", self.run_tool("my_transcript", course="Calc")["error"])
        self.assertIn("No course matches", self.run_tool("my_grades", course="Chemistry")["error"])

    def test_course_suggestion_cannot_replace_or_create_a_registration(self):
        old = self.prepare("prepare_registration")
        plan = self.run_tool("suggest_registration", free_day="Monday")
        self.assertTrue(plan["ok"])
        self.assertEqual({r[0] for r in plan["rows"]}, {"PHYS102", "CS206"})
        self.assertEqual(self.count("agent_actions"), 1)
        self.assertEqual(self.count("agent_registration"), 0)
        self.assertEqual(self.decide(old).status_code, 200)

    def test_invalid_exam_date_is_reported_and_never_scheduled(self):
        conn = records.connect()
        try:
            exam = conn.execute("SELECT * FROM finals LIMIT 1").fetchone()
            conn.execute("UPDATE finals SET exam_date='2027-02-31' WHERE id=?", (exam["id"],))
            conn.commit()
            calendar = self.run_tool("exam_calendar")
            self.assertNotIn(exam["course"], [r[2] for r in calendar["rows"]])
            self.assertEqual(calendar["skipped"], [exam["course"]])
            result = self.run_tool("prepare_study_schedule")
            self.assertEqual(result["skipped"], calendar["skipped"])
            self.assertIn(exam["course"], result["action"]["details"]["Skipped"])
            self.assertEqual(self.decide(result["action"]).json()["result"]["skipped"], calendar["skipped"])
            self.assertFalse(conn.execute("SELECT 1 FROM agent_sessions WHERE final_id=?", (exam["id"],)).fetchone())
        finally:
            conn.execute("UPDATE finals SET exam_date=? WHERE id=?", (exam["exam_date"], exam["id"]))
            conn.commit()
            conn.close()

    # --- approval ---

    def test_nothing_is_finished_before_approval(self):
        self.prepare("prepare_registration")
        self.prepare("prepare_study_schedule")
        self.prepare("prepare_document", kind="student_certificate")
        self.prepare("prepare_message", **self.MESSAGE)
        for table in ("agent_registration", "agent_sessions", "agent_documents", "agent_messages"):
            self.assertEqual(self.count(table), 0, table)

    def test_cancelled_action_cannot_be_approved(self):
        action = self.prepare("prepare_message", **self.MESSAGE)
        self.assertEqual(self.decide(action, "cancel").json()["status"], "cancelled")
        self.assertEqual(self.decide(action).status_code, 409)
        self.assertEqual(self.count("agent_messages"), 0)
        self.assertEqual(self.api.post("/api/agent/actions/nope/approve").status_code, 404)

    def test_double_click_runs_once(self):
        action = self.prepare("prepare_message", **self.MESSAGE)
        with ThreadPoolExecutor(6) as pool:
            codes = sorted(r.status_code for r in pool.map(lambda _: self.decide(action), range(6)))
        self.assertEqual(codes, [200] + [409] * 5)
        self.assertEqual(self.count("agent_messages"), 1)

    def test_registration_puts_the_retake_first(self):
        action = self.prepare("prepare_registration")
        self.assertTrue(any("PHYS102" in c and "(retake)" in c for c in action["details"]["Courses"]))
        self.assertEqual(action["details"]["Left out"], ["CS204: overlaps PHYS102"])
        self.assertIn("PHYS102", self.decide(action).json()["result"]["message"])
        self.assertEqual(self.count("agent_registration"), 3)

    def test_new_registration_replaces_the_waiting_one(self):
        old = self.prepare("prepare_registration")
        new = self.prepare("prepare_registration", free_day="Monday")
        self.assertFalse(any("Monday" in c for c in new["details"]["Courses"]))
        self.assertEqual(self.decide(old).status_code, 409)
        self.assertEqual(self.decide(new).status_code, 200)

    def test_rules_are_checked_again_on_approval(self):
        action = self.prepare("prepare_study_schedule", course="Calc II")
        conn = records.connect()
        saved = [tuple(r) for r in conn.execute("SELECT * FROM finals")]
        conn.execute("DELETE FROM finals")
        conn.commit()
        try:
            self.assertEqual(self.decide(action).status_code, 422)
            self.assertEqual(self.api.get("/api/agent/actions").json()["actions"][0]["status"], "pending")
        finally:
            conn.executemany(f"INSERT INTO finals VALUES ({','.join('?' * len(saved[0]))})", saved)
            conn.commit()
            conn.close()

    def test_changed_plan_needs_a_new_card(self):
        self.decide(self.prepare("prepare_registration", free_day="Monday"))
        waiting = [self.prepare("prepare_registration"), self.prepare("prepare_study_schedule", daily_minutes=60)]
        tomorrow = agent.utc_now() + timedelta(days=1)
        conn = records.connect()
        try:
            before = [tuple(r) for r in conn.execute("SELECT * FROM agent_registration")]
            conn.execute("UPDATE agent_timetable SET day='Monday' WHERE code='CS206'")
            conn.commit()
            with patch.object(agent, "utc_now", lambda: tomorrow):
                for action in waiting:
                    response = self.decide(action)
                    self.assertEqual(response.status_code, 422)
                    self.assertIn("Ask for a new one", response.json()["detail"])
            self.assertEqual([tuple(r) for r in conn.execute("SELECT * FROM agent_registration")], before)
            self.assertEqual(self.count("agent_sessions"), 0)
        finally:
            conn.execute("UPDATE agent_timetable SET day='Thursday' WHERE code='CS206'")
            conn.commit()
            conn.close()

    def test_one_course_plan_keeps_the_other_courses(self):
        def others():
            conn = records.connect()
            try:
                return [tuple(r) for r in conn.execute("SELECT * FROM agent_sessions WHERE course<>'Calc II' ORDER BY id")]
            finally:
                conn.close()
        self.decide(self.prepare("prepare_study_schedule"))
        before = others()
        action = self.prepare("prepare_study_schedule", course="Calc II", daily_minutes=50)
        self.assertEqual(set(action["details"]["Also kept, on top of this daily time"]), {r[2] for r in before})
        self.assertEqual(self.decide(action).status_code, 200)
        self.assertEqual(others(), before)

    # --- errands ---

    def test_study_schedule_has_topics_and_keeps_finished_sessions(self):
        self.decide(self.prepare("prepare_study_schedule", daily_minutes=100))
        today = self.run_tool("study_progress")["rows"]
        self.assertEqual(sum(r[3] for r in today), 100)
        self.assertNotIn("Course notes", [r[2] for r in today])
        change = self.prepare("prepare_session_done", session_id=today[0][0])
        self.assertEqual(self.run_tool("study_progress")["rows"][0][4], "no")
        self.assertEqual(self.decide(change).status_code, 200)
        self.assertEqual(self.run_tool("study_progress")["rows"][0][4], "yes")
        self.decide(self.prepare("prepare_study_schedule", daily_minutes=50))
        self.assertIn([*today[0][:4], "yes"], self.run_tool("study_progress")["rows"])
        self.assertFalse(self.run_tool("prepare_session_done", session_id=999999)["ok"])

    def test_model_cannot_mark_study_done_without_a_click(self):
        self.decide(self.prepare("prepare_study_schedule"))
        session_id = self.run_tool("study_progress")["rows"][0][0]
        self.assertFalse(self.run_tool("set_session_done", session_id=session_id)["ok"])
        change = self.prepare("prepare_session_done", session_id=session_id)
        self.decide(change, "cancel")
        self.assertEqual(self.run_tool("study_progress")["rows"][0][4], "no")

    def test_documents_are_marked_as_samples_and_escaped(self):
        self.api.put("/api/curriculum/profile", json={"student_name": "<script>x</script>", "current_year": 2, "current_semester": 3})
        try:
            for kind, extra, expected in (("student_certificate", {}, "Öğrenci Belgesi"), ("transcript", {"language": "en"}, "GPA: 2.46"), ("course_result", {"course": "CS101"}, "Intro to Programming")):
                page = self.api.get(self.decide(self.prepare("prepare_document", kind=kind, **extra)).json()["result"]["url"])
                self.assertIn(expected, page.text)
                self.assertRegex(page.text, "ÖRNEKTİR|SAMPLE")
                self.assertNotIn("<script>", page.text)
        finally:
            self.api.put("/api/curriculum/profile", json={"student_name": "Student", "current_year": 2, "current_semester": 3})
        self.assertIn("Which course", self.run_tool("prepare_document", kind="course_result")["error"])
        self.assertEqual(self.api.get("/api/agent/documents/guess").status_code, 404)

    def test_message_can_be_corrected_before_approval(self):
        self.assertIn("[Your Name]", self.run_tool("prepare_message", **{**self.MESSAGE, "body": "Regards, [Your Name] and thanks"})["error"])
        action = self.prepare("prepare_message", **self.MESSAGE)
        edited = {**self.MESSAGE, "body": "Dear Professor, may I visit you on Friday?"}
        url = f"/api/agent/actions/{action['id']}/message"
        self.assertEqual(self.api.put(url, json=edited).json()["details"]["Message"], edited["body"])
        self.assertFalse(self.decide(action).json()["result"]["delivered"])
        conn = records.connect()
        self.assertEqual(conn.execute("SELECT body FROM agent_messages").fetchone()[0], edited["body"])
        conn.close()
        self.assertEqual(self.api.put(url, json=edited).status_code, 409)

    # --- chat ---

    def test_pending_status_comes_from_db_even_on_the_next_turn(self):
        reply, _ = self.chat(call("prepare_message", **self.MESSAGE), {"content": "Gönderdim, aldım ve kaydettim."}, message="Danışmanıma mesaj yaz.")
        for text in (reply.json()["reply"], self.chat({"content": "Evet, gönderdim."}, message="Gönderdin mi?")[0].json()["reply"]):
            self.assertIn("onay", text.lower())
            self.assertNotRegex(text.lower(), "gönderdim|aldım|kaydettim")
        self.assertEqual(self.count("agent_messages"), 0)
        self.decide(reply.json()["actions"][0]["action"])
        status, _ = self.chat({"content": "Evet, teslim edildi."}, message="Gönderdin mi?")
        self.assertIn("gönderilmedi", status.json()["reply"].lower())

    def test_waiting_card_does_not_hide_answers_to_other_questions(self):
        self.prepare("prepare_document", kind="transcript")
        for question, steps, answer in [
            ("AGNO'm kaç?", [call("my_transcript")], "AGNO'n 2.46."),
            ("Harcımı kayıtlı kartımdan öde.", [], "Ödeme yapamam."),
            ("Merhaba, neler yapabilirsin?", [], "Notlarına bakabilirim."),
        ]:
            reply, _ = self.chat(*steps, {"content": answer}, message=question)
            self.assertEqual(reply.json()["reply"], answer)

    def test_waiting_card_still_blocks_false_completion_claims(self):
        self.prepare("prepare_document", kind="transcript")
        for question, steps, claim in [
            ("Onaylıyorum, devam et.", [], "Belgeni teslim edildi olarak kaydettim."),
            ("AGNO'm kaç?", [call("my_transcript")], "AGNO'n 2.46, belgeni de aldım."),
        ]:
            text = self.chat(*steps, {"content": claim}, message=question)[0].json()["reply"]
            self.assertIn("Belge talebi hazır, onayını bekliyor.", text)
            self.assertNotRegex(text, "teslim edildi|kaydettim|aldım")
        self.assertEqual(self.count("agent_documents"), 0)

    def test_waiting_claim_is_kept_with_the_real_card_status(self):
        self.prepare("prepare_document", kind="transcript")
        reply, _ = self.chat(call("my_transcript"), {"content": "AGNO'n 2.46. Mesajın onayını bekliyor."}, message="AGNO'm kaç?")
        self.assertIn("2.46", reply.json()["reply"])
        self.assertIn("Belge talebi hazır, onayını bekliyor.", reply.json()["reply"])

    def test_mixed_turn_keeps_read_results_and_reports_failure(self):
        response, _ = self.chat(call("prepare_document", kind="transcript"),
                                call("prepare_message", subject="missing body"), call("my_grades"),
                                {"content": "Sent and issued."}, message="Get a transcript, send a message and show grades.", language="en")
        data = response.json()
        self.assertTrue(data["actions"][-1]["rows"])
        self.assertIn("approval", data["reply"])
        self.assertIn("failed", data["reply"].lower())
        self.assertNotIn("issued", data["reply"])

    def test_model_disconnect_after_prepare_preserves_card(self):
        reply, _ = self.chat(call("prepare_message", **self.MESSAGE), httpx.ReadTimeout("lost"), language="en")
        self.assertEqual(reply.status_code, 200)
        self.assertIn("approval", reply.json()["reply"])
        self.assertEqual(reply.json()["actions"][0]["action"]["status"], "pending")

    def test_english_document_still_gets_a_turkish_approval_prompt(self):
        response, _ = self.chat(call("prepare_document", kind="transcript", language="en"),
                                {"content": "Belgeni aldım."}, message="İngilizce transkript talep et.")
        self.assertIn("onay", response.json()["reply"])
        self.assertNotIn("aldım", response.json()["reply"])

    def test_unsupported_completion_claim_gets_one_chance_to_use_tools(self):
        self.decide(self.prepare("prepare_study_schedule"))
        row = self.run_tool("study_progress")["rows"][0]
        question = f"Bugünkü {row[1]} çalışmamı bitirdim, işaretle."
        false_claim = {"content": f"{row[1]} oturumu tamamlandı olarak işaretlendi."}
        response, model = self.chat(false_claim, call("study_progress"),
                                    call("prepare_session_done", session_id=row[0]), {"content": "İşaretledim."},
                                    message=question)
        data = response.json()
        self.assertEqual([a["tool"] for a in data["actions"]], ["study_progress", "prepare_session_done"])
        self.assertIn("onay", data["reply"])
        self.assertNotIn("işaretlendi", data["reply"])
        self.assertNotIn(false_claim["content"], str(model.seen[1]))
        self.assertEqual(self.run_tool("study_progress")["rows"][0][4], "no")

    def test_done_claims_are_caught_by_ending_and_honest_answers_pass(self):
        for claim in ("Mesajı hocana ilettik.", "Transkriptin oluşturuldu.", "Kaydın tamamlanmıştır.", "Harcını ödedim.",
                      "Mesajın danışmanına ulaştı.", "Dersleri ekledim.", "Mesajınız iletilmiş.", "I paid your fee."):
            self.assertRegex(claim, agent._DONE_CLAIM)
        for honest in ("E-posta gönderilmedi.", "Mesajı gönderemedim.", "Harç ödeyemem.", "Mesaj henüz iletilmemiştir.",
                       "Bu, gönderildiği anlamına gelmez.", "Devamsızlık sınırına ulaştın.", "Fees must be paid at the office."):
            self.assertNotRegex(honest, agent._DONE_CLAIM)

    def test_second_ungrounded_claim_is_blocked(self):
        response, model = self.chat({"content": "Gönderdim."}, {"content": "Teslim edildi."}, message="Danışmanıma gönder.")
        self.assertEqual(len(model.seen), 2)
        self.assertNotRegex(response.json()["reply"], "Gönderdim|Teslim edildi")
        self.assertEqual(self.count("agent_messages"), 0)

    def test_all_invalid_dates_cannot_replace_a_saved_schedule(self):
        self.decide(self.prepare("prepare_study_schedule"))
        before = self.count("agent_sessions")
        pending = self.prepare("prepare_study_schedule")
        conn = records.connect()
        dates = conn.execute("SELECT exam_date, id FROM finals").fetchall()
        try:
            conn.execute("UPDATE finals SET exam_date='not a date'")
            conn.commit()
            result = self.run_tool("prepare_study_schedule")
            self.assertFalse(result["ok"])
            self.assertEqual(len(result["skipped"]), len(dates))
            self.assertEqual(self.decide(pending).status_code, 422)
            self.assertEqual(self.count("agent_sessions"), before)
        finally:
            conn.executemany("UPDATE finals SET exam_date=? WHERE id=?", dates)
            conn.commit()
            conn.close()

    def test_model_cannot_approve_and_never_sees_the_action_id(self):
        self.assertFalse([n for n in agent.TOOLS if any(w in n for w in ("approve", "confirm", "send", "issue"))])
        reply, model = self.chat(call("prepare_message", **self.MESSAGE), {"content": "It is ready for your approval."})
        action = reply.json()["actions"][0]["action"]
        self.assertEqual(action["status"], "pending")
        tool_text = model.seen[1][0][-1]["content"]
        self.assertIn("not done yet", tool_text)
        self.assertNotIn(action["id"], tool_text)
        reply, _ = self.chat(call("approve", action_id=action["id"]), {"content": "I cannot."})
        self.assertEqual(reply.json()["actions"][0]["error"], "Unknown tool: approve")
        self.assertEqual(self.count("agent_messages"), 0)

    def test_several_errands_in_one_message(self):
        reply, _ = self.chat(call("prepare_document", kind="transcript"), call("prepare_study_schedule"), {"content": "Two things are waiting."})
        self.assertEqual([a["action"]["kind"] for a in reply.json()["actions"]], ["document", "study_schedule"])

    def test_bad_tool_arguments_go_back_to_the_model(self):
        broken = {"content": "", "tool_calls": [{"id": "x", "function": {"name": "prepare_study_schedule", "arguments": "{oops"}}]}
        reply, _ = self.chat(call("prepare_study_schedule", daily_minutes=5), broken, {"content": "Sorry."})
        self.assertEqual([a["ok"] for a in reply.json()["actions"]], [False, False])
        self.assertEqual(self.count("agent_actions"), 0)

    def test_chat_stops_after_the_step_limit(self):
        reply, model = self.chat(*[call("my_grades")] * agent.MAX_STEPS, {"content": "Done."})
        self.assertEqual((reply.json()["reply"], len(model.seen), model.seen[-1][1]), ("Done.", agent.MAX_STEPS + 1, []))

    def test_offline_model_gives_503_and_buttons_still_work(self):
        reply, _ = self.chat(httpx.ConnectError("refused"))
        self.assertEqual(reply.status_code, 503)
        self.assertTrue(self.run_tool("my_timetable")["ok"])

    def test_existing_routes_still_answer(self):
        for path in ("/api/study/summary", "/api/curriculum", "/api/lost-found", "/openapi.json"):
            self.assertLess(self.api.get(path).status_code, 500, path)

    def test_campus_info_hours_and_complaints(self):
        hours = self.run_tool("campus_info", section="hours")
        self.assertTrue(hours["ok"], hours)
        self.assertEqual(hours["columns"], ["Yer", "Saatler", "Konum", "Not"])
        self.assertTrue(any("Central Library" in row[0] for row in hours["rows"]), hours["rows"])

        complaints = self.run_tool("campus_info", section="complaints")
        self.assertTrue(complaints["ok"], complaints)
        self.assertEqual(complaints["columns"], ["Başlık", "Kategori", "Önem", "Bina", "Konum", "Rapor", "Durum"])
        self.assertTrue(len(complaints["rows"]) >= 1, complaints["rows"])

    def test_dedupe_reply_collapses_repeated_paragraphs_and_tail(self):
        looped = (
            "İyiyim, teşekkür ederim!\n\n"
            "Bugünlerde neler yapıyorsun, sınav hazırlıklarıyla mı uğraşıyorsun?\n\n"
            "Bugünlerde neler yapıyorsun, sınav hazırlıklarıyla mı uğraşıyorsun?\n\n"
            "Bugünlerde neler yapıyorsun, sınav"
        )
        self.assertEqual(
            agent._dedupe_reply(looped),
            "İyiyim, teşekkür ederim!\n\nBugünlerde neler yapıyorsun, sınav hazırlıklarıyla mı uğraşıyorsun?",
        )
        self.assertEqual(
            agent._dedupe_reply("Satır bir.\nSatır iki.\nSatır iki.\nSatır i"),
            "Satır bir.\nSatır iki.",
        )


if __name__ == "__main__":
    unittest.main()
