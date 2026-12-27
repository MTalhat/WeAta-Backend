"""Exam preparation from course files. Temporary database and a scripted model, no LLM server."""
from __future__ import annotations

import io
import json
import re
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402
import exam_records  # noqa: E402
import exam_sample as sample  # noqa: E402
import exam_sources as sources  # noqa: E402
import llm  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402

BASE = "/api/exam-prep/courses/CS201"
STACK = "push adds an element to the top and pop removes the element from the top."


def question(**changes):
    return {"topic": "Stacks", "question": "Which operation removes the top element of a stack?",
            "options": ["pop", "push", "enqueue", "peek"], "answer": 0, "explanation": "pop takes the top element.",
            "quote": STACK, **changes}


class Model:
    """Answers the writer prompt from `drafts` and the solver prompt with `solve(options)`."""

    def __init__(self, *drafts, solve=lambda options: options.index("pop"), contradiction=False):
        self.drafts, self.solve, self.contradiction, self.prompts = list(drafts), solve, contradiction, []

    async def __call__(self, messages, task_name, **_):
        self.prompts.append((task_name, messages))
        if task_name == "exam_question":
            step = self.drafts.pop(0)
            if isinstance(step, Exception):
                raise step
            return (step if isinstance(step, str) else json.dumps(step)), 1
        options = re.findall(r"^\d\) (.*)$", messages[-1]["content"], re.M)
        right = self.solve(options)
        right = right if isinstance(right, list) else [right]
        return json.dumps({"options": [{"reason": "r", "correct": i in right} for i in range(4)], "slide_contradicts_itself": self.contradiction}), 1


