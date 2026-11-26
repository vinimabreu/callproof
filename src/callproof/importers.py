"""Turn a platform's call export into a CallRecord, so a real phone call can be scored with the same checks.

Retell: the object returned by GET /v2/get-call/{call_id}. Its `transcript_with_tool_calls` interleaves what was said
with each tool invocation and result, and `latency.e2e.values` holds the end-to-end response times Retell measured on
the call, in milliseconds. Those are the only latency numbers callproof ever scores.

A tool result counts as a success by what its own body says (`ok`, `success`, `status`, `error`); Retell's `successful`
flag on the result entry is only used when the body says nothing either way.
"""

from __future__ import annotations

import json
from pathlib import Path

from .record import CallRecord, ToolCall, Turn


def _json_or_text(raw: object) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        val = json.loads(str(raw))
    except (TypeError, ValueError):
        return {"text": str(raw)}
    return val if isinstance(val, dict) else {"value": val}


LIST_HINT = ("list endpoints leave it out; fetch the call with GET /v2/get-call/{call_id}")


def from_retell(call: dict) -> CallRecord:
    if not isinstance(call, dict) or not isinstance(call.get("transcript_with_tool_calls"), list):
        raise ValueError(f"not a Retell get-call object: no transcript_with_tool_calls ({LIST_HINT})")
    turns: list[Turn] = []
    calls: list[ToolCall] = []
    by_id: dict[str, ToolCall] = {}
    for item in call["transcript_with_tool_calls"]:
        if not isinstance(item, dict):
            raise ValueError("not a Retell get-call object: transcript_with_tool_calls holds a non-object entry")
        role = item.get("role")
        if role in ("agent", "user"):
            turns.append(Turn("agent" if role == "agent" else "caller", str(item.get("content", ""))))
        elif role == "tool_call_invocation":
            tc = ToolCall(str(item.get("name", "")), _json_or_text(item.get("arguments", "{}")), None, len(turns))
            calls.append(tc)
            by_id[str(item.get("tool_call_id"))] = tc
        elif role == "tool_call_result":
            tc = by_id.get(str(item.get("tool_call_id")))
            if tc is not None:
                result = _json_or_text(item.get("content", ""))
                if "successful" in item and "successful" not in result:
                    result["successful"] = bool(item["successful"])
                tc.result = result
    latency = call.get("latency") or {}
    if not isinstance(latency, dict) or not isinstance(latency.get("e2e", {}) or {}, dict):
        raise ValueError("not a Retell get-call object: latency.e2e must be an object holding 'values'")
    e2e = (latency.get("e2e") or {}).get("values")
    if e2e is not None and (not isinstance(e2e, list) or
                            not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in e2e)):
        raise ValueError("not a Retell get-call object: latency.e2e.values must be a list of numbers")
    return CallRecord(turns=turns, tool_calls=calls, state=None,
                      latency_ms=[float(v) for v in e2e] if e2e else None,
                      source=f"retell:{call.get('call_id', '?')}", ended_by="imported")


def load_record(path: str | Path, fmt: str = "auto") -> CallRecord:
    if fmt not in ("auto", "callproof", "retell"):
        raise ValueError(f"unknown record format {fmt!r} (auto | callproof | retell)")
    text = Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"{path} is not JSON ({exc})") from None
    if not isinstance(data, dict):
        raise ValueError(f"{path} holds a JSON {type(data).__name__}, not one call object")
    if fmt == "retell" or (fmt == "auto" and "transcript_with_tool_calls" in data):
        return from_retell(data)
    if fmt == "auto" and RETELL_KEYS & set(data):
        raise ValueError(f"{path} looks like a Retell call without its transcript ({LIST_HINT})")
    return CallRecord.from_dict(data)


RETELL_KEYS = {"call_id", "agent_id", "call_status", "transcript", "transcript_object", "call_type"}
