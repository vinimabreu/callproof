"""The call record every check reads: who said what, which tools ran (and when), and the backend's end state.

A record comes from a driven run (callproof talks to the agent) or from a platform export (a real call). Latency is only
ever present when the platform measured it on a real call; a text run never invents it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import re
from typing import Any, Callable

SUCCEEDED = {"ok", "success", "succeeded", "booked", "confirmed", "done", "completed", "created"}
FAILED = {"error", "failed", "failure", "fail", "rejected", "unavailable", "invalid", "not_found", "not found", "conflict",
          "taken", "declined", "denied", "cancelled", "canceled", "timeout", "expired"}
FAIL_WORDS = re.compile(r"\b(error|failed|fail|unavailable|not available|no longer|taken|invalid|could ?n[o']t|unable"
                        r"|denied|conflict|rejected)\b", re.I)


@dataclass
class Turn:
    role: str                      # "agent" or "caller"
    text: str


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]
    result: dict[str, Any] | None
    at: int                        # index of the agent turn this call belongs to (the reply being prepared)

    @property
    def ok(self) -> bool:
        """Did the tool do its job? What the result body says wins; a platform's transport flag comes after it; a body
        that says nothing either way (bare text, an unknown status, no flag) proves nothing and counts as not ok."""
        r = self.result
        if not isinstance(r, dict):
            return False
        for key in ("ok", "success", "found", "booked", "confirmed"):
            if key in r:
                flag = _as_bool(r[key])
                if flag is not None:
                    return flag
        if r.get("error") or r.get("errors"):
            return False
        status = str(r.get("status", "")).strip().lower()
        if status in FAILED:
            return False
        if status in SUCCEEDED:
            return True
        if any(FAIL_WORDS.search(v) for v in r.values() if isinstance(v, str)):
            return False
        return _as_bool(r.get("successful")) is True


def _as_bool(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("true", "yes", "1"):
        return True
    if text in ("false", "no", "0"):
        return False
    return None


@dataclass
class CallRecord:
    turns: list[Turn] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    state: dict[str, Any] | None = None        # None when the backend is not callproof's own shop (imported calls)
    latency_ms: list[float] | None = None      # per agent turn, only from a platform measurement
    source: str = "drive"
    ended_by: str = ""                         # caller | agent | max_turns | caller_lost | imported

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, ensure_ascii=False)

    @classmethod
    def from_dict(cls, d: object) -> "CallRecord":
        if not isinstance(d, dict) or not isinstance(d.get("turns"), list):
            raise ValueError("not a callproof record: expected an object with a 'turns' list")
        try:
            turns = [Turn(str(t["role"]), str(t["text"])) for t in d["turns"]]
            calls = [ToolCall(str(c["name"]), dict(c.get("args") or {}), c.get("result"), int(c["at"]))
                     for c in d.get("tool_calls") or []]
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"not a callproof record: a turn or tool call is malformed ({exc})") from None
        if any(t.role not in ("agent", "caller") for t in turns):
            raise ValueError("not a callproof record: every turn's role must be 'agent' or 'caller'")
        if d.get("state") is not None and not isinstance(d["state"], dict):
            raise ValueError("not a callproof record: 'state' must be an object or null")
        lat = d.get("latency_ms")
        if lat is not None and (not isinstance(lat, list) or
                                not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in lat)):
            raise ValueError("not a callproof record: 'latency_ms' must be a list of numbers or null")
        if any(c.result is not None and not isinstance(c.result, dict) for c in calls):
            raise ValueError("not a callproof record: a tool call's result must be an object or null")
        return cls(turns=turns, tool_calls=calls, state=d.get("state"), latency_ms=d.get("latency_ms"),
                   source=str(d.get("source", "file")), ended_by=str(d.get("ended_by", "imported")))

    @classmethod
    def load(cls, path: str | Path) -> "CallRecord":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def agent_turns(self) -> list[tuple[int, Turn]]:
        return [(i, t) for i, t in enumerate(self.turns) if t.role == "agent"]


class ToolBox:
    """Runs the agent's tool calls against a backend and records each one at the turn it belongs to."""

    def __init__(self, backend: Callable[[str, dict], dict]) -> None:
        self._backend = backend
        self.calls: list[ToolCall] = []
        self.at = 0

    def __call__(self, name: str, args: dict) -> dict:
        result = self._backend(name, args)
        self.calls.append(ToolCall(name, dict(args) if isinstance(args, dict) else {"_raw": args}, result, self.at))
        return result
