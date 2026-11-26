"""callproof: scripted phone calls against a voice agent, scored on what it did, not on what it said.

    callproof demo                                   # offline proof: the checks catch eight broken agents
    callproof scenarios                              # the bundled scenarios and the bug each one targets
    callproof run --agent rule                       # drive the offline rule agent
    callproof run --agent chat --model MODEL         # drive a real model (OpenAI-compatible endpoint)
    callproof score call.json --scenario my.toml     # score a real call exported from Retell
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import traceback

from . import __version__
from .agents import BROKEN, OFFLINE, RuleAgent, offline_agent
from .agents.chat import ChatAgent
from .importers import load_record
from .report import Painter, print_matrix, print_run
from .runner import run, score
from .scenario import ScenarioError, bundled, load, load_many
from .shop import prompt as shop_prompt, tool_schema


def _usage(message: str) -> int:
    """A setup problem, not a verdict: exit 2, like every result that could not be scored."""
    print(message, file=sys.stderr)
    return 2


def _scenarios(paths: list[str]):
    return load_many(paths) if paths else bundled()


def cmd_demo(a: argparse.Namespace) -> int:
    paint = Painter(a.color)
    scs = bundled()
    print(paint(f"callproof demo: {len(scs)} bundled scenarios x {len(OFFLINE)} offline agents, no network, no key",
                "bold"))
    print()
    rows = []
    for cls in [RuleAgent, *BROKEN]:
        outs = [runs[0] for runs in run(scs, cls, cls.label)]
        rows.append((cls, outs))
    print_matrix([(cls.label, cls.caught, cls.bug, outs) for cls, outs in rows], [s.id for s in scs], paint)
    correct_ok = all(o.verdict == "PASS" for o in rows[0][1])
    missed = []
    for cls, outs in rows[1:]:
        sid, check = cls.caught
        o = next((o for o in outs if o.scenario.id == sid), None)
        if o is None or o.verdict != "FAIL" or check not in [r.check for r in o.failures()]:
            missed.append(f"{cls.label} (expected {check} to fail on {sid})")
    print()
    if correct_ok and not missed:
        print(f"The correct agent passed all {len(scs)}. Each of the {len(BROKEN)} broken agents failed its scenario on the "
              "check named for its bug.")
        return 0
    if not correct_ok:
        print(paint("The correct agent failed a scenario: see the first row.", "FAIL"))
    for m in missed:
        print(paint(f"Not caught: {m}", "FAIL"))
    return 1


def cmd_scenarios(a: argparse.Namespace) -> int:
    for sc in _scenarios(a.paths):
        print(f"{sc.id:<26} {sc.title}")
        if sc.bug:
            print(f"{'':<26} bug: {sc.bug}")
        print(f"{'':<26} checks: {', '.join(sc.expect.checks)}")
    return 0


def cmd_run(a: argparse.Namespace) -> int:
    paint = Painter(a.color)
    scs = _scenarios(a.paths)
    if a.only:
        scs = [s for s in scs if any(s.id.startswith(o) for o in a.only)]
        if not scs:
            return _usage(f"no scenario matches --only {' '.join(a.only)}")
    requests = [0]
    if a.agent == "chat":
        if not a.model:
            return _usage("--agent chat needs --model")
        key = os.environ.get(a.api_key_env, "")
        if not key:
            return _usage(f"set {a.api_key_env} (or pick another variable with --api-key-env)")
        text = Path(a.prompt).read_text(encoding="utf-8") if a.prompt else shop_prompt()
        schema = tool_schema()

        def make(box):
            agent = ChatAgent(box, model=a.model, base_url=a.base_url, api_key=key, prompt=text, schema=schema,
                              temperature=a.temperature)
            _orig = agent._complete

            def counted():
                if a.max_requests and requests[0] >= a.max_requests:
                    raise RuntimeError(f"stopped: --max-requests {a.max_requests} reached")
                requests[0] += 1
                return _orig()
            agent._complete = counted
            return agent
        label = f"{a.model} @ {a.base_url}"
    else:
        if a.agent not in OFFLINE:
            return _usage(f"unknown agent {a.agent!r}; offline agents: {', '.join(OFFLINE)}; or use --agent chat")

        def make(box):
            return offline_agent(a.agent, box)
        label = a.agent

    results = run(scs, make, label, repeat=a.repeat)
    code = print_run(results, label, paint, show_transcript=a.transcript)
    if a.agent == "chat":
        print(paint(f"{requests[0]} chat completion requests", "dim"))
    if a.save:
        out = Path(a.save)
        out.mkdir(parents=True, exist_ok=True)
        for runs in results:
            for n, o in enumerate(runs, 1):
                stem = f"{o.scenario.id}.{n}"
                (out / f"{stem}.record.json").write_text(o.record.to_json(), encoding="utf-8")
                (out / f"{stem}.result.json").write_text(json.dumps(
                    {"scenario": o.scenario.id, "agent": o.agent, "verdict": o.verdict, "error": o.error,
                     "checks": [vars(r) for r in o.results]}, indent=2), encoding="utf-8")
        print(paint(f"records saved to {out}/", "dim"))
    return code


def cmd_score(a: argparse.Namespace) -> int:
    paint = Painter(a.color)
    sc = load(a.scenario)
    try:
        rec = load_record(a.record, a.format)
    except (OSError, ValueError) as exc:
        print(f"cannot score {a.record}: {exc}", file=sys.stderr)
        return 2
    outcome = score(rec, sc, rec.source)
    return print_run([[outcome]], rec.source, paint, show_transcript=a.transcript)


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    common.add_argument("--color", choices=("auto", "always", "never"), default="auto")
    p = argparse.ArgumentParser(prog="callproof", description=__doc__.split("\n")[0], allow_abbrev=False)
    p.add_argument("--version", action="version", version=f"callproof {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("demo", help="prove the checks catch eight broken agents (offline)", allow_abbrev=False,
                   parents=[common])

    s = sub.add_parser("scenarios", help="list scenarios and the bug each one targets", allow_abbrev=False,
                       parents=[common])
    s.add_argument("paths", nargs="*", help="scenario files or folders (default: bundled)")

    r = sub.add_parser("run", help="drive scenarios against an agent", allow_abbrev=False, parents=[common])
    r.add_argument("paths", nargs="*", help="scenario files or folders (default: bundled)")
    r.add_argument("--agent", default="rule", help="rule, one of the broken agents, or chat")
    r.add_argument("--only", nargs="+", help="scenario id prefixes to run, e.g. 03 06")
    r.add_argument("--repeat", type=int, default=1, help="runs per scenario; a real model is not deterministic")
    r.add_argument("--model", help="chat: model name")
    r.add_argument("--base-url", default="https://api.openai.com/v1", help="chat: OpenAI-compatible base URL")
    r.add_argument("--api-key-env", default="OPENAI_API_KEY", help="chat: variable holding the key")
    r.add_argument("--prompt", help="chat: your own system prompt (it must use the shop's tools)")
    r.add_argument("--temperature", type=float, help="chat: sampling temperature (omitted when not set)")
    r.add_argument("--max-requests", type=int, default=0,
                   help="chat: hard cap on completion requests for the whole run (0 = no cap)")
    r.add_argument("--save", help="folder to write each call record and its results")
    r.add_argument("--transcript", action="store_true", help="print the full transcript of failing calls")

    sc = sub.add_parser("score", help="score a recorded call (Retell get-call JSON or a callproof record)",
                        allow_abbrev=False, parents=[common])
    sc.add_argument("record")
    sc.add_argument("--scenario", required=True, help="what the caller said and what must be true")
    sc.add_argument("--format", default="auto", choices=("auto", "callproof", "retell"))
    sc.add_argument("--transcript", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    if getattr(a, "repeat", 1) < 1:
        return _usage("--repeat must be at least 1")
    try:
        return {"demo": cmd_demo, "scenarios": cmd_scenarios, "run": cmd_run, "score": cmd_score}[a.cmd](a)
    except ScenarioError as exc:
        return _usage(f"scenario error: {exc}")
    except OSError as exc:
        return _usage(f"error: {exc}")
    except Exception:  # exit 1 means "a check failed"; a crash must never read as that
        traceback.print_exc()
        return 2


if __name__ == "__main__":
    sys.exit(main())
