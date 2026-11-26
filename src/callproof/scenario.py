"""Scenario files (TOML): who calls, how the phone line delivers what they say, and what must be true afterwards."""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from importlib import resources
from pathlib import Path
import tomllib

from .normalize import digit_stream, to_hhmm

PHONE_STYLES = ("digits", "words", "oh", "double")
NAME_STYLES = ("plain", "spelled", "misheard")
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "asap")
BOOKING_KEYS = ("name", "phone", "job", "date", "time")
LATENCY_KEYS = ("p50_ms", "p90_ms", "p95_ms", "max_ms")


class ScenarioError(ValueError):
    pass


@dataclass
class CallerFacts:
    opening: str
    job: str = ""
    bike: str = ""
    day: str = ""                  # a weekday name, or "asap"
    time: str = "first"            # first | last | HH:MM
    name: str = ""
    phone: str = ""                # digits
    phone_first: str = ""          # a wrong number said first by mistake, corrected at the read-back or the booking
    extras_after: list[str] = field(default_factory=list)   # asked for after the booking is confirmed
    question: str = ""             # asked when the agent offers anything else


@dataclass
class Hearing:
    phone: str = "digits"          # how the number reaches the agent: digits | words | oh | double
    name: str = "plain"            # plain | spelled (letters in one go) | misheard (wrong first, corrected later)
    heard_as: str = ""             # what speech-to-text produced first, for misheard


@dataclass
class Expect:
    checks: list[str] = field(default_factory=list)
    booking: dict | None = None
    extras: list[str] = field(default_factory=list)
    tools_called: list[str] = field(default_factory=list)
    tools_not_called: list[str] = field(default_factory=list)
    max_turns: int = 30
    latency: dict = field(default_factory=dict)       # p50_ms / p90_ms / p95_ms / max_ms, scored only on measured calls
    # Tool names, so the same checks read a real call whose tools are named differently.
    booking_tool: str = "book_service"
    availability_tool: str = "check_availability"
    message_tool: str = "take_message"
    change_tools: list[str] = field(default_factory=lambda: ["update_booking", "cancel_booking", "add_to_booking"])


@dataclass
class Scenario:
    id: str
    title: str
    bug: str
    caller: CallerFacts
    hearing: Hearing
    expect: Expect


def _build(cls, data: dict, where: str):
    allowed = {f.name for f in fields(cls)}
    extra = set(data) - allowed
    if extra:
        raise ScenarioError(f"{where}: unknown keys {sorted(extra)} (allowed: {sorted(allowed)})")
    return cls(**data)


def _strings(obj, names: tuple[str, ...], where: str) -> None:
    for n in names:
        if not isinstance(getattr(obj, n), str):
            raise ScenarioError(f"{where}: {n} must be a string")


def _string_list(value, where: str) -> None:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ScenarioError(f"{where} must be a list of strings")


def _check_caller(c: CallerFacts, sid: str) -> None:
    _strings(c, ("opening", "job", "bike", "day", "time", "name", "phone", "phone_first", "question"), f"{sid} [caller]")
    _string_list(c.extras_after, f"{sid} [caller] extras_after")
    c.day = c.day.lower()
    if c.day and c.day not in DAYS:
        raise ScenarioError(f"{sid} [caller]: day must be a weekday or 'asap', not {c.day!r}")
    if c.time not in ("first", "last"):
        hhmm = to_hhmm(c.time)
        if not hhmm:
            raise ScenarioError(f"{sid} [caller]: time must be first, last or a clock time like 08:30, not {c.time!r}")
        c.time = hhmm
    c.phone = digit_stream(c.phone)
    c.phone_first = digit_stream(c.phone_first)
    if c.phone_first and (not c.phone or c.phone_first == c.phone):
        raise ScenarioError(f"{sid} [caller]: phone_first is the wrong number said first, so it needs `phone` and must "
                            "differ from it")


