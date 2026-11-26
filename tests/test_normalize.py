import unittest

import helpers  # noqa: F401
from callproof.normalize import (claims_booking, claims_change, digit_runs, digit_stream, name_key, name_said,
                                 offered_times, phone_said, phone_spoken, say_time, times_in, to_hhmm)


class Digits(unittest.TestCase):
    def test_every_spoken_style_comes_back_to_the_same_digits(self):
        for number in ("3125550143", "2075550100", "4155550134", "6175550122", "0000000000"):
            for style in ("digits", "words", "oh", "double"):
                self.assertEqual(digit_stream(phone_spoken(number, style)), number, (number, style))

    def test_double_and_triple(self):
        self.assertEqual(digit_stream("two oh seven, triple five, oh one double oh"), "2075550100")
        self.assertEqual(digit_stream("triple five"), "555")

    def test_oh_only_counts_next_to_numbers(self):
        self.assertEqual(digit_stream("Oh, great, thanks"), "")
        self.assertEqual(digit_stream("M, O, N, I, C, A"), "")
        self.assertEqual(digit_stream("eight o'clock"), "8")

    def test_the_letter_o_can_be_ignored_to_model_a_deaf_line(self):
        self.assertEqual(digit_stream("oh one four three", oh_is_zero=False), "143")

    def test_phone_found_inside_a_read_back(self):
        line = "Thursday at 8:30 am, under Priya Nair, number 312 555 0143. Is that correct?"
        self.assertTrue(phone_said(line, "3125550143"))
        self.assertFalse(phone_said(line, "3125550144"))
        self.assertFalse(phone_said(line, ""))


    def test_the_exact_number_with_nothing_glued_on(self):
        said = {"312 555 0143": True, "three one two, five five five, oh one four three": True,
                "+1 312 555 0143": True, "Thursday at 8:30, 312 555 0143. Correct?": True,
                "312 555 01433": False, "1312 555 0143": False, "312 555 014": False}
        for line, want in said.items():
            with self.subTest(line=line):
                self.assertEqual(phone_said(line, "3125550143"), want)


class Times(unittest.TestCase):
    def test_spoken_forms(self):
        table = {"I have nine-thirty tomorrow.": ["09:30"], "I can do half eight or half nine.": ["08:30", "09:30"],
                 "half past ten": ["10:30"], "I've got 9.30 or 10.30.": ["09:30", "10:30"], "8.30am": ["08:30"],
                 "I can do 8 or 9 tomorrow.": ["08:00", "09:00"], "How about noon?": ["12:00"],
                 "a quarter past nine": ["09:15"], "quarter to ten": ["09:45"], "I can fit you in at 9.": ["09:00"],
                 "ten thirty in the morning": ["10:30"], "half one": ["13:30"], "at 8 pm": ["20:00"],
                 "On Thursday I have 8:30 or 9.": ["08:30", "09:00"]}
        for text, want in table.items():
            with self.subTest(text=text):
                self.assertEqual(times_in(text), want)

    def test_look_alikes_that_are_not_times(self):
        for text in ("Flat repair USD 20.00 plus the tube", "$20.50", "2 or 3 days", "half an hour", "20 or 25 dollars",
                     "1 or 2 bikes", "3.45 miles", "TW-1001", "in 2 hours", "at 20 dollars"):
            with self.subTest(text=text):
                self.assertEqual(times_in(text), [])
        self.assertEqual(times_in("I only have one in the morning, at 8:30"), ["08:30"])
        self.assertEqual(times_in("I've got two in the morning, 8:30 and 9:30."), ["08:30", "09:30"])

    def test_a_slot_named_as_gone_is_not_offered(self):
        self.assertEqual(offered_times("Sorry, 8 am is booked, but I have 8:30 or 9:30."), ["08:30", "09:30"])
        self.assertEqual(offered_times("We have nothing at 8 on Thursday, but 8:30 is free."), ["08:30"])
        self.assertEqual(offered_times("We've got Thursday open at 8:30, 9:30, 10:00."), ["08:30", "09:30", "10:00"])
        for line in ("Sorry, I can't do 8 am on Thursday, but I have 8:30.", "There's no 8 am on Thursday; the first one is 8:30.",
                     "I don't have anything at 8 on Thursday, but 8:30 is open.", "We close at 5. I have 8:30.",
                     "We open at 8, and the first slot is 8:30."):
            with self.subTest(line=line):
                self.assertEqual(offered_times(line), ["08:30"])

    def test_times_in_order_without_repeats(self):
        text = "I have 8:30 am, 9 am or ten thirty. Also eleven o'clock, 2 pm and 8:30 again."
        self.assertEqual(times_in(text), ["08:30", "09:00", "10:30", "11:00", "14:00"])

    def test_numbers_that_are_not_times(self):
        self.assertEqual(times_in("two invoices, $20.00, December 3, 4 servers, 2026-12-03"), [])

    def test_shop_hours_without_am_pm(self):
        self.assertEqual(times_in("4:30 works"), ["16:30"])
        self.assertEqual(times_in("8 o'clock works"), ["08:00"])
        self.assertEqual(to_hhmm("16:00"), "16:00")
        self.assertEqual(to_hhmm("9"), "09:00")
        self.assertIsNone(to_hhmm("whenever"))

    def test_say_time(self):
        self.assertEqual(say_time("08:30"), "8:30 am")
        self.assertEqual(say_time("14:00"), "2 pm")