class SourceTest(unittest.TestCase):
    def test_reads_slides_and_pages_with_their_numbers(self):
        deck = sources.read_units("a.pptx", sample.make_pptx([("Stacks", ["One"]), ("Queues", ["Two"])]))
        self.assertEqual([(u.page, u.text) for u in deck], [(1, "Stacks\nOne"), (2, "Queues\nTwo")])
        pages = sources.read_units("a.pdf", sample.make_pdf([["Heaps", "First (page)"], ["Second page"]]))
        self.assertEqual([u.page for u in pages], [1, 2])
        self.assertIn("First (page)", pages[0].text)

    def test_reads_tables_and_grouped_shapes(self):
        from pptx import Presentation
        from pptx.util import Inches
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        cells = slide.shapes.add_table(1, 2, 0, 0, Inches(4), Inches(1)).table
        cells.cell(0, 0).text, cells.cell(0, 1).text = "insert", "O(log n)"
        group = slide.shapes.add_group_shape()
        group.shapes.add_textbox(0, 0, Inches(2), Inches(1)).text_frame.text = "inside a group"
        out = io.BytesIO()
        deck.save(out)
        text = sources.read_units("t.pptx", out.getvalue())[0].text
        self.assertIn("insert | O(log n)", text)
        self.assertIn("inside a group", text)

    def test_broken_and_unsupported_files_are_refused_with_a_reason(self):
        for name, data in (("lab.ipynb", b"{}"), ("old.ppt", b"x"), ("a.pdf", b"not a pdf"), ("a.pptx", b"PK\x03\x04 broken")):
            with self.assertRaises(sources.Refused, msg=name) as caught:
                sources.read_units(name, data)
            self.assertTrue(str(caught.exception))

    def test_name_rules_skip_old_and_grade_files_only(self):
        for name in ("VizeHaftası_CanlıDersNotları1_ESKİ.pptx", "Week 2 Trees OLD.pptx", "MYZ203 Quiz 1 Notları.pdf",
                     "Quiz 1 results.pdf", "Final sonuçları.pdf", "Vize not listesi.pdf"):
            self.assertTrue(sources.name_problem(name), name)
        for name in ("Hafta8 VizeHaftasi LineerCebir3.pptx", "VizeHaftası_CanlıDersNotları1.pptx", "MOM_LineerCebir1_DersNotu.pptx",
                     "7.pdf", "Threshold and folding.pdf", "Quiz 1 Cevap Anahtarı.pdf", "Final lecture notes.pdf"):
            self.assertEqual(sources.name_problem(name), "", name)

    def test_student_lists_are_found_by_content(self):
        rows = "\n".join(f"21{i}123456 Öğrenci {i} 7{i}" for i in range(4))
        self.assertTrue(sources.has_student_list([sources.Unit(1, rows)]))
        self.assertFalse(sources.has_student_list([sources.Unit(1, "Tel: 04422311111\nint x = 1000000000; int y = 1000000000;")]))

    def test_array_cells_glued_together_are_not_student_numbers(self):
        cells = "Selection sort\n529136478\n129536478\n129536487\n1234567890\n5291364780 529136478\n5291364781 529136478"
        self.assertFalse(sources.has_student_list([sources.Unit(1, cells)]))
        self.assertTrue(sources.has_student_list([sources.Unit(1, "210123456\nAyşe Örnek\n210123457\nAli Örnek\n210123458\nCan Örnek")]))
        self.assertTrue(sources.has_student_list([sources.Unit(1, "210123456 75\n210123457 60\n210123458 45")]))

    def test_broken_turkish_letters_from_latex_slides_are_repaired(self):
        text = sources._tidy("A\u02d8gaç ba\u02d8glı \u00b8sekil i\u00b8slem \u02d9I\u00b8slev \u00b8Simdi")
        self.assertEqual(text, "Ağaç bağlı şekil işlem İşlev Şimdi")

    def test_repeated_footer_is_removed_but_numbers_and_content_stay(self):
        pages = [sources.Unit(i, f"Topic {'abcdef'[i]}\n5 2 9\nDr. Örnek Hoca Veri Yapıları {i} / 6") for i in range(6)]
        kept = sources.drop_repeated(pages)
        self.assertEqual([u.text for u in kept], [f"Topic {c}\n5 2 9" for c in "abcdef"])
        self.assertEqual(sources.drop_repeated(pages[:3]), pages[:3])

    def test_personal_contact_data_is_removed(self):
        text = sources.clean("Ask hoca@example.edu or 12345678901 about trees\x00")
        self.assertNotIn("@", text)
        self.assertNotIn("12345678901", text)
        self.assertIn("about trees", text)

    def test_week_is_read_from_common_names(self):
        for name, week in {"Hafta-3 Regresyon.pptx": 3, "Hafta8 Vize.pptx": 8, "7.pdf": 7, "10-sorting.pdf": 10, "Sunu 6.pptx": 6,
                           "Week 2 Trees.pptx": 2, "Ders1: Giriş.pptx": 1, "KNN.pptx": 0, "Lecture 2026.pdf": 0}.items():
            self.assertEqual(sources.guess_week(name), week, name)

    def test_quote_must_be_on_the_page(self):
        page = "An AVL tree keeps the balance\nfactor between \u201c-1\u201d and 1."
        self.assertTrue(sources.quote_on_page('AVL tree keeps the balance factor between "-1" and 1', page))
        self.assertFalse(sources.quote_on_page("AVL tree keeps the balance factor between -2 and 2", page))
        self.assertFalse(sources.quote_on_page("AVL tree", page))
        self.assertFalse(sources.quote_on_page("", page))


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        patcher = patch.object(db, "DB_PATH", Path(self.tmp.name) / "exam.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        ctx = TestClient(app)
        self.api = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)

    def upload(self, name, data, week=None):
        return self.api.post(f"{BASE}/files", files={"file": (name, data)}, data={} if week is None else {"week": str(week)})

    def upload_stack(self):
        self.assertEqual(self.upload("Week 1.pptx", sample.make_pptx([("Stacks", [STACK, "Both operations run in constant time for an array stack."])])).json()["status"], "used")

    def ask(self, model, weeks=(1,)):
        with patch.object(llm, "_chat", model):
            return self.api.post(f"{BASE}/questions", json={"weeks": list(weeks)})

    def rows(self, sql):
        conn = exam_records.connect()
        try:
            return [tuple(r) for r in conn.execute(sql)]
        finally:
            conn.close()

    def test_sample_course_is_screened_and_grouped_by_week(self):
        page = self.api.post(f"{BASE}/sample").json()
        self.assertEqual([w["week"] for w in page["weeks"]], [1, 2, 3])
        files = {f["name"]: f for w in page["weeks"] for f in w["files"]}
        self.assertEqual({n for n, f in files.items() if f["status"] == "used"},
                         {"Week 1 Stacks and queues.pptx", "Week 2 Trees.pptx", "Week 3 Heaps.pdf"})
        self.assertTrue(all(f["reason"] for f in files.values() if f["status"] == "skipped"))
        self.assertEqual(files["Week 3 Heaps.pdf"]["pages"], 3)
        self.api.post(f"{BASE}/sample")
        self.assertEqual(len(self.rows("SELECT 1 FROM exam_files")), 6)

    def test_text_of_a_skipped_file_is_never_stored(self):
        self.assertEqual(self.upload("list.pdf", sample.make_pdf(sample._GRADES)).json()["status"], "skipped")
        self.assertEqual(self.rows("SELECT * FROM exam_units"), [])

    def test_upload_checks(self):
        self.assertEqual(self.api.post("/api/exam-prep/courses/NOPE/files", files={"file": ("a.pdf", b"x")}).status_code, 404)
        self.assertEqual(self.upload("a.pdf", b"").status_code, 422)
        with patch.object(sources, "MAX_BYTES", 10):
            self.assertEqual(self.upload("a.pdf", b"x" * 11).status_code, 413)
        self.assertEqual(self.upload("..\\..\\x/Hafta-3.pdf", sample.make_pdf([["Some page text"]])).json()["name"], "Hafta-3.pdf")
        self.assertEqual(self.upload("b.pdf", sample.make_pdf([["Other page"]]), week=5).json()["week"], 5)
        self.assertEqual(self.upload("b.pdf", sample.make_pdf([["Other page 2"]]), week=99).status_code, 422)

    def test_question_hides_the_answer_until_the_student_chooses(self):
        self.upload_stack()
        model = Model(question())
        body = self.ask(model).json()
        q = body["question"]
        self.assertEqual(set(q), {"id", "topic", "question", "options", "week"})
        self.assertCountEqual(q["options"], ["pop", "push", "enqueue", "peek"])
        self.assertNotIn("quote", json.dumps(body))
        done = self.api.post(f"/api/exam-prep/questions/{q['id']}/answer", json={"choice": q["options"].index("pop")}).json()
        self.assertTrue(done["correct"])
        self.assertEqual(done["source"], {"file": "Week 1.pptx", "week": 1, "page": 1, "unit": "slide", "quote": STACK})
        self.assertEqual([t for t, _ in model.prompts], ["exam_question", "exam_check"])
        self.assertNotIn(STACK, model.prompts[1][1][0]["content"])

    def test_unsupported_questions_are_never_shown(self):
        self.upload_stack()
        bad = {
            "source": question(quote="pop is always slower than push in every implementation."),
            "form": question(options=["pop", "pop", "push", "peek"]),
            "standalone": question(question="According to this slide, which operation removes the top?"),
            "json": "I cannot do that.",
        }
        for reason, draft in bad.items():
            body = self.ask(Model(draft, draft, draft)).json()
            self.assertIsNone(body["question"], reason)
            self.assertTrue(body["rejected"], reason)
        self.assertEqual(self.rows("SELECT * FROM exam_questions"), [])

    def test_question_is_dropped_when_the_second_check_disagrees(self):
        self.upload_stack()
        body = self.ask(Model(question(), question(), question(), solve=lambda o: o.index("push"))).json()
        self.assertIsNone(body["question"])
        self.assertIn("disagree", body["rejected"][0])

    def test_question_with_two_correct_options_is_dropped(self):
        self.upload_stack()
        body = self.ask(Model(question(), solve=lambda o: [o.index("pop"), o.index("peek")])).json()
        self.assertIsNone(body["question"])
        self.assertIn("More than one", body["rejected"][0])

    def test_contradicting_slide_gives_no_question(self):
        self.upload_stack()
        body = self.ask(Model(question(), contradiction=True)).json()
        self.assertIsNone(body["question"])
        self.assertIn("contradicts", body["rejected"][0])

    def test_incomplete_check_is_not_a_pass(self):
        self.upload_stack()
        for reply in ({"options": [{"correct": True}]}, {"options": "all"}, {}, {"options": [{"correct": "false"}] * 4}):
            async def chat(messages, task, **_):
                return json.dumps(question() if task == "exam_question" else reply), 1  # noqa: B023
            self.assertIsNone(self.ask(chat).json()["question"], reply)

    def test_slide_without_course_content_is_not_offered_again(self):
        self.upload_stack()
        body = self.ask(Model({"skip": True})).json()
        self.assertIsNone(body["question"])
        self.assertIn("nothing to examine", body["rejected"][0])
        self.assertEqual(self.ask(Model()).status_code, 409)

    def test_writer_sees_earlier_questions_and_repeats_are_dropped(self):
        self.upload_stack()
        first = self.ask(Model(question())).json()["question"]
        model = Model(question())
        body = self.ask(model).json()
        self.assertIn(first["question"], model.prompts[0][1][-1]["content"])
        self.assertIsNone(body["question"])
        self.assertIn("already asked", body["rejected"][0])

    def test_next_slide_is_tried_after_a_bad_question(self):
        text = "This sentence is long enough to make the slide useful for a question about data structures."
        self.upload("Week 1.pptx", sample.make_pptx([("Stacks", [STACK, text]), ("Stacks again", [STACK, text])]))
        body = self.ask(Model("nonsense", question())).json()
        self.assertTrue(body["question"])
        self.assertEqual(len(body["rejected"]), 1)

    def test_only_chosen_weeks_are_used(self):
        self.upload_stack()
        self.assertEqual(self.ask(Model(), weeks=(2,)).status_code, 409)
        self.assertEqual(self.ask(Model(), weeks=()).status_code, 422)

    def test_offline_model_is_reported(self):
        self.upload_stack()
        self.assertEqual(self.ask(Model(httpx.ConnectError("refused"))).status_code, 503)
        self.assertEqual(self.api.get(BASE).status_code, 200)

    def test_wrong_topics_lead_the_study_schedule_until_answered_correctly(self):
        self.upload_stack()
        q = self.ask(Model(question(topic="Stack operations"))).json()["question"]
        right = q["options"].index("pop")
        answer = lambda choice: self.api.post(f"/api/exam-prep/questions/{q['id']}/answer", json={"choice": choice}).json()

        def topics():
            action = self.api.post("/api/agent/run", json={"tool": "prepare_study_schedule", "args": {"course": "Data Structures"}}).json()["action"]
            self.assertEqual(self.api.post(f"/api/agent/actions/{action['id']}/approve").status_code, 200)
            return [r[0] for r in self.rows("SELECT topic FROM agent_sessions ORDER BY day, id")]

        before = topics()
        self.assertNotIn("Stack operations", before)
        self.assertFalse(answer((right + 1) % 4)["correct"])
        self.assertEqual(self.api.get(BASE).json()["weak_topics"], ["Stack operations"])
        self.assertEqual(topics()[0], "Stack operations")
        self.assertTrue(answer(right)["correct"])
        self.assertEqual(self.api.get(BASE).json()["weak_topics"], [])
        self.assertEqual(topics(), before)

    def test_wrong_topic_reaches_a_plan_for_all_exams(self):
        """With four exams this course gets one session, the day before its exam."""
        self.upload_stack()
        q = self.ask(Model(question(topic="Stack operations"))).json()["question"]
        run = lambda: self.api.post("/api/agent/run", json={"tool": "prepare_study_schedule", "args": {}}).json()["action"]
        self.assertNotIn("Topics you got wrong", run()["details"])
        self.api.post(f"/api/exam-prep/questions/{q['id']}/answer", json={"choice": (q["options"].index("pop") + 1) % 4})
        action = run()
        self.assertEqual(action["details"]["Topics you got wrong"], ["Data Structures: Stack operations"])
        self.api.post(f"/api/agent/actions/{action['id']}/approve")
        self.assertEqual(self.rows("SELECT topic FROM agent_sessions WHERE course='Data Structures'"), [("Full review, start with Stack operations",)])

    def test_wrong_questions_can_be_repeated_and_bad_choices_are_refused(self):
        self.upload_stack()
        q = self.ask(Model(question())).json()["question"]
        url = f"/api/exam-prep/questions/{q['id']}/answer"
        self.assertEqual(self.api.post(url, json={"choice": 4}).status_code, 422)
        self.assertEqual(self.api.post("/api/exam-prep/questions/999/answer", json={"choice": 0}).status_code, 404)
        self.api.post(url, json={"choice": (q["options"].index("pop") + 1) % 4})
        self.assertEqual(self.api.get(BASE).json()["repeat"], [q])

    def test_flagged_question_no_longer_counts_and_is_not_written_again(self):
        self.upload_stack()
        q = self.ask(Model(question())).json()["question"]
        url = f"/api/exam-prep/questions/{q['id']}"
        self.api.post(f"{url}/answer", json={"choice": (q["options"].index("pop") + 1) % 4})
        page = self.api.get(BASE).json()
        self.assertEqual((page["weak_topics"], page["answered"], len(page["repeat"])), (["Stacks"], 1, 1))
        page = self.api.post(f"{url}/flag").json()
        self.assertEqual((page["weak_topics"], page["answered"], page["correct"], page["repeat"]), ([], 0, 0, []))
        action = self.api.post("/api/agent/run", json={"tool": "prepare_study_schedule", "args": {}}).json()["action"]
        self.assertNotIn("Topics you got wrong", action["details"])
        self.assertEqual(self.api.post(f"{url}/flag").status_code, 200)
        self.assertEqual(self.api.post(f"{url}/answer", json={"choice": 0}).status_code, 409)
        self.assertEqual(self.api.post("/api/exam-prep/questions/999/flag").status_code, 404)
        self.assertIn("already asked", self.ask(Model(question())).json()["rejected"][0])

    def test_deleting_a_file_removes_its_text_and_questions(self):
        self.upload_stack()
        q = self.ask(Model(question())).json()["question"]
        self.api.post(f"/api/exam-prep/questions/{q['id']}/answer", json={"choice": 0})
        file_id = self.api.get(BASE).json()["weeks"][0]["files"][0]["id"]
        self.assertEqual(self.api.delete(f"/api/exam-prep/files/{file_id}").status_code, 200)
        for table in ("exam_files", "exam_units", "exam_questions", "exam_attempts"):
            self.assertEqual(self.rows(f"SELECT * FROM {table}"), [], table)
        self.upload_stack()

    def test_schedule_still_works_before_any_course_file_exists(self):
        self.assertTrue(self.api.post("/api/agent/run", json={"tool": "prepare_study_schedule", "args": {}}).json()["ok"])


if __name__ == "__main__":
    unittest.main()
