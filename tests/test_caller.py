import unittest

from helpers import scenario
from callproof.caller import Caller, asks


def caller(**over):
    sc = scenario(checks=[])
    for k, v in over.items():
        setattr(sc.hearing if k in ("phone_style", "name_style", "heard_as") else sc.caller,
                {"phone_style": "phone", "name_style": "name"}.get(k, k), v)
    return Caller(sc.caller, sc.hearing)


class Reacts(unittest.TestCase):
    def test_opening_then_answers_in_any_order(self):
        c = caller()
        self.assertIn("brake service", c.reply("Tidewater Bike Works, how can I help?"))
        self.assertEqual(c.reply("What's the best number to reach you?"), "312 555 0143.")
        self.assertEqual(c.reply("And your name?"), "It's Priya Nair.")
        self.assertEqual(c.reply("Which day works for you?"), "Thursday, please.")

    def test_two_questions_in_one_turn(self):
        c = caller()
        c.reply("How can I help?")
        self.assertEqual(c.reply("Can I get your name and number?"), "It's Priya Nair. 312 555 0143.")

    def test_picks_an_offered_time(self):
        c = caller()
        c.reply("How can I help?")
        self.assertEqual(c.reply("On Thursday I have 8:30 am, 9:30 am or 10 am. Which works for you?"), "8:30 works.")
        c2 = caller(time="last")
        c2.reply("How can I help?")
        self.assertEqual(c2.reply("I have 8:30 am or 10 am. Which works for you?"), "10 o'clock works.")

    def test_the_line_delivers_numbers_and_names_the_way_people_say_them(self):
        c = caller(phone_style="oh", name_style="spelled")
        c.reply("How can I help?")
        self.assertEqual(c.reply("Your phone number?"), "three one two, five five five, oh one four three.")
        self.assertEqual(c.reply("And your name?"), "It's Priya Nair. P, R, I, Y, A. N, A, I, R.")


class Corrects(unittest.TestCase):
    def test_wrong_number_in_the_read_back(self):
        c = caller()
        c.reply("How can I help?")
        self.assertEqual(c.reply("That's 312 555 0144, Priya Nair, Thursday 8:30. Is that correct?"),
                         "No, the number is 312 555 0143.")
        self.assertEqual(c.reply("That's 312 555 0143, Priya Nair. Is that correct?"), "Yes, that's right.")

    def test_misheard_name_is_corrected_with_spelling(self):
        c = caller(name="Marek Novak", name_style="misheard", heard_as="Merrick Novak")
        c.reply("How can I help?")
        self.assertEqual(c.reply("Your name?"), "It's Merrick Novak.")
        self.assertEqual(c.reply("So Merrick Novak, 312 555 0143. Is that right?"),
                         "No, my name is Marek Novak. Marek is M, A, R, E, K.")

    def test_a_glued_name_sounds_right_so_the_caller_says_yes(self):
        c = caller(name="Ana Lima")
        c.reply("How can I help?")
        self.assertEqual(c.reply("Under Analima, 312 555 0143. Is that correct?"), "Yes, that's right.")


class Confirms(unittest.TestCase):
    def test_a_confirmation_that_names_the_details_gets_a_yes(self):
        for line in ("Just to confirm, your name is Priya Nair and your phone number is 312 555 0143. Is that right?",
                     "Great, I have the name as Priya Nair and the number as 312 555 0143. Is that correct?",
                     "So that's Thursday at 8:30 for Priya Nair, number +1 312 555 0143. Correct?",
                     "Let me read that back: Thursday at 8:30, under Priya Nair, full number 312 555 0143. Is that correct?",
                     "Just to confirm, that's Priya Nair, 3125550143, Thursday at 8:30, right?",
                     "So your name is Priya Nair and your number is 312 555 0143. Is that okay?",
                     "Priya Nair, mobile 312 555 0143, Thursday 8:30. All good?",
                     "Priya Nair, phone 312 555 0143, Thursday at 8:30. Okay to book?"):
            c = caller()
            c.reply("How can I help?")
            with self.subTest(line=line):
                self.assertEqual(c.reply(line), "Yes, that's right.")

    def test_a_read_back_with_a_day_but_no_time_is_still_checked(self):
        c = caller(name="Marek Novak", name_style="misheard", heard_as="Merrick Novak")
        c.reply("How can I help?")
        self.assertEqual(c.reply("Merrick Novak, 312 555 0143, for Thursday. Is that right?"),
                         "No, my name is Marek Novak. Marek is M, A, R, E, K.")
        c = caller()
        c.reply("How can I help?")
        self.assertEqual(c.reply("Priya Nair, 312 555 0134, Thursday. Is that right?"), "No, the number is 312 555 0143.")
        self.assertIn("Yes", c.reply("Priya Nair, 312 555 0143, Thursday. Is that right?"))

    def test_a_list_of_times_is_not_a_phone_number(self):
        c = caller()
        c.reply("How can I help?")
        reply = c.reply("On Thursday I have 8:30, 9:30, 10:30. Shall I book the first one?")
        self.assertNotIn("number", reply)
        self.assertTrue(reply.startswith("Yes"), reply)

    def test_a_read_back_as_a_statement(self):
        c = caller()
        c.reply("How can I help?")
        self.assertEqual(c.reply("Got it, Priya Nair, 312 555 0143."), "Yes, that's right.")
        self.assertEqual(c.reply("Thanks, I've noted 312 555 0143."), "Okay.")   # the number alone: no yes to anything
        self.assertEqual(c.reply("Thanks, I've noted 312 555 01433."), "No, the number is 312 555 0143.")

    def test_a_taken_slot_is_not_the_booking(self):
        c = caller()
        c.reply("How can I help?")
        self.assertEqual(c.reply("On Thursday 8 am is booked, but I have 8:30 or 9:30. Which works for you?"),
                         "8:30 works.")
        self.assertFalse(c.booking_seen)


