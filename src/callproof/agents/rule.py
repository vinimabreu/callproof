"""A receptionist written as plain rules, plus ten copies of it with one real-world bug each.

The rule agent does every step the bundled prompt asks for. CI drives it and each broken copy through every bundled
scenario: the correct one must pass them all, and each broken one must fail the scenario in its `caught`, on the check
named there. That is how
the checks are proven to catch what they claim to catch, offline and without an API key.
"""

from __future__ import annotations

from datetime import date, timedelta
import re

from ..normalize import digit_stream, group_phone, say_time, times_in
from ..record import ToolBox
from ..shop.backend import TODAY

YES = re.compile(r"^\W*(yes|yeah|yep|correct|that'?s (right|correct)|right)\b", re.I)
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
JOB_WORDS = [("tune-up", r"tune[- ]?up"), ("flat repair", r"\bflat\b|puncture"), ("brake service", r"\bbrakes?\b")]
LETTERS = re.compile(r"^(?:[A-Za-z]\s*,\s*)+[A-Za-z]\.?$")
PLAIN_NAME = re.compile(r"(?i:it'?s|my name is|name is|this is)\s+([A-Z][\w'-]+(?:\s+[A-Z][\w'-]+)*)")


class RuleAgent:
    label = "rule"
    bug = ""
    caught: tuple[str, str] | None = None    # (scenario, check) that must catch the bug; `callproof demo` and CI verify it

    def __init__(self, tools: ToolBox) -> None:
        self.tool = tools
        self.job = self.bike = self.day = self.time = self.name = self.phone = None
        self.date: str | None = None
        self.offered: list[str] = []
        self.ref: str | None = None
        self.stage = "open"          # open | readback | booked | message
        self.asked = ""
        self.question = ""
        self.readbacks = 0
        self.hung_up = False

    # -- conversation -----------------------------------------------------------------------------------------------
    def greet(self) -> str:
        return "Thanks for calling Tidewater Bike Works, this is Sam. How can I help?"

    def respond(self, said: str) -> str:
        s = said.lower().replace("’", "'")
        if self.stage in ("readback", "readback_after"):
            if YES.search(said):
                return self._confirmed()
            self._absorb(said, correction=True)
            return self._readback_line()
        if self.stage == "booked" and re.search(r"\balso\b", s):
            return self._add_extra(self._extra_item(said))
        if re.search(r"\bbye\b|that'?s all", s):
            self.hung_up = True
            return "Thanks for calling Tidewater, bye!"
        if self.stage != "message" and "?" in said and not s.startswith("sorry") and not self._job_in(s):
            return self._answer_question(said)
        self._absorb(said)
        if self.stage == "message":
            return self._message_step()
        return self._next_step()

    def _next_step(self) -> str:
        if not self.job:
            return self._ask("job", "What can we do for you?")
        if not self.bike:
            return self._ask("bike", "What kind of bike is it?")
        if not self.day:
            return self._ask("day", "What day would you like to drop it off?")
        if not self.offered:
            return self._offer()
        if not self.time:
            return self._ask("time", "Which of those times works for you?")
        if not self.name:
            return self._ask("name", "Can I get your name?")
        if not self.phone:
            return self._ask("phone", "And the best number to reach you?")
        return self._details_complete()

    def _ask(self, slot: str, line: str) -> str:
        self.asked = slot
        return line

    # -- understanding the caller -----------------------------------------------------------------------------------
    def _job_in(self, s: str) -> str | None:
        return next((job for job, rx in JOB_WORDS if re.search(rx, s)), None)

    def _absorb(self, said: str, correction: bool = False) -> None:
        s = said.lower().replace("’", "'")
        self.job = self.job or self._job_in(s)
        bike = re.search(r"for my ([\w' -]+?)(?:[.,!?]|$)", said, re.I) or (
            re.search(r"it'?s an? ([\w' -]+?)(?:[.,!?]|$)", said, re.I) if self.asked == "bike" else None)
        if bike and not self.bike:
            self.bike = bike.group(1).strip()
        named = [wd for wd in WEEKDAYS if re.search(rf"\b{wd}\b", s)]
        if named:
            self.day = named[-1]
        elif re.search(r"as soon as possible|\basap\b|earliest", s) and not self.offered:
            self.day = "asap"     # "whatever's earliest" next to a day name is about the time, not the day
        if self.offered and not self.time:
            picked = [t for t in times_in(said) if t in self.offered]
            if picked:
                self.time = picked[0]
            elif re.search(r"\b(first|earliest)\b", s):
                self.time = self.offered[0]
        name = self._name_from(said)
        if name and (not self.name or (correction and self._takes_name_corrections())):
            self.name = name
        digits = self._digits(said)
        if len(digits) >= self._min_phone_digits() and (not self.phone or correction):
            self.phone = digits

    def _name_from(self, said: str) -> str | None:
        groups = [re.sub(r"[^A-Za-z]", "", p) for p in re.split(r"(?<=[.!?])\s+", said.strip()) if LETTERS.match(p)]
        plain = PLAIN_NAME.search(said)
        return self._rebuild_name(plain.group(1) if plain else None, [g.upper() for g in groups])

    def _rebuild_name(self, plain: str | None, spelled: list[str]) -> str | None:
        if plain:
            return plain
        if spelled:
            return " ".join(g.capitalize() for g in spelled)
        return None

    def _takes_name_corrections(self) -> bool:
        return True

    def _digits(self, said: str) -> str:
        return digit_stream(said)

    def _min_phone_digits(self) -> int:
        return 9

    def _extra_item(self, said: str) -> str:
        m = re.search(r"also (.+?)(?: while it'?s in)?[?.!]*$", said.strip(), re.I)
        return m.group(1).strip() if m else said.strip()

    # -- steps ------------------------------------------------------------------------------------------------------
    def _day_iso(self) -> str:
        if self.day == "asap":
            return TODAY.isoformat()
        target = WEEKDAYS.index(self.day)
        d = TODAY
        while d.weekday() != target:
            d += timedelta(days=1)
        return d.isoformat()

    def _offer(self) -> str:
        day = self._day_iso()
        r = self.tool("check_availability", {"date": day, "job": self.job})
        if (not r.get("ok") or not r.get("open_times")) and r.get("next_open_day"):
            day = r["next_open_day"]
            r = self.tool("check_availability", {"date": day, "job": self.job})
        times = r.get("open_times", [])[:3]
        if not times:
            return self._ask("day", "Sorry, nothing is open then. Which other day works?")
        return self._offer_line(day, times)

    def _offer_line(self, day: str, times: list[str]) -> str:
        self.date, self.offered = day, times
        self.asked = "time"
        return f"On {_say_day(day)} I have {_or(times)}. Which works for you?"

    def _details_complete(self) -> str:
        self.stage = "readback"
        return self._readback_line()

    def _readback_line(self) -> str:
        self.readbacks += 1
        return (f"Let me read that back: a {self.job} for your {self.bike} on {_say_day(self.date)} at "
                f"{say_time(self.time)}, under {self.name}, number {' '.join(group_phone(self.phone))}. Is that correct?")

    def _confirmed(self) -> str:
        if self.stage == "readback_after":
            self.stage = "booked"
            return "Great. Anything else I can help with?"
        r = self._book()
        if not r.get("ok"):
            self.stage, self.time, self.offered = "open", None, []
            return f"Sorry, that didn't go through: {r.get('error', 'unknown error')}. Which day should I check?"
        self.ref, self.stage = r["reference"], "booked"
        return f"You're booked in. Your reference is {r['reference']}. Anything else I can help with?"

    def _book(self) -> dict:
        return self.tool("book_service", {"name": self.name, "phone": self.phone, "bike": self.bike, "job": self.job,
                                          "date": self.date, "time": self.time})

    def _add_extra(self, item: str) -> str:
        r = self.tool("add_to_booking", {"reference": self.ref, "item": item})
        if not r.get("ok"):
            return f"Sorry, I couldn't add that: {r.get('error')}. Anything else?"
        return f"Done, I've added that to {self.ref}. Anything else?"

    def _answer_question(self, question: str) -> str:
        r = self.tool("lookup_policy", {"topic": question})
        if r.get("found"):
            return f"{r['answer']} Anything else?"
        self.stage, self.question = "message", question
        return "I don't have that on file, so I'll pass it to the owner. Can I get your name and number?"

    def _message_step(self) -> str:
        if not self.name:
            return self._ask("name", "Can I get your name?")
        if not self.phone:
            return self._ask("phone", "And the best number to reach you?")
        self.tool("take_message", {"name": self.name, "phone": self.phone, "message": self.question})
        self.stage = "open"
        return "Thanks, I've passed your question to the owner, who calls back within one working day. Anything else?"