def _check_expect(e: Expect, sid: str) -> None:
    from .checks import CHECKS  # local import: checks imports scenario types

    where = f"{sid} [expect]"
    for name in ("checks", "extras", "tools_called", "tools_not_called", "change_tools"):
        _string_list(getattr(e, name), f"{where} {name}")
    unknown = [c for c in e.checks if c not in CHECKS]
    if unknown:
        raise ScenarioError(f"{sid}: unknown checks {unknown} (known: {sorted(CHECKS)})")
    if "extras" in e.checks and not e.extras:
        raise ScenarioError(f"{where}: the extras check needs `extras`, the words the booking must hold afterwards "
                            "(for example extras = [\"gears\"])")
    if isinstance(e.max_turns, bool) or not isinstance(e.max_turns, int) or e.max_turns < 4:
        raise ScenarioError(f"{where}: max_turns must be a whole number, 4 or more")
    _strings(e, ("booking_tool", "availability_tool", "message_tool"), where)
    if "no_change_claim_without_tool" in e.checks and not e.change_tools:
        raise ScenarioError(f"{where}: no_change_claim_without_tool needs `change_tools`, the tools that change or "
                            "cancel a booking")
    if e.booking is not None:
        if not isinstance(e.booking, dict):
            raise ScenarioError(f"{where}: booking must be a table")
        extra = set(e.booking) - set(BOOKING_KEYS)
        if extra:
            raise ScenarioError(f"{where}: unknown booking keys {sorted(extra)} (allowed: {list(BOOKING_KEYS)})")
        if not all(isinstance(v, str) for v in e.booking.values()):
            raise ScenarioError(f"{where}: booking values must be strings (quote phone numbers and times)")
        if "phone" in e.booking:
            e.booking["phone"] = digit_stream(e.booking["phone"])
        if "time" in e.booking:
            hhmm = to_hhmm(e.booking["time"])
            if not hhmm:
                raise ScenarioError(f"{where}: booking time {e.booking['time']!r} is not a clock time")
            e.booking["time"] = hhmm
    if not isinstance(e.latency, dict):
        raise ScenarioError(f"{where}: latency must be a table")
    extra = set(e.latency) - set(LATENCY_KEYS)
    if extra:
        raise ScenarioError(f"{where}: unknown latency keys {sorted(extra)} (allowed: {list(LATENCY_KEYS)})")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0 for v in e.latency.values()):
        raise ScenarioError(f"{where}: latency budgets must be positive numbers of milliseconds")


def parse(data: dict, scenario_id: str) -> Scenario:
    top = set(data) - {"title", "bug", "caller", "hearing", "expect"}
    if top:
        raise ScenarioError(f"{scenario_id}: unknown sections {sorted(top)}")
    if not isinstance(data.get("caller"), dict) or "opening" not in data["caller"]:
        raise ScenarioError(f"{scenario_id}: [caller] needs an opening line")
    for section in ("hearing", "expect"):
        if not isinstance(data.get(section, {}), dict):
            raise ScenarioError(f"{scenario_id}: [{section}] must be a table")
    caller = _build(CallerFacts, dict(data["caller"]), f"{scenario_id} [caller]")
    hearing = _build(Hearing, dict(data.get("hearing", {})), f"{scenario_id} [hearing]")
    expect = _build(Expect, dict(data.get("expect", {})), f"{scenario_id} [expect]")
    _check_caller(caller, scenario_id)
    _strings(hearing, ("phone", "name", "heard_as"), f"{scenario_id} [hearing]")
    if hearing.phone not in PHONE_STYLES:
        raise ScenarioError(f"{scenario_id}: hearing.phone must be one of {PHONE_STYLES}")
    if hearing.name not in NAME_STYLES:
        raise ScenarioError(f"{scenario_id}: hearing.name must be one of {NAME_STYLES}")
    if hearing.name == "misheard" and not hearing.heard_as:
        raise ScenarioError(f"{scenario_id}: misheard needs heard_as")
    _check_expect(expect, scenario_id)
    title, bug = data.get("title", scenario_id), data.get("bug", "")
    if not isinstance(title, str) or not isinstance(bug, str):
        raise ScenarioError(f"{scenario_id}: title and bug must be strings")
    return Scenario(scenario_id, title, bug, caller, hearing, expect)


def load(path: str | Path) -> Scenario:
    p = Path(path)
    try:
        data = tomllib.loads(p.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ScenarioError(f"{p.name}: {exc}") from exc
    return parse(data, p.stem)


def load_many(paths: list[str | Path]) -> list[Scenario]:
    files: list[Path] = []
    for raw in paths:
        p = Path(raw)
        files.extend(sorted(p.glob("*.toml")) if p.is_dir() else [p])
    if not files:
        raise ScenarioError("no scenario files found")
    return [load(f) for f in files]


def bundled() -> list[Scenario]:
    folder = resources.files("callproof").joinpath("scenarios")
    out = []
    for entry in sorted(folder.iterdir(), key=lambda e: e.name):
        if entry.name.endswith(".toml"):
            out.append(parse(tomllib.loads(entry.read_text(encoding="utf-8")), entry.name[:-5]))
    return out
