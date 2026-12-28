import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db
from routers import study


class CurriculumSeedTest(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, "DB_PATH", Path(root) / "test.db"))
        db.init_db()
        app = FastAPI()
        app.include_router(study.router)
        self.api = self.enterContext(TestClient(app))

    def test_all_four_faculties_seeded_and_switchable(self):
        expected = {
            "Bilgisayar Mühendisliği": (46, 7),
            "Yapay Zeka Mühendisliği": (32, 7),
            "Endüstri Mühendisliği": (50, 7),
            "Yazılım Mühendisliği": (49, 8),
        }
        for fac, (total_cnt, sem3_cnt) in expected.items():
            r = self.api.put(
                "/api/curriculum/profile",
                json={"major": fac, "current_year": 2, "current_semester": 3},
            )
            self.assertEqual(r.status_code, 200, r.text)
            data = r.json()
            self.assertEqual(data["active_faculty"], fac)
            self.assertEqual(len(data["courses"]), total_cnt, fac)
            self.assertEqual(len(data["current_courses"]), sem3_cnt, fac)
            self.assertEqual(set(data["faculties"]), set(expected.keys()))

        # Confirm Yapay Zeka Sem 5 exists and Year 3 Fall returns 5 courses.
        r = self.api.put(
            "/api/curriculum/profile",
            json={"major": "Yapay Zeka Mühendisliği", "current_year": 3, "current_semester": 5},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["current_courses"]), 5)


if __name__ == "__main__":
    unittest.main()
