"""Evaluation limits and a compatibility client using the ordinary API transport."""
import math
import os

import httpx  # Also used by the evaluator's offline transport test.
import llm
from routers import agent


def limit_run(budget: float, *, maximum: float) -> None:
    if llm.LLM_BASE_URL != "https://openrouter.ai/api/v1":
        raise ValueError("OpenRouter HTTPS endpoint required.")
    current = float(os.getenv("LLM_BUDGET_USD", "1"))
    if not math.isfinite(current) or current <= 0 or not 0 < budget <= maximum:
        raise ValueError(f"Provide an approved budget up to {maximum} USD.")
    os.environ["LLM_BUDGET_USD"] = str(min(current, budget))


class Qwen:
    """Older evaluator imports still go through the same redaction and budget checks."""

    model = "qwen/qwen4-35b-a3b"

    def __init__(self, budget):
        if not llm._api_key():
            raise SystemExit("OPENROUTER_API_KEY required for a paid run.")
        self.budget = budget
        self.start = llm.usage_snapshot()["cost"]

    @property
    def cost(self):
        return llm.usage_snapshot()["cost"] - self.start

    async def __call__(self, messages, tools):
        return await self.send(agent.completion_payload(messages, tools))

    async def send(self, payload):
        limit_run(self.budget, maximum=0.50)
        try:
            return await llm.completion({**payload, "model": self.model})
        except llm.LLMUnavailableError:
            raise SystemExit("Provider unavailable or budget exhausted.") from None
