"""Terminal output. Plain text with optional color; every failure names the check and shows the turn that proves it."""

from __future__ import annotations

import os
import sys

from .runner import Outcome

COLORS = {"PASS": "32", "FAIL": "31", "FLAKY": "33", "LOST": "35", "ERROR": "35", "UNSCORED": "33", "dim": "2",
          "bold": "1"}
NOT_SCORED = ("ERROR", "LOST", "UNSCORED")


class Painter:
    def __init__(self, mode: str = "auto") -> None:
        tty = sys.stdout.isatty() and "NO_COLOR" not in os.environ
        self.on = mode == "always" or (mode == "auto" and tty)

    def __call__(self, text: str, key: str) -> str:
        return f"\033[{COLORS[key]}m{text}\033[0m" if self.on and key in COLORS else text


def _clip(text: str, n: int = 104) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


def verdict_of(runs: list[Outcome]) -> tuple[str, str]:
    passed = sum(o.verdict == "PASS" for o in runs)
    if len(runs) == 1:
        return runs[0].verdict, ""
    ratio = f"{passed}/{len(runs)}"
    unscored = next((v for v in NOT_SCORED if any(o.verdict == v for o in runs)), None)
    if unscored:
        return unscored, ratio      # a run the harness could not score says nothing about the agent being flaky
    if passed == len(runs):
        return "PASS", ratio
    return ("FAIL" if passed == 0 else "FLAKY"), ratio


def exit_code(results: list[list[Outcome]]) -> int:
    """0: everything passed. 1: a check failed. 2: something could not be scored (error, lost call, nothing scored)."""
    verdicts = {o.verdict for runs in results for o in runs}
    if verdicts & set(NOT_SCORED) or not verdicts:
        return 2
    return 1 if "FAIL" in verdicts else 0


def print_run(results: list[list[Outcome]], agent: str, paint: Painter, show_transcript: bool = False) -> int:
    n = len(results[0]) if results else 0
    noun = "scenario" if len(results) == 1 else "scenarios"
    print(paint(f"callproof  {len(results)} {noun} against {agent}" + (f", {n} runs each" if n > 1 else ""), "bold"))
    print()
    tally: dict[str, int] = {}
    for runs in results:
        v, ratio = verdict_of(runs)
        tally[v] = tally.get(v, 0) + 1
        sc = runs[0].scenario
        turns = len(runs[0].record.turns)
        label = f"{v:<5}" + (f" {ratio}" if ratio else "")
        print(f" {paint(f'{label:<9}', v)} {sc.id:<24} {_clip(sc.title, 46):<46} {paint(f'{turns} turns', 'dim')}")
        bad = next((o for o in runs if o.verdict != "PASS"), None)
        if bad is None:
            _skips(runs[0], paint)
            continue
        if bad.error:
            print(f"        {bad.error}")
        elif bad.verdict == "LOST":
            print("        the scripted caller lost the thread: a harness problem, not a verdict on the agent")
        elif bad.verdict == "UNSCORED":
            print("        nothing was scored: every check was skipped")
        for r in bad.failures():
            print(f"        {r.check}: {r.detail}")
            if r.turn is not None and 0 <= r.turn < len(bad.record.turns):
                t = bad.record.turns[r.turn]
                print(paint(f"          turn {r.turn} {t.role}: {_clip(t.text)}", "dim"))
        _skips(bad, paint)
        if show_transcript:
            for i, t in enumerate(bad.record.turns):
                print(paint(f"          {i:>2} {t.role:<6} {_clip(t.text, 110)}", "dim"))
    print()
    print(", ".join(f"{k.lower()} {v}" for k, v in sorted(tally.items())))
    return exit_code(results)


def _skips(o: Outcome, paint: Painter) -> None:
    for r in o.results:
        if r.status == "skip":
            print(paint(f"        skipped {r.check}: {r.detail}", "dim"))


def print_matrix(rows: list[tuple[str, tuple[str, str] | None, str, list[Outcome]]], scenario_ids: list[str],
                 paint: Painter) -> None:
    head = " ".join(f"{sid[:2]:>4}" for sid in scenario_ids)
    wide = max([24] + [len(r[0]) + 2 for r in rows])
    by_wide = max([25] + [len(r[1][0][:2]) + len(r[1][1]) + 3 for r in rows if r[1]])
    print(f"{'agent':<{wide}}{head}   {'caught by':<{by_wide}}bug")
    for label, caught, bug, outs in rows:
        cells = []
        for o in outs:
            mark = "ok" if o.verdict == "PASS" else ("FAIL" if o.verdict == "FAIL" else o.verdict[:4])
            cells.append(paint(f"{mark:>4}", "PASS" if mark == "ok" else o.verdict))
        by = f"{caught[0][:2]} {caught[1]}" if caught else ""
        print(f"{label:<{wide}}{' '.join(cells)}   {by:<{by_wide}}{paint(bug or 'none: follows every rule', 'dim')}")
