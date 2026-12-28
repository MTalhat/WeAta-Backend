"""Synthetic HTTP transport only. No private files, model server or network needed."""

import asyncio
import json
import os
import sqlite3
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx

import llm
from routers import complaints, exam_prep, lost_found, overview, yogunluk

EMBER = "meta/muse-ember-1.1"
GLIMMER = "meta/muse-glimmer-1.5"
QWEN = "qwen/qwen4-35b-a3b"
ROLES = {"LLM_ROLE_CHAT": EMBER, "LLM_ROLE_BACKGROUND": GLIMMER,
         "LLM_ROLE_VISION": QWEN, "LLM_ROLE_FALLBACK": QWEN}
TEXT = [{"role": "user", "content": "sentetik"}]
PHOTO = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,eA=="}}]}]


def completion(value):
    return httpx.Response(200, json={"choices": [{"message": {"content": value}}]})


class RoleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ROLES | {"LLM_BUDGET_USD": "1"}))
        self.enterContext(patch.object(llm, "_api_key", return_value="synthetic-fixture"))
        self.enterContext(patch.object(llm, "_meter", llm._Meter()))
        self.sent = []
        self.answers = []
        self.client = httpx.AsyncClient
        self.enterContext(patch.object(llm.httpx, "AsyncClient", self.mock_client))

        # Never inspect host configuration or contact an external provider.
        self.lost_config = self.enterContext(patch.object(lost_found, "_get_gemini_api_key", return_value="", create=True))
        self.density_config = self.enterContext(patch.object(yogunluk, "_get_gemini_api_key", return_value="", create=True))
        self.lost_gemini = self.enterContext(patch.object(lost_found, "_call_gemini_json", new_callable=AsyncMock, create=True))
        self.density_gemini = self.enterContext(patch.object(yogunluk, "_call_gemini_multiframe_json", new_callable=AsyncMock, create=True))

    def mock_client(self, **kwargs):
        def respond(request):
            body = json.loads(request.content)
            self.sent.append(body)
            reply = self.answers.pop(0) if self.answers else completion("{}")
            if reply.status_code != 200:
                return reply
            return httpx.Response(200, json={"model": body["model"], "usage": {"cost": 0}, **reply.json()})
        return self.client(transport=httpx.MockTransport(respond), **kwargs)

    @property
    def models(self):
        return [body["model"] for body in self.sent]

    async def test_all_unset_roles_use_openrouter_defaults_and_budget(self):
        for name in ROLES:
            os.environ.pop(name)
        os.environ["LLM_ROLE_CHAT"] = "  "
        for role, expected in (("chat", EMBER), ("background", GLIMMER), ("vision", QWEN), ("fallback", QWEN)):
            self.assertEqual(llm.model_for(role), expected)
            await llm._chat(TEXT, "task", role=role, max_tokens=128)
        self.assertEqual(self.models, [EMBER, GLIMMER, QWEN, QWEN])
        self.assertEqual([b["max_tokens"] for b in self.sent], [2176, 4224, 128, 128])
        self.assertEqual(self.sent[-1]["reasoning"], {"enabled": False})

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
        self.answers.extend([httpx.Response(503), httpx.Response(503)])
        with self.assertRaises(llm.LLMUnavailableError):
            await llm._chat(PHOTO, "meal_snap")
        self.assertEqual(self.models, [QWEN, QWEN])

    async def test_lost_and_mixed_photos_always_use_vision(self):
        with patch.object(llm, "resize_image_bytes", return_value=b"photo"):
            for flag in ("0", "1"):
                os.environ["LLM_LOST_FOUND_VISION"] = flag
                await llm.analyze_found_item(b"x")
                await llm.analyze_snap(b"x")
                await lost_found._analyze_found_image_structured(b"x", "", jpeg_bytes=b"photo")
        self.assertEqual(self.models, [QWEN] * 6)
        self.assertTrue(all("lost_found_local_only" not in p for p in self.sent))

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
        self.assertEqual(tuple(result), (22, QWEN))
        self.assertNotIn("lost_found_local_only", self.sent[0])

    async def test_complaints_use_vision_for_photos_only(self):
        with patch.object(llm, "resize_image_bytes", return_value=b"photo"), \
             patch.object(complaints, "triage_anthropic", side_effect=AssertionError), \
             patch.dict(os.environ, {"COMPLAINT_LLM_PROVIDER": "anthropic"}):
            for image in (b"photo", None):
                await complaints.triage(image, "Broken", "", "", [])
        self.assertEqual(self.models, [QWEN, EMBER])

    async def test_background_uses_dedicated_model_then_configured_backup(self):
        result = await asyncio.wait_for(llm._chat(TEXT, "memory", role="background"), timeout=1)
        self.assertEqual(result[0], "{}")
        self.answers.extend([httpx.Response(503), httpx.Response(503), completion("ok")])
        await llm._chat(TEXT, "memory", role="background")
        self.assertEqual(self.models, [GLIMMER, GLIMMER, GLIMMER, QWEN])
        self.assertGreater(self.sent[0]["max_tokens"], 2048)

    async def test_reasoning_without_text_triggers_just_one_backup(self):
        empty = httpx.Response(200, json={"choices": [{"message": {"reasoning": "private", "content": ""}}]})
        self.answers.extend([empty, completion("   ")])
        with self.assertRaises(llm.LLMUnavailableError):
            await llm._chat(TEXT, "task")
        self.assertEqual(self.models, [EMBER, QWEN])

    async def test_stream_never_yields_abandoned_attempt(self):
        self.answers.extend([
            httpx.Response(200, json={"choices": [{"message": {"content": "discard"}, "finish_reason": "length"}]}),
            completion("ok")])
        self.assertEqual([s async for s in llm.stream_rag("Saat?", "")], ["ok"])
        self.assertEqual(self.models, [EMBER, QWEN])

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

    async def test_gemini_not_consulted_when_primary_vision_works(self):
        self.lost_config.return_value = self.density_config.return_value = "fixture"
        await lost_found._analyze_found_image_structured(b"photo", jpeg_bytes=b"jpeg")
        await yogunluk._analyze_density_qwen([b"frame"], venue="B", media_type="video")
        self.assertEqual(self.models, [QWEN, QWEN])
        self.lost_config.assert_not_called()
        self.density_config.assert_not_called()
        self.lost_gemini.assert_not_awaited()
        self.density_gemini.assert_not_awaited()

    async def test_lost_image_falls_back_to_gemini_after_selected_vision_failure(self):
        os.environ["LLM_LOST_FOUND_VISION"] = "1"
        self.answers.extend([httpx.Response(503), httpx.Response(503)])
        self.lost_config.return_value = "fixture"
        self.lost_gemini.return_value = ({"category": "wallet"}, 7, "test-vision")
        with patch.object(lost_found, "analyze_found_item", side_effect=llm.LLMUnavailableError) as basic:
            data, ms, name = await lost_found._analyze_found_image_structured(b"photo", jpeg_bytes=b"jpeg")
        self.assertEqual(self.models, [QWEN, QWEN])
        self.lost_gemini.assert_awaited_once()
        self.assertEqual(self.lost_gemini.await_args.kwargs["jpeg_bytes"], b"jpeg")
        self.assertEqual((data["category"], ms, name), ("wallet", 7, "gemini:test-vision"))
        basic.assert_not_awaited()

    async def test_density_falls_back_to_gemini_after_selected_vision_failure(self):
        self.answers.extend([httpx.Response(503), httpx.Response(503)])
        self.density_config.return_value = "fixture"
        self.density_gemini.return_value = ({"est_people": 5}, 11, "gemini:test-vision")
        frames = [b"frame1", b"frame2"]
        result = await yogunluk._analyze_density_qwen(frames, venue="B", media_type="video")
        self.assertEqual(self.models, [QWEN, QWEN])
        self.density_gemini.assert_awaited_once()
        self.assertEqual(self.density_gemini.await_args.args[-1], frames)
        self.assertEqual(result, self.density_gemini.return_value)

    async def test_no_gemini_without_configuration_and_legacy_lost_helper_kept(self):
        self.answers.extend(httpx.Response(503) for _ in range(4))
        with patch.object(lost_found, "analyze_found_item", return_value=({"category": "wallet"}, 5)) as basic:
            result = await lost_found._analyze_found_image_structured(b"photo", jpeg_bytes=b"jpeg")
        self.assertEqual(result[0]["category"], "wallet")
        basic.assert_awaited_once()
        with self.assertRaises(llm.LLMUnavailableError):
            await yogunluk._analyze_density_qwen([b"frame"], venue="B", media_type="image")
        self.assertEqual(self.models, [QWEN] * 4)
        self.lost_config.assert_called_once()
        self.density_config.assert_called_once()
        self.lost_gemini.assert_not_awaited()
        self.density_gemini.assert_not_awaited()

    async def test_unconfigured_roles_keep_team_text_and_complaint_provider(self):
        for name in ROLES:
            os.environ.pop(name)
        self.lost_config.return_value = "fixture"
        self.lost_gemini.return_value = ({"category": "bag"}, 9, "test-text")
        with patch.object(complaints, "setting", return_value="anthropic"), \
             patch.object(complaints, "triage_anthropic", return_value={"title": "demo"}) as original:
            await complaints.triage(b"photo", "desk", "", "", [])
            result = await lost_found._extract_lost_text_structured("çanta")
        self.lost_gemini.assert_awaited_once()
        self.assertEqual(result[2], "gemini:test-text")
        original.assert_awaited_once()
        self.assertEqual(self.models, [])

    async def test_configured_lost_item_text_uses_chat_role(self):
        self.lost_config.return_value = "fixture"
        await lost_found._extract_lost_text_structured("Kalemliğim kayıp")
        self.assertEqual(self.models, [EMBER])
        self.lost_gemini.assert_not_awaited()
