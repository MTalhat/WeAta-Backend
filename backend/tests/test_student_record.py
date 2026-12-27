"""The sample student's record must tell one story in every tool. No model or network required."""
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent_records as records
import db
from routers import agent


class StudentRecord(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, "DB_PATH", Path(folder.name) / "synthetic.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()

    def tool(self, name, args="{}"):
        result = agent.run_tool(name, args)
        self.assertTrue(result["ok"], result.get("error"))
        return result

    def codes(self, name, column):
        return {row[column].split()[0] for row in self.tool(name)["rows"]}

    def test_letters_follow_the_marks(self):
        with closing(records.connect()) as conn:
            rows = records.results(conn)
        self.assertEqual(len(rows), 12)
        for r in rows:
            average = records.average(r["midterm"], r["final"])
            passed = r["final"] >= records.MIN_FINAL
            letter = next((name for name, least in records.LETTERS if passed and average >= least), "FF")
            self.assertEqual(r["grade"], letter, r["code"])
        self.assertEqual(records.gpa(rows), 2.46)

    def test_every_tool_lists_the_same_courses(self):
        current = self.codes("my_courses", 0)
        self.assertEqual(current, {"CS201", "MATH201", "EE201", "STAT201"})
        for name, column in (("my_timetable", 2), ("my_grades", 0), ("my_attendance", 0)):
            self.assertEqual(self.codes(name, column), current, name)
        self.assertFalse(current & self.codes("my_transcript", 1))

    def test_every_exam_belongs_to_a_course_or_raises_a_grade(self):
        exams = self.tool("exam_calendar")
        self.assertEqual(exams["raising"], ["Calc II"])
        self.assertIn("Grade improvement: Calc II (CB).", exams["note"])
        others = {records.course_key(r[2]).upper() for r in exams["rows"] if r[2] not in exams["raising"]}
        self.assertEqual(others, self.codes("my_courses", 0))
        self.assertEqual(self.tool("exam_calendar", '{"window": "today"}')["raising"], [])
        self.assertEqual(self.tool("my_transcript")["raising"], ["MATH102 Calc II"])
        self.assertEqual(self.tool("my_transcript", '{"course": "CS101"}')["raising"], [])
        self.assertTrue(records.same_course("Matematik II", "Calc II"))

    def test_course_result_shows_the_marks_behind_the_letter(self):
        with closing(records.connect()) as conn:
            token = records.issue_document(conn, "course_result", "tr", "PHYS102")["url"].rsplit("/", 1)[1]
            page = conn.execute("SELECT html FROM agent_documents WHERE token=?", (token,)).fetchone()[0]
        self.assertIn("<th>Vize</th><th>Final</th><th>Ortalama</th>", page)
        self.assertIn("<td>FF</td><td>38</td><td>41</td><td>39.8</td>", page)

    def test_an_older_database_gets_the_new_rows_and_keeps_its_own(self):
        with closing(sqlite3.connect(db.DB_PATH)) as conn:
            conn.executescript("""
                CREATE TABLE agent_results (code TEXT PRIMARY KEY, grade TEXT NOT NULL);
                INSERT INTO agent_results VALUES ('MATH101', 'BB'), ('PHYS102', 'DD');""")
        for _ in range(2):  # opening it again changes nothing
            with closing(records.connect()) as conn:
                rows = {r["code"]: r for r in records.results(conn)}
        self.assertEqual(len(rows), 12)
        self.assertEqual((rows["MATH101"]["midterm"], rows["MATH101"]["final"]), (72, 76))
        self.assertEqual((rows["PHYS102"]["grade"], rows["PHYS102"]["midterm"]), ("DD", None))


if __name__ == "__main__":
    unittest.main()
