from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from callproof.record import CallRecord, ToolCall, Turn  # noqa: E402
from callproof.scenario import parse  # noqa: E402


def scenario(**expect):
    caller = expect.pop("caller", {"opening": "Hi, I'd like to book a brake service for my road bike.",
                                   "job": "brake service", "bike": "road bike", "day": "thursday",
                                   "name": "Priya Nair", "phone": "312 555 0143"})
    return parse({"caller": caller, "expect": expect}, "test")


def record(*turns: tuple[str, str], calls: list[ToolCall] | None = None, state=None, latency=None) -> CallRecord:
    return CallRecord(turns=[Turn(r, t) for r, t in turns], tool_calls=calls or [], state=state, latency_ms=latency)
