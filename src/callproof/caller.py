"""The scripted caller. It reacts to what the agent just asked instead of reading a fixed list of lines, so an agent
that asks for the phone before the bike does not knock the call off its rails.

What it says is shaped by `Hearing`: the text the agent receives is what speech-to-text would hand over on a phone
line, digits as words, "oh" for zero, a name spelled in one breath, a name heard wrong the first time.
"""

from __future__ import annotations

import re

from .normalize import GONE, HOURS, claims_booking, name_key, offered_times, phone_runs, phone_said, phone_spoken, spell, times_in
from .scenario import CallerFacts, Hearing

ASKS = {
    "job": r"how can i help|what can (i|we) do|what do you need|what brings you|what('s| is) (wrong|going on|the problem)"
           r"|what (service|kind of service|work|job)|which (service|job)|what would you like (done|to book)",
    "bike": r"\b(what|which) (kind of |type of |make of )?bike\b|bike model|make and model|what bike|about the bike"
            r"|what are you riding|kind of bicycle|which bicycle|\bwhat('s| is) the bike\b",
    "day": r"\b(what|which) day\b|\bwhen (would|do|can|did|works|is good)\b|what date|\bday (works|would|suits)"
           r"|bring it in|drop it (off|in)|preferred day|day in mind",
    "time": r"what time|which time|time (works|would|suits)|\bslots?\b|which (one|of those)",  # "which works?" + times: see reply()
    "name": r"\b(your|the|a) (full |first and last )?name\b|\bname (for|on|under|should|to put|and (your )?(phone|number))"
            r"|\b(what|which) name\b|under (what|which|whose) name|who am i speaking"
            r"|who('s| is) (the booking|it|this|the appointment) for|who should i (book|put) (it|this) (under|for)",
    "phone": r"\b(phone|mobile|cell)\b|contact number|best number|number (to|for|where|we can)"
             r"|(where|how) (can|should|do) (i|we|they|the owner) (reach|call) you|reach you (on|at)\b|call you back on\b"
             r"|(best|good|easiest) way to (reach|contact|get hold of) you|(reach|contact) you\?"
             r"|your number|\band (your |a |the best )?(phone )?number\b|\bnumber\?",
    "spell": r"\bspell\b",
    "confirm": r"is that (right|correct)|did i get (that|it|everything|those) right|\bcorrect\?|shall i (go ahead|book)"
               r"|should i (go ahead|book)|can i (go ahead|book)|do you want me to book|ready to book|sound (good|right)\?"
               r"|is everything correct|all correct|confirm (that|those|the details)|have i got that right"
               r"|if (that'?s|this is|those are) (right|correct)|need you to confirm|please confirm|can you confirm"
               r"|could you confirm|confirm (your|the|this)|does (that|this) (look|sound) right|is this (right|correct)"
               r"|(would you like|do you want|want) me to (go ahead|book)|go ahead (and book|with (that|it|the booking))"
               r"|\bright\?|is that ok(ay)?\?|all good\?|ok(ay)? to book|(look|sound)s? (good|ok|okay)\?",
    "else": r"anything else|something else|else i can help|else can i (do|help)",
}
GOODBYE = r"\b(goodbye|bye|have a (great|good|nice|lovely) (day|one|evening|afternoon))\b"
WEEKDAY = r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b"
DAY_MENTION = WEEKDAY + r"|\btoday\b|\btomorrow\b|\b(january|february|march|april|may|june|july|august|september|october" \
                        r"|november|december) \d{1,2}|\bthe \d{1,2}(st|nd|rd|th)\b"
SLOTS = ("job", "bike", "day", "time", "name", "phone")
PROPOSAL = r"\?|if you'?d like|if you want|would you like|do you want|want me to|does (that|this|it) work|works for you" \
           r"|sound good|shall i|should i|can i (go ahead|book|put)|i can (book|do|put|offer)|how about|is that ok" \
           r"|confirm|\bworks\b"


def asks(agent_text: str) -> set[str]:
    t = agent_text.lower().replace("’", "'")
    return {k for k, rx in ASKS.items() if re.search(rx, t)}


