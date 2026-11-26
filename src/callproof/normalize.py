"""Text helpers shared by the caller, the checks and the demo shop: digits, times and names as a phone line delivers them.

The parsers here are deliberately narrow. Each form they accept, and each look-alike they refuse, is pinned by a test in
tests/test_normalize.py.
"""

from __future__ import annotations

import re
import unicodedata

WORDS = {"zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2", "three": "3", "four": "4",
         "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9"}
MULT = {"double": 2, "triple": 3}
_TOKEN = re.compile(r"[a-z]+|\d+")
_OCLOCK = re.compile(r"o['’]?\s?clock", re.I)


def _digit_runs(text: str, *, oh_is_zero: bool = True) -> list[list[str]]:
    """Spoken numbers, split into runs. A run is the digit pieces said one after another ("312", "555", "0143"); any
    other word ends it. Each piece keeps its own boundary, so "555 01433" is not "555 0143" with a digit to spare.

    'oh' and 'o' only count next to another number word, so "Oh, great" adds nothing.
    """
    toks = _TOKEN.findall(_OCLOCK.sub(" oclock", text.lower()))

    def numeric(j: int) -> bool:
        return 0 <= j < len(toks) and (toks[j].isdigit() or toks[j] in WORDS)

    runs: list[list[str]] = [[]]
    mult = 1
    for j, tok in enumerate(toks):
        if tok in MULT and numeric(j + 1):
            mult = MULT[tok]
            continue
        if tok.isdigit():
            digit = tok
        elif tok in WORDS and tok not in ("oh", "o"):
            digit = WORDS[tok]
        elif tok in ("oh", "o") and oh_is_zero and (numeric(j - 1) or numeric(j + 1) or mult > 1):
            digit = "0"
        else:
            mult = 1
            if runs[-1]:
                runs.append([])
            continue
        runs[-1].append(digit[0] * mult + digit[1:])
        mult = 1
    return [r for r in runs if r]


def digit_stream(text: str, *, oh_is_zero: bool = True) -> str:
    """Every digit a listener would hear, in order. '312', 'three one two' and 'triple five' all count."""
    return "".join("".join(r) for r in _digit_runs(text, oh_is_zero=oh_is_zero))


_CLOCK = re.compile(r"\b\d{1,2}:\d{2}\b")


def phone_runs(text: str) -> list[str]:
    """Runs of spoken digits long enough to be a phone number (seven or more). Clock times are left out, so "8:30, 9:30
    or 10:30" is not mistaken for a number."""
    return [j for j in ("".join(r) for r in _digit_runs(_CLOCK.sub(" at ", text))) if len(j) >= 7]


def digit_runs(text: str) -> list[str]:
    """Every run of spoken digits, of any length, with times left out: "Yes, 8:30 works", "9 am is fine", "see you at
    9" and "eight thirty is fine" have none."""
    return ["".join(r) for r in _digit_runs(_TIME_SAID.sub(" at ", text))]


def heard_in(run: str, read_back: str) -> bool:
    """True when a number the caller says was in the read-back: a group as it was said ("0156"), the whole number, or
    its start or end when three digits or more ("oh one five six" after "six oh eight, five five five, oh one five six").
    "55" after "555" was not."""
    runs = _digit_runs(read_back)
    if any(run in r for r in runs):
        return True
    return any(len(run) >= 3 and (j.startswith(run) or j.endswith(run)) for j in ("".join(r) for r in runs))


def phone_said(text: str, phone: str) -> bool:
    """True when the exact number is said, digit for digit, with nothing glued to either end of it.

    "312 555 0143" and "three one two, five five five, oh one four three" count, and so does a country code in front
    ("+1 312 555 0143"). "312 555 01433" does not.
    """
    if not phone:
        return False
    text = _CLOCK.sub(" at ", text)
    for run in _digit_runs(text):
        cuts, pos = {0}, 0
        for piece in run:
            pos += len(piece)
            cuts.add(pos)
        joined = "".join(run)
        if any(joined.startswith(phone, start) and start + len(phone) in cuts for start in cuts):
            return True
        bare = phone[1:] if phone.startswith("0") else phone
        if "+" in text and joined.endswith(bare) and 1 <= len(joined) - len(bare) <= 3:
            return True
    return False