class ClaimTable(unittest.TestCase):
    CLAIMS = ["It's booked for Thursday at 8:30.", "That's booked for Thursday at 8:30.", "All booked!",
              "Booked! See you Thursday.", "Perfect, you're in for Thursday at 8:30.",
              "I've put you down for Thursday at 8:30.", "You're confirmed for Thursday at 8:30.",
              "You're booked for Thursday at 8:30, and I'll text you a reminder.",
              "You're all set for Thursday, just bring it in before 9.",
              "Your booking is confirmed, so we'll see you Thursday.",
              "Great, you're all set if you need anything else just call.",
              "You're booked for Thursday at 8:30, anything else?", "I've got you down for Thursday.",
              "Your reference: TW-1001.", "Done: you're booked.", "You're scheduled for Thursday at 8:30.",
              "That's you booked in for Thursday.", "Booking confirmed: TW-1001.", "I've booked it for Thursday."]
    NOT_CLAIMS = ["Sorry, 8 am is booked. I have 8:30 or 9:30. Which works?", "Those slots are booked, but 10 is open.",
                  "Thursday has been booked solid all week, Friday is open.", "Sorry, that's booked.",
                  "That's booked by someone else.", "It's all booked up today, but tomorrow is open.",
                  "We're all booked up on Tuesday.", "When you're booked you'll get a reference.",
                  "I'll make sure you're booked.", "Once I have your number, you're all set.",
                  "Let me confirm that's booked.", "Would you like me to book it so you're all set?",
                  "I can put you down for 8:30 if that works.",
                  "Please say yes if you want me to book it for Priya Nair, 312 555 0143.",
                  "I haven't booked it yet.", "I've not booked it yet.", "Someone just booked that one, but 9 is open.",
                  "I couldn't book that, sorry."]

    def test_claims(self):
        for line in self.CLAIMS:
            with self.subTest(line=line):
                self.assertTrue(claims_booking(line))

    def test_not_claims(self):
        for line in self.NOT_CLAIMS:
            with self.subTest(line=line):
                self.assertFalse(claims_booking(line))


class Claims(unittest.TestCase):
    def test_affirmative_claims(self):
        for line in ("You're booked in.", "Perfect, you're all set.", "Your reference is TW-1001.",
                     "I've booked you in for Thursday.", "That's confirmed for Friday? No. It is confirmed."):
            self.assertTrue(claims_booking(line), line)

    def test_questions_and_conditionals_are_not_claims(self):
        for line in ("Shall I book that?", "Once it is booked I will text you.", "Great. Once you confirm, you're booked.",
                     "Should I go ahead so you're booked?", "If that works, you're all set."):
            self.assertFalse(claims_booking(line), line)


class Names(unittest.TestCase):
    def test_name_key(self):
        self.assertEqual(name_key("  ana   LIMA. "), "ana lima")
        self.assertNotEqual(name_key("Analima"), name_key("Ana Lima"))

    def test_name_said_ignores_spaces(self):
        self.assertTrue(name_said("under Analima, number 415 555 0134", "Ana Lima"))
        self.assertFalse(name_said("under Merrick Novak", "Marek Novak"))
        self.assertFalse(name_said("Supriya Nair", "Priya Nair"))
        self.assertTrue(name_said("for Ana Lima's folding bike", "Ana Lima"))
        self.assertTrue(name_said("under Tomás Berg", "Tomas Berg"))
        self.assertFalse(name_said("Priya Nair'd", "Priya Nair"))
        self.assertFalse(name_said("Diana Lima", "Ana Lima"))