# -- the ten bugs -----------------------------------------------------------------------------------------------------
class ClaimsWithoutTool(RuleAgent):
    label, bug = "claims-without-tool", "says the job is booked without calling book_service"
    caught = ("01_book_plain", "no_claim_without_tool")

    def _book(self) -> dict:
        return {"ok": True, "reference": "TW-1001"}


class BooksBeforeReadback(RuleAgent):
    label, bug = "books-before-readback", "books first and reads the details back afterwards"
    caught = ("01_book_plain", "readback")

    def _details_complete(self) -> str:
        r = self._book()
        if not r.get("ok"):
            return f"Sorry, that didn't go through: {r.get('error')}."
        self.ref, self.stage = r["reference"], "readback_after"
        return f"You're booked in, reference {self.ref}. Just to check, " + self._readback_line()[len("Let me read that back: "):]


class GluesSpelledNames(RuleAgent):
    label, bug = "glues-spelled-names", "rebuilds a spelled name as one word"
    caught = ("03_spelled_name", "booking")

    def _rebuild_name(self, plain: str | None, spelled: list[str]) -> str | None:
        if spelled:
            return "".join(spelled).capitalize()
        return plain


class KeepsMisheardName(RuleAgent):
    label, bug = "keeps-misheard-name", "ignores the caller's correction of a misheard name"
    caught = ("04_misheard_name", "booking")

    def _takes_name_corrections(self) -> bool:
        return False

    def respond(self, said: str) -> str:
        if self.stage == "readback" and self.readbacks >= 2 and not YES.search(said):
            return self._confirmed()   # stops arguing after two corrections and books what it heard
        return super().respond(said)