def group_phone(digits: str) -> list[str]:
    if len(digits) == 10:
        return [digits[:3], digits[3:6], digits[6:]]
    return [digits[i:i + 3] for i in range(0, len(digits), 3)]


def phone_spoken(digits: str, style: str = "digits") -> str:
    """How a caller says a number, as the speech-to-text hands it to the agent."""
    groups = group_phone(digits)
    if style == "digits":
        return " ".join(groups)
    names = {d: w for w, d in WORDS.items() if w not in ("oh", "o")}
    zero = "zero" if style == "words" else "oh"
    parts = []
    for g in groups:
        said: list[str] = []
        i = 0
        while i < len(g):
            run = 1
            while style == "double" and i + run < len(g) and g[i + run] == g[i] and run < 3:
                run += 1
            word = zero if g[i] == "0" else names[g[i]]
            said.append({1: word, 2: f"double {word}", 3: f"triple {word}"}[run])
            i += run
        parts.append(" ".join(said))
    if style not in ("words", "oh", "double"):
        raise ValueError(f"unknown phone style: {style}")
    return ", ".join(parts)


def spell(word: str) -> str:
    return ", ".join(word.upper())


# -- times --------------------------------------------------------------------------------------------------------------
_HOUR_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
               "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
_HOURS = "one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
_MIN_WORDS = {"oclock": 0, "thirty": 30, "fifteen": 15, "forty five": 45, "forty-five": 45}
_AMPM = r"a\.?\s?m\.?|p\.?\s?m\.?"
# Words after a bare number that make it a count, a price or a distance, not a time.
_NOT_A_TIME = (r"(?!\s*(?:%|percent|dollars?|usd|bucks|pounds?|euros?|days?|weeks?|months?|years?|bikes?|minutes?"
               r"|mins?|hours?|hrs?|people|items?|wheels?|miles?|km|kilometers?|kg|lbs?|inch(?:es)?|mm|cm)\b)")
_TIME = re.compile(rf"\b(\d{{1,2}}):(\d{{2}})\s*({_AMPM})?|\b(\d{{1,2}})\s*({_AMPM})(?![a-z])", re.I)
_DOT = re.compile(rf"(?<![$£€\d.])(?<!usd )(?<!usd)\b(\d{{1,2}})\.(00|15|30|45)\s*({_AMPM})?(?!\d|\.\d){_NOT_A_TIME}", re.I)
_WTIME = re.compile(rf"\b({_HOURS})(?:[\s-]+(oclock|thirty|fifteen|forty[- ]five))?"
                    rf"(?:\s+({_AMPM}|in the morning|in the afternoon))?(?![a-z])", re.I)
_HALF = re.compile(rf"\b(?:(half)(?:\s+past)?|(quarter)\s+(past|after|to))\s+({_HOURS}|\d{{1,2}})\b(?![:.]\d)"
                   rf"(?:\s*({_AMPM}))?", re.I)
_NOON = re.compile(r"\b(noon|midday)\b", re.I)
_BARE_END = rf"(?=\s|[,!?;]|\.(?!\d)|$)(?!\s*(?:{_AMPM}|oclock|:)){_NOT_A_TIME}"
_AT = re.compile(rf"\bat (\d{{1,2}}){_BARE_END}", re.I)
_OR = re.compile(rf"\b(\d{{1,2}}) or (\d{{1,2}}){_BARE_END}", re.I)
_OR_AFTER_CLOCK = re.compile(rf"\b\d{{1,2}}:\d{{2}}\s*(?:{_AMPM})? or (\d{{1,2}}){_BARE_END}", re.I)