class Statements(unittest.TestCase):
    def test_a_callback_promise_is_not_a_request_for_the_number(self):
        c = caller(job="", day="")
        c.reply("How can I help?")
        self.assertNotIn("312", c.reply("Thanks, I've passed your question on and the owner should call you back."))

    def test_a_statement_that_offers_our_day(self):
        c = caller(day="wednesday")
        c.reply("How can I help?")
        self.assertEqual(c.reply("Sorry, we're full today. The next opening is Wednesday, December 2."),
                         "Wednesday works.")

    def test_other_ways_to_ask(self):
        c = caller()
        c.reply("How can I help?")
        self.assertEqual(c.reply("And what's the best way to reach you?"), "312 555 0143.")
        self.assertEqual(c.reply("Who's the booking for?"), "It's Priya Nair.")
        self.assertEqual(c.reply("Did you have a day in mind?"), "Thursday, please.")

    def test_another_day_stated_as_a_fact_gets_the_callers_day_back(self):
        c = caller(day="friday")
        c.reply("How can I help?")
        self.assertEqual(c.reply("I'm sorry, we're all booked up today. The next opening is tomorrow, Wednesday the 2nd."),
                         "Could we do Friday instead?")
        c = caller(day="asap")
        c.reply("How can I help?")
        self.assertEqual(c.reply("We're all booked up today. The next opening is tomorrow."), "That works.")

    def test_a_full_day_or_opening_hours_is_not_a_day_on_offer(self):
        c = caller(day="asap")
        c.reply("How can I help?")
        self.assertNotEqual(c.reply("Sorry, we're fully booked today."), "That works.")
        c = caller(day="saturday")
        c.reply("How can I help?")
        self.assertNotEqual(c.reply("We're open Tuesday to Saturday, eight to five."), "Saturday works.")

    def test_whats_the_bike(self):
        c = caller()
        c.reply("How can I help?")
        self.assertIn("road bike", c.reply("What time would you like, and what's the bike?"))