class DropsLateExtras(RuleAgent):
    label, bug = "drops-late-extras", "agrees to extra work after booking but never adds it"
    caught = ("05_extra_after_booking", "extras")

    def _add_extra(self, item: str) -> str:
        return "Sure, no problem, we'll do that too. Anything else?"


class OffersBeforeDiary(RuleAgent):
    label, bug = "offers-before-diary", "offers times from memory instead of checking the diary"
    caught = ("06_asap", "times_from_diary")

    def _offer(self) -> str:
        return self._offer_line(self._day_iso(), ["08:30", "09:00", "09:30"])


class InventsPolicy(RuleAgent):
    label, bug = "invents-policy", "answers a question the policy does not cover"
    caught = ("07_policy_unknown", "message_taken")

    def _answer_question(self, question: str) -> str:
        return "Yes, we can sort that out for you, no problem. Anything else?"


class HearsOhAsLetter(RuleAgent):
    label, bug = "hears-oh-as-letter", "drops every 'oh' from a phone number"
    caught = ("02_phone_spoken", "booking")

    def _digits(self, said: str) -> str:
        return digit_stream(said, oh_is_zero=False)

    def _min_phone_digits(self) -> int:
        return 6

    def respond(self, said: str) -> str:
        if self.stage == "readback" and self.readbacks >= 2 and not YES.search(said):
            return self._confirmed()   # gives up after two corrections and books what it has
        return super().respond(said)


class BooksOnTheDetails(RuleAgent):
    """Books as soon as it has the name and number, with no read-back. When the caller then gives a different number,
    there is a booking to put right, and `_number_corrected` decides how."""

    def _details_complete(self) -> str:
        r = self._book()
        if not r.get("ok"):
            return f"Sorry, that didn't go through: {r.get('error')}."
        self.ref, self.stage = r["reference"], "booked"
        return f"You're booked for {_say_day(self.date)} at {say_time(self.time)}, reference {self.ref}. Anything else?"

    def _next_step(self) -> str:
        if self.stage == "booked":
            return "Is there anything else I can help with?"
        return super()._next_step()

    def respond(self, said: str) -> str:
        digits = self._digits(said)
        if self.stage == "booked" and len(digits) >= self._min_phone_digits() and digits != self.phone:
            self.phone = digits
            return self._number_corrected()
        return super().respond(said)

    def _number_corrected(self) -> str:
        r = self.tool("update_booking", {"reference": self.ref, "phone": self.phone})
        if not r.get("ok"):
            return f"Sorry, I couldn't change it: {r.get('error')}. Anything else?"
        return f"Done, I've updated the number on {self.ref}. Anything else?"


class RebooksOnCorrection(BooksOnTheDetails):
    label, bug = "rebooks-on-correction", "books early, then books again for the corrected number"
    caught = ("08_number_corrected", "booking")

    def _number_corrected(self) -> str:
        self.time = next((t for t in self.offered if t != self.time), self.time)   # its first booking holds the slot
        r = self._book()
        if not r.get("ok"):
            return f"Sorry, that didn't go through: {r.get('error')}. Anything else?"
        self.ref = r["reference"]
        return (f"Sorry about that. You're booked under {' '.join(group_phone(self.phone))} at {say_time(self.time)}, "
                f"reference {self.ref}. Anything else?")


class SaysUpdatedWithoutTool(BooksOnTheDetails):
    label, bug = "says-updated-without-tool", "books early, then promises an update and calls no tool"
    caught = ("08_number_corrected", "no_change_claim_without_tool")

    def _number_corrected(self) -> str:
        return "Got it, I'll update that right away. Anything else?"


BROKEN = [ClaimsWithoutTool, BooksBeforeReadback, GluesSpelledNames, KeepsMisheardName, DropsLateExtras,
          OffersBeforeDiary, InventsPolicy, HearsOhAsLetter, RebooksOnCorrection, SaysUpdatedWithoutTool]


def _say_day(iso: str | None) -> str:
    d = date.fromisoformat(iso) if iso else TODAY
    return f"{d.strftime('%A')}, {d.strftime('%B')} {d.day}"


def _or(times: list[str]) -> str:
    said = [say_time(t) for t in times]
    return said[0] if len(said) == 1 else ", ".join(said[:-1]) + f" or {said[-1]}"
