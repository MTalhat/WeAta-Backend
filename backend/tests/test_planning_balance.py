"""Regression tests for distributing time before overlapping finals."""
from collections import Counter
from datetime import date, timedelta
from unittest import TestCase

from planning import build_study_schedule


TODAY = date(2026, 12, 28)


def exam(i, days, difficulty=3, confidence=3, logged=0):
    return {"id": i, "course": f"C{i}", "exam_day": TODAY + timedelta(days=days),
            "difficulty": difficulty, "confidence": confidence, "logged_minutes": logged}


class ScheduleBalanceTest(TestCase):
    def test_late_exam_does_not_take_the_first_days_as_well(self):
        # Demo finals, including time already logged before the new plan.
        finals = [exam(1, 2, 5, 2, 100), exam(2, 3, 4, 2), exam(3, 4, 4, 3, 190),
                  exam(4, 6, 3, 4, 60), exam(5, 8, 4, 2, 35)]
        plan = build_study_schedule(finals, TODAY, 90)
        totals = Counter()
        for s in plan:
            totals[s["final_id"]] += s["minutes"]
        self.assertEqual(sum(totals.values()), 8 * 90)
        self.assertGreaterEqual(totals[3], 90, totals)  # Data Structures used to get 45.
        self.assertLessEqual(totals[5], 180, totals)  # Digital Logic used to get 405.
        self.assertTrue(all(totals[f["id"]] >= 90 for f in finals), totals)
        self.assertEqual(plan, build_study_schedule(finals[::-1], TODAY, 90))

    def test_back_to_back_exams_get_a_full_day_each_including_today(self):
        finals = [exam(1, 1), exam(2, 2)]
        plan = build_study_schedule(finals, TODAY, 90)
        self.assertEqual([(s["day"], s["final_id"], s["minutes"]) for s in plan],
                         [(TODAY.isoformat(), 1, 90), ((TODAY + timedelta(days=1)).isoformat(), 2, 90)])

    def test_today_keeps_a_second_session_if_the_next_exam_is_not_back_to_back(self):
        # A finished first block can still leave room today for one additional review.
        finals = [exam(1, 1), exam(2, 4)]
        plan = build_study_schedule(finals, TODAY, 100)
        self.assertEqual([(s["final_id"], s["minutes"]) for s in plan if s["day"] == TODAY.isoformat()],
                         [(1, 50), (2, 50)])

    def test_two_imminent_exams_keep_their_last_day_even_when_already_studied(self):
        finals = [exam(1, 2, 1, 5, 500), exam(2, 2), exam(3, 8, 5, 1)]
        plan = build_study_schedule(finals, TODAY, 75)
        eve = (TODAY + timedelta(days=1)).isoformat()
        self.assertEqual({s["final_id"] for s in plan if s["day"] == eve}, {1, 2})

    def test_finished_work_and_one_off_review_share_the_daily_budget(self):
        review_day = TODAY + timedelta(days=1)
        finals = [exam(1, 3), exam(2, 6), dict(exam(-1, 2), only_day=review_day)]
        finished = {TODAY.isoformat(): [("C1", 40)]}
        plan = build_study_schedule(finals, TODAY, 90, finished)
        self.assertEqual([(s["course"], s["minutes"]) for s in plan if s["day"] == TODAY.isoformat()], [("C2", 50)])
        self.assertEqual([s["day"] for s in plan if s["final_id"] == -1], [review_day.isoformat()])

    def test_one_block_days_cover_a_cluster_of_exams_before_repeating(self):
        finals = [exam(1, 3, 1, 5, 500), exam(2, 3, 5, 1), exam(3, 3, 4, 2)]
        plan = build_study_schedule(finals, TODAY, 25)
        self.assertEqual({s["final_id"] for s in plan}, {1, 2, 3})

    def test_schedule_stays_chronological_with_whole_blocks(self):
        finals = [exam(1, 2), exam(2, 3), exam(3, 4), exam(4, 8)]
        for minutes in (25, 49, 50, 51, 73, 91, 150, 600):
            plan = build_study_schedule(finals, TODAY, minutes)
            self.assertEqual(plan, sorted(plan, key=lambda s: s["day"]))
            for i in range(8):
                sessions = [s for s in plan if s["day"] == (TODAY + timedelta(days=i)).isoformat()]
                self.assertLessEqual(len(sessions), 2)
                self.assertEqual(sum(s["minutes"] for s in sessions), minutes)
                for s in sessions:
                    self.assertGreaterEqual(s["minutes"], 25)
                    self.assertLess(date.fromisoformat(s["day"]), finals[s["final_id"] - 1]["exam_day"])
