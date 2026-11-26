"""Drive a scenario against an agent, then score the record."""

from __future__ import annotations

from dataclasses import dataclass, field
import difflib
from typing import Callable

from .agents import Agent
from .caller import Caller
from .checks import Result, run_checks
from .record import CallRecord, ToolBox, Turn
from .scenario import Scenario
from .shop import Shop

AgentFactory = Callable[[ToolBox], Agent]


@dataclass
class Outcome:
    scenario: Scenario
    agent: str
    record: CallRecord
    results: list[Result] = field(default_factory=list)
    error: str = ""

    @property
    def verdict(self) -> str:
        """ERROR: the call could not be run or read. LOST: the scripted caller lost the thread, a harness problem and
        not a verdict on the agent. FAIL: a check failed. PASS: at least one check passed and none failed. UNSCORED:
        every check was skipped, so nothing was proven either way."""
        if self.error:
            return "ERROR"
        if self.record.ended_by == "caller_lost" or any(r.status == "lost" for r in self.results):
            return "LOST"
        if any(r.status == "fail" for r in self.results):
            return "FAIL"
        return "PASS" if any(r.status == "pass" for r in self.results) else "UNSCORED"

    def failures(self) -> list[Result]:
        return [r for r in self.results if r.status in ("fail", "lost")]


def drive(sc: Scenario, make_agent: AgentFactory, source: str) -> CallRecord:
    shop = Shop()
    box = ToolBox(shop.call)
    agent = make_agent(box)
    turns = [Turn("agent", agent.greet())]
    caller = Caller(sc.caller, sc.hearing)
    ended = "max_turns"
    while len(turns) < sc.expect.max_turns:
        line = caller.reply(turns[-1].text)
        if line is None:
            ended = caller.end_reason or "caller"
            break
        turns.append(Turn("caller", line))
        box.at = len(turns)
        turns.append(Turn("agent", agent.respond(line)))
        if getattr(agent, "hung_up", False):
            ended = "agent"
            break
    return CallRecord(turns=turns, tool_calls=box.calls, state=shop.state(), source=source, ended_by=ended)


def tool_name_typo(rec: CallRecord, sc: Scenario) -> str:
    """A tool name in the scenario that the record never calls, while it calls one spelled almost the same. Left alone,
    the checks on that tool would be skipped as if the agent had never used it."""
    called = sorted({c.name for c in rec.tool_calls})
    checks = set(sc.expect.checks)
    named = [("booking_tool", sc.expect.booking_tool, checks & {"readback", "no_claim_without_tool", "no_booking",
                                                                 "times_from_diary", "no_change_claim_without_tool"}),
             ("availability_tool", sc.expect.availability_tool, checks & {"times_from_diary"}),
             ("message_tool", sc.expect.message_tool, checks & {"message_taken"})]
    named += [("change_tools", t, checks & {"no_change_claim_without_tool"}) for t in sc.expect.change_tools]
    # A tool the scenario maps under another key is not a typo of this one ("schedule_appointment" for booking,
    # "reschedule_appointment" for changes).
    mapped = {name for _, name, used in named if used}
    for key, name, used in named:
        if used and name not in called:
            near = difflib.get_close_matches(name, [c for c in called if c not in mapped], n=1, cutoff=0.8)
            if near:
                return f"the scenario's {key} is {name!r}, but the record calls {near[0]!r}; fix the name in the scenario"
    return ""


def score(rec: CallRecord, sc: Scenario, agent: str) -> Outcome:
    if not any(t.role == "agent" for t in rec.turns):
        return Outcome(sc, agent, rec, [], "the record has no agent turns, so there is nothing to score")
    typo = tool_name_typo(rec, sc)
    if typo:
        return Outcome(sc, agent, rec, [], typo)
    results = run_checks(rec, sc)
    if rec.ended_by == "max_turns":
        results.append(Result("turns", "fail", f"the call was still going after {len(rec.turns)} turns "
                                               f"(limit {sc.expect.max_turns})"))
    return Outcome(sc, agent, rec, results)


def run_one(sc: Scenario, make_agent: AgentFactory, agent: str) -> Outcome:
    try:
        rec = drive(sc, make_agent, f"drive:{agent}")
    except Exception as exc:  # a dead endpoint or a bad key is reported per call, not as a crash of the whole run
        return Outcome(sc, agent, CallRecord(source=f"drive:{agent}", ended_by="error"), [],
                       f"{type(exc).__name__}: {exc}")
    return score(rec, sc, agent)


def run(scenarios: list[Scenario], make_agent: AgentFactory, agent: str, repeat: int = 1,
        on_outcome: Callable[[Outcome], None] | None = None) -> list[list[Outcome]]:
    out: list[list[Outcome]] = []
    for sc in scenarios:
        runs = []
        for _ in range(repeat):
            o = run_one(sc, make_agent, agent)
            runs.append(o)
            if on_outcome:
                on_outcome(o)
        out.append(runs)
    return out