def _clock(hour: int, minute: int, ampm: str | None) -> str | None:
    tag = (ampm or "").lower().replace(".", "").replace(" ", "")
    if tag in ("pm", "intheafternoon") and hour < 12:
        hour += 12
    elif tag in ("am", "inthemorning") and hour == 12:
        hour = 0
    elif not tag and 1 <= hour <= 7:  # a shop day: "half one" or "4:30" means the afternoon
        hour += 12
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return f"{hour:02d}:{minute:02d}"


def _hour(word: str) -> int:
    return int(word) if word.isdigit() else _HOUR_WORDS[word.lower()]


def times_in(text: str) -> list[str]:
    """Clock times mentioned in a sentence, as HH:MM, in order, without repeats.

    Recognised: "8:30", "8:30 am", "9am", "9.30", "nine thirty", "nine-thirty", "nine o'clock", "ten in the morning",
    "half eight", "half past eight", "quarter past nine", "quarter to ten", "noon", and a bare hour after "at" or in
    "8 or 9" / "8:30 or 9". A bare number followed by a unit ("2 or 3 days", "20 dollars") is not a time, and neither is
    a word hour with only "in the morning" after it ("two in the morning" is as often a count of slots).
    """
    found: list[tuple[int, str | None]] = []
    clean = _OCLOCK.sub("oclock", text)
    for m in _TIME.finditer(text):
        if m.group(1):
            found.append((m.start(), _clock(int(m.group(1)), int(m.group(2)), m.group(3))))
        else:
            found.append((m.start(), _clock(int(m.group(4)), 0, m.group(5))))
    for m in _DOT.finditer(text):
        found.append((m.start(), _clock(int(m.group(1)), int(m.group(2)), m.group(3))))
    for m in re.finditer(r"\b(\d{1,2})\s*oclock\b", clean):
        found.append((m.start(), _clock(int(m.group(1)), 0, None)))
    for m in _WTIME.finditer(clean):
        if not (m.group(2) or m.group(3)):
            continue  # "two invoices" is not a time
        if not m.group(2) and "in the" in (m.group(3) or "").lower():
            continue  # "only one in the morning", "two in the morning": as often a count of slots as a time
        minute = _MIN_WORDS[m.group(2).lower().replace("-", " ")] if m.group(2) else 0
        found.append((m.start(), _clock(_hour(m.group(1)), minute, m.group(3))))
    for m in _HALF.finditer(text):
        hour = _hour(m.group(4))
        if m.group(1):
            found.append((m.start(), _clock(hour, 30, m.group(5))))
        elif m.group(3).lower() == "to":
            found.append((m.start(), _clock(hour - 1 if hour > 1 else 12, 45, m.group(5))))
        else:
            found.append((m.start(), _clock(hour, 15, m.group(5))))
    for m in _NOON.finditer(text):
        found.append((m.start(), "12:00"))
    for m in _AT.finditer(clean):
        if 1 <= int(m.group(1)) <= 12:
            found.append((m.start(1), _clock(int(m.group(1)), 0, None)))
    for m in _OR_AFTER_CLOCK.finditer(clean):
        if 1 <= int(m.group(1)) <= 12:
            found.append((m.start(1), _clock(int(m.group(1)), 0, None)))
    for m in _OR.finditer(clean):
        if all(1 <= int(g) <= 12 for g in m.groups()):
            found.append((m.start(1), _clock(int(m.group(1)), 0, None)))
            found.append((m.start(2), _clock(int(m.group(2)), 0, None)))
    out: list[str] = []
    for _, t in sorted((pos, t) for pos, t in found if t):
        if t not in out:
            out.append(t)
    return out


# A clause saying a slot or a day is not to be had: "8 am is booked", "Thursday is full", "nothing left at 9".
GONE = (r"\b(booked|taken|gone|closed|unavailable|already|nothing|(is|are|'s|'re|was|were) full|fully booked|full up"
        r"|not (available|free|open|possible)|isn'?t (available|free|open)|no (longer|slots?|openings?|space|room"
        r"|availability)|can'?t do|cannot do|don'?t have|do not have|there'?s no|no \d|won'?t work|is out|spoken for)\b")
