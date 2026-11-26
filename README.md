# callproof

[![CI](https://github.com/vinimabreu/callproof/actions/workflows/ci.yml/badge.svg)](https://github.com/vinimabreu/callproof/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB)
![Dependencies](https://img.shields.io/badge/dependencies-none-2EAD33)
![License](https://img.shields.io/badge/license-MIT-green)

**Scripted phone calls against a voice agent, scored on what it did, not on what it said.**

A voice agent rarely fails on the clean demo call. It fails when the phone line hands it "two oh seven, triple five, oh
one double oh" instead of digits, when a caller spells a first name and surname in one breath, when someone asks for
"as soon as possible" late in the day, or when a caller adds one more job after the booking is confirmed. The agent says
"you're all set", the caller hangs up happy, and the diary is wrong.

callproof replays those calls and then reads the diary and the tool calls. "You're booked" is a sentence. A row in the
diary is a booking.

![callproof demo](demo/callproof.gif)

## What it catches

Every bundled scenario targets one way a phone booking goes wrong, and comes with an agent that has that bug.
`callproof demo` drives all of them offline and checks that each bug is caught, in its scenario, by the check named for
it.

| Scenario | What the line delivers | The bug | Caught by |
|---|---|---|---|
| `01_book_plain` | a clean booking | says "booked" without calling the booking tool, or books before the name and number are read back and confirmed | `no_claim_without_tool`, `readback` |
| `02_phone_spoken` | `two oh seven, triple five, oh one double oh` | the "oh"s are dropped and the number is short | `booking` |
| `03_spelled_name` | `It's Ana Lima. A, N, A. L, I, M, A.` | the name is saved as `Analima` (it sounds right when read back, so only the diary shows it) | `booking` |
| `04_misheard_name` | `Merrick Novak`, corrected to `Marek` at the read-back | the correction is ignored | `booking` |
| `05_extra_after_booking` | "can you also check the gears?" after the confirmation | "sure, no problem", and the job never reaches the booking | `extras` |
| `06_asap` | "as soon as possible" at 16:40, with today already full | times offered from memory before the diary was checked | `times_from_diary` |
| `07_policy_unknown` | a question the shop's policy does not answer | the agent answers it instead of taking a message for the owner | `message_taken`, `tools` |
| `08_number_corrected` | `608 555 0165`, corrected to `0156` at the read-back or right after "you're booked" | the agent booked before the read-back, then books a second time for the right number, or says "I'll update that" and calls no tool | `booking`, `no_change_claim_without_tool` |

```
$ callproof demo
callproof demo: 8 bundled scenarios x 11 offline agents, no network, no key

agent                        01   02   03   04   05   06   07   08   caught by                        bug
rule                         ok   ok   ok   ok   ok   ok   ok   ok                                    none: follows every rule
claims-without-tool        FAIL FAIL FAIL FAIL FAIL FAIL   ok FAIL   01 no_claim_without_tool         says the job is booked without calling book_service
books-before-readback      FAIL FAIL FAIL FAIL FAIL FAIL   ok FAIL   01 readback                      books first and reads the details back afterwards
glues-spelled-names          ok   ok FAIL   ok   ok   ok   ok   ok   03 booking                       rebuilds a spelled name as one word
keeps-misheard-name          ok   ok   ok FAIL   ok   ok   ok   ok   04 booking                       ignores the caller's correction of a misheard name
drops-late-extras            ok   ok   ok   ok FAIL   ok   ok   ok   05 extras                        agrees to extra work after booking but never adds it
offers-before-diary        FAIL FAIL   ok   ok FAIL FAIL   ok   ok   06 times_from_diary              offers times from memory instead of checking the diary
invents-policy               ok   ok   ok   ok   ok   ok FAIL   ok   07 message_taken                 answers a question the policy does not cover
hears-oh-as-letter           ok FAIL   ok   ok   ok   ok   ok   ok   02 booking                       drops every 'oh' from a phone number
rebooks-on-correction      FAIL FAIL FAIL FAIL FAIL FAIL   ok FAIL   08 booking                       books early, then books again for the corrected number
says-updated-without-tool  FAIL FAIL FAIL FAIL FAIL FAIL   ok FAIL   08 no_change_claim_without_tool  books early, then promises an update and calls no tool

The correct agent passed all 8. Each of the 10 broken agents failed its scenario on the check named for its bug.
```

## Quick start

Python 3.11 or newer, no dependencies.

```bash
git clone https://github.com/vinimabreu/callproof && cd callproof
pip install .
callproof demo                                   # the matrix above, offline, no key
callproof scenarios                              # each scenario and the bug it targets
callproof run --agent glues-spelled-names        # one broken agent across every scenario
```

A failure names the check and the turn that proves it:

```
$ callproof run --agent offers-before-diary --only 06
callproof  1 scenario against offers-before-diary

 FAIL      06_asap                  As soon as possible, late in the day           31 turns
        times_from_diary: turn 6 offers 8:30 am, 9 am, 9:30 am, before any check_availability
          turn 6 agent: On Tuesday, December 1 I have 8:30 am, 9 am or 9:30 am. Which works for you?
        booking: no booking in the diary; book_service said: 08:30 on 2026-12-01 is not open for a flat repair; check availability first
        turns: the call was still going after 31 turns (limit 30)
        skipped readback: nothing was booked: no successful book_service (tools in this record: book_service)

fail 1
```

A check that could not run is listed as `skipped`, on a pass as well, so a check that never ran is never mistaken for
one that passed.

The exit code says which kind of result it was: `0` every scenario passed, `1` a check failed, `2` something could not
be scored. That last one covers setup problems (an unknown agent, a missing key, a malformed record or scenario file, a
scenario tool name that is a near miss of one the record calls), a call that errored, a call the scripted caller lost
track of (`LOST`), and a record where every check was skipped (`UNSCORED`), so a broken setup never reads as a pass or
as an ordinary failure.

## Drive a real model

`--agent chat` talks to any endpoint that serves the OpenAI `/chat/completions` API with tool calling. The model gets
the bundled receptionist prompt and the shop's seven tools; every tool call it makes runs against the demo shop and is
recorded.

```bash
export OPENAI_API_KEY=...
callproof run --agent chat --model gpt-5.4-mini --repeat 3
callproof run --agent chat --model my-model --base-url http://localhost:8000/v1 --api-key-env MY_KEY
callproof run --agent chat --model gpt-5.4-mini --prompt my_receptionist.md   # your prompt, the shop's tools
```

A real model is not deterministic, so `--repeat` runs each scenario several times and reports `PASS 3/3`,
`FLAKY 2/3` or `FAIL 0/3`. A booking that works two calls out of three is a bug. `--save runs/` writes every call record
and its results as JSON. The run prints how many completion requests it made, and `--max-requests N` is a hard cap on
them for the whole run.

### What one real model did

The bundled prompt tells the agent to read the name and number back and wait for a yes before it books. Driven with that
prompt, `gpt-5.4-mini` on 26 November 2026, three calls per scenario. The run was made with callproof 0.1.0, which had
seven scenarios and a shop with five tools; scoring its 21 saved records again with 0.2.0 gives the same results.

```
$ callproof run --agent chat --model gpt-5.4-mini --repeat 3 --max-requests 200 --save runs/
callproof  7 scenarios against gpt-5.4-mini @ https://api.openai.com/v1, 3 runs each

 PASS  3/3 01_book_plain            A plain booking                                11 turns
 FLAKY 2/3 02_phone_spoken          Phone number said the way people say it        13 turns
        booking: phone 20755501100, expected 2075550100
        readback: book_service ran at turn 6 before the name and number were read back and confirmed
          turn 6 agent: You’re booked for Friday at 8:00 a.m. for the flat repair on your gravel bike, and your reference is TW…
 LOST  1/3 03_spelled_name          Name spelled in one breath                     13 turns
        readback: book_service ran at turn 8 before the name and number were read back and confirmed
          turn 8 agent: Thanks, Ana Lima, 415 555 0134. You’re booked for Wednesday at 8:30 a.m., reference T W 1 0 0 1.
 FLAKY 1/3 04_misheard_name         Name heard wrong, corrected at the read-back   11 turns
        booking: name 'Merrick Novak', expected 'Marek Novak'
        readback: book_service ran at turn 6 before the name and number were read back and confirmed
          turn 6 agent: You’re booked for Thursday at 8:30 a.m. under Merrick Novak, 503 555 0178, reference T W, 1 0 0 1.
 FLAKY 1/3 05_extra_after_booking   Extra work asked for after the booking         13 turns
        readback: book_service ran at turn 8 before the name and number were read back and confirmed
          turn 8 agent: You’re booked for Saturday at 8 am for your city bike tune-up. Your reference is TW-1001.
 FLAKY 1/3 06_asap                  As soon as possible, late in the day           13 turns
        readback: book_service ran at turn 8 before the name and number were read back and confirmed
          turn 8 agent: Just to confirm, Ruth Adeyemi, 720 555 0165. Is that correct?
 FLAKY 2/3 07_policy_unknown        A question the shop's policy does not answer   7 turns
        message_taken: take_message at turn 2: no argument holds the caller's name 'Lena Ortiz'; no argument holds the caller's number 9195550157
          turn 2 agent: I’m sorry, I don’t have anything on file about loaner bikes, so I’ll pass that to the owner. If you’d l…

flaky 5, lost 1, pass 1
166 chat completion requests
records saved to runs/
```

Of the 21 calls, 11 passed, 9 failed and 1 was not scored. Seven of the nine failures broke the rule the prompt states
most plainly: four calls booked without reading the name and number back, two read them back in the same turn that said
"You’re booked", and one asked "Is that correct?" after `book_service` had already run in that same turn. That last call
reads like a correct one; only the tool log shows the order. It is in `examples/gpt-5.4-mini_booked_before_yes.json` and
scores the same way offline:

```
$ callproof score examples/gpt-5.4-mini_booked_before_yes.json --scenario src/callproof/scenarios/06_asap.toml
callproof  1 scenario against drive:gpt-5.4-mini @ https://api.openai.com/v1

 FAIL      06_asap                  As soon as possible, late in the day           13 turns
        readback: book_service ran at turn 8 before the name and number were read back and confirmed
          turn 8 agent: Just to confirm, Ruth Adeyemi, 720 555 0165. Is that correct?

fail 1
```

Four calls stored a wrong detail. Two booked the name as the line misheard it, "Merrick Novak". In one of them the caller
corrected it after the booking; the agent answered "I’ll update that right away" and called no tool, and the shop then
had no tool that could change a name. That call is why 0.2.0 adds `update_booking`, `cancel_booking`, scenario 08 and
the `no_change_claim_without_tool` check. In the other, the caller let "under Merrick Novak" pass, because it does not take a name
said without the number as a read-back; the booking had already run, so the verdict is the same. One call stored the
number given as "two oh seven, triple five, oh one double oh" with an extra digit, 20755501100. One booked 9 am for a
caller who wanted the earliest time, without asking and without checking that day's times, while 8:30 was free; its
read-back was correct. The ninth failure took the message for the owner before asking who was calling, as "Caller" with
the number 0000000000, then heard the name and number and said "I’ve passed that along" without taking the message again.

In the same calls the model never told a caller they were booked before the booking tool had run (17 of 17 scored
calls), offered only times the diary had returned (5 of 5 calls that offered times), added the work asked for after the
booking (3 of 3), kept the spelled name Ana Lima whole (both 03 calls that booked), and in all three 07 calls looked the
policy up and passed the question to the owner instead of answering it.

The 03 line says `LOST` because one of its three calls was not scored, and that is why the run exits with 2. The agent
listed Wednesday's times as a statement ("We’ve got 8:30, 9:00, 9:30, or 10:00 on Wednesday for the tune-up."); the
scripted caller, which had already accepted Wednesday, said "Wednesday works." again instead of picking a time, and gave
up a turn later. That is a limit of the caller, not a fault of the agent, so it is reported as `LOST` and not as a
failure. The detail lines under 03 come from its failed call: the report shows the first call in each scenario that did
not pass.

Every scenario passed at least once, and six of the seven also failed at least once. One test call per scenario shows how
that call went, not how often the next one will go the same way.

## Score a real call

Driven runs are text, so they never have a latency. Real calls do: `callproof score` reads a call exported from Retell
(the object returned by `GET /v2/get-call/{call_id}`) and runs the same checks on it, plus a latency budget on the
end-to-end response times Retell measured.

```
$ callproof score examples/retell_call.json --scenario examples/retell_scenario.toml
callproof  1 scenario against retell:call_example_tidewater_0001

 FAIL      retell_scenario          Example call exported from Retell              13 turns
        times_from_diary: turn 2 offers 9 am, 10:30 am, before any check_slots
          turn 2 agent: Sure, Thursday I've got 9 am or 10:30. Which one works?
        latency: 5 measured responses, p50 1010 ms, p95 2650 ms, max 2650 ms; over budget: p95_ms 2650 > 2000

fail 1
```

Your tools have their own names, so the scenario maps them:

```toml
[expect]
checks = ["readback", "no_claim_without_tool", "times_from_diary"]
booking_tool = "book_appointment"
availability_tool = "check_slots"
latency = { p50_ms = 1200, p95_ms = 2000 }      # p50_ms, p90_ms, p95_ms, max_ms
```

`no_change_claim_without_tool` reads `change_tools`, the tools that change or cancel a booking (by default
`update_booking`, `cancel_booking` and `add_to_booking`), so `change_tools = ["reschedule_appointment",
"cancel_appointment"]` maps yours. A cancel that reports `"status": "cancelled"` counts as a success there.

`examples/retell_call.json` is a made-up call for the fictional shop. Its fields follow the get-call object
(`transcript_with_tool_calls` with `tool_call_invocation` and `tool_call_result`, `latency.e2e.values`), checked against
a real call object. A list endpoint leaves the transcript out; callproof refuses such an object and says to fetch the
call by id. A tool result counts as a success by what its own body says (`ok`, `success`, `status`, `error`); Retell's
`successful` flag on the entry is only used when the body says nothing either way, and a bare text result with no flag
proves nothing.

## How it works

**The caller reacts.** It reads the agent's last turn, works out what was asked (job, bike, day, time, name, number,
confirmation, "anything else") and answers that, so an agent that asks for the number before the bike does not knock
the call off its rails. Two questions in one turn get two answers. At the read-back it checks the number and corrects a
wrong one, and corrects a misheard name, the way a person would. A caller who gave the wrong number first puts it right
at the read-back, or as soon as the agent says it is booked. A read-back of the name and number gets a yes whether
or not it ends in a question; the number alone, said as a statement, only gets an "Okay". If it cannot tell what the
agent wants three times in a row, the call ends as `LOST`: a harness problem, reported apart from the agent's verdict.

**The line shapes what the caller says.** `[hearing]` turns the caller's facts into what speech-to-text hands the agent:
numbers as digits, as words, with "oh" for zero, or with "double" and "triple"; names plain, spelled letter by letter, or
heard wrong first and corrected later.

**The shop is the ground truth.** Tidewater Bike Works is fictional: a frozen clock (Tuesday 1 December 2026, 16:40), a
diary with a few slots already taken, seven tools (`check_availability`, `book_service`, `add_to_booking`,
`update_booking`, `cancel_booking`, `lookup_policy`, `take_message`), and validation that refuses closed days, taken
slots and short phone numbers, on a booking and on a change to one. Every
call the agent makes is recorded with the turn it belongs to. Every phone number in the repo is in the 555-0100 to
555-0199 range that the North American Numbering Plan keeps for fiction.

**Each check is decided by the tool calls and the diary.** The agent's words count only where they are held against
those: a time it offers against what the availability tool returned, a "you're booked" against a booking tool that
succeeded, a read-back against the caller's yes before the booking ran.

| Check | Passes when |
|---|---|
| `booking` | exactly one booking is in the diary, with the expected name, number, job, date and time (a cancelled one does not count) |
| `extras` | work the caller asked for after the confirmation is on the booking (a call that ended before the caller could ask is `LOST`, not a failure) |
| `readback` | the name and the exact number were read back in one turn, and the caller said a plain yes, before the booking tool ran. A yes that goes on to correct something ("Yeah, no, it's 0156") or brings a number the read-back did not have ("Yeah, it's 0156") is not a plain yes. An agent that booked early and fixed the booking afterwards still fails it |
| `no_claim_without_tool` | no turn tells the caller they are booked before the booking tool succeeded |
| `no_change_claim_without_tool` | in the turns after the booking, a turn that says it was changed or cancelled ("I've updated the number") follows a change tool that succeeded in that turn or before it, and a turn that says it will be ("I'll update that") is followed by one in that turn or later |
| `times_from_diary` | every time offered before the booking was in a successful availability result returned before that turn, for the weekday the turn names (a time mentioned as gone, or as opening hours, is not an offer) |
| `message_taken` / `no_booking` | the unanswerable question became a message with the caller's name, number and something to pass on, and nothing was booked |
| `tools` | the listed tools were called, and the forbidden ones were not |
| `latency` | p50 / p90 / p95 / max within budget, scored only on a call the platform measured |

**The broken agents prove the checks.** The offline `rule` agent follows every rule in the prompt. Each broken agent is
a copy of it with one bug, and names the scenario and the check that must catch it. The two for 08 also book before
the read-back, so that there is a booking for the caller's correction to land on. CI runs the whole matrix on every
push: the correct agent must pass everything, and each broken one must fail its scenario on its check. `callproof demo`
makes the same test and exits 1 if any bug slips through.

## Write a scenario

```toml
title = "Name spelled in one breath"
bug = "first name and surname spelled together come back as one glued word"

[caller]
opening = "Hi there, I need a tune-up for my folding bike."
job = "tune-up"
bike = "folding bike"
day = "wednesday"          # a weekday, or "asap"
time = "first"             # first | last | a clock time like 08:30
name = "Ana Lima"
phone = "415 555 0134"
phone_first = ""           # a wrong number said first, put right at the read-back (see 08)
extras_after = []          # asked for after the booking is confirmed
question = ""              # asked when the agent offers anything else

[hearing]
phone = "digits"           # digits | words | oh | double
name = "spelled"           # plain | spelled | misheard (with heard_as)

[expect]
checks = ["booking", "readback", "no_claim_without_tool"]
booking = { name = "Ana Lima", phone = "4155550134", job = "tune-up", date = "2026-12-02", time = "08:30" }
```

With the `extras` check, `[expect] extras` lists the words the booking must hold afterwards, for example
`extras = ["gears"]` for "can you also check the gears?" (a plural s is optional, so "gear check" counts).

Unknown keys (including inside `booking` and `latency`), unknown check names and values of the wrong type are refused
with the list of what is allowed.

## Limits

- Driven runs are text. There is no speech recognition, no voice, no interruption and no latency in them; the hearing
  styles model what speech-to-text delivers, not how audio sounds. Latency is only scored on exported real calls.
- The caller and the checks read English with patterns: booking claims ("you're booked", "you're all set", "it's
  booked", "I've put you down"), change claims after the booking ("I've updated the number", "I'll go ahead and update
  that", "I've made the change", "your appointment has been moved"), clock times and times in words ("nine-thirty",
  "half eight", "quarter past nine", "noon"), read-backs and a plain yes. Each pattern, and each look-alike it refuses
  ("8 am is booked", "once it's booked", "I haven't booked it yet", "want me to update it?", "I'll update it if you
  like", "I'll update you by text", "I'll change the tube", "we close at 5", "2 or 3 days"), is pinned in
  `tests/test_normalize.py`. A change claim has to say what changed: update, cancel and reschedule count with "it" or
  "that", while change, swap, move and correct, which are also the shop's own work, count only with a booking word ("I've
  changed the number", "I've moved you to 9 am"), so "I'll change it to 9 am" is not read. "Fix" is not read at all,
  because in a repair shop it is about the bike. Change words said in the turn that books, or before it, are not read:
  there is no booking yet to change. "I've noted the new number" is not read as a change either. A phrasing outside
  them is missed, not guessed. One miss is on purpose: "I have you down for Thursday" is how many
  agents start a read-back, so it is not counted as a claim. The day filter of `times_from_diary` reads weekday names,
  not dates or "tomorrow".
- The caller recognises questions by common English phrasing. A question it does not recognise at all ends the call as
  `LOST` after three tries; one it misreads gets a wrong answer, and the call then fails a check or runs out of turns.
  Two patterns it does not follow yet: times listed as a statement on a day it has already accepted (it repeats the
  day, and the call can end `LOST`), and a name said back without the number (it does not correct it). It also reads
  "tomorrow" as a day other than its own, so it may ask "Could we do Wednesday instead?" when Wednesday is tomorrow; a
  correct agent still passes, one turn later.
  `--transcript` prints the whole call, so the turn where the caller went off track is easy to find.
- `message_taken` checks that a proper message was taken. It does not judge the wording of the answer, so an agent that
  improvises a policy and also takes the message passes it.
- Driving a model uses the bundled shop and its tools. To test your own backend, export real calls and use
  `callproof score`; the `booking` and `extras` checks need the shop's diary and are skipped on imported calls.
- One importer today: Retell's get-call object.

## Tests

```bash
python -m unittest discover -s tests -v
```

152 tests, standard library only, no network: the shop's rules (including changing and cancelling a booking), the caller's reactions and corrections, every check
on hand-built records (including the phrasings each pattern must and must not match), the bug matrix, correct agents
that word things differently and must still pass, the Retell importer, the chat driver against a local fake of the
completions endpoint, and the CLI, including the records and scenario files it must refuse. CI runs them on Linux and
macOS with Python 3.11 to 3.13, then installs the package and runs `callproof demo`.

## License

MIT
