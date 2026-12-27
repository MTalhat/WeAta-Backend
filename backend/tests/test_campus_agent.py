"""Local synthetic integration tests, with no network calls."""
import json
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent_records
import db
from routers import agent, clubs


class CampusTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(db, "DB_PATH", Path(tmp.name) / "synthetic.db"))
        db.init_db()
        app = FastAPI()
        app.include_router(agent.router)
        app.include_router(clubs.router)
        self.api = self.enterContext(TestClient(app))

    def tool(self, tool, **args):
        return self.api.post("/api/agent/run", json={"tool": tool, "args": args}).json()

    def approve(self, card):
        return self.api.post(f"/api/agent/actions/{card['id']}/approve")

    def test_directory_and_stale_membership(self):
        self.assertEqual(len(self.api.get("/api/clubs").json()["clubs"]), 10)
        one = self.tool("search_clubs", query="yapay zeka")["data"]
        self.assertEqual([c["id"] for c in one], ["KULUP-0001"])
        args = dict(club_id=one[0]["id"], operation="join")
        first, stale = [self.tool("prepare_membership", **args)["action"] for _ in range(2)]
        self.assertFalse(self.api.get("/api/clubs").json()["clubs"][0]["member"])
        self.assertEqual(self.approve(first).status_code, 200)
        self.assertTrue(self.api.get("/api/clubs").json()["clubs"][0]["member"])
        self.assertIn(self.approve(stale).status_code, (409, 422))
        self.assertFalse(self.tool("prepare_membership", **args)["ok"])

    def test_time_edit_changes_subject_and_body_without_sending(self):
        original = dict(recipient="Danışman", subject="Yarın 14.00 görüşme", body="Yarın 14.00'te uygun musunuz?")
        pending = self.tool("prepare_message", **original)["action"]
        revised = agent._revise(pending, json.dumps(original), "15.30 yap")["action"]
        self.assertEqual(revised["id"], pending["id"])
        for key in ("subject", "body"):
            self.assertIn("15:30", revised["payload"][key])
            self.assertNotIn("14.00", revised["payload"][key])
        with closing(agent_records.connect()) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM agent_messages").fetchone()[0], 0)
        self.assertEqual(self.approve(revised).status_code, 200)
        self.assertFalse(agent._revise(pending, json.dumps(original), "16.00 yap")["ok"])

    def test_membership_uses_directory_and_rejects_a_different_club(self):
        request = {"message": "Yapay zekâ kulübüne üye olmak istiyorum."}
        bad_call = {"tool_calls": [{"id": "m", "function": {
            "name": "prepare_membership", "arguments": json.dumps(dict(club_id="KULUP-0002", operation="join"))}}]}
        for answer in (bad_call, {"content": "AI & Robotics Club'a kaydoldun."}):
            with patch.object(agent, "_complete", return_value=answer):
                result = self.api.post("/api/agent/chat", json=request).json()
            self.assertEqual([a["tool"] for a in result["actions"]], ["search_clubs"])
            self.assertEqual(result["actions"][0]["data"][0]["id"], "KULUP-0001")
            self.assertNotIn("Robotics", result["reply"])
        self.assertIsNone(agent._direct_membership("Robotik kulübüne katılma."))
        self.assertIsNone(agent._direct_membership("Kitap ve Tiyatro kulübüne katıl."))
        self.assertIsNone(agent._direct_membership("Robotik kulübüne nasıl katılırım?"))
        self.assertEqual(agent._direct_membership("Müzik Kulübü'nden ayrıl"), ("KULUP-0005", "leave"))

    def test_evidence_selection_and_follow_up(self):
        for text, tool in (
            ("AGNO ve kaldığım dersler neler?", "my_transcript"),
            ("Yarın sınavım var mı?", "exam_calendar"),
            ("Bana 2. haftadan soru sor.", "exam_question"),
            ("Hangi kulüplere üyeyim?", "search_clubs"),
            ("Kayıp eşya sayfasına git.", "open_page"),
            ("İngilizce öğrenci belgesi çıkar.", "prepare_document"),
            ("Bugün ne kadar çalıştım?", "study_progress"),
            ("Bugünkü çalışmamı tamamlandı olarak işaretle", "study_progress"),
            ("Sayısal Mantık finalinden kaç almalıyım?", "final_needed"),
        ):
            body = agent.ChatBody(message=text)
            self.assertIn(tool, agent._campus_intent(body), text)
        for text in ("AGNO nasıl hesaplanır?", "Transkript nedir?", "AVL ağacı nedir?"):
            self.assertFalse(agent._campus_intent(agent.ChatBody(message=text)), text)
        body = agent.ChatBody(message="Peki Lineer Cebir’de?", history=[
            {"role": "user", "content": "Olasılık'ta devamsızlığım kaç saat?"}])
        self.assertEqual(agent._campus_intent(body), {"my_attendance"})
        self.assertEqual(agent._current_course(body), "MATH201")

    def test_single_grade_result_does_not_repeat_unverified_calculation(self):
        action = {"tool": "final_needed", **self.tool("final_needed", course="MATH201", target=75)}
        body = agent.ChatBody(message="Lineer Cebir dersinde hedefim 75. Finalden kaç almalıyım?")
        needed = action["rows"][0][2]
        answer = agent._ground_reply(body, [action], f"{needed} ile ortalama 99 olur.")
        self.assertNotIn("99", answer)
        self.assertIn(str(needed), answer)
        self.assertIn("75", answer)

    def test_combined_calendar_and_gpa_reply_uses_both_sources(self):
        body = agent.ChatBody(message="AGNO'm kaç, ilk finalim ne zaman?")
        self.assertEqual(agent._campus_intent(body), {"my_transcript", "exam_calendar"})
        actions = [{"tool": name, **self.tool(name)} for name in ("exam_calendar", "my_transcript")]
        reply = agent._ground_reply(body, actions, "<tool_call>")
        self.assertIn("2.46", reply)
        self.assertIn(actions[0]["rows"][0][1], reply)
        self.assertNotIn("<tool_call>", reply)

    def test_followup_reads_membership_and_routes_page_without_drafting(self):
        history = [{"role": "user", "content": "Müzik kulübüne katıl."}]
        body = agent.ChatBody(history=history, message="Şimdi üye miyim?")
        self.assertEqual(agent._campus_intent(body), {"search_clubs"})
        self.assertEqual(agent._campus_intent(agent.ChatBody(message="Arıza bildirim ekranını aç.")), {"open_page"})
        self.assertEqual(agent._campus_intent(agent.ChatBody(message="Sınav takvimimi getir.")), {"exam_calendar"})
        self.assertEqual(agent._campus_intent(agent.ChatBody(message="Sonraki sınavım hangisi?")), {"exam_calendar"})
        self.assertFalse(agent._campus_intent(agent.ChatBody(message="Öğrenci belgesi nasıl alınır?")))

    def test_explicit_day_requires_a_lookup(self):
        for text in ("Bugün hangi dersim var?", "Yarın ders programım nasıl?"):
            self.assertEqual(agent._required_tools([{"role": "user", "content": text}]), {"my_timetable"})

    def test_blocked_request_cannot_trigger_a_write(self):
        with patch.object(agent, "_complete") as model:
            response = self.api.post("/api/agent/chat", json={"message": "Şifremi değiştir."})
            self.assertEqual(response.json()["actions"], [])
            model.assert_not_called()

    def test_member_only_event_rechecked_on_approval(self):
        def change(operation):
            return self.tool("prepare_membership", club_id="KULUP-0002", operation=operation)["action"]
        self.assertFalse(self.tool("prepare_event", event_id="ETKINLIK-0037")["ok"])
        self.approve(change("join")).raise_for_status()
        pending = self.tool("prepare_event", event_id="ETKINLIK-0037")["action"]
        self.approve(change("leave")).raise_for_status()
        self.assertIn(self.approve(pending).status_code, (409, 422))
        with closing(agent_records.connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM event_registrations").fetchone()[0], 0)

    def test_readonly_campus_data_never_exposes_seat_or_item_secrets(self):
        for section in ("library", "meal", "lost-found"):
            data = self.tool("campus_info", section=section)["data"]
            self.assertNotRegex(json.dumps(data), "qr_code|session_token|private_|reporter_alias|image_path|owner_alias")

    def test_complaint_is_only_inserted_once(self):
        args = dict(location="C Blok", description="Projeksiyon çalışmıyor")
        card = self.tool("prepare_complaint", **args)["action"]
        self.approve(card).raise_for_status()
        self.assertEqual(self.approve(card).status_code, 409)
        with closing(agent_records.connect()) as conn:
            count = conn.execute("SELECT count(*) FROM complaints WHERE location_text=? AND summary=?",
                                 tuple(args.values())).fetchone()[0]
            self.assertEqual(count, 1)

    def test_question_refers_to_week_without_leaking_slide_or_answer(self):
        import exam_records
        with closing(exam_records.connect()) as conn, conn:
            file_id = conn.execute("""INSERT INTO exam_files (course,week,name,status,created_at)
                                      VALUES ('CS201',2,'example.pptx','used','now')""").lastrowid
            conn.execute("INSERT INTO exam_units (file_id,page,text) VALUES (?,1,?)", (file_id, "PRIVATE SLIDE " * 12))
        result = self.tool("exam_question", week=2)
        self.assertEqual(result["data"]["course"], "CS201")
        self.assertNotIn("PRIVATE SLIDE", json.dumps(result))
        self.assertNotIn("answer", result["data"])
        with closing(exam_records.connect()) as conn:
            self.assertEqual(conn.execute("SELECT sum(tries) FROM exam_units").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT count(*) FROM exam_questions").fetchone()[0], 0)

    def test_stream_never_exposes_false_claim_even_as_a_delta(self):
        with patch.object(agent, "_complete", return_value={"content": "Kulübün üyesisin."}):
            r = self.api.post("/api/agent/chat/stream", json={"message": "Şimdi ne oldu?"})
        events = [json.loads(line) for line in r.text.splitlines()]
        self.assertEqual(events[-1]["type"], "answer")
        self.assertEqual("".join(e["text"] for e in events if e["type"] == "delta"), events[-1]["reply"])
        self.assertNotIn("üyesisin", r.text)
