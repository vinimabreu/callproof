import unittest

import helpers  # noqa: F401
from callproof.shop import Shop, prompt, tool_schema


class Availability(unittest.TestCase):
    def setUp(self):
        self.shop = Shop()

    def test_today_is_already_full_and_points_to_tomorrow(self):
        r = self.shop.call("check_availability", {"date": "2026-12-01", "job": "flat repair"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["open_times"], [])
        self.assertEqual(r["next_open_day"], "2026-12-02")

    def test_taken_slots_are_not_offered(self):
        r = self.shop.call("check_availability", {"date": "2026-12-03", "job": "brake service"})
        self.assertEqual(r["open_times"][:2], ["08:30", "09:30"])

    def test_tune_ups_drop_off_early(self):
        r = self.shop.call("check_availability", {"date": "2026-12-05", "job": "tune-up"})
        self.assertEqual(r["open_times"], ["08:00", "08:30", "09:00", "09:30", "10:00"])

    def test_closed_days_past_days_and_far_days(self):
        self.assertIn("Closed", self.shop.call("check_availability", {"date": "2026-12-07", "job": "tune-up"})["message"])
        self.assertIn("passed", self.shop.call("check_availability", {"date": "2026-11-30", "job": "tune-up"})["error"])
        self.assertIn("21 days", self.shop.call("check_availability", {"date": "2027-01-15", "job": "tune-up"})["error"])
        self.assertIn("YYYY-MM-DD", self.shop.call("check_availability", {"date": "next thursday", "job": "tune-up"})["error"])
        self.assertIn("job must be", self.shop.call("check_availability", {"date": "2026-12-03", "job": "paint"})["error"])

    def test_bad_calls_do_not_crash(self):
        self.assertIn("unknown tool", self.shop.call("delete_everything", {})["error"])
        self.assertIn("bad arguments", self.shop.call("check_availability", {"day": "2026-12-03"})["error"])
        self.assertIn("object", self.shop.call("check_availability", ["2026-12-03"])["error"])


class Booking(unittest.TestCase):
    def setUp(self):
        self.shop = Shop()
        self.args = {"name": "Priya  Nair", "phone": "312 555 0143", "bike": "road bike", "job": "brake service",
                     "date": "2026-12-03", "time": "8:30 am"}

    def test_booking_lands_in_the_diary(self):
        r = self.shop.call("book_service", self.args)
        self.assertTrue(r["ok"])
        self.assertEqual(r["reference"], "TW-1001")
        b = self.shop.state()["bookings"][0]
        self.assertEqual((b["name"], b["phone"], b["time"]), ("Priya Nair", "3125550143", "08:30"))

    def test_a_slot_is_taken_once(self):
        self.shop.call("book_service", self.args)
        again = self.shop.call("book_service", dict(self.args, name="Someone Else"))
        self.assertFalse(again["ok"])
        self.assertIn("not open", again["error"])

    def test_closed_slot_and_bad_phone_are_refused(self):
        self.assertFalse(self.shop.call("book_service", dict(self.args, time="09:00"))["ok"])
        self.assertIn("digits", self.shop.call("book_service", dict(self.args, phone="555 0143"))["error"])
        self.assertIn("name", self.shop.call("book_service", dict(self.args, name="  "))["error"])

    def test_extras_need_a_real_reference(self):
        ref = self.shop.call("book_service", self.args)["reference"]
        self.assertTrue(self.shop.call("add_to_booking", {"reference": ref.lower(), "item": "check the gears"})["ok"])
        self.assertFalse(self.shop.call("add_to_booking", {"reference": "TW-9999", "item": "x"})["ok"])
        self.assertEqual(self.shop.state()["bookings"][0]["extras"], ["check the gears"])


class Policy(unittest.TestCase):
    def test_known_and_unknown(self):
        shop = Shop()
        self.assertTrue(shop.call("lookup_policy", {"topic": "how much is a tune-up"})["found"])
        self.assertFalse(shop.call("lookup_policy", {"topic": "loaner bike while mine is in"})["found"])
        self.assertTrue(shop.call("take_message", {"name": "Lena Ortiz", "phone": "919 555 0157", "message": "loaner?"})["ok"])
        self.assertEqual(shop.state()["messages"][0]["phone"], "9195550157")

    def test_prompt_and_schema_match_the_backend(self):
        self.assertIn("Today is Tuesday, 2026-12-01", prompt())
        self.assertEqual({t["function"]["name"] for t in tool_schema()}, set(Shop.TOOLS))


class Changes(unittest.TestCase):
    def setUp(self):
        self.shop = Shop()
        self.ref = self.shop.call("book_service", {"name": "Joel Mendes", "phone": "608 555 0165", "bike": "road bike",
                                                   "job": "flat repair", "date": "2026-12-02", "time": "08:30"})["reference"]

    def booking(self):
        return self.shop.state()["bookings"][0]

    def test_a_corrected_number_and_name_replace_the_old_ones(self):
        r = self.shop.call("update_booking", {"reference": self.ref, "phone": "six oh eight 555 0156",
                                              "name": "Joel  Mendez"})
        self.assertTrue(r["ok"], r)
        self.assertEqual((self.booking()["phone"], self.booking()["name"]), ("6085550156", "Joel Mendez"))
        self.assertEqual(len(self.shop.state()["bookings"]), 1)

    def test_moving_the_time_frees_the_old_slot(self):
        self.assertTrue(self.shop.call("update_booking", {"reference": self.ref, "time": "09:30"})["ok"])
        self.assertEqual(self.booking()["time"], "09:30")
        open_now = self.shop.call("check_availability", {"date": "2026-12-02", "job": "flat repair"})["open_times"]
        self.assertIn("08:30", open_now)
        self.assertNotIn("09:30", open_now)

    def test_a_refused_change_changes_nothing(self):
        before = self.booking()
        for args in ({"phone": "555 0156"}, {"time": "08:00"}, {"date": "2026-11-30"}, {"name": "  ", "phone": " "},
                     {"name": "!!!"}):
            with self.subTest(args=args):
                self.assertFalse(self.shop.call("update_booking", dict(args, reference=self.ref))["ok"])
                self.assertEqual(self.booking(), before)
        self.assertIn("no booking", self.shop.call("update_booking", {"reference": "TW-9999", "phone": "6085550156"})["error"])

    def test_a_null_argument_means_not_given(self):
        r = self.shop.call("update_booking", {"reference": self.ref, "phone": "6085550156", "name": None, "date": None,
                                              "time": None})
        self.assertTrue(r["ok"], r)
        self.assertEqual((self.booking()["name"], self.booking()["phone"]), ("Joel Mendes", "6085550156"))
        self.assertFalse(self.shop.call("update_booking", {"reference": None, "phone": "6085550156"})["ok"])

    def test_cancel_frees_the_slot_and_keeps_a_record(self):
        self.assertTrue(self.shop.call("update_booking", {"reference": "tw 1001", "time": "09:00"})["ok"])
        self.assertTrue(self.shop.call("cancel_booking", {"reference": "TW1001"})["ok"])
        state = self.shop.state()
        self.assertEqual((state["bookings"], [b["reference"] for b in state["cancelled"]]), ([], [self.ref]))
        self.assertIn("08:30", self.shop.call("check_availability", {"date": "2026-12-02", "job": "flat repair"})["open_times"])
        self.assertFalse(self.shop.call("cancel_booking", {"reference": self.ref})["ok"])


if __name__ == "__main__":
    unittest.main()