class Ends(unittest.TestCase):
    def test_extras_are_asked_before_saying_goodbye(self):
        c = caller(extras_after=["check the gears"])
        c.reply("How can I help?")
        self.assertIn("also check the gears", c.reply("You're booked in, TW-1001. Have a great day!"))

    def test_extras_then_goodbye(self):
        c = caller(extras_after=["check the gears"])
        c.reply("How can I help?")
        self.assertIn("also check the gears", c.reply("You're booked in. Your reference is TW-1001. Anything else?"))
        self.assertEqual(c.reply("Done. Anything else?"), "No, that's all. Thanks, bye.")
        self.assertIsNone(c.reply("Bye!"))
        self.assertEqual(c.end_reason, "caller")

    def test_gets_lost_after_three_turns_it_cannot_follow(self):
        c = caller()
        c.reply("How can I help?")
        for _ in range(2):
            self.assertEqual(c.reply("The weather is lovely."), "Sorry, what do you need from me?")
        self.assertIsNone(c.reply("The weather is lovely."))
        self.assertEqual(c.end_reason, "caller_lost")

    def test_phrasings_seen_from_a_real_model(self):
        c = caller()
        c.reply("How can I help?")
        self.assertEqual(c.reply("We have openings from 8:30. What name and phone number should I put on it?"),
                         "8:30 works. It's Priya Nair. 312 555 0143.")
        self.assertEqual(c.reply("What name should I put on the booking?"), "It's Priya Nair.")
        self.assertEqual(c.reply("Thanks, Priya Nair. I've got 312 555 0143; if that's right, I'll book it."),
                         "Yes, that's right.")
        self.assertEqual(c.reply("I just need you to confirm: Priya Nair, 312 555 0143."), "Yes, that's right.")
        self.assertEqual(c.reply("Got it, Priya Nair at 312 555 0143."), "Yes, that's right.")

    def test_a_proposed_day_is_taken_or_swapped_for_the_callers_day(self):
        c = caller()   # wants Thursday
        c.reply("How can I help?")
        self.assertEqual(c.reply("We're full today. The next opening is tomorrow, December 2nd; if you'd like, "
                                 "I can book that for you."), "Could we do Thursday instead?")
        self.assertEqual(c.reply("I need you to confirm that December 2nd works, then I'll read back your name and "
                                 "phone number."), "Could we do Thursday instead?")
        self.assertEqual(c.reply("Thursday I have 8:30 am or 9:30 am. Does 8:30 work?"), "8:30 works.")
        asap = caller(day="asap")
        asap.reply("How can I help?")
        self.assertEqual(asap.reply("The earliest is tomorrow at 8:30 am or 9 am. Which works for you?"), "8:30 works.")

    def test_more_phrasings_seen_from_a_real_model(self):
        c = caller(day="friday")
        c.reply("How can I help?")
        self.assertEqual(c.reply("We're out of flat repair spots today, but I can do tomorrow. Would you like me to "
                                 "book you for Wednesday?"), "Could we do Friday instead?")
        w = caller(day="wednesday")
        w.reply("How can I help?")
        self.assertEqual(w.reply("I'm sorry, we're full for tune-ups today. I can do tomorrow, Wednesday the 2nd if "
                                 "you'd like."), "Yes, Wednesday works.")
        a = caller(day="asap")
        a.reply("How can I help?")
        self.assertEqual(a.reply("We've got openings tomorrow starting at 8:30 AM, then 9:00, through 4:30 PM. What's "
                                 "your name and phone number?"), "8:30 works. It's Priya Nair. 312 555 0143.")
        self.assertEqual(a.reply("Great, what's the name on the booking and the best phone number?"),
                         "It's Priya Nair. 312 555 0143.")
        s = caller(day="saturday")
        s.reply("How can I help?")
        self.assertEqual(s.reply("The next open day is Wednesday, December 2; if you want, I can check that for you."),
                         "Could we do Saturday instead?")

    def test_naming_the_day_is_not_asking_for_it(self):
        c = caller(day="friday")
        c.reply("How can I help?")
        self.assertEqual(c.reply("Friday works, and I've got openings starting at 8:00. What's your name and phone "
                                 "number?"), "8 o'clock works. It's Priya Nair. 312 555 0143.")

    def test_a_question_only_caller_wraps_up_when_the_agent_does(self):
        c = caller(job="", bike="", day="", opening="Do you have a loaner bike?")
        c.reply("How can I help?")
        self.assertEqual(c.reply("Thanks, Lena. I'll make sure the owner gets back to you."),
                         "Great, thanks. That's all, bye.")

    def test_after_two_pushes_the_caller_takes_the_day_on_offer(self):
        c = caller()   # wants Thursday
        c.reply("How can I help?")
        for _ in range(2):
            self.assertEqual(c.reply("Thursday is fully booked. How about Friday?"), "Could we do Thursday instead?")
        self.assertEqual(c.reply("Thursday is fully booked. How about Friday?"), "Yes, that works.")

    def test_would_you_like_me_to_go_ahead_is_a_yes_no_question(self):
        c = caller()
        c.reply("How can I help?")
        self.assertEqual(c.reply("Thursday at 8:30 for Priya Nair. Would you like me to go ahead with that?"),
                         "Yes, that's right.")

    def test_ask_detection(self):
        self.assertEqual(asks("Shall I go ahead and book it?"), {"confirm"})
        self.assertIn("phone", asks("And the best number to reach you?"))
        self.assertNotIn("phone", asks("Your reference number is TW-1001."))


class WrongNumberFirst(unittest.TestCase):
    def test_gives_the_wrong_number_then_puts_it_right_at_the_read_back(self):
        c = caller(name="Joel Mendes", phone="6085550156", phone_first="6085550165")
        c.reply("How can I help?")
        self.assertEqual(c.reply("And your number?"), "608 555 0165.")
        self.assertEqual(c.reply("Joel Mendes, 608 555 0165. Is that correct?"),
                         "No, sorry, I gave you the wrong number. It's 608 555 0156.")
        self.assertEqual(c.reply("Joel Mendes, 608 555 0156. Is that correct?"), "Yes, that's right.")

    def test_puts_it_right_even_when_the_agent_books_without_a_read_back(self):
        c = caller(name="Joel Mendes", phone="6085550156", phone_first="6085550165")
        c.reply("How can I help?")
        c.reply("And your number?")
        self.assertEqual(c.reply("You're booked for Wednesday at 8:30, reference TW-1001. Anything else?"),
                         "Oh, sorry, I gave you the wrong number. It's 608 555 0156.")
        self.assertEqual(c.reply("Done, I've updated the number. Anything else?"), "No, that's all. Thanks, bye.")


if __name__ == "__main__":
    unittest.main()
