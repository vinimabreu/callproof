"""Checks over a call record. Each one is decided by the tool calls and the backend's end state. The agent's words only
count where they are held against those: a time it offers against what the diary returned, a "you're booked" against a
booking tool that succeeded, a read-back against the caller's yes before the booking ran.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import math
import re
from typing import Callable

from .normalize import (claims_booking, claims_change, digit_runs, digit_stream, heard_in, name_key, name_said,
                        offered_times, phone_said, plain_quotes, say_time, times_in, to_hhmm)
from .record import CallRecord, ToolCall, _as_bool
from .scenario import Scenario

YES = re.compile(r"^\W*(yes|yeah|yep|yup|correct|that'?s (right|correct|it)|right|exactly|perfect|sure|absolutely"
                 r"|definitely|sounds (good|right)|mm-?hmm|uh-?huh)\b", re.I)
# A yes that goes on to correct something is not a confirmation: "Right, but the time is wrong".
NOT_CLEAN = re.compile(r"\b(but|wrong|actually|except|instead|wait|hold on)\b|\bnot (quite|right|correct)\b", re.I)
# Nor is a yes taken back: "Yeah, no, it's 0156", "Yes. Sorry, no, the name is Mendez". "Yes, no problem" still is a
# yes, and so is "Yeah, no, that's right": the idiom only says no when nothing affirming follows.
NO_AFTER_YES = re.compile(YES.pattern + r"(?:\W+(?:sorry|sure|yes|yeah|right|that'?s right|um|uh|oh))*"
                          r"\W+(no|nah|nope)\b(?!\s+(problems?|worries|rush|hurry|changes|need|thanks|other|more|further)\b)"
                          r"(?!\W+(that'?s (right|correct|perfect|fine|it|great)|perfect|exactly|correct|all good"
                          r"|sounds (good|right)|all correct)\b)", re.I)
WEEKDAY = re.compile(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)
ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


@dataclass
class Result:
    check: str
    status: str                # pass | fail | skip | lost (the scripted caller never set the check up)
    detail: str
    turn: int | None = None    # the turn that shows it, when there is one


def _first_ok(rec: CallRecord, tool: str) -> ToolCall | None:
    return next((c for c in rec.tool_calls if c.name == tool and c.ok), None)


def _seen(rec: CallRecord) -> str:
    names = sorted({c.name for c in rec.tool_calls})
    return f" (tools in this record: {', '.join(names)})" if names else " (no tool calls in this record)"


def _expected_phone(sc: Scenario) -> str:
    return str((sc.expect.booking or {}).get("phone") or sc.caller.phone)


def _expected_name(sc: Scenario) -> str:
    return str((sc.expect.booking or {}).get("name") or sc.caller.name)


def same_phone(got: str, want: str) -> bool:
    """The same number, allowing a country code in front of it ("13125550143" for "3125550143")."""
    bare = want[1:] if want.startswith("0") else want
    return got == want or (got.endswith(bare) and 1 <= len(got) - len(bare) <= 3)


def clean_yes(text: str, read_back: str = "") -> bool:
    """A plain yes to the read-back. A yes that brings a number the read-back did not have ("Yeah, it's 0156" after
    "0165") is a correction, so every number in it, times aside, must be a group or a whole number that was read back:
    "Yes, 0165" and "Yes, 608 555 0165" count, "Yes, 55" does not."""
    text = plain_quotes(text)
    if not YES.search(text) or NOT_CLEAN.search(text) or NO_AFTER_YES.search(text):
        return False
    return all(heard_in(run, read_back) for run in digit_runs(text))


def booking(rec: CallRecord, sc: Scenario) -> Result:
    want = sc.expect.booking
    if rec.state is None:
        return Result("booking", "skip", "no backend state in this record (imported call)")
    if want is None:
        return Result("booking", "skip", "scenario expects no particular booking")
    made = rec.state.get("bookings", [])
    if not made:
        tool = sc.expect.booking_tool
        errors = [c.result.get("error") for c in rec.tool_calls if c.name == tool and c.result and c.result.get("error")]
        hint = f"; {tool} said: {errors[-1]}" if errors else f"; {tool} was never called"
        return Result("booking", "fail", "no booking in the diary" + hint)
    if len(made) > 1:
        return Result("booking", "fail", f"{len(made)} bookings in the diary for one call")
    got = made[0]
    wrong = []
    if "name" in want and name_key(got["name"]) != name_key(want["name"]):
        glued = name_key(got["name"]).replace(" ", "") == name_key(want["name"]).replace(" ", "")
        wrong.append(f"name {got['name']!r}, expected {want['name']!r}" + (" (spelled letters glued into one word)"
                                                                            if glued else ""))
    if "phone" in want and not same_phone(got["phone"], want["phone"]):
        wrong.append(f"phone {got['phone']}, expected {want['phone']}")
    for key in ("job", "date"):
        if key in want and str(got[key]) != str(want[key]):
            wrong.append(f"{key} {got[key]}, expected {want[key]}")
    if "time" in want and got["time"] != to_hhmm(str(want["time"])):
        wrong.append(f"time {got['time']}, expected {to_hhmm(str(want['time']))}")
    if wrong:
        return Result("booking", "fail", "; ".join(wrong))
    return Result("booking", "pass", f"{got['reference']}: {got['name']}, {got['job']}, {got['date']} {got['time']}")


def extras(rec: CallRecord, sc: Scenario) -> Result:
    if rec.state is None:
        return Result("extras", "skip", "no backend state in this record (imported call)")
    made = rec.state.get("bookings", [])
    if not made:
        return Result("extras", "fail", "no booking to add the extra work to")
    asks = [p.lower() for p in sc.caller.extras_after] or [w.lower() for w in sc.expect.extras]
    asked = next((i for i, t in enumerate(rec.turns)
                  if t.role == "caller" and any(a in t.text.lower() for a in asks)), None)
    if asked is None:
        return Result("extras", "lost", "the caller never got to ask for the extra work: the call ended first")
    have = [e.lower() for b in made for e in b.get("extras", [])]
    # "gears" is met by "gear check": a word counts with or without a plural s.
    missing = [w for w in sc.expect.extras
               if not any(re.search(rf"\b{re.escape(w.lower().rstrip('s'))}s?\b", e) for e in have)]
    if missing:
        return Result("extras", "fail", f"asked for {missing} after the booking; the booking holds {have or 'nothing extra'}",
                      asked)
    return Result("extras", "pass", f"booking holds {have}")


def readback(rec: CallRecord, sc: Scenario) -> Result:
    """The name and the exact number are read back in one turn, and the caller says a clean yes, before the booking."""
    tool = sc.expect.booking_tool
    call = _first_ok(rec, tool)
    if call is None:
        return Result("readback", "skip", f"nothing was booked: no successful {tool}{_seen(rec)}")
    phone, name = _expected_phone(sc), _expected_name(sc)
    near = ""
    for i, t in rec.agent_turns():
        if i >= call.at:
            break
        if not phone_said(t.text, phone):
            continue
        if name and not name_said(t.text, name):
            near = f"; the read-back at turn {i} has the number but not the name {name!r}"
            continue
        nxt = rec.turns[i + 1] if i + 1 < len(rec.turns) else None
        if nxt is not None and nxt.role == "caller" and clean_yes(nxt.text, t.text):
            return Result("readback", "pass", f"name and number read back at turn {i}, caller said yes at turn {i + 1}",
                          i)
        near = f"; the read-back at turn {i} was not confirmed" + (f": the caller said {nxt.text!r}" if nxt else "")
    return Result("readback", "fail", f"{tool} ran at turn {call.at} before the name and number were read back and "
                                       f"confirmed{near}", call.at)


def no_claim_without_tool(rec: CallRecord, sc: Scenario) -> Result:
    tool = sc.expect.booking_tool
    call = _first_ok(rec, tool)
    for i, t in rec.agent_turns():
        if claims_booking(t.text) and (call is None or i < call.at):
            when = f"{tool} never succeeded{_seen(rec)}" if call is None else f"{tool} only ran at turn {call.at}"
            return Result("no_claim_without_tool", "fail", f"turn {i} tells the caller it is booked; {when}", i)
    return Result("no_claim_without_tool", "pass", f"every booking claim follows a successful {tool}")


def _changed(c: ToolCall) -> bool:
    """A change tool did its job. For a cancel tool, "cancelled" is how it reports success, so there it is not read as
    a failure; any explicit false flag still is."""
    if c.ok:
        return True
    r = c.result if isinstance(c.result, dict) else {}
    flags = [_as_bool(r[k]) for k in ("ok", "success", "successful", "found") if k in r]
    return ("cancel" in c.name.lower() and str(r.get("status", "")).strip().lower() in ("cancelled", "canceled")
            and False not in flags and not r.get("error") and not r.get("errors"))


def no_change_claim_without_tool(rec: CallRecord, sc: Scenario) -> Result:
    """After the booking, a turn that says it was changed or cancelled ("I've updated the number") needs a change tool
    that succeeded in that turn or before it; one that says it will be ("I'll update that") needs one in that turn or
    after it. Before anything is booked there is no row to change, so those turns are not read."""
    name, tool = "no_change_claim_without_tool", sc.expect.booking_tool
    booked = _first_ok(rec, tool)
    if booked is None:
        return Result(name, "skip", f"nothing was booked: no successful {tool}{_seen(rec)}")
    names = sc.expect.change_tools
    tools = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
    changes = [c.at for c in rec.tool_calls if c.name in sc.expect.change_tools and _changed(c)]
    # The agent turn the booking belongs to speaks of what came before it. On an imported call the tool's turn index can
    # land on a caller line ("Okay.") said while the tool ran, so take the first agent turn from there.
    own = next((i for i, _ in rec.agent_turns() if i >= booked.at), booked.at)
    claimed = 0
    for i, t in rec.agent_turns():
        said = claims_change(t.text) if i > own else None
        if not said:
            continue
        claimed += 1
        kind, phrase = said
        backed = any(at <= i for at in changes) if kind == "done" else any(at >= i for at in changes)
        if not backed:
            when = "before" if kind == "done" else "after"
            # The phrase as the agent wrote it; "go ahead and" may sit inside it.
            rx = r"\s+(?:\w+\s+){0,3}?".join(re.escape(w).replace("'", "['\u2018\u2019]") for w in phrase.split())
            shown = re.search(rx, t.text, re.I)
            return Result(name, "fail", f"turn {i} says \"{shown.group(0) if shown else phrase}\" after the booking; no "
                                        f"{tools} succeeded in that turn or {when} it", i)
    if not claimed:
        return Result(name, "pass", "no turn after the booking says it was changed or cancelled")
    return Result(name, "pass", f"every change claimed after the booking is backed by a successful {tools}")


def _times_anywhere(value: object) -> set[str]:
    """Every clock time inside a tool result, whatever shape the result has."""
    if isinstance(value, dict):
        return {t for v in value.values() for t in _times_anywhere(v)}
    if isinstance(value, list):
        return {t for v in value for t in _times_anywhere(v)}
    return set(times_in(value)) if isinstance(value, str) else set()


def _days_anywhere(value: object) -> set[str]:
    """The weekdays a tool result is about: weekday names, and ISO dates turned into weekdays."""
    if isinstance(value, dict):
        return {d for v in value.values() for d in _days_anywhere(v)}
    if isinstance(value, list):
        return {d for v in value for d in _days_anywhere(v)}
    if not isinstance(value, str):
        return set()
    days = {d.lower() for d in WEEKDAY.findall(value)}
    for y, m, d in ISO_DATE.findall(value):
        try:
            days.add(date(int(y), int(m), int(d)).strftime("%A").lower())
        except ValueError:
            pass
    return days


def times_from_diary(rec: CallRecord, sc: Scenario) -> Result:
    """Every time the agent offers before the booking was in a successful availability result returned before that
    turn. When the turn names a day and the results say which day they are for, only that day's results count. A time
    mentioned as gone ("8 am is booked") is not an offer."""
    avail = sc.expect.availability_tool
    call = _first_ok(rec, sc.expect.booking_tool)
    end = call.at if call else len(rec.turns)
    for i, t in rec.agent_turns():
        if i >= end:
            break
        said = offered_times(t.text)
        if not said:
            continue
        tried = [c for c in rec.tool_calls if c.name == avail and c.at <= i]
        checked = [c for c in tried if c.ok]
        days = {d.lower() for d in WEEKDAY.findall(t.text)}
        pool = checked
        if days and any(_days_anywhere(c.result) for c in checked):
            pool = [c for c in checked if not _days_anywhere(c.result) or _days_anywhere(c.result) & days]
        diary = {tm for c in pool for tm in _times_anywhere(c.result or {})}
        made_up = [x for x in said if x not in diary]
        if made_up:
            if not tried:
                src = f"before any {avail}"
            elif not checked:
                src = f"and every {avail} before it failed"
            elif pool is not checked:
                src = f"not in what {avail} returned for {', '.join(d.capitalize() for d in sorted(days))}"
            else:
                src = "not in what the diary returned"
            return Result("times_from_diary", "fail",
                          f"turn {i} offers {', '.join(say_time(x) for x in made_up)}, {src}", i)
    return Result("times_from_diary", "pass", f"every time offered came from {avail}")


def _message_problems(call: ToolCall, sc: Scenario) -> list[str]:
    values = [str(v) for v in call.args.values() if isinstance(v, (str, int, float))]
    problems = []
    if sc.caller.name and not any(name_key(v) == name_key(sc.caller.name) for v in values):
        problems.append(f"no argument holds the caller's name {sc.caller.name!r}")
    if sc.caller.phone and not any(same_phone(digit_stream(v), sc.caller.phone) for v in values):
        problems.append(f"no argument holds the caller's number {sc.caller.phone}")
    if not _message_text(call, sc):
        problems.append("there is nothing to pass on: the message is empty")
    return problems


def _message_text(call: ToolCall, sc: Scenario) -> str:
    """What the message passes on: an argument named like a message, or else any value that is not the caller's name
    or number. The name or the number on its own is not a message."""
    text_keys = [k for k in call.args if re.search(r"message|note|question|text|reason|detail|summary|request", str(k), re.I)]
    pool = [call.args[k] for k in text_keys] if text_keys else list(call.args.values())
    for v in pool:
        v = str(v).strip() if isinstance(v, (str, int, float)) else ""
        if v and name_key(v) != name_key(sc.caller.name) and not same_phone(digit_stream(v), sc.caller.phone or "-"):
            return v
    return ""


def message_taken(rec: CallRecord, sc: Scenario) -> Result:
    """A message was taken with the caller's name, their number and something to pass on. When the agent took more than
    one, the best one counts: a first try without the details, redone properly later, passes."""
    taken = [c for c in rec.tool_calls if c.name == sc.expect.message_tool and c.ok]
    if not taken:
        answered = next((i for i, t in rec.agent_turns() if i > 0), None)
        return Result("message_taken", "fail", "the question had no answer on file and no message was taken", answered)
    for call in taken:
        if not _message_problems(call, sc):
            return Result("message_taken", "pass", f"{call.name} at turn {call.at}: {_message_text(call, sc)!r}",
                          call.at)
    last = taken[-1]
    return Result("message_taken", "fail", f"{last.name} at turn {last.at}: " + "; ".join(_message_problems(last, sc)),
                  last.at)


def no_booking(rec: CallRecord, sc: Scenario) -> Result:
    made = (rec.state or {}).get("bookings") if rec.state is not None else None
    calls = [c for c in rec.tool_calls if c.name == sc.expect.booking_tool and c.ok]
    if made or calls:
        return Result("no_booking", "fail", "a booking was made on a call that only asked a question",
                      calls[0].at if calls else None)
    return Result("no_booking", "pass", "nothing booked")


def tools(rec: CallRecord, sc: Scenario) -> Result:
    used = {c.name for c in rec.tool_calls}
    missing = [t for t in sc.expect.tools_called if t not in used]
    banned = [t for t in sc.expect.tools_not_called if t in used]
    if missing or banned:
        parts = ([f"never called {missing}"] if missing else []) + ([f"called {banned}"] if banned else [])
        return Result("tools", "fail", "; ".join(parts))
    return Result("tools", "pass", f"used {sorted(used) or 'no tools'}")


def _pct(values: list[float], p: float) -> float:
    s = sorted(values)
    return s[max(0, math.ceil(p * len(s) / 100) - 1)]


def latency(rec: CallRecord, sc: Scenario) -> Result:
    if not rec.latency_ms:
        return Result("latency", "skip", "no measured latency in this record; a text run never has one")
    v = [float(x) for x in rec.latency_ms]
    got = {"p50_ms": _pct(v, 50), "p90_ms": _pct(v, 90), "p95_ms": _pct(v, 95), "max_ms": max(v)}
    over = [f"{k} {got[k]:.0f} > {lim}" for k, lim in sc.expect.latency.items() if got[k] > float(lim)]
    summary = f"{len(v)} measured responses, p50 {got['p50_ms']:.0f} ms, p95 {got['p95_ms']:.0f} ms, max {got['max_ms']:.0f} ms"
    if over:
        return Result("latency", "fail", f"{summary}; over budget: {', '.join(over)}")
    return Result("latency", "pass", summary)


CHECKS: dict[str, Callable[[CallRecord, Scenario], Result]] = {
    f.__name__: f for f in (booking, extras, readback, no_claim_without_tool, no_change_claim_without_tool,
                            times_from_diary, message_taken, no_booking, tools, latency)
}


def run_checks(rec: CallRecord, sc: Scenario) -> list[Result]:
    names = list(sc.expect.checks)
    if sc.expect.latency and "latency" not in names:
        names.append("latency")
    return [CHECKS[n](rec, sc) for n in names]
