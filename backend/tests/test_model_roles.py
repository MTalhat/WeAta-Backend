"""Synthetic HTTP transport only. No private files, model server or network needed."""

import asyncio
import json
import os
import sqlite3
import unittest
from unittest.mock import Mock, patch

import httpx

import llm
from routers import complaints, exam_prep, lost_found, overview, yogunluk

EMBER = "meta/muse-ember-1.1"
GLIMMER = "meta/muse-glimmer-1.5"
QWEN = "qwen/qwen4-35b-a3b"
ROLES = {"LLM_ROLE_CHAT": EMBER, "LLM_ROLE_BACKGROUND": GLIMMER,
         "LLM_ROLE_VISION": QWEN, "LLM_ROLE_FALLBACK": "backup"}
TEXT = [{"role": "user", "content": "sentetik"}]
PHOTO = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,eA=="}}]}]


def completion(value):
    return httpx.Response(200, json={"choices": [{"message": {"content": value}}]})


class RoleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ROLES | {"LLM_LOST_FOUND_VISION": ""}))
        self.enterContext(patch.object(llm, "LLM_MODEL", "team-local"))
        self.sent = []
        self.answers = []
        self.client = httpx.AsyncClient
        self.enterContext(patch.object(llm.httpx, "AsyncClient", self.mock_client))

    def mock_client(self, **kwargs):
        def respond(request):
            body = json.loads(request.content)
            self.sent.append(body)
            return self.answers.pop(0) if self.answers else completion("{}")
        return self.client(transport=httpx.MockTransport(respond), **kwargs)

    @property
    def models(self):
        return [body["model"] for body in self.sent]

    async def test_all_unset_roles_keep_local_defaults_and_budget(self):
        for name in ROLES:
            os.environ.pop(name)
        os.environ["LLM_ROLE_CHAT"] = "  "
        for role in ("chat", "background", "vision", "fallback"):
            self.assertEqual(llm.model_for(role), "team-local")
            await llm._chat(TEXT, "task", role=role, max_tokens=128)
        self.assertEqual(self.models, ["team-local"] * 4)
        self.assertTrue(all(body["max_tokens"] == 128 and "reasoning" not in body for body in self.sent))

    async def test_live_tasks_use_chat_and_allow_room_for_reasoning(self):
        await llm.answer_rag("Saat?", "")
        await llm.generate_ops_briefing("test")
        await llm.generate_study_plan("Plan?", "")
        self.assertEqual(self.models, [EMBER] * 3)
        for p in self.sent:
            self.assertGreater(p["max_tokens"], 900)
            self.assertEqual(p["reasoning"], {"effort": "low"})

    async def test_images_override_chat_background_and_tools(self):
        for role in ("chat", "background", "fallback"):
            await llm._chat(PHOTO, "other", role=role)
        await llm._chat_raw(PHOTO, "other")
        await yogunluk._analyze_density_qwen([b"photo"], venue="B", media_type="image")
        with patch.object(llm, "resize_image_bytes", return_value=b"photo"):
            await llm.run_finals_single_shot(None, image_bytes=b"photo")
            await llm.run_finals_single_shot(None, extracted_text="CSE")
        self.assertEqual(self.models, [QWEN] * 6 + [EMBER])

    async def test_failed_vision_never_goes_to_text_model(self):
        self.answers.append(httpx.Response(503))
        with self.assertRaises(llm.LLMUnavailableError):
            await llm._chat(PHOTO, "meal_snap")
        self.assertEqual(self.models, [QWEN])

    async def test_lost_and_mixed_photos_require_opt_in_even_for_bridge(self):
        with patch.object(llm, "resize_image_bytes", return_value=b"photo"):
            for flag in ("0", "1"):
                os.environ["LLM_LOST_FOUND_VISION"] = flag
                await llm.analyze_found_item(b"x")
                await llm.analyze_snap(b"x")
                await lost_found._analyze_found_image_structured(b"x", "", jpeg_bytes=b"photo")
        self.assertEqual(self.models, ["team-local"] * 3 + [QWEN] * 3)
        self.assertEqual([p.get("lost_found_local_only", False) for p in self.sent], [True]*3 + [False]*3)

    async def test_mixed_camera_records_the_actual_model_and_density(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        conn.execute("""CREATE TABLE meal_pulses (id INTEGER PRIMARY KEY, venue TEXT, est_people INTEGER,
                        est_wait_min INTEGER, crowd_level TEXT, note TEXT, created_at TEXT, expires_at TEXT)""")
        proxy = Mock(wraps=conn)
        proxy.close = Mock()  # inspect the connection after the handler has returned
        self.answers.append(completion(json.dumps({"route": "meal", "est_people": 10, "crowd_level": "low"})))
        with patch.object(overview, "get_conn", return_value=proxy), \
             patch.object(overview, "read_image_upload", return_value=b"photo"), \
             patch.object(llm, "resize_image_bytes", return_value=b"photo"):
            await overview.api_universal_snap(None, "", "", "", None)
        result = conn.execute("SELECT density_percent, model_used FROM density_meta").fetchone()
        self.assertEqual(tuple(result), (22, "team-local"))
        self.assertTrue(self.sent[0]["lost_found_local_only"])

    async def test_complaints_use_vision_for_photos_only(self):
        with patch.object(llm, "resize_image_bytes", return_value=b"photo"), \
             patch.object(complaints, "triage_anthropic", side_effect=AssertionError), \
             patch.dict(os.environ, {"COMPLAINT_LLM_PROVIDER": "anthropic"}):
            for image in (b"photo", None):
                await complaints.triage(image, "Broken", "", "", [])
        self.assertEqual(self.models, [QWEN, EMBER])

    async def test_background_has_an_independent_slot_and_one_base_fallback(self):
        async with llm._llm_lock:
            result = await asyncio.wait_for(llm._chat(TEXT, "memory", role="background"), timeout=1)
        self.assertEqual(result[0], "{}")
        self.answers.extend([httpx.Response(503), completion("ok")])
        await llm._chat(TEXT, "memory", role="background")
        self.assertEqual(self.models, [GLIMMER, GLIMMER, "team-local"])
        self.assertGreater(self.sent[0]["max_tokens"], 2048)

    async def test_reasoning_without_text_triggers_just_one_backup(self):
        empty = httpx.Response(200, json={"choices": [{"message": {"reasoning": "private", "content": ""}}]})
        self.answers.extend([empty, completion("   ")])
        with self.assertRaises(llm.LLMUnavailableError):
            await llm._chat(TEXT, "task")
        self.assertEqual(self.models, [EMBER, "backup"])

    async def test_stream_never_yields_abandoned_attempt(self):
        self.answers.extend([
            httpx.Response(200, text='data: {"choices":[{"delta":{"content":"discard"}}]}' + "\n"),
            httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"}}]}' + "\ndata: [DONE]\n")])
        self.assertEqual([s async for s in llm.stream_rag("Saat?", "")], ["ok"])
        self.assertEqual(self.models, [EMBER, "backup"])

    async def test_writer_uses_chat_checker_uses_background(self):
        slide = "A stack removes its top element with pop."
        draft = {"topic": "Stack", "question": "Which operation removes the top of a stack?",
                 "options": ["pop", "push", "enqueue", "peek"], "answer": 0,
                 "explanation": "pop takes the top element.", "quote": slide}
        verdicts = [{"correct": i == 0} for i in range(4)]
        self.answers.extend([completion(json.dumps(draft)), completion(json.dumps(
            {"options": verdicts, "slide_contradicts_itself": False}))])
        with patch.object(exam_prep.random, "shuffle"):
            self.assertEqual((await exam_prep.write_question(slide)).answer, 0)
        self.assertEqual(self.models, [EMBER, GLIMMER])
        self.assertGreater(self.sent[1]["max_tokens"], 2048)
