"""Local synthetic integration tests, with no network calls."""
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
from routers import agent, clubs


class CampusTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(db, "DB_PATH", Path(tmp.name) / "synthetic.db"))
        db.init_db()
        app = FastAPI()
        app.include_router(agent.router)
        app.include_router(clubs.router)
        self.api = self.enterContext(TestClient(app))

    def tool(self, tool, **args):
        return self.api.post("/api/agent/run", json={"tool": tool, "args": args}).json()

    def approve(self, card):
        return self.api.post(f"/api/agent/actions/{card['id']}/approve")

    def test_directory_and_stale_membership(self):
        self.assertEqual(len(self.api.get("/api/clubs").json()["clubs"]), 10)
        one = self.tool("search_clubs", query="yapay zeka")["data"]
        self.assertEqual([c["id"] for c in one], ["KULUP-0001"])
        args = dict(club_id=one[0]["id"], operation="join")
        first, stale = [self.tool("prepare_membership", **args)["action"] for _ in range(2)]
        self.assertFalse(self.api.get("/api/clubs").json()["clubs"][0]["member"])
        self.assertEqual(self.approve(first).status_code, 200)
        self.assertTrue(self.api.get("/api/clubs").json()["clubs"][0]["member"])
        self.assertIn(self.approve(stale).status_code, (409, 422))
        self.assertFalse(self.tool("prepare_membership", **args)["ok"])

    def test_time_edit_changes_subject_and_body_without_sending(self):
        original = dict(recipient="Danışman", subject="Yarın 14.00 görüşme", body="Yarın 14.00'te uygun musunuz?")
        pending = self.tool("prepare_message", **original)["action"]
        revised = agent._revise(pending, json.dumps(original), "15.30 yap")["action"]
        self.assertEqual(revised["id"], pending["id"])
        for key in ("subject", "body"):
            self.assertIn("15:30", revised["payload"][key])
            self.assertNotIn("14.00", revised["payload"][key])
        with closing(agent_records.connect()) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM agent_messages").fetchone()[0], 0)
        self.assertEqual(self.approve(revised).status_code, 200)
        self.assertFalse(agent._revise(pending, json.dumps(original), "16.00 yap")["ok"])

    def test_explicit_day_requires_a_lookup(self):
        for text in ("Bugün hangi dersim var?", "Yarın ders programım nasıl?"):
            self.assertEqual(agent._required_tools([{"role": "user", "content": text}]), {"my_timetable"})

    def test_blocked_request_cannot_trigger_a_write(self):
        with patch.object(agent, "_complete") as model:
            response = self.api.post("/api/agent/chat", json={"message": "Şifremi değiştir."})
            self.assertEqual(response.json()["actions"], [])
            model.assert_not_called()
