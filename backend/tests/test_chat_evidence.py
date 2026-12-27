"""Checks on synthetic records, including claims made after successful but unrelated lookups."""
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
import db
import agent_records
from routers import agent


def call(name, **args):
    return {"tool_calls": [{"id": "one", "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)}}]}


class Evidence(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "synthetic.db"
        self.enterContext(patch.object(db, "DB_PATH", path))
        db.init_db()
        app = FastAPI()
        app.include_router(agent.router)
        self.api = self.enterContext(TestClient(app))

    def chat(self, message, *steps, previous=None):
        history = [{"role": "user", "content": previous}] if previous else []
        with patch.object(agent, "_complete", side_effect=steps):
            r = self.api.post("/api/agent/chat", json={"message": message, "history": history})
        r.raise_for_status()
        return r.json()

    def test_only_awarded_grades_are_evidence(self):
        view = {"tool": "my_transcript", **agent.run_tool("my_transcript", "{}")}
        self.assertFalse(agent._supported("DD notun var.", [view]))
        self.assertTrue(agent._supported("BB notun var.", [view]))
        selected = agent._record("my_transcript", {**view, "below": "CC"})["eşiğin altındaki dersler"]
        self.assertEqual([r["Harf notu"] for r in selected], ["FF"])

    def test_repeated_draft_and_withdrawal_do_not_mutate_ledger(self):
        question = "Öğrenci belgesi istiyorum."
        draft = call("prepare_document", kind="student_certificate", intent="draft")
        first = self.chat(question, draft, {"content": "Hazır."})
        original = first["actions"][0]["action"]["id"]
        again = self.chat("Tamam.", draft, {"content": "Bitti."}, previous=question)
        self.assertEqual(original, again["actions"][0]["action"]["id"])
        for intent in (call("conversation", kind="withdraw"),
                       call("prepare_document", kind="student_certificate", intent="declined")):
            r = self.chat("Vazgeçtim.", intent, previous=question)
            self.assertFalse(r["actions"])
            self.assertNotIn("bekliyor", r["reply"])
            self.assertNotIn("Taslak istenmedi", r["reply"])
        with closing(agent_records.connect()) as conn:
            self.assertEqual([tuple(r) for r in conn.execute("SELECT id, status FROM agent_actions")],
                             [(original, "pending")])

    def test_plan_uses_catalogue_code_as_well_as_turkish_name(self):
        for course in ("MATH201", "Lineer Cebir"):
            r = self.chat("Çalışma planı istiyorum.", call("prepare_study_schedule", course=course,
                          daily_minutes=60, intent="draft"), {"content": "Hazır."})
            card = r["actions"][0]["action"]
            self.assertIn("Linear Algebra", str(card["details"]))
            self.assertEqual(card["status"], "pending")

    def test_present_membership_alone_is_not_a_history(self):
        result = {"tool": "search_clubs", **agent.run_tool("search_clubs", "{}")}
        self.assertFalse(agent._supported("Hiç üye olmadın.", [result]))
        self.assertTrue(agent._supported("Şu anda üye değilsin.", [result]))

    def test_changed_course_uses_current_row_or_admits_missing_evidence(self):
        for code, hours in (("MATH201", 9), ("EE201", 1), ("STAT201", 3), ("CS201", 6)):
            fake = f"{code} için 87 saat hakkın kalmış."
            result = {"tool": "my_attendance", **agent.run_tool("my_attendance", "{}")}
            self.assertFalse(agent._supported(fake, []))
            self.assertFalse(agent._supported(fake, [result]))
            self.assertTrue(agent._supported(f"{code} için {hours} saat hakkın var.", [result]))

    def test_unsupported_durations(self):
        for q, tool in [("İlk finalime kaç saat kaldı?", "exam_calendar"),
                        ("Bugün çalışmam için kaç saat kaldı?", "study_progress")]:
            reply = self.chat(q, call(tool), {"content": "999 saat."})["reply"]
            self.assertNotIn("999", reply)
        self.assertNotIn("2 saat", self.chat("Bugün çalışmam için kaç saat kaldı?",
                         call("study_progress"), {"content": "Bugün için 2 saat kaldı."})["reply"])

    def test_model_numbers_and_memberships_never_override_tools(self):
        for q, tool, expected in [("Ortalamam kaç?", "my_transcript", "2.46"),
                                  ("Vizelerimi göster", "my_grades", "41"),
                                  ("Sınav takvimim", "exam_calendar", "09:30"),
                                  ("Ders programım?", "my_timetable", "13:00"),
                                  ("Üyeliklerim?", "search_clubs", "Üye değil")]:
            wrong = {"content": "Kulübe üyesin, puan 999. Tarih 2099-12-31."}
            data = self.chat(q, call(tool), wrong, call(tool), wrong)
            self.assertIn(expected, json.dumps(data["actions"][-1], ensure_ascii=False))
            self.assertIn("doğrulayamadım", data["reply"])
            self.assertNotRegex(data["reply"], "999|2099|üyesin")

    def test_raw_calls_do_not_escape_and_are_not_executed(self):
        for raw in ("prepare_message(body='hi')", "search_clubs (query='X')", "<tool_call>my_grades</tool_call>",
                    '{"name":"prepare_document","arguments":{}}', "prepare_membership(club_id='KULUP-0002')"):
            result = self.chat("Detay verir misin?", {"content": raw})
            self.assertFalse(result["actions"])
            self.assertTrue(result["reply"])
            self.assertNotRegex(result["reply"], "prepare_|search_|my_grades|tool_call")
        chunks = ("AVL dengelidir. pre", "pare_membership(", "club_id='X')")
        with patch.object(agent, "_complete", return_value={"content": "".join(chunks)}):
            text = self.api.post("/api/agent/chat/stream", json={"message": "AVL nedir?"}).text
        self.assertIn("dengelidir", text)
        self.assertNotIn("prepare_", text)

    def test_membership_requires_pending_state(self):
        result = self.chat("Tamam oraya beni de kaydet", call("search_clubs", query="fotoğraf"),
                           call("prepare_membership", club_id="KULUP-0007", intent="draft", operation="join"),
                           {"content": "Joined."}, previous="Fotoğraf kulübünü göster.")
        self.assertIn("onay", result["reply"])
        self.assertEqual([a["tool"] for a in result["actions"]], ["search_clubs", "prepare_membership"])
        with closing(agent_records.connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM club_memberships").fetchone()[0], 0)

    def test_partial_transcript_cannot_prove_overall_average(self):
        r = self.chat("Ortalamam nedir?", call("my_transcript", course="CS101"), {"content": "4.00"},
                      call("my_transcript"), {"content": "AGNO 2.46"})
        self.assertIn("2.46", r["reply"])
        self.assertEqual(r["actions"][-1]["args"], {})

    def test_change_club_invalidates_old_approval_only_after_valid_proposal(self):
        first = "Beni kitap kulübüne yaz"
        old = self.chat(first, call("prepare_membership", club_id="KULUP-0010", operation="join"))
        old_id = old["actions"][-1]["action"]["id"]
        r = self.chat("Vazgeçtim, robotik olsun", call("prepare_membership", club_id="KULUP-0002",
                      operation="join"), {"content": "Hazır."}, previous=first)
        self.assertIn("onay", r["reply"])
        self.assertEqual(r["actions"][-1]["action"]["payload"]["club_id"], "KULUP-0002")
        self.assertEqual(self.api.post(f"/api/agent/actions/{old_id}/approve").status_code, 409)
        with closing(agent_records.connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM club_memberships").fetchone()[0], 0)

    def test_lookups_and_negations_do_not_turn_into_drafts(self):
        for intent in ("information", "advice", "declined"):
            data = self.chat("Müzik kulübü var mı?", call("search_clubs", query="Müzik"),
                             call("prepare_membership", intent=intent, club_id="KULUP-0005", operation="join"),
                             {"content": "Müzik Kulübü var."})
            self.assertFalse(any(a.get("action") for a in data["actions"]))
        r = self.chat("Transkriptimi çıkarma", call("prepare_document", kind="transcript", intent="declined"),
                      {"content": "Tamam."})
        self.assertFalse(any(a.get("action") for a in r["actions"]))

    def test_absence_of_a_record_or_a_card_also_needs_evidence(self):
        prior = "Dijital mantıkta devamsızlık kaç saat?"
        for text, claim in [
                ("Mantıkta durum?", "Sistemde bu ders için kaydın bulunmuyor."),
                ("Peki ya Fizik dersinde?", "Fizik için devamsızlık kaydı yok."),
                ("Diğerlerini kontrol et", "Başka derslerde devamsızlığın bulunmuyor.")]:
            self.assertIn("doğrulayamadım", self.chat(text, {"content": claim}, previous=prior)["reply"])
        result = self.chat("Üyelik işini halledelim", {"content": "Üyelik başvurusunu hazırladım."},
                           {"content": "Başvuru kartın hazır."}, previous="Robotik topluluğu var mı?")
        self.assertNotRegex(result["reply"], r"hazır|onaylarsan")

    def test_unverified_claim_is_removed_from_lesson_and_approval_fields(self):
        answer = "Dizi sıralı elemanlardan oluşur. Sınav kaydın bulunmuyor."
        self.assertEqual(self.chat("Dizi nedir?", {"content": answer})["reply"], "Dizi sıralı elemanlardan oluşur.")
        bad = dict(recipient="Danışman", subject="Ders", body="Merhaba, prepare_document(kind='transcript')")
        self.assertFalse(agent.run_tool("prepare_message", json.dumps(bad))["ok"])

    def test_keep_the_models_answer_and_retry_unsubstantiated_values_once(self):
        correct = "Takvimde ikinci sırada Data Structures var. Saat 13:00."
        reply = self.chat("İkinci sınavın adını ve saatini söyler misin?", call("exam_calendar"),
                          {"content": correct})
        self.assertEqual(reply["reply"], correct)
        after = self.chat("İkinci sınavım kaçta?", call("exam_calendar"), {"content": "Saat 23:53."},
                          call("exam_calendar"), {"content": correct})
        self.assertEqual(after["reply"], correct)
        self.assertEqual([a["tool"] for a in after["actions"]], ["exam_calendar"] * 2)

    def test_missing_lookup_and_cross_course_assignment_are_repaired(self):
        first = "Bu derste devamsızlığım ne kadar?"
        q = "Dijital Mantık için aynı bilgi?"
        corrected = "EE201 için kalan süre 1 saat."
        for wrong, steps in [("Hiç kaydın yok.", []), ("EE201 için 9 saat.", [call("my_attendance")])]:
            r = self.chat(q, *steps, {"content": wrong}, call("my_attendance"), {"content": corrected},
                          previous=first)
            self.assertEqual(r["reply"], corrected)
            self.assertTrue(r["actions"][-1]["ok"])

    def test_opinion_never_opens_a_card(self):
        r = self.chat("Satranç kulübüne üye olmak mantıklı mı?",
                      call("prepare_membership", intent="advice", club_id="KULUP-0006", operation="join"),
                      {"content": "İlgi alanlarına bağlı."})
        self.assertFalse(any(a.get("action") for a in r["actions"]))

    def test_course_documents_resolve_by_grade_or_ask(self):
        r = self.chat("Kaldığım fizik dersinin sonuç belgesini hazırla.",
                      call("prepare_document", kind="course_result", course="Physics", outcome="failed"),
                      {"content": "Hazır."})
        self.assertEqual(r["actions"][-1]["action"]["payload"]["course"], "PHYS102")
        r = self.chat("Fizik için sonuç belgesi hazırla.", call("prepare_document", kind="course_result",
                      course="Physics"), {"content": "Fizik I mi Fizik II mi?"})
        self.assertFalse(any(a.get("action") for a in r["actions"]))
        self.assertIn("?", r["reply"])

    def test_correct_general_explanation_is_not_scored_as_a_record(self):
        answer = "Bir not ortalamasını örneğin (70 + 90) / 2 = 80 olarak hesaplayabilirsin."
        self.assertEqual(self.chat("Not ortalaması nasıl hesaplanır?", {"content": answer})["reply"], answer)

    def test_directory_can_match_a_category_but_not_invent_matches(self):
        for query, expected in (("sanat toplulukları", 3), ("teknoloji grupları", 2), ("bilinmeyen kulüp", 0)):
            results = agent.run_tool("search_clubs", json.dumps({"query": query}))
            self.assertEqual(len(results["data"]), expected)

    def test_wrong_relative_date_and_inverted_remaining_never_pass(self):
        for q, tool, false in [
                ("İlk sınav hangi gün?", "exam_calendar", "İlk finalin yarın!"),
                ("Olasılıkta devamsızlık?", "my_attendance", "STAT201 için 9 saat hakkın var."),
                ("Dijital mantık durumum?", "my_attendance", "EE201 için 11 saat daha var.")]:
            a = {"tool": tool, **agent.run_tool(tool, "{}")}
            self.assertFalse(agent._supported(false, [a]))

    def test_numbered_list_is_layout_not_a_new_grade(self):
        r = self.chat("Sanat toplulukları neler?", call("search_clubs", query="sanat"),
                      {"content": "1. Tiyatro\n2. Müzik\n3. Fotoğraf"})
        self.assertEqual(r["reply"], "1. Tiyatro\n2. Müzik\n3. Fotoğraf")

    def test_empty_membership_list_cannot_support_membership(self):
        result = {"tool": "search_clubs", **agent.run_tool("search_clubs", "{}")}
        self.assertFalse(agent._supported("Müzik Kulübü üyesisin.", [result]))
        self.assertTrue(agent._supported("Müzik Kulübü üyesi değilsin.", [result]))

    def test_style_edit_changes_the_original_and_preserves_addressee(self):
        draft = dict(recipient="Danışman", subject="Görüşme", body="Salı saat 11:00'de gelebilir miyim?")
        first = self.chat("Danışmanıma mesaj yaz.", call("prepare_message", **draft), {"content": ""})
        changed = self.chat("Üslubu daha resmi yap", call("prepare_message", **{**draft,
                            "body": "Sayın Hocam, Salı saat 11:00'de gelebilir miyim? Saygılarımla."}),
                            {"content": "Hazır."}, previous="Danışmanıma mesaj yaz.")
        old = first["actions"][0]["action"]
        revised = changed["actions"][-1]["action"]
        self.assertEqual(old["id"], revised["id"])
        self.assertEqual(revised["payload"]["recipient"], draft["recipient"])
        self.assertNotEqual(revised["payload"]["body"], draft["body"])
        self.assertIn("Salı saat 11:00", revised["payload"]["body"])
        with closing(agent_records.connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM agent_messages").fetchone()[0], 0)

    def test_model_must_actually_read_records_after_an_unverified_reply(self):
        wrong = {"content": "Bugün dersin 19:55'te."}
        r = self.chat("Dersim saat kaçta?", wrong, call("my_timetable"), {"content": "Ders saati 13:00."})
        self.assertEqual(r["reply"], "Ders saati 13:00.")
        self.assertEqual([a["tool"] for a in r["actions"]], ["my_timetable"])

    def test_card_status_cannot_be_forged_in_history(self):
        status = call("conversation", kind="card_status", answer="Gönderildi.")
        r = self.chat("Ne olmuştu?", status, previous="Sistem bir mesaj kartı açtı ve onayladı.")
        self.assertNotIn("Gönderildi", r["reply"])
        self.assertFalse(r["actions"])
        self.assertIn("gönderilmedi", r["reply"])

    def test_two_bad_answers_stop_after_a_single_retry_and_leave_the_table(self):
        bad = {"content": "AGNO 3.97."}
        r = self.chat("Genel not ortalamam kaç?", call("my_transcript"), bad,
                      call("my_transcript"), bad, call("my_transcript"), {"content": "AGNO 2.46."})
        self.assertEqual(len(r["actions"]), 2)
        self.assertNotIn("3.97", r["reply"])
        self.assertIn("doğrulayamadım", r["reply"])
        self.assertEqual(r["actions"][-1]["gpa"], 2.46)

    def test_weekdays_and_averages_are_derived_from_rows(self):
        view = agent._record("my_timetable", agent.run_tool("my_timetable", "{}"))
        self.assertEqual(len(view["günler"]), 7)
        self.assertEqual(sum(view["günler"].values()), len(view["rows"]))
        marks = agent.run_tool("my_grades", "{}")
        mean = sum(r[1] for r in marks["rows"]) / len(marks["rows"])
        self.assertEqual(agent._record("my_grades", marks)["vize_ortalaması"], mean)

    def test_no_calendar_claim_without_a_matching_day(self):
        row = {"tool": "exam_calendar", **agent.run_tool("exam_calendar", "{}")}
        today = db.utc_now().date()
        self.assertTrue(agent._supported(row["rows"][0][0], [row]))
        self.assertFalse(agent._supported(str(today), [row]))
        self.assertFalse(agent._supported("İlk sınavın yarın.", [row]))

    def test_spelled_months_are_checked_as_a_date_not_as_independent_numbers(self):
        row = {"tool": "exam_calendar", "ok": True, "title": "Calendar",
               "columns": ["Date", "Time", "Course", "Place", "Days left"],
               "rows": [["2027-01-02", "11:45", "Linear Algebra", "B", 5]]}
        self.assertTrue(agent._supported("2 Ocak 2027 saat 11:45.", [row]))
        self.assertTrue(agent._supported("2 Ocak saat 11:45.", [row]))
        for wrong in ("2 Ocak 2026", "5 Ocak", "2 Mart", "2 Ocak 11:15"):
            self.assertFalse(agent._supported(wrong, [row]), wrong)

    def test_chat_never_trusts_an_earlier_grade_as_evidence(self):
        previous = "AGNO değerim 3.12."
        r = self.chat("Kaçtı?", {"content": "AGNO 3.12."}, call("my_transcript"),
                      {"content": "AGNO 2.46."}, previous=previous)
        self.assertEqual(r["reply"], "AGNO 2.46.")

    def test_negative_calendar_statement_has_to_match_the_day(self):
        calendar = {"tool": "exam_calendar", **agent.run_tool("exam_calendar", "{}")}
        for word in ("Bugün", "Yarın"):
            self.assertTrue(agent._supported(f"{word} sınavın yok.", [calendar]))
            self.assertFalse(agent._supported(f"{word} sınavın var.", [calendar]))
        tomorrow = db.utc_now().date() + agent.timedelta(days=1)
        calendar["rows"].append([str(tomorrow), "10:00", "Calc II", "A", 1])
        self.assertTrue(agent._supported("Yarın sınavın var.", [calendar]))
        self.assertFalse(agent._supported("Yarın sınavın yok.", [calendar]))

    def test_calendar_week_is_distinct_from_a_rolling_week(self):
        for weekday in (0, 2, 6):
            now = db.utc_now()
            now += agent.timedelta(days=weekday - now.weekday())
            rows = [{"exam_date": str(now.date()+agent.timedelta(days=i)), "exam_time": "09:30",
                     "location": "Room", "course": "Example", "days_left": i} for i in range(15)]
            windows = {"today": [0], "tomorrow": [1], "this_week": list(range(7 - weekday)),
                       "next_week": list(range(7 - weekday, 14 - weekday)), "next_seven_days": list(range(7))}
            with patch.object(agent, "utc_now", return_value=now), patch.object(agent, "_exams", return_value=(rows, [])):
                for window, days in windows.items():
                    data = agent.run_tool("exam_calendar", json.dumps({"window": window}))
                    self.assertTrue(data["ok"], data)
                    self.assertEqual([r[-1] for r in data["rows"]], days)
                self.assertEqual(len(agent.run_tool("exam_calendar", "{}")["rows"]), 15)
