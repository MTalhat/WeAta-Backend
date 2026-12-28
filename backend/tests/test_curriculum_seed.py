import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db
from routers import overview, study


class CurriculumSeedTest(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, "DB_PATH", Path(root) / "test.db"))
        db.init_db()
        app = FastAPI()
        app.include_router(study.router)
        app.include_router(overview.router)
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

    def test_profiles_and_study_logs_isolated_per_user(self):
        s24 = {"X-User-Id": "phone-s24"}
        a25 = {"X-User-Id": "phone-a25"}

        # Each phone picks a different department/year/semester.
        r1 = self.api.put(
            "/api/curriculum/profile",
            headers=s24,
            json={"major": "Yapay Zeka Mühendisliği", "current_year": 3, "current_semester": 5},
        )
        r2 = self.api.put(
            "/api/curriculum/profile",
            headers=a25,
            json={"major": "Endüstri Mühendisliği", "current_year": 1, "current_semester": 1},
        )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)

        # Reading back each phone returns only its own profile.
        c1 = self.api.get("/api/curriculum", headers=s24).json()
        c2 = self.api.get("/api/curriculum", headers=a25).json()
        self.assertEqual(c1["profile"]["major"], "Yapay Zeka Mühendisliği")
        self.assertEqual(c1["profile"]["current_semester"], 5)
        self.assertEqual(c2["profile"]["major"], "Endüstri Mühendisliği")
        self.assertEqual(c2["profile"]["current_semester"], 1)

        # Study logs are isolated across summary and overview.
        self.assertEqual(
            self.api.post("/api/study/logs", headers=s24, json={"course": "MYZ301", "minutes": 60}).status_code,
            200,
        )
        self.assertEqual(
            self.api.post("/api/study/logs", headers=a25, json={"course": "MEN101", "minutes": 120}).status_code,
            200,
        )
        s1 = self.api.get("/api/study/summary", headers=s24).json()
        s2 = self.api.get("/api/study/summary", headers=a25).json()
        self.assertEqual(s1["total_minutes"], 60)
        self.assertEqual(s2["total_minutes"], 120)

        o1 = self.api.get("/api/overview", headers=s24).json()
        o2 = self.api.get("/api/overview", headers=a25).json()
        self.assertEqual(o1["study"]["weekly_hours"], 1.0)
        self.assertEqual(o2["study"]["weekly_hours"], 2.0)


if __name__ == "__main__":
    unittest.main()
