"""Drive a real model: any OpenAI-compatible /chat/completions endpoint with tool calling.

The model gets the bundled shop prompt (or yours) and the shop's tools. Every tool call it makes runs against the demo
shop and is recorded, so the checks see exactly what the model did, not what it said it did. Standard library only.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from ..record import ToolBox

GREETING = "Thanks for calling Tidewater Bike Works, this is Sam. How can I help?"


class ChatAgent:
    label = "chat"
    hung_up = False

    def __init__(self, tools: ToolBox, *, model: str, base_url: str, api_key: str, prompt: str, schema: list[dict],
                 temperature: float | None = None, greeting: str = GREETING, max_tool_rounds: int = 6,
                 timeout: float = 90.0) -> None:
        self.tool = tools
        self.model = model
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.api_key = api_key
        self.schema = schema
        self.temperature = temperature
        self.greeting = greeting
        self.max_tool_rounds = max_tool_rounds
        self.timeout = timeout
        self.requests = 0
        self.messages: list[dict] = [{"role": "system", "content": prompt}, {"role": "assistant", "content": greeting}]

    def greet(self) -> str:
        return self.greeting

    def respond(self, said: str) -> str:
        self.messages.append({"role": "user", "content": said})
        for _ in range(self.max_tool_rounds):
            msg = self._complete()
            calls = msg.get("tool_calls") or []
            keep = {"role": "assistant", "content": msg.get("content")}
            if calls:
                keep["tool_calls"] = calls
            self.messages.append(keep)
            if not calls:
                return (msg.get("content") or "").strip()
            for c in calls:
                fn = c.get("function", {})
                raw = fn.get("arguments") or "{}"
                try:
                    args = json.loads(raw)
                except ValueError:
                    args = {"_raw": raw}
                result = self.tool(str(fn.get("name", "")), args)
                self.messages.append({"role": "tool", "tool_call_id": c.get("id", ""), "content": json.dumps(result)})
        return ""

    def _complete(self) -> dict:
        body: dict = {"model": self.model, "messages": self.messages, "tools": self.schema}
        if self.temperature is not None:
            body["temperature"] = self.temperature
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {self.api_key}",
                                              "Content-Type": "application/json"})
        self.requests += 1
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                data = json.load(r)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300]
            exc.close()
            raise RuntimeError(f"{self.url} answered {exc.code}: {detail}") from None
        try:
            return data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            raise RuntimeError(f"unexpected response from {self.url}: {str(data)[:300]}") from None
