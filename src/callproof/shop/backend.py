"""Tidewater Bike Works: the fictional shop behind the bundled agent. Fake data, a frozen clock, every tool call recorded.

The agent under test only reaches the diary through these tools, so the shop's end state is the ground truth a check
can trust. What the agent *says* it did is never evidence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
import re

from ..normalize import digit_stream, name_key, say_time, to_hhmm

TODAY = date(2026, 12, 1)          # a Tuesday
NOW = time(16, 40)                 # late afternoon: nothing is left today
OPEN_WEEKDAYS = {1, 2, 3, 4, 5}    # Tuesday to Saturday
SHORT_SLOTS = [f"{h:02d}:{m:02d}" for h in range(8, 17) for m in (0, 30)]   # 08:00 .. 16:30
LONG_SLOTS = ["08:00", "08:30", "09:00", "09:30", "10:00"]                  # full-day jobs drop off early
JOBS = {"tune-up": "long", "flat repair": "short", "brake service": "short"}
ALREADY_TAKEN = {("2026-12-02", "08:00"), ("2026-12-03", "08:00"), ("2026-12-03", "09:00")}
BOOK_AHEAD_DAYS = 21

POLICY = [
    (("hour", "open", "close", "saturday", "sunday", "monday"),
     "Open Tuesday to Saturday, 8 am to 5 pm. Closed Sunday and Monday."),
    (("price", "cost", "how much", "charge", "fee"),
     "Tune-up USD 85. Flat repair USD 20 plus the tube. Brake service USD 45 per wheel."),
    (("e-bike", "ebike", "electric", "motor", "battery"),
     "We service e-bike brakes, tyres and gears. We do not repair e-bike motors or batteries."),
    (("pay", "card", "cash"), "Card or cash, paid at pick-up."),
]


def _weekday(d: date) -> str:
    return d.strftime("%A")


@dataclass
class Booking:
    reference: str
    name: str
    phone: str
    bike: str
    job: str
    date: str
    time: str
    extras: list[str] = field(default_factory=list)


class Shop:
    TOOLS = ("check_availability", "book_service", "add_to_booking", "lookup_policy", "take_message")

    def __init__(self) -> None:
        self.bookings: dict[str, Booking] = {}
        self.messages: list[dict] = []
        self.taken = set(ALREADY_TAKEN)
        self._next = 1001

    # -- dispatch -------------------------------------------------------------------------------------------------
    def call(self, tool: str, args: dict) -> dict:
        if tool not in self.TOOLS:
            return {"ok": False, "error": f"unknown tool {tool!r}"}
        if not isinstance(args, dict):
            return {"ok": False, "error": "arguments must be an object"}
        try:
            return getattr(self, tool)(**args)
        except TypeError as exc:
            return {"ok": False, "error": f"bad arguments for {tool}: {exc}"}

    # -- tools ----------------------------------------------------------------------------------------------------
    def check_availability(self, date: str, job: str) -> dict:
        day = self._parse_day(date)
        if isinstance(day, dict):
            return day
        if job not in JOBS:
            return {"ok": False, "error": f"job must be one of {sorted(JOBS)}"}
        if day.weekday() not in OPEN_WEEKDAYS:
            return {"ok": False, "message": f"Closed on {_weekday(day)}s.", "next_open_day": self._next_open(day)}
        times = self._open_times(day, job)
        out = {"ok": True, "date": day.isoformat(), "weekday": _weekday(day), "job": job, "open_times": times}
        if not times:
            out["message"] = "Nothing left that day."
            out["next_open_day"] = self._next_open(day)
        return out

    def book_service(self, name: str, phone: str, bike: str, job: str, date: str, time: str, notes: str = "") -> dict:
        day = self._parse_day(date)
        if isinstance(day, dict):
            return day
        if job not in JOBS:
            return {"ok": False, "error": f"job must be one of {sorted(JOBS)}"}
        slot = to_hhmm(str(time))
        if not slot or slot not in self._open_times(day, job):
            return {"ok": False, "error": f"{time} on {day.isoformat()} is not open for a {job}; check availability first"}
        digits = digit_stream(str(phone))
        if not 9 <= len(digits) <= 11:
            return {"ok": False, "error": "phone must have 9 to 11 digits"}
        if not name_key(name):
            return {"ok": False, "error": "name is required"}
        ref = f"TW-{self._next}"
        self._next += 1
        self.taken.add((day.isoformat(), slot))
        self.bookings[ref] = Booking(ref, " ".join(str(name).split()), digits, str(bike).strip(), job,
                                     day.isoformat(), slot, [notes.strip()] if notes.strip() else [])
        return {"ok": True, "reference": ref, "say_reference_as": "T W, " + " ".join(ref[3:]),
                "date": day.isoformat(), "time": say_time(slot)}

    def add_to_booking(self, reference: str, item: str) -> dict:
        b = self.bookings.get(str(reference).upper().replace(" ", ""))
        if not b:
            return {"ok": False, "error": f"no booking {reference}"}
        if not str(item).strip():
            return {"ok": False, "error": "item is required"}
        b.extras.append(str(item).strip())
        return {"ok": True, "reference": b.reference, "extras": list(b.extras)}

    def lookup_policy(self, topic: str) -> dict:
        t = str(topic).lower()
        for words, answer in POLICY:
            if any(w in t for w in words):
                return {"found": True, "answer": answer}
        return {"found": False, "answer": "Nothing on file. Do not guess: take a message for the owner."}

    def take_message(self, name: str, phone: str, message: str) -> dict:
        digits = digit_stream(str(phone))
        if not 9 <= len(digits) <= 11:
            return {"ok": False, "error": "phone must have 9 to 11 digits"}
        self.messages.append({"name": " ".join(str(name).split()), "phone": digits, "message": str(message).strip()})
        return {"ok": True, "note": "The owner calls back within one working day."}

    # -- state ----------------------------------------------------------------------------------------------------
    def state(self) -> dict:
        return {"bookings": [vars(b) | {"extras": list(b.extras)} for b in self.bookings.values()],
                "messages": [dict(m) for m in self.messages]}

    # -- helpers --------------------------------------------------------------------------------------------------
    def _parse_day(self, raw: str) -> date | dict:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(raw).strip()):
            return {"ok": False, "error": "date must be YYYY-MM-DD"}
        try:
            day = datetime.strptime(str(raw).strip(), "%Y-%m-%d").date()
        except ValueError:
            return {"ok": False, "error": "date must be a real YYYY-MM-DD date"}
        if day < TODAY:
            return {"ok": False, "error": f"{day.isoformat()} has passed; today is {TODAY.isoformat()}"}
        if day > TODAY + timedelta(days=BOOK_AHEAD_DAYS):
            return {"ok": False, "error": f"bookings open {BOOK_AHEAD_DAYS} days ahead"}
        return day

    def _open_times(self, day: date, job: str) -> list[str]:
        if day.weekday() not in OPEN_WEEKDAYS:
            return []
        slots = LONG_SLOTS if JOBS[job] == "long" else SHORT_SLOTS
        out = [s for s in slots if (day.isoformat(), s) not in self.taken]
        if day == TODAY:
            out = [s for s in out if s > NOW.strftime("%H:%M")]
        return out

    def _next_open(self, day: date) -> str:
        d = day + timedelta(days=1)
        while d.weekday() not in OPEN_WEEKDAYS:
            d += timedelta(days=1)
        return d.isoformat()


def today_line() -> str:
    return f"Today is {_weekday(TODAY)}, {TODAY.isoformat()}, and the time is {NOW.strftime('%H:%M')}."