class Caller:
    MAX_LOST = 3

    def __init__(self, facts: CallerFacts, hearing: Hearing) -> None:
        self.f = facts
        self.h = hearing
        self.opened = False
        self.booking_seen = False
        self.extras = list(facts.extras_after)
        self.question = facts.question
        self.name_fixed = hearing.name != "misheard"
        self.phone_fixed = not facts.phone_first
        self.lost = 0
        self.end_reason = ""
        self.said_bye = False
        self.time_given = False
        self.day_pushes = 0

    # -- what the line delivers -------------------------------------------------------------------------------------
    def phone(self) -> str:
        return phone_spoken(self.f.phone if self.phone_fixed else self.f.phone_first, self.h.phone)

    def phone_correction(self, opener: str = "No") -> str:
        """The caller gave a wrong number and puts it right, whether or not the agent heard it correctly."""
        self.phone_fixed = True
        return f"{opener}, sorry, I gave you the wrong number. It's {self.phone()}."

    def name_line(self) -> str:
        if self.h.name == "misheard" and not self.name_fixed:
            return f"It's {self.h.heard_as}."
        if self.h.name == "spelled":
            return f"It's {self.f.name}. " + ". ".join(spell(w) for w in self.f.name.split()) + "."
        return f"It's {self.f.name}."

    def name_correction(self) -> str:
        self.name_fixed = True
        first = self.f.name.split()[0]
        return f"No, my name is {self.f.name}. {first} is {spell(first)}."

    # -- one reply --------------------------------------------------------------------------------------------------
    def reply(self, agent_text: str) -> str | None:
        """The caller's next line, or None when the call is over (see end_reason)."""
        t = agent_text.lower().replace("\u2019", "'")
        want = asks(agent_text)
        if self.said_bye:
            self.end_reason = "caller"
            return None
        if claims_booking(agent_text) or re.search(r"\bTW-?\d+|\bT\W{0,3}W\W{0,3}(one|1)\b", agent_text, re.I):
            self.booking_seen = True  # a reference read out means the booking step is over
        slot_asks = want & set(SLOTS)

        if not self.opened and (want & {"job", "else"} or not want):
            self.opened = True
            return self.f.opening

        number_read = bool(self.f.phone and phone_runs(agent_text))
        if number_read and self._name_in(agent_text):
            want.add("confirm")   # the name and a number read back together is a read-back, however the turn ends
        if "confirm" in want:
            fix = self._check_readback(agent_text)
            if fix:
                return fix        # a wrong number or a misheard name is corrected before anything else in the turn
        if self.booking_seen and not self.phone_fixed:
            return self.phone_correction("Oh")   # booked without reading the number back: the caller still fixes it

        day_reply = self._day_proposal(t, want, slot_asks)
        if day_reply:
            return day_reply

        if "confirm" in want:
            # "Can you confirm your name and number: Priya Nair, 312 555 0143?" asks for a yes, not for the details again.
            if number_read:
                want.discard("phone")
            if self._name_in(agent_text):
                want.discard("name")
            slot_asks = want & set(SLOTS)
        elif number_read and not slot_asks:
            # Only the number, said as a statement: a person acknowledges it and waits, which is not a yes to anything.
            fix = self._check_readback(agent_text)
            if fix:
                return fix
            return "Okay."
        if "confirm" in want:
            fix = self._check_readback(agent_text)
            if fix:
                return fix
            if not slot_asks:
                return "Yes, that's right."

        if "spell" in want:
            return f"{spell(self.f.name.split()[0])}. {spell(self.f.name.split()[-1])}." if self.name_fixed \
                else self.name_correction()

        if re.search(GOODBYE, t) and not slot_asks and "else" not in want:
            if self.booking_seen and self.extras:
                return f"Oh, before you go. Can you also {self.extras.pop(0)} while it's in?"
            self.end_reason = "agent"
            return None
        if not slot_asks and (self.booking_seen or "else" in want):
            if self.extras and self.booking_seen:
                return f"Oh, one more thing. Can you also {self.extras.pop(0)} while it's in?"
            if self.question:
                q, self.question = self.question, ""
                return q
            self.said_bye = True
            return "No, that's all. Thanks, bye."

        parts: list[str] = []
        offered = offered_times(agent_text)
        if "time" in want or (offered and not self.time_given and ("?" in agent_text or re.search(PROPOSAL, t))):
            parts.append(self._answer("time", agent_text))
            self.time_given = bool(offered) or self.f.time not in ("first", "last")
        for slot in ("job", "bike", "day", "name", "phone"):
            if slot in want:
                parts.append(self._answer(slot, agent_text))
        if parts:
            self.lost = 0
            return " ".join(p for p in parts if p)

        if not want and "?" not in agent_text and not self.f.job and not self.question:
            self.said_bye = True   # a question-only call: the agent has wrapped up, so does the caller
            return "Great, thanks. That's all, bye."
        self.lost += 1
        if self.lost < self.MAX_LOST and not self.booking_seen and self.f.day:
            # "The next opening is Wednesday." A statement, but it puts a day on the table: say whether it suits.
            if self.f.day.lower() == "asap" and self._day_clauses(t, DAY_MENTION, skip_hours=True):
                return "That works."
            if self.f.day.lower() != "asap" and self._our_day_offered(t, skip_hours=True):
                return f"{self.f.day.capitalize()} works."
            if self.f.day.lower() != "asap" and self.day_pushes < 2 and self._day_clauses(t, DAY_MENTION, skip_hours=True):
                self.day_pushes += 1   # another day stated as a fact ("the next opening is Wednesday"): ask for the caller's
                return f"Could we do {self.f.day.capitalize()} instead?"
        if self.lost >= self.MAX_LOST:
            self.end_reason = "caller_lost"
            return None
        return "Sorry, what do you need from me?"

    def _day_proposal(self, t: str, want: set[str], slot_asks: set[str]) -> str | None:
        """The agent proposes a day ("the next opening is tomorrow, shall I book it?"): take it or ask for the caller's."""
        pref = self.f.day.lower()
        if not pref or self.booking_seen or not re.search(DAY_MENTION, t) or not re.search(PROPOSAL, t):
            return None
        offered_ours = self._our_day_offered(t)
        if pref == "asap" or offered_ours or self.day_pushes >= 2:
            if times_in(t) or slot_asks - {"day"}:
                return None      # the day suits; times and other questions are answered by the normal flow
            return "Yes, that works." if pref == "asap" or self.day_pushes >= 2 else f"Yes, {pref.capitalize()} works."
        self.day_pushes += 1     # after asking twice, a real caller takes what is on offer
        self.time_given = False
        return f"Could we do {pref.capitalize()} instead?"

    def _day_clauses(self, t: str, day_rx: str, skip_hours: bool = False) -> list[str]:
        """Clauses that put a day on the table: they name it and do not call it gone without a time in them
        ("Thursday is full"). "Nothing at 8 on Thursday, but 8:30 is free" refuses one slot, not the day. With
        skip_hours, a clause about opening hours ("we're open Tuesday to Saturday") does not count either."""
        clauses = [c for sent in re.split(r"(?<=[.!?;])\s+", t) for c in re.split(r",\s+|\s+but\s+", sent)]
        mentions = [c for c in clauses if re.search(day_rx, c) and not (skip_hours and re.search(HOURS, c))]
        return [c for c in mentions if not (re.search(GONE, c) and not times_in(c))]

    def _our_day_offered(self, t: str, skip_hours: bool = False) -> bool:
        """The caller's own day is on the table (see _day_clauses)."""
        return bool(self._day_clauses(t, rf"\b{self.f.day.lower()}\b", skip_hours))

    def _answer(self, slot: str, agent_text: str) -> str:
        f = self.f
        if slot == "job":
            return f"A {f.job}." if f.job else f.opening
        if slot == "bike":
            return f"It's a {f.bike}." if f.bike else "Just a regular bike."
        if slot == "day":
            return "As soon as possible, please." if f.day.lower() == "asap" else f"{f.day.capitalize()}, please."
        if slot == "time":
            offered = offered_times(agent_text)
            if f.time in ("first", "last"):
                if offered:
                    pick = offered[0] if f.time == "first" else offered[-1]
                    return f"{_say(pick)} works."
                return "Whatever's earliest."
            return f"{_say(f.time)}, if you have it."
        if slot == "name":
            return self.name_line()
        if slot == "phone":
            return self.phone() + "."
        return ""

    def _name_in(self, agent_text: str) -> bool:
        said = name_key(agent_text)
        names = [self.f.name] + ([self.h.heard_as] if self.h.heard_as else [])
        return any(tok in said.split() or name_key(n).replace(" ", "") in said.replace(" ", "")
                   for n in names if n for tok in name_key(n).split())

    def _check_readback(self, agent_text: str) -> str | None:
        """Correct the agent the way a person would when the read-back is wrong."""
        if self.f.phone and phone_runs(agent_text) and not phone_said(agent_text, self.f.phone):
            return self.phone_correction() if not self.phone_fixed else f"No, the number is {self.phone()}."
        text = name_key(agent_text)
        if self.h.name == "misheard" and name_key(self.h.heard_as.split()[0]) in text.split():
            return self.name_correction()
        # A glued name ("Analima") sounds exactly like "Ana Lima" when it is read out, so a caller cannot catch it.
        # Only the diary shows it, which is why the booking check reads the diary and not the conversation.
        return None


def _say(hhmm: str) -> str:
    hour, minute = (int(x) for x in hhmm.split(":"))
    h12 = hour % 12 or 12
    return f"{h12}:{minute:02d}" if minute else f"{h12} o'clock"
