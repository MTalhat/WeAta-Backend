"""Small talk must reach the student, while claims about their records still need a lookup."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db
from routers import agent


class TalkTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        path = patch.object(db, "DB_PATH", Path(tmp.name) / "synthetic.db")
        path.start()
        self.addCleanup(path.stop)
        db.init_db()
        app = FastAPI()
        app.include_router(agent.router)
        self.api = TestClient(app)

    def chat(self, message, *replies, history=()):
        """The model picks conversation, then answers in words."""
        talk = {"tool_calls": [{"id": "1", "type": "function", "function": {
            "name": "conversation", "arguments": json.dumps({"kind": "general"})}}]}
        script = [m for text in replies for m in (talk, {"content": text})]
        with patch.object(agent, "_complete", side_effect=script):
            r = self.api.post("/api/agent/chat", json={"message": message, "history": list(history)})
        self.assertEqual(r.status_code, 200)
        return r.json()["reply"]

    def test_questions_that_get_to_know_the_student_pass(self):
        for question in ("Hangi derslerde zorlanıyorsun?", "Peki notların seni nasıl hissettiriyor?",
                         "Biraz kendin hakkında anlatır mısın?", "Fizikten kaldın mı?", "Which courses are you taking?"):
            self.assertEqual(self.chat("Moralim bozuk", question), question)

    def test_the_students_own_words_can_be_reflected(self):
        reply = "Fizikte zorlanıyorsun, bu yorucu olmalı. Seni en çok ne zorluyor?"
        self.assertEqual(self.chat("Fizikte zorlanıyorum", reply), reply)
        before = [{"role": "user", "content": "Fizikte zorlanıyorum"}, {"role": "assistant", "content": "Anlıyorum."}]
        self.assertEqual(self.chat("Evet öyle", reply, history=before), reply)
        self.assertNotIn("zorlanıyorsun", self.chat("Merhaba", reply))

    def test_a_question_cannot_carry_an_unchecked_record(self):
        for claim in ("Notun 90, sevindin mi?", "Fizikten kaldın, üzüldün mü?", "Vizen 41 mi?", "Sınavın yok değil mi?",
                      "Finalin saat 09:30'da mı?", "AGNO'n düşük."):
            self.assertFalse(agent._supported(claim, []), claim)

    def test_an_empty_club_search_shows_the_whole_directory(self):
        for query in ("Kulüplerim", "None", "yüzme"):
            result = agent._invoke("search_clubs", json.dumps({"query": query}), [])
            self.assertEqual(len(result["rows"]), 10)
            self.assertIn(query, agent._record("search_clubs", result)["arama"])
        found = agent._invoke("search_clubs", '{"query": "doğa"}', [])
        self.assertEqual([r[1] for r in found["rows"]], ["Dağcılık Kulübü"])
        self.assertNotIn("arama", agent._record("search_clubs", found))

    def test_every_course_near_the_limit_is_asked_for(self):
        record = agent._record("my_attendance", agent._invoke("my_attendance", "{}", []))
        self.assertEqual([c.split()[0] for c in record["sınıra_en_yakın"]], ["EE201", "STAT201"])
        self.assertIn("her dersi", record["note"])

    def test_paragraphs_survive_when_a_sentence_is_removed(self):
        reply = self.chat("Merhaba", "Notun AA. Selam!\n\nBugün nasılsın?\n\n- Çay\n- Kahve")
        self.assertEqual(reply, "Selam!\n\nBugün nasılsın?\n\n- Çay\n- Kahve")


if __name__ == "__main__":
    unittest.main()
