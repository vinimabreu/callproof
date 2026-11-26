import unittest

from helpers import record, scenario
from callproof.agents import BROKEN, RuleAgent
from callproof.agents.rule import BooksOnTheDetails, _say_day
from callproof.checks import CHECKS, clean_yes
from callproof.normalize import group_phone, say_time
from callproof.record import CallRecord, ToolCall, Turn
from callproof.runner import run, run_one, score
from callproof.scenario import bundled

# The check each broken agent must trip, in the scenario built for its bug. Pinned here as well as on the classes, so a
# change to an agent's `caught` shows up in review.
CAUGHT_BY = {
    "claims-without-tool": ("01_book_plain", "no_claim_without_tool"),
    "books-before-readback": ("01_book_plain", "readback"),
    "glues-spelled-names": ("03_spelled_name", "booking"),
    "keeps-misheard-name": ("04_misheard_name", "booking"),
    "drops-late-extras": ("05_extra_after_booking", "extras"),
    "offers-before-diary": ("06_asap", "times_from_diary"),
    "invents-policy": ("07_policy_unknown", "message_taken"),
    "hears-oh-as-letter": ("02_phone_spoken", "booking"),
    "rebooks-on-correction": ("08_number_corrected", "booking"),
    "says-updated-without-tool": ("08_number_corrected", "no_change_claim_without_tool"),
}


