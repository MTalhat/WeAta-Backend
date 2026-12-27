"""Explicit opt-in adapter for the synthetic eval only. Never mounted by the app."""
import json
import os

import httpx

from routers import agent


class Qwen:
    model = "qwen/qwen4-35b-a3b"

    def __init__(self, budget):
        self.budget = budget
        self.cost = 0.0
        self._key = os.environ.get("OPENROUTER_API_KEY")
        if not self._key:
            raise SystemExit("Set OPENROUTER_API_KEY for this process only.")

    async def __call__(self, messages, tools):
        payload = agent.completion_payload(messages, tools)
        return await self.send(payload)

    async def send(self, payload):
        """Send one chat payload within the budget and return the assistant message."""
        payload.pop("chat_template_kwargs", None)
        rates = {"prompt": 0.05, "completion": 0.35}
        payload.update(model=self.model, reasoning={"enabled": False},
                       provider={"max_price": rates, "data_collection": "deny"})
        # Reserve for the full output and a conservative input bound including tool framing.
        reserve = ((len(json.dumps(payload)) + 4096) * rates["prompt"]
                   + payload["max_tokens"] * rates["completion"]) / 1_000_000
        if self.cost + reserve > self.budget:
            raise SystemExit("Stopped before exceeding this run's budget.")
        async with httpx.AsyncClient(timeout=90, trust_env=False) as client:
            try:
                r = await client.post("https://openrouter.ai/api/v1/chat/completions", json=payload,
                                      headers={"Authorization": f"Bearer {self._key}"})
            except httpx.HTTPError as exc:
                raise SystemExit(f"Provider connection failed ({type(exc).__name__}).") from None
        if r.status_code != 200:
            raise SystemExit(f"Provider HTTP {r.status_code}.")
        data = r.json()
        cost = data.get("usage", {}).get("cost")
        if not isinstance(cost, (int, float)) or cost < 0:
            raise SystemExit("Missing provider billing data.")
        self.cost += cost
        if self.cost > self.budget or data.get("model", "").split(":")[0] != self.model:
            raise SystemExit("Provider cost or model mismatch.")
        return data["choices"][0]["message"]
