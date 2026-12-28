"""Chat regressions on invented data. Exercise the same routes the UI calls."""
import json
import os

import httpx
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

    def test_non_draft_intent_cannot_prepare_a_message(self):
        for intent in ("information", "declined", "advice"):
            result = self.chat("Hocama mesaj yazma.", call("prepare_message", intent=intent, **self.DRAFT),
                               {"content": "Yeni taslak yok."})
            self.assertFalse(any(a.get("action") for a in result["actions"]))
        with closing(agent_records.connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM agent_actions").fetchone()[0], 0)

    def test_long_chat_keeps_the_last_turns_instead_of_failing(self):
        """The phone app sends its whole chat, so the seventh question used to get an error."""
        history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"turn-{i:02d} " + "x" * 5000} for i in range(40)]
        seen = []

        async def model(messages, tools):
            seen.extend(m["content"] for m in messages if m["role"] != "system")
            return {"content": "Merhaba."}
        with patch.object(agent, "_complete", model):
            r = self.api.post("/api/agent/chat", json={"message": "Naber", "history": history})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([c[:7] for c in seen], [f"turn-{i}" for i in range(28, 40)] + ["Naber"])
        for bad in ("text", [{"role": "system", "content": "x"}], [1]):
            self.assertEqual(self.api.post("/api/agent/chat", json={"message": "Naber", "history": bad}).status_code, 422)

    def test_explicit_draft_does_not_deliver(self):
        data = self.chat("Danışmanıma mesaj hazırla. Gönderme, önce ben bakacağım.",
                         call("prepare_message", intent="draft", **self.DRAFT), {"content": "Gönderdim."})
        self.assertEqual(data["actions"][0]["action"]["status"], "pending")
        self.assertNotIn("Gönderdim", data["reply"])
        with closing(agent_records.connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM agent_messages").fetchone()[0], 0)

    def test_time_left_is_not_attendance(self):
        # Make both expected durations true, independent of the wall clock.
        now = db.utc_now().replace(hour=15, minute=30, second=0, microsecond=0)
        self.enterContext(patch.object(agent, "utc_now", return_value=now))
        with closing(agent_records.connect()) as conn:
            conn.execute("INSERT INTO agent_sessions(final_id, course, topic, day, minutes) "
                         "SELECT id, course, 'Review', ?, 120 FROM finals ORDER BY exam_date LIMIT 1",
                         (now.date().isoformat(),))
            conn.commit()
        for q, tool, answer in (
            ("İlk finalime kaç saat kaldı?", "exam_calendar", "İlk finaline 42 saat kaldı."),
            ("Bugün çalışmam için kaç saat kaldı?", "study_progress", "Bugün için 2 saat kaldı."),
        ):
            with self.subTest(q=q):
                data = self.chat(q, call(tool), {"content": answer})
                self.assertTrue(data["actions"][0]["ok"])
                self.assertEqual(data["reply"], answer)

    def test_attendance_still_needs_evidence(self):
        q = "Olasılık dersinde kaç saat devamsızlık hakkım kaldı?"
        self.assertIn("doğrulayamadım", self.chat(q, {"content": "21 saat."})["reply"])
        data = self.chat(q, call("my_attendance"), {"content": "21 saat."})
        self.assertNotIn("21 saat", data["reply"])
        self.assertEqual(next(r[-1] for r in data["actions"][0]["rows"] if r[0].startswith("STAT201")), 3)

    def test_follow_up_uses_the_new_course_and_fresh_attendance(self):
        history = [{"role": "user", "content": "Olasılık dersinde devamsızlığım kaç saat?"}]
        with patch.object(agent, "_complete", side_effect=[call("my_attendance"), {"content": "50 saat."}]):
            data = self.api.post("/api/agent/chat", json={"message": "Peki Lineer Cebir'de?", "history": history}).json()
        self.assertIn("doğrulayamadım", data["reply"])
        self.assertEqual(next(r[-1] for r in data["actions"][0]["rows"] if r[0].startswith("MATH201")), 9)
        self.assertNotIn("50 saat", data["reply"])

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
        chunks = ("Bu hafta çalışı", "yor olman gereki", "yor. AVL dengeli bir ağaçtır. ",
                  "Bunu derste görüyor olma", "lısın")
        with patch.object(agent, "_complete", return_value={"content": "".join(chunks)}):
            r = self.api.post("/api/agent/chat/stream", json={"message": "AVL ağacı nedir?"})
        events = [json.loads(line) for line in r.text.splitlines()]
        self.assertEqual(events[-1]["type"], "answer")
        answer = "".join(e["text"] for e in events if e["type"] == "delta")
        self.assertEqual(answer.strip(), "AVL dengeli bir ağaçtır.")
        self.assertEqual(events[-1]["reply"], answer)

    def test_teaching_stream_filters_before_first_unsafe_delta_and_at_eof(self):
        chunks = ("AVL dengeli bir ağaçtır. Senin vi", "ze notun 93. Arama O(log n) sürer. ",
                  "Bu dönem CS201 dersini alıyorsun")
        with patch.object(agent, "_complete", return_value={"content": "".join(chunks)}):
            r = self.api.post("/api/agent/chat/stream", json={"message": "AVL ağacı nedir?"})
        events = [json.loads(line) for line in r.text.splitlines()]
        text = "".join(e["text"] for e in events if e["type"] == "delta")
        self.assertEqual(events[-1]["reply"], text)
        self.assertEqual(text.strip(), "AVL dengeli bir ağaçtır. Arama O(log n) sürer.")
        self.assertNotRegex(r.text, "93|CS201")

    def bridge(self, replies):
        requests = []
        client = httpx.AsyncClient

        def handle(request):
            payload = json.loads(request.content)
            requests.append(payload)
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            if isinstance(reply, str):
                return httpx.Response(200, text=reply)
            return httpx.Response(200, json={"model": payload["model"], "usage": {"cost": 0},
                                             "choices": [{"message": reply}]})

        self.enterContext(patch.object(agent.llm, "_api_key", return_value="invented-provider", create=True))
        if hasattr(agent.llm, "_Meter"):
            self.enterContext(patch.object(agent.llm, "_meter", agent.llm._Meter()))
        self.enterContext(patch.object(httpx, "AsyncClient", side_effect=lambda **kw: client(
            transport=httpx.MockTransport(handle), **kw)))
        self.enterContext(patch.object(agent.llm, "model_for", side_effect=lambda role:
            "qwen/qwen4-35b-a3b" if role == "fallback" else "meta/muse-ember-1.1"))
        return requests

    def test_only_one_fallback_and_no_replay_of_failed_output(self):
        requests = self.bridge([{"reasoning": "reasoning-only-discard-731", "content": ""}, call("my_grades"),
                                {"content": "Notları listede görebilirsin."}])
        r = self.api.post("/api/agent/chat", json={"message": "Notlarım ne?"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual([req["model"] for req in requests],
                         ["meta/muse-ember-1.1", "qwen/qwen4-35b-a3b", "qwen/qwen4-35b-a3b"])
        self.assertEqual(requests[0]["messages"], requests[1]["messages"])
        self.assertNotIn("reasoning-only-discard-731", str(requests))
        self.assertGreater(requests[0]["max_tokens"], 900)
        self.assertEqual(requests[0]["tool_choice"], "required")
        self.assertEqual(requests[2]["tool_choice"], "auto")

    def test_timeout_followed_by_empty_fallback_stops(self):
        requests = self.bridge([TimeoutError(), {"content": "  "}])
        r = self.api.post("/api/agent/chat", json={"message": "Selam"})
        self.assertEqual(r.status_code, 503)
        self.assertEqual(len(requests), 2)

    def test_real_stream_buffers_partial_failure_and_unsupported_claim(self):
        def chunk(text):
            return "data: " + json.dumps({"choices": [{"delta": {"content": text}}]}) + "\n\n"

        requests = self.bridge([chunk("Yarım cevap"), {"content": "AVL bir ağaçtır. Vize notun 93."}])
        r = self.api.post("/api/agent/chat/stream", json={"message": "AVL nedir?"})
        events = [json.loads(row) for row in r.text.splitlines()]
        self.assertEqual(events[-1]["reply"], "AVL bir ağaçtır.")
        self.assertNotRegex(r.text, "93|Yarım cevap")
        self.assertEqual(len(requests), 2)
        self.assertIn("status", [item["type"] for item in events])

    def test_explicit_first_tool_choice_does_not_force_subsequent_tools(self):
        messages = [{"role": "user", "content": "Derslerim"}]
        with patch.dict(os.environ, LLM_FIRST_TOOL_CHOICE="auto"):
            self.assertEqual(agent.completion_payload(messages, agent.tool_schemas())["tool_choice"], "required")
            messages.append({"role": "tool", "content": "{}"})
            self.assertEqual(agent.completion_payload(messages, agent.tool_schemas())["tool_choice"], "auto")