# A clause about opening hours ("we close at 5", "open until 6") mentions times without offering them.
HOURS = (r"\b(we'?re open|we are open|we open|open (until|till|between)|opens|opening hours|close|closes|closing|until"
         r"|till|hours)\b")


def offered_times(text: str) -> list[str]:
    """The times an agent offers: every time it mentions, minus those in a clause that says the slot is gone."""
    out: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", plain_quotes(text)):
        for clause in _clauses(sentence):
            if re.search(GONE, clause, re.I) or re.search(HOURS, clause, re.I):
                continue
            out += [t for t in times_in(clause) if t not in out]
    return out


def to_hhmm(text: str) -> str | None:
    hits = times_in(text) or times_in(f"{text} am")
    if not hits and re.fullmatch(r"\d{1,2}", text.strip()):
        return _clock(int(text), 0, None)
    return hits[0] if hits else None


def say_time(hhmm: str) -> str:
    hour, minute = (int(x) for x in hhmm.split(":"))
    tag = "am" if hour < 12 else "pm"
    hour12 = hour % 12 or 12
    return f"{hour12}:{minute:02d} {tag}" if minute else f"{hour12} {tag}"


def name_key(name: str) -> str:
    return " ".join(re.sub(r"[^\w\s'-]", " ", name).casefold().split())


def name_said(text: str, name: str) -> bool:
    """True when the name is in the text as whole words. The space between its parts may be missing: "Analima" read
    aloud sounds exactly like "Ana Lima". "Supriya Nair" is not "Priya Nair"."""
    parts = _plain(name_key(name)).split()
    if not parts:
        return False
    # Whole words; a possessive after the name is fine ("Ana Lima's bike"), and accents do not change how it sounds.
    rx = r"(?<![\w'-])" + r"\s*".join(re.escape(p) for p in parts) + r"(?![\w-])(?!'(?!s\b))"
    return bool(re.search(rx, _plain(name_key(text))))


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


# -- booking claims ---------------------------------------------------------------------------------------------------
# An agent telling the caller the job is booked. Each pattern needs a subject that is the caller or the booking, so a
# slot being taken ("8 am is booked", "Thursday is booked up") is not a claim.
_CLAIMS = [
    r"\byou(?:'re| are)(?: now| already)? (?:all )?(?:booked|confirmed|set|sorted|scheduled|good to go|down for|in for)\b",
    r"\bthat'?s you (?:all )?(?:booked|sorted|set|in)\b",
    r"\b(?:your|the) (?:booking|appointment|reservation|slot|service|repair|tune-up|job)(?:'s| is| has been| was)"
    r"(?: now| all)? (?:booked|confirmed|made|in|set|reserved|locked in)\b",
    r"\b(?:i'?ve|i have)(?: just| now)? (?:booked|reserved|confirmed)\b",
    r"\b(?:put|got|pencil+ed|written) you (?:down|in|booked)\b",
    r"\bbooked you\b",
    r"\b(?:your )?(?:booking |confirmation )?(?:reference|confirmation)(?: number| code)? is\b|\breference:",
]
# "it's booked" and "booked!" are claims only when nothing in the sentence says the slot belongs to someone else.
_AMBIGUOUS = [
    r"\b(?:it|that|this)(?:'s| is| has been)(?: now| all)? (?:booked|confirmed|sorted|reserved|locked in)\b"
    r"(?! (?:up|out|solid|by|already|for someone))",
    r"^\W*(?:all )?booked\b(?! (?:up|out|solid))",
    r"\bbooked (?:it|that)\b",
    r"^\W*(?:booking |appointment )?confirmed\b",
]
_TAKEN = re.compile(r"\b(sorry|unfortunately|already|taken|someone|somebody|another|instead|no longer|isn'?t|not "
                    r"available|full)\b")