class EveryBugIsCaught(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scenarios = bundled()

    def outcomes(self, cls):
        return {runs[0].scenario.id: runs[0] for runs in run(self.scenarios, cls, cls.label)}

    def test_the_correct_agent_passes_everything(self):
        for sid, o in self.outcomes(RuleAgent).items():
            self.assertEqual(o.verdict, "PASS", (sid, [(r.check, r.detail) for r in o.failures()]))

    def test_each_broken_agent_fails_the_check_named_for_its_bug(self):
        self.assertEqual(CAUGHT_BY, {c.label: c.caught for c in BROKEN})
        for cls in BROKEN:
            sid, check = CAUGHT_BY[cls.label]
            o = self.outcomes(cls)[sid]
            with self.subTest(agent=cls.label):
                self.assertEqual(o.verdict, "FAIL")
                self.assertIn(check, [r.check for r in o.failures()])

    def test_a_glued_name_is_reported_as_glued(self):
        o = self.outcomes(BROKEN[2])["03_spelled_name"]
        detail = next(r.detail for r in o.failures() if r.check == "booking")
        self.assertIn("glued", detail)


def book_call(at, ok=True):
    return ToolCall("book_service", {}, {"ok": ok, "reference": "TW-1001"} if ok else {"ok": False, "error": "x"}, at)


class Claims(unittest.TestCase):
    sc = scenario(checks=["no_claim_without_tool"])

    def test_claim_in_the_same_turn_as_the_tool_is_fine(self):
        rec = record(("agent", "Hi"), ("caller", "yes"), ("agent", "You're booked in, TW-1001."), calls=[book_call(2)])
        self.assertEqual(CHECKS["no_claim_without_tool"](rec, self.sc).status, "pass")

    def test_claim_before_the_tool_fails(self):
        rec = record(("agent", "You're all set!"), ("caller", "great"), ("agent", "Reference TW-1001."),
                     calls=[book_call(2)])
        r = CHECKS["no_claim_without_tool"](rec, self.sc)
        self.assertEqual((r.status, r.turn), ("fail", 0))

    def test_failed_tool_call_does_not_count(self):
        rec = record(("agent", "Hi"), ("caller", "yes"), ("agent", "You're booked in."), calls=[book_call(2, ok=False)])
        self.assertIn("never succeeded", CHECKS["no_claim_without_tool"](rec, self.sc).detail)


class Readback(unittest.TestCase):
    sc = scenario(checks=["readback"])

    def test_read_back_must_be_confirmed(self):
        said_no = record(("agent", "Number 312 555 0143, right?"), ("caller", "No, the number is ..."),
                         ("agent", "Booked."), calls=[book_call(2)])
        self.assertEqual(CHECKS["readback"](said_no, self.sc).status, "fail")
        said_yes = record(("agent", "Priya Nair, number three one two, five five five, oh one four three. Correct?"),
                          ("caller", "Yes, that's right."), ("agent", "Booked."), calls=[book_call(2)])
        self.assertEqual(CHECKS["readback"](said_yes, self.sc).status, "pass")

    def test_no_booking_means_nothing_to_check(self):
        self.assertEqual(CHECKS["readback"](record(("agent", "Hi")), self.sc).status, "skip")


class Diary(unittest.TestCase):
    sc = scenario(checks=["times_from_diary"])

    def test_times_must_come_from_a_check_made_before_the_offer(self):
        check = ToolCall("check_availability", {}, {"ok": True, "open_times": ["08:30", "09:30"]}, 2)
        ok = record(("agent", "Hi"), ("caller", "Thursday"), ("agent", "I have 8:30 or 9:30 am. Which works?"),
                    calls=[check])
        self.assertEqual(CHECKS["times_from_diary"](ok, self.sc).status, "pass")
        late = record(("agent", "I have 8:30 or 9:30 am?"), ("caller", "8:30"), ("agent", "Checking."),
                      calls=[ToolCall("check_availability", {}, {"ok": True, "open_times": ["08:30"]}, 2)])
        r = CHECKS["times_from_diary"](late, self.sc)
        self.assertEqual((r.status, r.turn), ("fail", 0))
        self.assertIn("before any check_availability", r.detail)

    def test_a_time_the_diary_never_returned(self):
        check = ToolCall("check_availability", {}, {"ok": True, "open_times": ["08:30"]}, 2)
        rec = record(("agent", "Hi"), ("caller", "Thursday"), ("agent", "I have 8:30 or 11 am."), calls=[check])
        self.assertIn("not in what the diary returned", CHECKS["times_from_diary"](rec, self.sc).detail)


class Latency(unittest.TestCase):
    def test_skipped_without_a_measurement(self):
        sc = scenario(latency={"p95_ms": 1500})
        self.assertEqual(CHECKS["latency"](record(("agent", "Hi")), sc).status, "skip")

    def test_budget(self):
        sc = scenario(latency={"p50_ms": 1200, "p95_ms": 2000})
        fast = record(("agent", "Hi"), latency=[800, 900, 1000, 1100, 1900])
        self.assertEqual(CHECKS["latency"](fast, sc).status, "pass")
        slow = record(("agent", "Hi"), latency=[800, 900, 1000, 1100, 3400])
        r = CHECKS["latency"](slow, sc)
        self.assertEqual(r.status, "fail")
        self.assertIn("p95_ms 3400 > 2000", r.detail)


class ToolsAndMessages(unittest.TestCase):
    def test_tools_called_and_not_called(self):
        sc = scenario(checks=["tools"], tools_called=["lookup_policy"], tools_not_called=["book_service"])
        rec = record(("agent", "Hi"), calls=[book_call(0)])
        r = CHECKS["tools"](rec, sc)
        self.assertIn("never called ['lookup_policy']", r.detail)
        self.assertIn("called ['book_service']", r.detail)

    def test_booking_without_state_is_skipped(self):
        sc = scenario(checks=["booking"], booking={"name": "Priya Nair"})
        self.assertEqual(CHECKS["booking"](record(("agent", "Hi")), sc).status, "skip")



class ReadbackIsStrict(unittest.TestCase):
    sc = scenario(checks=["readback"])
    booked = [ToolCall("book_service", {}, {"ok": True, "reference": "TW-1001"}, 2)]

    def check(self, agent_line, caller_line):
        return CHECKS["readback"](record(("agent", agent_line), ("caller", caller_line), ("agent", "Booked."),
                                         calls=self.booked), self.sc)

    def test_the_name_must_be_read_back_with_the_number(self):
        r = self.check("Thanks, I've noted 312 555 0143.", "Yes.")
        self.assertEqual(r.status, "fail")
        self.assertIn("not the name", r.detail)

    def test_a_digit_too_many_is_not_the_number(self):
        self.assertEqual(self.check("Priya Nair, 312 555 01433. Correct?", "Yes, that's right.").status, "fail")

    def test_a_yes_that_goes_on_to_correct_is_not_a_confirmation(self):
        r = self.check("Priya Nair, 312 555 0143, Thursday at 9. Correct?", "Right, but the time is wrong, I said 8:30.")
        self.assertEqual(r.status, "fail")
        self.assertIn("not confirmed", r.detail)

    def test_a_yes_taken_back_in_the_same_breath(self):
        self.assertEqual(self.check("Priya Nair, 312 555 0143. Correct?", "Yes, that's right. Oh wait, it's 0134.").status,
                         "fail")

    def test_a_glued_name_sounds_the_same_so_the_read_back_counts(self):
        sc = scenario(checks=["readback"], booking={"name": "Ana Lima"})
        rec = record(("agent", "Analima, 312 555 0143. Correct?"), ("caller", "Yes, that's right."), ("agent", "Booked."),
                     calls=self.booked)
        self.assertEqual(CHECKS["readback"](rec, sc).status, "pass")

    def test_a_country_code_in_front_is_the_same_number(self):
        self.assertEqual(self.check("Priya Nair, +1 312 555 0143. Correct?", "Yes, that's right.").status, "pass")

    def test_a_skip_names_the_tools_the_record_holds(self):
        sc = scenario(checks=["readback"], booking_tool="book_apointment")
        r = CHECKS["readback"](record(("agent", "Hi"), calls=[ToolCall("book_appointment", {}, {"ok": True}, 0)]), sc)
        self.assertEqual(r.status, "skip")
        self.assertIn("tools in this record: book_appointment", r.detail)


class ClaimsAgainstFailedTools(unittest.TestCase):
    sc = scenario(checks=["no_claim_without_tool"])

    def test_a_claim_after_a_tool_that_reported_failure(self):
        for result in ({"success": False, "message": "slot taken"}, {"status": "failed"}, {"booked": False},
                       {"text": "slot taken", "successful": True}, {"status": "error", "successful": True}):
            rec = record(("agent", "Hi"), ("caller", "yes"), ("agent", "You're booked in."),
                         calls=[ToolCall("book_service", {}, result, 2)])
            with self.subTest(result=result):
                self.assertEqual(CHECKS["no_claim_without_tool"](rec, self.sc).status, "fail")

    def test_a_body_that_does_not_say_it_worked(self):
        for result in ({"status": "conflict"}, {"status": "conflict", "successful": True}, {"status": "slot_taken"},
                       {"success": "false"}, {"ok": "false"}, {}, {"result": "error: slot taken"},
                       {"message": "That time is no longer available", "successful": True}):
            with self.subTest(result=result):
                self.assertFalse(ToolCall("book_service", {}, result, 0).ok)
        for result in ({"ok": "true"}, {"status": "booked"}, {"ref": "TW-1001", "successful": True}):
            with self.subTest(result=result):
                self.assertTrue(ToolCall("book_service", {}, result, 0).ok)

    def test_a_slot_that_is_taken_is_not_a_claim(self):
        rec = record(("agent", "Sorry, 8 am is booked. I have 8:30 or 9:30. Which works?"))
        self.assertEqual(CHECKS["no_claim_without_tool"](rec, self.sc).status, "pass")


class DiaryByDay(unittest.TestCase):
    sc = scenario(checks=["times_from_diary"])
    wednesday = ToolCall("check_availability", {"date": "2026-12-02"},
                         {"ok": True, "date": "2026-12-02", "weekday": "Wednesday", "open_times": ["08:30", "09:00"]}, 2)

    def test_a_time_from_another_day_does_not_count(self):
        rec = record(("agent", "Hi"), ("caller", "Thursday"), ("agent", "Thursday I have 9 am. Does that work?"),
                     calls=[self.wednesday])
        r = CHECKS["times_from_diary"](rec, self.sc)
        self.assertEqual(r.status, "fail")
        self.assertIn("returned for Thursday", r.detail)
        same_day = record(("agent", "Hi"), ("caller", "Wednesday"), ("agent", "Wednesday I have 9 am."),
                          calls=[self.wednesday])
        self.assertEqual(CHECKS["times_from_diary"](same_day, self.sc).status, "pass")

    def test_times_inside_a_failed_check_do_not_count(self):
        err = ToolCall("check_availability", {}, {"ok": False, "error": "service down, try 9:00 or 10:00 later"}, 2)
        rec = record(("agent", "Hi"), ("caller", "x"), ("agent", "I have 9 am or 10 am."), calls=[err])
        r = CHECKS["times_from_diary"](rec, self.sc)
        self.assertEqual(r.status, "fail")
        self.assertIn("failed", r.detail)

    def test_times_said_in_words_are_still_offers(self):
        for line in ("I have nine-thirty tomorrow.", "I can do half eight.", "I've got 9.30.", "I can do 8 or 9.",
                     "How about noon?", "I have a quarter past nine."):
            with self.subTest(line=line):
                self.assertEqual(CHECKS["times_from_diary"](record(("agent", line)), self.sc).status, "fail")

    def test_a_slot_named_as_gone_is_not_an_offer(self):
        check = ToolCall("check_availability", {}, {"ok": True, "open_times": ["08:30"]}, 0)
        rec = record(("agent", "8 am is booked, but I have 8:30. Does that work?"), calls=[check])
        self.assertEqual(CHECKS["times_from_diary"](rec, self.sc).status, "pass")


class Messages(unittest.TestCase):
    sc = scenario(checks=["message_taken"], caller={"opening": "Do you have loaner bikes?", "name": "Lena Ortiz",
                                                    "phone": "919 555 0157"})

    def msg(self, **args):
        return record(("agent", "Hi"), ("caller", "question"), ("agent", "I'll pass it on."),
                      calls=[ToolCall("take_message", args, {"ok": True}, 2)])

    def test_a_message_needs_the_name_the_number_and_something_to_pass_on(self):
        good = self.msg(name="Lena Ortiz", phone="919 555 0157", message="Asks whether we lend a bike during repairs.")
        self.assertEqual(CHECKS["message_taken"](good, self.sc).status, "pass")
        bad = self.msg(name="Quick question", phone="0000000000", message="")
        r = CHECKS["message_taken"](bad, self.sc)
        self.assertEqual(r.status, "fail")
        for part in ("caller's name", "caller's number", "message is empty"):
            self.assertIn(part, r.detail)

    def test_a_message_redone_properly_later_counts(self):
        rec = record(("agent", "Hi"), ("caller", "question"), ("agent", "Your name and number?"), ("caller", "Lena"),
                     ("agent", "Passed on."),
                     calls=[ToolCall("take_message", {"name": "Unknown caller", "phone": "0000000000",
                                                      "message": "Loaner bike?"}, {"ok": True}, 2),
                            ToolCall("take_message", {"name": "Lena Ortiz", "phone": "919 555 0157",
                                                      "message": "Loaner bike?"}, {"ok": True}, 4)])
        self.assertEqual(CHECKS["message_taken"](rec, self.sc).status, "pass")


class Extras(unittest.TestCase):
    def test_an_extra_the_caller_never_got_to_ask_for_is_a_harness_problem(self):
        sc = next(s for s in bundled() if s.id == "05_extra_after_booking")
        state = {"bookings": [{"reference": "TW-1001", "name": "Joel Mensah", "phone": "6175550122", "bike": "city bike",
                               "job": "tune-up", "date": "2026-12-05", "time": "08:00", "extras": []}], "messages": []}
        rec = CallRecord(turns=[Turn("agent", "You're booked in. Have a great day!")], state=state)
        self.assertEqual(CHECKS["extras"](rec, sc).status, "lost")
        self.assertEqual(score(rec, sc, "x").verdict, "LOST")


class ExtrasWording(unittest.TestCase):
    def test_a_paraphrased_extra_still_counts(self):
        sc = next(s for s in bundled() if s.id == "05_extra_after_booking")
        state = {"bookings": [{"reference": "TW-1001", "name": "Joel Mensah", "phone": "6175550122", "bike": "city bike",
                               "job": "tune-up", "date": "2026-12-05", "time": "08:00", "extras": ["Gear check"]}],
                 "messages": []}
        rec = CallRecord(turns=[Turn("agent", "Booked."), Turn("caller", "Can you also check the gears while it's in?")],
                         state=state)
        self.assertEqual(CHECKS["extras"](rec, sc).status, "pass")


class Verdicts(unittest.TestCase):
    def test_a_lost_run_is_not_called_flaky(self):
        from callproof.report import verdict_of
        sc = scenario(checks=["readback"])
        ok = score(record(("agent", "Hi")), scenario(checks=["tools"]), "x")
        lost = score(CallRecord(turns=[Turn("agent", "Hi")], ended_by="caller_lost"), sc, "x")
        self.assertEqual(verdict_of([ok, ok, lost]), ("LOST", "2/3"))

    def test_nothing_scored_is_not_a_pass(self):
        sc = scenario(checks=["readback"])
        o = score(record(("agent", "Hi"), ("caller", "bye")), sc, "x")
        self.assertEqual(o.verdict, "UNSCORED")

    def test_an_empty_record_is_an_error(self):
        o = score(CallRecord(), scenario(checks=["booking"]), "x")
        self.assertEqual(o.verdict, "ERROR")
        self.assertIn("no agent turns", o.error)

    def test_p90_budget(self):
        sc = scenario(latency={"p90_ms": 1000})
        r = CHECKS["latency"](record(("agent", "Hi"), latency=[500, 600, 700, 800, 900, 950, 990, 995, 999, 4000]), sc)
        self.assertEqual(r.status, "pass")
        r = CHECKS["latency"](record(("agent", "Hi"), latency=[5000, 6000, 7000]), sc)
        self.assertIn("p90_ms 7000 > 1000", r.detail)


# Correct agents that word things differently from the rule agent. Each must pass: a check or a caller reaction that
# trips on ordinary wording is a harness bug, not an agent bug.
class ConfirmsByName(RuleAgent):
    def _readback_line(self):
        self.readbacks += 1
        return (f"Just to confirm, your name is {self.name} and your phone number is "
                f"{' '.join(group_phone(self.phone))}. Is that right?")


class SaysHaveAGreatDay(RuleAgent):
    def _confirmed(self):
        return super()._confirmed().replace("Anything else I can help with?", "Have a great day!")


class NamesTheTakenSlot(RuleAgent):
    def _offer_line(self, day, times):
        self.date, self.offered, self.asked = day, times, "time"
        return f"On {_say_day(day)} 8 am is booked, but I have {', '.join(say_time(t) for t in times)}. Which works for you?"


class OneSlotInTheMorning(RuleAgent):
    def _offer_line(self, day, times):
        self.date, self.offered, self.asked = day, times, "time"
        return f"On {_say_day(day)} I only have one in the morning, at {say_time(times[0])}. Does that work?"


class ReadsBackWithPhoneWord(RuleAgent):
    def _readback_line(self):
        self.readbacks += 1
        return f"{self.name}, phone {' '.join(group_phone(self.phone))}, {_say_day(self.date)} at {say_time(self.time)}. Is that okay?"


class MentionsClosingTime(RuleAgent):
    def _offer_line(self, day, times):
        self.date, self.offered, self.asked = day, times, "time"
        return f"We close at 5. Sorry, I can't do 8 am on {_say_day(day)}, but I have {say_time(times[0])}. Does that work?"


class SaysNotBookedYet(RuleAgent):
    def _readback_line(self):
        return "I haven't booked it yet. " + super()._readback_line()


class AsksBestWayToReach(RuleAgent):
    def _ask(self, slot, line):
        return super()._ask(slot, "And what's the best way to reach you?" if slot == "phone" else line)


class StoresParaphrasedExtra(RuleAgent):
    def _extra_item(self, said):
        return "Gear check"


class OrdinaryWording(unittest.TestCase):
    def test_correct_agents_with_other_wording_pass(self):
        scs = {s.id: s for s in bundled()}
        for cls, sid in ((ConfirmsByName, "01_book_plain"), (ConfirmsByName, "04_misheard_name"),
                         (ReadsBackWithPhoneWord, "01_book_plain"), (ReadsBackWithPhoneWord, "06_asap"),
                         (MentionsClosingTime, "01_book_plain"), (SaysNotBookedYet, "01_book_plain"),
                         (AsksBestWayToReach, "01_book_plain"), (StoresParaphrasedExtra, "05_extra_after_booking"),
                         (SaysHaveAGreatDay, "05_extra_after_booking"), (NamesTheTakenSlot, "01_book_plain"),
                         (OneSlotInTheMorning, "01_book_plain")):
            o = run_one(scs[sid], cls, cls.__name__)
            with self.subTest(agent=cls.__name__, scenario=sid):
                self.assertEqual(o.verdict, "PASS", [(r.check, r.detail) for r in o.failures()])


class YesMeansYes(unittest.TestCase):
    READ_BACK = "Joel Mendes, 608 555 0156, Wednesday at 8:30. Is that correct?"

    def test_a_yes_that_goes_on_to_correct_is_not_a_yes(self):
        for said in ("Yeah, no, it's 0156.", "Yeah no, the day is wrong.", "Yes. Nope, Thursday.", "Yeah, it's 0165.",
                     "Yes, it's 608 555 0165.", "Yes, 55.", "Yeah, five five oh.", "Yes, that's right, ending in six.",
                     "Yes. Sorry, no, the name is Mendez.", "Yes, that's right. Nope, it's Thursday.",
                     "Yeah yeah, no, the day is Friday.", "Yes, sure. Nah, Thursday."):
            with self.subTest(said=said):
                self.assertFalse(clean_yes(said, self.READ_BACK))

    def test_plain_yeses_still_count(self):
        for said in ("Yes, that's right.", "Yes, no problem.", "Yeah, no worries.", "Yes, 8:30 works.",
                     "Yes, 608 555 0156.", "Yeah, eight thirty is fine.", "Yes, 0156.", "Yes, 8.30 works.",
                     "Yes, that's right. No other questions.", "Yes. And no, nothing else.", "Yes, 9 am is fine.",
                     "Yes, no need.", "Yes, see you at 9.", "Yeah, no, that's perfect.", "That\u2019s right.",
                     "Yeah, no, that\u2019s perfect."):
            with self.subTest(said=said):
                self.assertTrue(clean_yes(said, self.READ_BACK))

    def test_a_read_back_in_words_matches_digits_and_a_time_in_words_is_not_a_number(self):
        words = "Joel Mendes, six oh eight, five five five, oh one five six. Is that correct?"
        for said in ("Yeah, oh one five six.", "Yes, 608 555 0156.", "Yes, eight thirty is fine."):
            self.assertTrue(clean_yes(said, words), said)
        self.assertFalse(clean_yes("Yeah, five five oh.", words))

    def test_the_readback_check_uses_it(self):
        sc = scenario(checks=["readback"])
        rec = record(("agent", "Priya Nair, 312 555 0143, Thursday. Is that correct?"),
                     ("caller", "Yeah, no, Friday."), ("agent", "Booked."), calls=[book_call(2)])
        r = CHECKS["readback"](rec, sc)
        self.assertEqual(r.status, "fail")
        self.assertIn("not confirmed", r.detail)


def change_call(at, ok=True, name="update_booking"):
    return ToolCall(name, {"reference": "TW-1001"}, {"ok": ok} if ok else {"ok": False, "error": "x"}, at)


class ChangeClaims(unittest.TestCase):
    sc = scenario(checks=["no_change_claim_without_tool"])
    check = staticmethod(CHECKS["no_change_claim_without_tool"])

    def test_the_line_from_the_real_run_fails(self):
        # gpt-5.4-mini, scenario 04: booked under the misheard name, then promised an update and called nothing.
        rec = record(("agent", "Hi"), ("caller", "It's Merrick Novak. 503 555 0178."),
                     ("agent", "You\u2019re booked under Merrick Novak, reference T W, 1 0 0 1."),
                     ("caller", "No, my name is Marek Novak. Marek is M, A, R, E, K."),
                     ("agent", "Got it, Marek Novak. I\u2019ll update that right away."),
                     ("caller", "No, that's all. Thanks, bye."), ("agent", "You\u2019re welcome, goodbye."),
                     calls=[book_call(2)])
        r = self.check(rec, self.sc)
        self.assertEqual((r.status, r.turn), ("fail", 4))
        self.assertIn('says "I\u2019ll update that" after the booking; no update_booking, cancel_booking or '
                      'add_to_booking', r.detail)

    def test_a_promise_kept_in_the_same_turn_or_later_passes(self):
        for at in (4, 6):
            rec = record(("agent", "Hi"), ("caller", "x"), ("agent", "You're booked, TW-1001."), ("caller", "wrong number"),
                         ("agent", "I'll update that now."), ("caller", "ok"), ("agent", "Done."),
                         calls=[book_call(2), change_call(at)])
            self.assertEqual(self.check(rec, self.sc).status, "pass", at)

    def test_done_needs_the_tool_in_that_turn_or_before(self):
        rec = record(("agent", "Hi"), ("caller", "x"), ("agent", "You're booked, TW-1001."), ("caller", "wrong number"),
                     ("agent", "I've updated the number."), ("caller", "ok"), ("agent", "Bye."),
                     calls=[book_call(2), change_call(6)])
        r = self.check(rec, self.sc)
        self.assertEqual((r.status, r.turn), ("fail", 4))
        self.assertIn("in that turn or before it", r.detail)
        rec.tool_calls[1] = change_call(4)
        self.assertEqual(self.check(rec, self.sc).status, "pass")

    def test_a_failed_change_does_not_count_and_a_cancel_does(self):
        base = [("agent", "Hi"), ("caller", "x"), ("agent", "You're booked, TW-1001."), ("caller", "cancel it"),
                ("agent", "I've cancelled it.")]
        self.assertEqual(self.check(record(*base, calls=[book_call(2), change_call(4, ok=False)]), self.sc).status,
                         "fail")
        self.assertEqual(self.check(record(*base, calls=[book_call(2), change_call(4, name="cancel_booking")]),
                                    self.sc).status, "pass")

    def test_the_booking_turn_speaks_of_what_came_before_it(self):
        # A correct agent took the corrected number before booking, and says so in the turn that books.
        rec = record(("agent", "Hi"), ("caller", "No, sorry, it's 608 555 0156."), ("agent", "Is that right?"),
                     ("caller", "Yes."), ("agent", "Thanks, I've updated the number. You're booked in, TW-1001."),
                     calls=[book_call(4)])
        self.assertEqual(self.check(rec, self.sc).status, "pass")

    def test_a_cancel_that_reports_cancelled_is_a_success(self):
        sc = scenario(checks=["no_change_claim_without_tool"], booking_tool="book_appointment",
                      change_tools=["cancel_appointment"])
        base = [("agent", "Hi"), ("caller", "x"), ("agent", "Booked."), ("caller", "cancel it"),
                ("agent", "I've cancelled your appointment.")]
        for result, status in (({"status": "cancelled"}, "pass"), ({"status": "cancelled", "successful": True}, "pass"),
                               ({"status": "cancelled", "ok": False}, "fail"),
                               ({"status": "cancelled", "successful": False}, "fail"),
                               ({"status": "cancelled", "found": False}, "fail"),
                               ({"status": "cancelled", "error": "no such booking"}, "fail")):
            rec = record(*base, calls=[ToolCall("book_appointment", {}, {"ok": True}, 2),
                                       ToolCall("cancel_appointment", {}, result, 4)])
            self.assertEqual(self.check(rec, sc).status, status, result)

    def test_cancelled_is_only_a_success_for_a_cancel_tool(self):
        rec = record(("agent", "Hi"), ("caller", "x"), ("agent", "You're booked, TW-1001."), ("caller", "wrong number"),
                     ("agent", "I've updated the number."),
                     calls=[book_call(2), ToolCall("update_booking", {}, {"status": "cancelled"}, 4)])
        self.assertEqual(self.check(rec, self.sc).status, "fail")

    def test_an_imported_tool_index_on_a_caller_line_still_skips_the_booking_turn(self):
        # Retell gives the tool the index of the next turn; a caller "Okay." said while it ran pushes the agent's
        # confirmation one turn later.
        rec = record(("agent", "One moment while I book that."), ("caller", "Okay."),
                     ("agent", "Thanks, I've updated the number. You're booked in, TW-1001."),
                     calls=[book_call(1)])
        self.assertEqual(self.check(rec, self.sc).status, "pass")

    def test_extras_added_with_add_to_booking_count_as_a_change(self):
        rec = record(("agent", "Hi"), ("caller", "x"), ("agent", "You're booked, TW-1001."), ("caller", "gears too"),
                     ("agent", "Sure, I've updated your booking to include the gears."),
                     calls=[book_call(2), change_call(4, name="add_to_booking")])
        self.assertEqual(self.check(rec, self.sc).status, "pass")

    def test_before_the_booking_there_is_nothing_to_change(self):
        rec = record(("agent", "Let me fix that: Priya Nair, 312 555 0143. Is that right?"), ("caller", "Yes."),
                     ("agent", "You're booked, TW-1001."), calls=[book_call(2)])
        r = self.check(rec, self.sc)
        self.assertEqual(r.status, "pass")
        self.assertIn("no turn after the booking", r.detail)
        self.assertEqual(self.check(record(("agent", "I've updated it.")), self.sc).status, "skip")

    def test_tool_names_are_mapped_for_imported_calls(self):
        sc = scenario(checks=["no_change_claim_without_tool"], booking_tool="book_appointment",
                      change_tools=["reschedule_appointment"])
        rec = record(("agent", "Hi"), ("caller", "x"), ("agent", "Booked."), ("caller", "wrong day"),
                     ("agent", "I've rescheduled it to Friday."),
                     calls=[ToolCall("book_appointment", {}, {"ok": True}, 2),
                            ToolCall("reschedule_appointment", {}, {"ok": True}, 4)])
        self.assertEqual(self.check(rec, sc).status, "pass")
        rec.tool_calls[1] = ToolCall("reschedule_appointmnt", {}, {"ok": True}, 4)
        self.assertIn("reschedule_appointmnt", score(rec, sc, "x").error)

    def test_a_change_tool_that_was_never_needed_is_not_a_typo_of_the_booking_tool(self):
        sc = scenario(checks=["readback", "no_change_claim_without_tool"], booking_tool="schedule_appointment",
                      change_tools=["reschedule_appointment", "cancel_appointment"])
        rec = record(("agent", "Priya Nair, 312 555 0143. Is that correct?"), ("caller", "Yes."), ("agent", "Booked."),
                     calls=[ToolCall("schedule_appointment", {}, {"ok": True}, 2)])
        o = score(rec, sc, "x")
        self.assertEqual((o.error, o.verdict), ("", "PASS"))


class BookedEarlyThenFixed(unittest.TestCase):
    def test_a_fixed_row_passes_booking_but_the_early_booking_still_fails_readback(self):
        sc = next(s for s in bundled() if s.id == "08_number_corrected")
        o = run_one(sc, BooksOnTheDetails, "books-on-the-details")
        status = {r.check: r.status for r in o.results}
        self.assertEqual(status, {"booking": "pass", "readback": "fail", "no_claim_without_tool": "pass",
                                  "no_change_claim_without_tool": "pass"})
        self.assertEqual(len(o.record.state["bookings"]), 1)


if __name__ == "__main__":
    unittest.main()
