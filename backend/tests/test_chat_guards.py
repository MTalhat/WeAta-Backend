"""Chat regressions on invented data. Exercise the same routes the UI calls."""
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
from routers import agent


def call(name, **args):
    return {"tool_calls": [{"id": "step", "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)}}]}


class ChatGuards(unittest.TestCase):
    DRAFT = dict(recipient="Danışman", subject="Ders seçimi", body="Yarın 14:00'te görüşebilir miyiz?")

    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, "DB_PATH", Path(root) / "demo.db"))
        db.init_db()
        app = FastAPI()
        app.include_router(agent.router)
        self.api = self.enterContext(TestClient(app))

    def chat(self, question, *steps):
        with patch.object(agent, "_complete", side_effect=steps):
            r = self.api.post("/api/agent/chat", json={"message": question})
        r.raise_for_status()
        return r.json()

    def test_past_messages_and_opt_out_do_not_request_a_draft(self):
        for q in ("Danışmanıma yazdığın mesaj gönderildi mi?",
                  "Hocaya gönderdiğim mesajda ne yazıyordu?",
                  "Danışmanıma mesaj yazmak istemiyorum, vazgeçtim",
                  "Hocama mesaj yazma.", "Danışmanıma yaz, yok vazgeçtim.",
                  "Hocama mesaj göndermek istemiyorum."):
            with self.subTest(q=q):
                messages = [{"role": "user", "content": q}]
                self.assertNotIn("prepare_message", agent._required_tools(messages))
                result = self.chat(q, call("prepare_message", **self.DRAFT), {"content": "Yeni taslak yok."})
                self.assertFalse(any(a.get("action") for a in result["actions"]))
        with closing(agent_records.connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM agent_actions").fetchone()[0], 0)

    def test_draft_request_is_still_grounded_even_if_delivery_is_declined(self):
        for q in ("Danışmanıma yaz, yarın görüşmek istiyorum.",
                  "Hocama bir mesaj yazar mısın?",
                  "Danışmanıma mesaj hazırla. Gönderme, önce ben bakacağım.",
                  "Hocaya mesaj at.", "Danışmana ders seçimi konulu bir mesaj gönder."):
            with self.subTest(q=q):
                self.assertEqual(agent._required_tools([{"role": "user", "content": q}]), {"prepare_message"})

    def test_no_message_for_non_message_requests_about_a_teacher(self):
        for q in ("Hocanın anlattığı algoritmayı Python ile yaz.", "Danışmanlık dersi için çalışma planı hazırla."):
            with self.subTest(q=q):
                self.assertNotIn("prepare_message", agent._required_tools([{"role": "user", "content": q}]))

    def test_time_left_is_not_attendance(self):
        for q, tool, answer in (
            ("İlk finalime kaç saat kaldı?", "exam_calendar", "İlk finaline 42 saat kaldı."),
            ("Bugün çalışmam için kaç saat kaldı?", "study_progress", "Bugün için 2 saat kaldı."),
        ):
            with self.subTest(q=q):
                self.assertEqual(agent._campus_intent(agent.ChatBody(message=q)), {tool})
                data = self.chat(q, call(tool), {"content": answer})
                self.assertTrue(data["actions"][0]["ok"])
                self.assertEqual(data["reply"], answer)

    def test_attendance_still_needs_evidence(self):
        q = "Olasılık dersinde kaç saat devamsızlık hakkım kaldı?"
        self.assertIn("doğrulayamadım", self.chat(q, {"content": "21 saat."})["reply"])
        self.assertIn("3 saat", self.chat(q, call("my_attendance"), {"content": "21 saat."})["reply"])

    def test_follow_up_uses_the_new_course_and_fresh_attendance(self):
        history = [{"role": "user", "content": "Olasılık dersinde devamsızlığım kaç saat?"}]
        with patch.object(agent, "_complete", side_effect=[call("my_attendance"), {"content": "50 saat."}]):
            data = self.api.post("/api/agent/chat", json={"message": "Peki Lineer Cebir'de?", "history": history}).json()
        self.assertIn("MATH201", data["reply"])
        self.assertIn("9 saat", data["reply"])
        self.assertNotIn("50 saat", data["reply"])

    def test_no_document_draft_for_information_or_negative_requests(self):
        for text in ("Öğrenci belgesi nereden alınır?", "Transkript için belge hazırlama.",
                     "İngilizce öğrenci belgesi istemiyorum.", "Öğrenci belgesi ücretli mi?"):
            with self.subTest(text=text):
                self.assertNotIn("prepare_document", agent._campus_intent(agent.ChatBody(message=text)))

    def test_an_explicit_document_or_schedule_request_is_distinct_from_advice(self):
        for text, tool in (("Türkçe öğrenci belgesi talep et.", "prepare_document"),
                           ("Bana bir ders planı öner, henüz ekleme.", "suggest_registration"),
                           ("Finaller için günde iki saatlik çalışma planı hazırla.", "prepare_study_schedule")):
            with self.subTest(text=text):
                self.assertEqual(agent._campus_intent(agent.ChatBody(message=text)), {tool})
        self.assertFalse(agent._campus_intent(agent.ChatBody(message="Çalışma planı hazırlama.")))

    def test_message_retry_only_hides_the_resolved_error(self):
        # Place a real blank in the body, not the optional signature stripped on input.
        bad = call("prepare_message", **{**self.DRAFT, "body": "Merhaba [Adınız], yarın görüşebilir miyiz?"})
        for more in ([], [call("prepare_document", kind="unknown")]):
            with self.subTest(mixed=bool(more)):
                data = self.chat("Danışmanıma mesaj yaz.", bad, *more, call("prepare_message", **self.DRAFT),
                                 {"content": "Tamam."})
                self.assertEqual([a["ok"] for a in data["actions"] if a["tool"] == "prepare_message"], [False, True])
                self.assertNotIn("[Adınız]", data["reply"])
                self.assertIn("onayını bekliyor", data["reply"])
                self.assertEqual(data["reply"].count("İşlem başarısız"), len(more))
                if more:
                    self.assertIn(data["actions"][1]["error"], data["reply"])
        failure = self.chat("Danışmanıma mesaj yaz.", bad, {"content": "Tamam."})
        self.assertIn("[Adınız]", failure["reply"])

    def test_unverified_personal_claims_are_not_part_of_a_lesson(self):
        for claim in ("Sen bu dersten 94 aldın.", "Vize notun 72, finalden 80 alırsın.",
                      "Muhtemelen bu konuyu kendi sınavında göreceksin.",
                      "Your GPA is 3.85.", "Senin AGNO'n 3.85.", "CS201'den BB almışsın.",
                      "Sen muhtemelen bu konuda zorlanıyorsun."):
            with self.subTest(claim=claim):
                answer = "Kuyruk FIFO ilkesini kullanır. " + claim + " İlk giren ilk çıkar."
                reply = self.chat("Kuyruk hangi ilkeyle çalışır?", {"content": answer})["reply"]
                self.assertEqual(reply.strip(), "Kuyruk FIFO ilkesini kullanır. İlk giren ilk çıkar.")
        safe = ("Veri yapıları dersinde AVL örneği yaygındır. 3 düğümlü bir ağaç düşünebilirsin. "
                "Bir öğrencinin notu örnek veri olabilir.")
        self.assertEqual(self.chat("AVL ağacı nedir?", {"content": safe})["reply"], safe)

    def test_personal_guess_alone_is_not_an_answer(self):
        reply = self.chat("AVL ağacı nedir?", {"content": "Bu dönemki vize notun 89."})["reply"]
        self.assertTrue(reply.strip())
        self.assertNotIn("89", reply)

    def test_lesson_does_not_assume_what_the_student_is_studying(self):
        fact = "AVL, yüksekliği dengeli bir ikili arama ağacıdır."
        for assumption in ("Bu konuyu şu an çalışıyor olman gerekiyor.",
                           "Bu yapıyı derste görüyor olmalısın.",
                           "Şimdi ÇALIŞIYOR  OLMAN GEREKİYOR!",
                           "Bu konuyu **görüyor** olmalısın"):
            with self.subTest(assumption=assumption):
                reply = self.chat("AVL ağacı nedir?", {"content": f"{fact} {assumption}"})["reply"]
                self.assertEqual(reply.strip(), fact)
        neutral = "Programın çalışıyor olması gerekiyor. Düğümleri çizimde görebilirsin."
        self.assertEqual(self.chat("Ağaç nasıl çizilir?", {"content": neutral})["reply"], neutral)

    def test_stream_drops_split_guesses_including_the_last_sentence(self):
        async def tokens(*args, **kwargs):
            for part in ("Bu hafta çalışı", "yor olman gereki", "yor. AVL dengeli bir ağaçtır. ",
                         "Bunu derste görüyor olma", "lısın"):
                yield part

        with patch.object(agent.llm, "_stream_chat", tokens):
            r = self.api.post("/api/agent/chat/stream", json={"message": "AVL ağacı nedir?"})
        events = [json.loads(line) for line in r.text.splitlines()]
        self.assertEqual(events[-1]["type"], "answer")
        answer = "".join(e["text"] for e in events if e["type"] == "delta")
        self.assertEqual(answer.strip(), "AVL dengeli bir ağaçtır.")
        self.assertEqual(events[-1]["reply"], answer)

    def test_teaching_stream_filters_before_first_unsafe_delta_and_at_eof(self):
        async def tokens(*args, **kwargs):
            for chunk in ("AVL dengeli bir ağaçtır. Senin vi", "ze notun 93. Arama O(log n) sürer. ",
                          "Bu dönem CS201 dersini alıyorsun"):
                yield chunk

        with patch.object(agent.llm, "_stream_chat", tokens):
            r = self.api.post("/api/agent/chat/stream", json={"message": "AVL ağacı nedir?"})
        events = [json.loads(line) for line in r.text.splitlines()]
        text = "".join(e["text"] for e in events if e["type"] == "delta")
        self.assertEqual(events[-1]["reply"], text)
        self.assertEqual(text.strip(), "AVL dengeli bir ağaçtır. Arama O(log n) sürer.")
        self.assertNotRegex(r.text, "93|CS201")