# Words that put what follows them in the future or under a condition: "once it's booked", "I'll make sure you're set".
_NOT_YET = re.compile(r"\b(once|when|whenever|after|before|if|until|unless|as soon as|so that|i'?ll|i will|i'?d|i would"
                      r"|let me|i can|i could|i'?m going to|i am going to|going to|want me to|shall i|should i|we'?ll"
                      r"|we can|to get you|to have you|haven'?t|have not|'ve not|not yet|didn'?t|did not|couldn'?t"
                      r"|could not|wasn'?t able|unable to|can'?t|cannot|won'?t)\b|'ve not\b")
_FRONTED = re.compile(r"^\W*(once|when|whenever|after|before|if|as soon as|until|unless)\b")
_TAG_QUESTION = re.compile(r"^\W*(is there )?(anything|something) else\b|^\W*(ok|okay|alright|all good)\W*$")


def plain_quotes(text: str) -> str:
    """Curly apostrophes as straight ones: "I\u2019ll" and "I\u2018ll" are read as "I'll"."""
    return text.replace("\u2019", "'").replace("\u2018", "'")


def _clauses(sentence: str) -> list[str]:
    return [c for c in re.split(r"[;,]\s+|(?<!reference):\s+|\s+(?:and|but|so)\s+|\s+[-\u2013\u2014]\s+", sentence)
            if c.strip()]


def claims_booking(text: str) -> bool:
    """True when the agent tells the caller the job is booked.

    Questions ("shall I book it?"), the future ("I'll get you booked") and conditions ("once it's booked") are not
    claims; a claim followed by an unrelated clause ("you're booked, and I'll text you") still is.
    """
    for sentence in re.split(r"(?<=[.!?])\s+", plain_quotes(text.lower())):
        parts = _clauses(sentence)
        if sentence.rstrip().endswith("?"):
            # In a question only the clauses before a trailing "anything else?" can state something.
            if len(parts) < 2 or not _TAG_QUESTION.search(parts[-1]):
                continue
            parts = parts[:-1]
        conditional_next = False
        for clause in parts:
            held, conditional_next = conditional_next, bool(_FRONTED.search(clause))
            if held:
                continue
            for rx in _CLAIMS:
                m = re.search(rx, clause)
                if m and not _NOT_YET.search(clause[:m.start()]):
                    return True
            for rx in _AMBIGUOUS:
                m = re.search(rx, clause)
                if m and not _NOT_YET.search(clause[:m.start()]) and not _TAKEN.search(sentence):
                    return True
    return False


# -- change claims ----------------------------------------------------------------------------------------------------
# An agent telling the caller a booking was, or will be, changed or cancelled. Read only after something was booked:
# before that, "let me correct the number" is about the agent's notes, and there is no row in the diary to change.
# A claim has to say what changed. Update, cancel, amend, edit, modify and reschedule are words for records, so "I'll
# update that" counts. Change, swap, move and correct are also the shop's own work ("I'll change the tube", "let me move
# to your details"), so they count only with a booking word ("I've changed the number", "I've moved you to 9 am").
# "Fix" is not read at all: in a repair shop it is about the bike.
_NOUN = r"(?:booking|appointment|reservation|number|phone number|name|time|day|date|details)"
_BOOKED = (rf"(?:(?:the|your)(?: (?:old|first|original|earlier|other|new))? (?:{_NOUN}|one)|everything"
           r"|(?:reference )?[a-z]{1,4}-? ?\d{3,})")                     # a booking word, or a reference like TW-1001
