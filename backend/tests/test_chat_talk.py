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

    def test_a_looping_model_answers_once(self):
        # Seen on a phone: the last paragraph repeated until the token limit cut it off.
        cases = (("İyiyim, teşekkür ederim! 😊", "Bugünlerde neler yapıyorsun, yoksa başka bir şey mi konuşmak istersin? 😊", "Bugünlerde neler yapıyorsun, yok"),
                 ("Anladım, canını sıktım. Kusura bakma. 😔", "Sana nasıl daha iyi yardımcı olabilirim? Bir şey mi sormak istiyorsun, yoksa sohbet mi edelim? 😊", "Sana nasıl"),
                 ("Hah, bunu bana soruyorsun 😄", "Bazen 10'a 10 veririm, bazen 7 veririm, bazen de hiç vermem. Sen ne verdin peki? 😊", ""))
        for first, loop, cut in cases:
            for times in (2, 3, 12):
                for gap in ("\n\n", "\n", " "):
                    if times == 2 and gap != "\n\n":
                        continue  # one repeated sentence can be meant
                    fixed = agent._dedupe_reply(gap.join([first, *[loop] * times, cut]).strip())
                    self.assertEqual(fixed.count(loop.rstrip(" 😊")), 1, (times, gap, fixed))
                    self.assertTrue(fixed.startswith(first))
                    self.assertTrue(fixed.rstrip(" 😊").endswith(loop.rstrip(" 😊")), fixed)
        self.assertEqual(self.chat("naber", "Selam! 😊\n\n" + "\n\n".join(["Bugün neler yaptın bakalım, anlatsana biraz?"] * 9)),
                         "Selam! 😊\n\nBugün neler yaptın bakalım, anlatsana biraz?")

    def test_a_loop_of_two_paragraphs_is_removed(self):
        pair = "Bugün nasılsın, anlat bakalım biraz?\n\nSınavlar yaklaşıyor, çalışmaya başladın mı?"
        self.assertEqual(agent._dedupe_reply("\n\n".join(["Selam!", *[pair] * 5])), "Selam!\n\n" + pair)

    def test_normal_answers_are_not_shortened(self):
        table = "| Ders | Gün | Saat |\n|----------------|----------------|----------------|\n" + "\n".join(
            f"| CS20{i} | Pazartesi | 13:00-16:00 |" for i in range(6))
        same = "- Pazartesi: 13:00-16:00\n- Salı: 13:00-16:00\n- Çarşamba: 13:00-16:00\n- Perşembe: 13:00-16:00"
        code = "```\nprint(x)\nprint(x)\n\nif x > 0 then print x\n\nif x > 0 then print x\n```\n\nBu kod x'i iki kez yazar."
        for text in (table, same, code, "Selam!\n\nNasılsın?", "0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0", ""):
            self.assertEqual(agent._dedupe_reply(text), text)

    def test_loops_leave_the_history_and_only_small_talk_gets_the_penalty(self):
        loop = "Bugün neler yaptın bakalım, anlatsana biraz?"
        body = agent.ChatBody(message="sen kimsin", history=[{"role": "user", "content": "\n\n".join([loop] * 5)},
                                                              {"role": "assistant", "content": "\n\n".join([loop] * 5)}])
        self.assertEqual([t.content.count(loop) for t in body.history], [5, 1])
        ask = [{"role": "user", "content": "naber"}]
        self.assertNotIn("dry_multiplier", agent.completion_payload(ask, []))
        self.assertNotIn("dry_multiplier", agent.completion_payload(ask, agent.tool_schemas()))
        self.assertNotIn("dry_multiplier", agent.completion_payload([*ask, {"role": "tool", "content": "{}"}], []))

    def test_paragraphs_survive_when_a_sentence_is_removed(self):
        reply = self.chat("Merhaba", "Notun AA. Selam!\n\nBugün nasılsın?\n\n- Çay\n- Kahve")
        self.assertEqual(reply, "Selam!\n\nBugün nasılsın?\n\n- Çay\n- Kahve")


if __name__ == "__main__":
    unittest.main()