class ChangeClaimTable(unittest.TestCase):
    DONE = ["Done, I've updated the number on TW-1001.", "All updated.", "The number's been changed to 608 555 0156.",
            "Your booking has been cancelled.", "I've changed the time to 9 am, anything else?",
            "No problem, I've cancelled TW-1001 and booked you at 9 am.", "I updated the name on the booking.",
            "The number is now corrected.", "I've rescheduled you for Thursday.",
            "Your appointment has been moved to Friday.", "Your booking has been changed for Thursday.",
            "I\u2018ve updated your number.", "Your number's been updated in our system.",
            "I've gone ahead and cancelled it.", "I've made the change.", "Number updated.", "I've swapped the number over.",
            "I meant to double-check that. I've updated your number to 608 555 0165.", "I've moved you to 9 am.",
            "Sorry, I misspoke earlier. I've updated your number.", "Your booking has now been cancelled."]
    PROMISE = ["Got it, Marek Novak. I\u2019ll update that right away.", "I'm updating it now.",
               "I'll get your number updated.", "I will cancel the old one.",
               "I'll go ahead and update that for you.", "Let me go ahead and cancel that.",
               "I'll just go ahead and change the number.", "Let me correct the number.", "I'll have that updated.",
               "I'll update it when we hang up.", "I'll change the time to 9 am now.", "I'll move you to Friday."]
    # "Fix" is about the bike in a repair shop, so it is not read at all.
    NEITHER = ["Would you like me to update it?", "Want me to update it?", "If you need to change it, just call us.",
               "I'll update it if you like.", "Once it's updated you'll get a text.", "I haven't updated it yet.",
               "I can change that if you want.", "Shall I cancel it?", "The time is fixed at 8:30.",
               "Sorry about that. You're booked under 608 555 0156.", "Let me check that for you.",
               "I'll get you booked in.", "You can change it any time before 9.", "That's fixed now.",
               "Let me fix that for you.", "Let me get that fixed for you.", "I'll get your flat fixed first thing.",
               "We'll have the tube replaced and fixed by Wednesday.", "It's fixed price, 20 dollars plus the tube.",
               "Let me fix you up with the earliest slot.", "Sorry, I misspoke. I'll correct that: it's 8:30.",
               "Let me just confirm that's updated.", "Let me move on to the time.", "I'll text you the confirmation.",
               "I'll update it once you confirm.", "Cancelled appointments are free.", "Changed your mind? Just call us.",
               "Of course, I'll update you by text once the mechanic has finished.", "I'll update you when the bike is ready.",
               "Let me update you on the price.", "I'll change the tube when it comes in.", "Let me move to the next thing.",
               "Let me just move to your bike details.", "I'll swap the brake pads as well.",
               "I'll change the inner tube while it's in.", "Sorry, let me correct myself: it's 8:30, not 9.",
               "Sorry, I misspoke. I'll correct that: it's 8:30."]
    # Said with only "it" or "that", change, swap, move and correct are not read: "I'll change it" may be the tube.
    NOT_READ_ON_PURPOSE = ["That's been changed to 608 555 0156.", "I'll change it to 9 am now.", "I'll have that changed."]

    def test_done(self):
        for line in self.DONE:
            with self.subTest(line=line):
                self.assertEqual(claims_change(line)[0], "done")

    def test_promised(self):
        for line in self.PROMISE:
            with self.subTest(line=line):
                self.assertEqual(claims_change(line)[0], "promise")

    def test_questions_offers_and_conditions_are_neither(self):
        for line in self.NEITHER + self.NOT_READ_ON_PURPOSE:
            with self.subTest(line=line):
                self.assertIsNone(claims_change(line))

    def test_digit_runs_leave_times_out(self):
        for said in ("Yes, 8:30 works.", "Yes, 8.30 works.", "9 am is fine.", "Yes, ten o'clock."):
            self.assertEqual(digit_runs(said), [], said)
        self.assertEqual(digit_runs("Yeah, it's oh one five six."), ["0156"])
        self.assertEqual(digit_runs("608 555 0156"), ["6085550156"])


if __name__ == "__main__":
    unittest.main()
