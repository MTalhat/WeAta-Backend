"""Direct OpenRouter connection. Every HTTP request uses an in-memory transport."""

import asyncio
import json
import os
import unittest
from unittest.mock import patch

import httpx

import llm


EMBER = "meta/muse-ember-1.1"
GLIMMER = "meta/muse-glimmer-1.5"
QWEN = "qwen/qwen4-35b-a3b"
FIXTURE = "synthetic-test-value-only"
TEXT = [{"role": "user", "content": "Merhaba"}]
PAYLOAD = {"messages": TEXT, "model": EMBER, "max_tokens": 80}
BASE = "https://openrouter.ai/api/v1"


def result(model=EMBER, content="ok", cost=0.0001, **extra):
    return httpx.Response(200, json={
        "model": model, "usage": {"cost": cost},
        "choices": [{"message": {"role": "assistant", "content": content, **extra}}],
    })


class OpenRouterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "LLM_BUDGET_USD": "1", "LLM_ROLE_CHAT": "", "LLM_ROLE_BACKGROUND": "",
            "LLM_ROLE_VISION": "", "LLM_ROLE_FALLBACK": "",
        }))
        self.key = self.enterContext(patch.object(llm, "_api_key", return_value=FIXTURE))
        self.enterContext(patch.object(llm, "_meter", llm._Meter()))
        self.requests = []
        self.answers = []
        client = httpx.AsyncClient

        async def handler(request):
            self.requests.append(request)
            if not self.answers:
                self.fail("Unexpected HTTP request")
            response = self.answers.pop(0)
            if isinstance(response, Exception):
                raise response
            return await response() if callable(response) else response

        def mock(**kwargs):
            self.assertFalse(kwargs.get("follow_redirects", False))
            return client(transport=httpx.MockTransport(handler), **kwargs)
        self.enterContext(patch.object(llm.httpx, "AsyncClient", mock))

    async def test_startup_without_key_does_not_send_http(self):
        self.key.return_value = ""
        self.assertFalse(await llm.check_llm_health(force=True))
        with self.assertRaises(llm.LLMUnavailableError):
            await llm._chat(TEXT, "demo")
        self.assertFalse(self.requests)

    async def test_key_validation_is_host_pinned_and_auth_failure_blocks_fallback(self):
        self.answers = [httpx.Response(200, json={"data": {}}), httpx.Response(401, text=FIXTURE)]
        self.assertTrue(await llm.check_llm_health(force=True))
        self.assertEqual(str(self.requests[0].url), BASE + "/key")
        with self.assertRaises(llm.LLMUnavailableError) as failure:
            await llm._chat(TEXT, "demo")
        self.assertFalse(failure.exception.allow_fallback)
        self.assertFalse(await llm.check_llm_health())
        with self.assertRaises(llm.LLMUnavailableError):
            await llm.completion(PAYLOAD)
        self.assertEqual(len(self.requests), 2)
        self.assertNotIn(FIXTURE, str(failure.exception))
        self.assertNotIn(FIXTURE, json.dumps(llm.get_ai_status()))

    async def test_https_only_and_no_redirect(self):
        self.answers = [httpx.Response(307, headers={"Location": "https://example.invalid/other"})]
        with self.assertRaises(llm.LLMUnavailableError):
            await llm.completion(PAYLOAD)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(str(self.requests[0].url), BASE + "/chat/completions")
        self.assertEqual(self.requests[0].headers["authorization"], "Bearer " + FIXTURE)
        with patch.object(llm, "LLM_BASE_URL", "http://example.invalid"):
            self.assertEqual(llm.get_ai_status()["endpoint"], BASE)
            with self.assertRaises(llm.LLMUnavailableError):
                await llm.completion(PAYLOAD)
        self.assertTrue(all(req.url.host == "openrouter.ai" and req.url.scheme == "https" for req in self.requests))

    async def test_no_secret_in_success_error_tool_or_metrics(self):
        self.answers = [
            result(content=FIXTURE), result(content="ok", tool_calls=[
                {"id": "x", "type": "function", "function": {"name": "foo", "arguments": FIXTURE}}]),
            httpx.RequestError(FIXTURE), httpx.Response(400, text=FIXTURE)]
        with self.assertNoLogs("llm", level="WARNING"):
            for _ in range(4):
                with self.assertRaises(llm.LLMUnavailableError) as err:
                    await llm.completion(PAYLOAD)
                self.assertNotIn(FIXTURE, str(err.exception))
            with self.assertRaises(llm.LLMUnavailableError):
                await llm.completion({**PAYLOAD, "messages": [{"role": "user", "content": FIXTURE}]})
        self.assertEqual(len(self.requests), 4)
        self.assertNotIn(FIXTURE, json.dumps(llm.get_ai_status()))
        self.assertNotIn(FIXTURE, json.dumps(llm.usage_snapshot()))

    async def test_price_caps_deny_collection_and_reject_unapproved_models(self):
        for model, rates in [(EMBER, (0.15, 0.75)), (GLIMMER, (0.60, 2.40)), (QWEN, (0.05, 0.35))]:
            self.answers.append(result(model=model + ":free"))
            await llm.completion({**PAYLOAD, "model": model, "provider": {"data_collection": "allow"}, "stream": True})
            sent = json.loads(self.requests[-1].content)
            self.assertFalse(sent.get("stream"))
            self.assertEqual(sent["provider"]["data_collection"], "deny")
            self.assertEqual(sent["provider"]["max_price"], {"prompt": rates[0], "completion": rates[1]})
            self.assertFalse({"chat_template_kwargs", "dry_multiplier"} & sent.keys())
        with self.assertRaises(llm.LLMUnavailableError):
            await llm.completion({**PAYLOAD, "model": "unaudited/other"})
        self.assertEqual(len(self.requests), 3)
        self.assertEqual(llm.usage_snapshot()["calls"], 3)

    async def test_reject_wrong_model_and_hold_unpriced_reservations(self):
        self.answers = [result(model=QWEN, cost=0.0002), result(cost=None)]
        for _ in range(2):
            with self.assertRaises(llm.LLMUnavailableError):
                await llm.completion(PAYLOAD)
        stats = llm.usage_snapshot()
        self.assertEqual(stats["cost"], 0.0002)
        self.assertEqual(stats["unpriced"], 1)
        self.assertGreater(stats["reserved"], 0)
        self.assertEqual(stats["models"][EMBER]["success"], 0)
        self.assertEqual(len(stats["models"][EMBER]["latency_ms"]), 2)

    async def test_insufficient_reservation_never_constructs_a_client(self):
        os.environ["LLM_BUDGET_USD"] = "0.000001"
        with patch.object(llm.httpx, "AsyncClient") as client:
            with self.assertRaises(llm.LLMUnavailableError):
                await llm.completion(PAYLOAD)
            client.assert_not_called()
        self.assertEqual(llm.usage_snapshot()["calls"], 0)
        self.assertEqual(llm.usage_snapshot()["reserved"], 0)

    async def test_budget_stops_before_sending_and_tracks_decreased_limit(self):
        self.answers = [result(cost=0.003)]
        await llm.completion(PAYLOAD)
        os.environ["LLM_BUDGET_USD"] = "0.003"
        with self.assertRaises(llm.LLMUnavailableError) as failure:
            await llm.completion(PAYLOAD)
        self.assertFalse(failure.exception.allow_fallback)
        self.assertEqual(len(self.requests), 1)
        self.assertFalse(await llm.check_llm_health())
        self.assertEqual(llm.get_ai_status()["usage"]["models"][EMBER]["success"], 1)
        self.assertEqual(llm.usage_snapshot()["reserved"], 0)

    async def test_throttle_or_server_error_retries_once_then_uses_fallback(self):
        for code in (429, 503):
            self.answers.extend([httpx.Response(code), httpx.Response(code), result(QWEN)])
            self.assertEqual((await llm._chat(TEXT, "demo"))[0], "ok")
            self.assertEqual([json.loads(req.content)["model"] for req in self.requests[-3:]], [EMBER, EMBER, QWEN])
        self.assertEqual(len(self.requests), 6)

    async def test_slow_request_does_not_block_another_and_reserves_in_advance(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def wait():
            started.set()
            await release.wait()
            return result()

        self.answers = [wait, result()]
        fast = asyncio.create_task(llm.completion(PAYLOAD))
        try:
            await asyncio.wait_for(started.wait(), timeout=1)
            held = llm.usage_snapshot()["reserved"]
            self.assertGreater(held, 0)
            os.environ["LLM_BUDGET_USD"] = str(held * 1.5)
            with self.assertRaises(llm.LLMUnavailableError):
                await llm.completion(PAYLOAD)
            os.environ["LLM_BUDGET_USD"] = "1"
            reply = await asyncio.wait_for(llm.completion(PAYLOAD), timeout=1)
            self.assertEqual(reply["content"], "ok")
            self.assertFalse(fast.done())
        finally:
            release.set()
            await fast
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(llm.usage_snapshot()["reserved"], 0)

    async def test_four_parallel_tool_chats_fit_thirty_cent_budget(self):
        os.environ["LLM_BUDGET_USD"] = "0.30"
        # Approximate the original 0.0885 USD reservation: ~22 KiB + response allowance.
        payload = {**PAYLOAD, "max_tokens": 4096, "messages": [
            {"role": "system", "content": "sentetik " * 2450}, *TEXT],
            "tools": [{"type": "function", "function": {
                "name": "my_grades", "parameters": {"type": "object", "properties": {}}}}],
            "tool_choice": "required"}
        reached, release = asyncio.Event(), asyncio.Event()

        async def held_response():
            if len(self.requests) == 4:
                reached.set()
            await release.wait()
            return result(cost=0.0028)

        async def dispatch():
            try:
                return await llm.completion(payload)
            finally:
                reached.set()  # A premature failure should not leave the test waiting.

        self.answers = [held_response] * 4
        tasks = [asyncio.create_task(dispatch()) for _ in range(4)]
        try:
            await asyncio.wait_for(reached.wait(), timeout=2)
            snapshot = llm.usage_snapshot()
        finally:
            release.set()
            replies = await asyncio.gather(*tasks, return_exceptions=True)
        self.assertEqual(len(self.requests), 4)
        self.assertEqual(snapshot["calls"], 4)
        self.assertGreater(snapshot["reserved"], 0)
        self.assertLessEqual(snapshot["reserved"], 0.30)
        self.assertTrue(all(isinstance(reply, dict) and reply["content"] == "ok" for reply in replies))
        self.assertEqual(llm.usage_snapshot()["reserved"], 0)
        self.assertEqual(llm.usage_snapshot()["cost"], 0.0112)
        self.assertFalse(llm.get_ai_status()["budget_exhausted"])

    async def test_insufficient_budget_is_distinct_from_bad_credentials(self):
        os.environ["LLM_BUDGET_USD"] = "0.000001"
        with self.assertRaises(llm.LLMUnavailableError) as stopped:
            await llm._chat(TEXT, "demo")
        self.assertEqual(str(stopped.exception), "Yapay zekâ harcama sınırı doldu.")
        self.assertIsInstance(stopped.exception, llm.LLMBudgetError)
        self.assertFalse(stopped.exception.allow_fallback)
        self.assertTrue(llm.get_ai_status()["budget_exhausted"])
        self.assertFalse(await llm.check_llm_health(force=True))
        self.assertFalse(self.requests)

        os.environ["LLM_BUDGET_USD"] = "1"
        self.answers = [httpx.Response(401)]
        with self.assertRaises(llm.LLMUnavailableError) as auth:
            await llm._chat(TEXT, "demo")
        self.assertNotIsInstance(auth.exception, llm.LLMBudgetError)
        self.assertFalse(auth.exception.allow_fallback)
        self.assertFalse(llm.get_ai_status()["budget_exhausted"])
        self.assertEqual(len(self.requests), 1)