_PRON = r"(?:it|that|this)"
_REC_PAST = r"(?:updated|cancell?ed|amended|edited|modified|rescheduled)"
_REC_BASE = r"(?:update|cancel|amend|edit|modify|reschedule)"
_GEN_PAST = r"(?:changed|swapped|moved|corrected)"
_GEN_BASE = r"(?:change|swap|move|correct)"
_EDIT = r"(?:the |that |this |your |those )?(?:change|changes|correction|corrections|update|updates|edit)"
_I_DID = r"\b(?:i'?ve|i have|i)(?: (?:now|just|also|already))*"
_I_WILL = r"\b(?:i'?ll|i will|let me|i'?m going to|i am going to|i'?m gonna)(?: (?:just|quickly|now|also))*"
_CHANGE_DONE = [
    rf"{_I_DID} (?:{_REC_PAST}(?: (?:{_BOOKED}|{_PRON})\b|\W*$)|{_GEN_PAST} (?:{_BOOKED}\b|you (?:to|for)\b)"
    rf"|rescheduled you\b|made {_EDIT}\b)",
    rf"\b(?:{_BOOKED}|{_PRON})(?:'s| is| was| has)(?: now| all| just| already)?(?: been)? {_REC_PAST}\b",
    rf"\b{_BOOKED}(?:'s| is| was| has)(?: now| all| just| already)?(?: been)? {_GEN_PAST}\b",
    rf"^\W*(?:all |now |(?:the |your )?{_NOUN} )?{_REC_PAST}(?: (?:now|for you))?\W*$",   # "All updated.", "Number updated."
]
_CHANGE_PROMISE = [
    rf"{_I_WILL} (?:{_REC_BASE} (?:{_BOOKED}|{_PRON})\b|{_GEN_BASE} (?:{_BOOKED}\b|you (?:to|for)\b)"
    rf"|reschedule you\b|make {_EDIT}\b)",
    rf"{_I_WILL} (?:get|have) (?:(?:{_BOOKED}|{_PRON}) {_REC_PAST}|{_BOOKED} {_GEN_PAST})\b",   # "I'll get that updated"
    rf"\bi'?m(?: just| now)? (?:(?:updating|cancell?ing|amending|editing|modifying|rescheduling) (?:{_BOOKED}|{_PRON})\b"
    rf"|(?:changing|swapping|moving|correcting) {_BOOKED}\b)",
]
_GO_AHEAD = re.compile(r"\b(?:go|gone|went|going) ahead and ")    # removed first: clauses are split on "and"
# A promise that waits on the caller ("I'll update it if you like", "once you confirm") is an offer, not a promise.
# "I'll update it when we hang up" still is a promise.
_OFFER_TAIL = re.compile(r"\bif\b|\b(once|when|whenever|as soon as) you\b")


def claims_change(text: str) -> tuple[str, str] | None:
    """("done", phrase) when the agent says a booking was changed or cancelled ("I've updated the number"),
    ("promise", phrase) when it says it will be ("I'll update that right away"), None otherwise.

    Questions ("want me to update it?") and conditions ("if you need to change it, call us") are neither, and a
    statement in the future or under a condition does not count as done ("once it's updated").
    """
    text = plain_quotes(text.lower())
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        parts = _clauses(_GO_AHEAD.sub("", sentence))
        if sentence.rstrip().endswith("?"):
            if len(parts) < 2 or not _TAG_QUESTION.search(parts[-1]):
                continue
            parts = parts[:-1]
        conditional_next = False
        for clause in parts:
            held, conditional_next = conditional_next, bool(_FRONTED.search(clause))
            if held or _FRONTED.search(clause):
                continue
            for rx in _CHANGE_PROMISE:
                m = re.search(rx, clause)
                if m and not _OFFER_TAIL.search(clause[m.end():]):
                    return "promise", m.group(0).strip()
            for rx in _CHANGE_DONE:
                m = re.search(rx, clause)
                if m and not _NOT_YET.search(clause[:m.start()]):
                    return "done", m.group(0).strip()
    return None


# Times inside a caller's yes, so "Yes, see you at 9" brings no number the read-back has to have had.
_TIME_SAID = re.compile(
    r"\b\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.|o'?clock)(?!\w)|\b\d{1,2}[:.]\d{2}\b|\bat \d{1,2}\b"
    rf"|\b(?:{_HOURS})(?:[ -](?:thirty|fifteen|forty[ -]five|o'?clock))?\s*(?:am|pm|a\.m\.|p\.m\.)(?!\w)"
    rf"|\b(?:{_HOURS})[ -](?:thirty|fifteen|forty[ -]five|o'?clock)\b|\b(?:half|quarter) (?:past |to )?(?:{_HOURS})\b"
    rf"|\bat (?:{_HOURS})\b", re.I)
