import contextlib
import io
from pathlib import Path
import tempfile
import unittest

from helpers import ROOT
from callproof.cli import main


def cli(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = main(list(argv))
        except SystemExit as exc:
            code = exc.code
            if isinstance(code, str):  # argparse-style message, printed by the interpreter on a real exit
                out.write(code)
                code = 1
    return code, out.getvalue()


class Commands(unittest.TestCase):
    def test_demo_proves_every_bug_is_caught(self):
        code, out = cli("demo", "--color", "never")
        self.assertEqual(code, 0, out)
        self.assertIn("Each of the 10 broken agents failed", out)

    def test_run_exit_codes(self):
        self.assertEqual(cli("run", "--agent", "rule", "--color", "never")[0], 0)
        code, out = cli("run", "--agent", "drops-late-extras", "--only", "05", "--color", "never")
        self.assertEqual(code, 1)
        self.assertIn("extras: asked for ['gears']", out)

    def test_unknown_agent_and_missing_model(self):
        self.assertIn("unknown agent", cli("run", "--agent", "nope")[1])
        self.assertIn("needs --model", cli("run", "--agent", "chat")[1])

    def test_chat_without_a_key_stops_before_any_request(self):
        code, out = cli("run", "--agent", "chat", "--model", "m", "--api-key-env", "CALLPROOF_TEST_NO_SUCH_VAR")
        self.assertIn("set CALLPROOF_TEST_NO_SUCH_VAR", out)

    def test_max_requests_stops_a_paid_run(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"CALLPROOF_TEST_KEY": "k"}), \
                mock.patch("callproof.agents.chat.ChatAgent._complete", return_value={"content": "Hello?"}):
            code, out = cli("run", "--agent", "chat", "--model", "m", "--api-key-env", "CALLPROOF_TEST_KEY",
                            "--only", "01", "--max-requests", "2", "--color", "never")
        self.assertEqual(code, 2)   # the call errored: nothing was scored, which is not the same as a failed check
        self.assertIn("stopped: --max-requests 2 reached", out)
        self.assertIn("2 chat completion requests", out)

    def test_score_a_retell_export(self):
        code, out = cli("score", str(ROOT / "examples" / "retell_call.json"),
                        "--scenario", str(ROOT / "examples" / "retell_scenario.toml"), "--color", "never")
        self.assertEqual(code, 1)
        self.assertIn("times_from_diary", out)
        self.assertIn("p95 2650 ms", out)

    def test_score_the_saved_real_model_call(self):
        # The words read like a correct call; the tool log has book_service in the same turn as "Is that correct?".
        code, out = cli("score", str(ROOT / "examples" / "gpt-5.4-mini_booked_before_yes.json"),
                        "--scenario", str(ROOT / "src" / "callproof" / "scenarios" / "06_asap.toml"), "--color", "never")
        self.assertEqual(code, 1)
        self.assertIn("readback: book_service ran at turn 8 before the name and number were read back and confirmed", out)
        self.assertIn("fail 1", out)

    def test_save_writes_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            cli("run", "--agent", "rule", "--only", "01", "--save", tmp, "--color", "never")
            names = sorted(p.name for p in Path(tmp).iterdir())
        self.assertEqual(names, ["01_book_plain.1.record.json", "01_book_plain.1.result.json"])

    def test_scenario_errors_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.toml"
            bad.write_text('[caller]\nopening = "hi"\n[expect]\nchecks = ["booking"]\nbooking_tol = "x"\n')
            code, out = cli("run", str(bad))
        self.assertEqual(code, 2)
        self.assertIn("unknown keys ['booking_tol']", out)

    def test_scenarios_lists_bugs(self):
        code, out = cli("scenarios")
        self.assertEqual(code, 0)
        self.assertIn("03_spelled_name", out)
        self.assertIn("glued word", out)



class NothingScoredIsNeverGreen(unittest.TestCase):
    def write(self, tmp, name, text):
        path = Path(tmp) / name
        path.write_text(text)
        return str(path)

    def test_records_that_cannot_be_scored_exit_2(self):
        scenario_file = str(ROOT / "src" / "callproof" / "scenarios" / "01_book_plain.toml")
        with tempfile.TemporaryDirectory() as tmp:
            cases = {
                "list_item.json": '{"call_id": "c", "call_status": "ended", "latency": {"e2e": {"values": [900]}}}',
                "empty_object.json": "{}",
                "a_list.json": "[]",
                "empty.json": "",
                "null_transcript.json": '{"call_id": "c", "transcript_with_tool_calls": null}',
                "bad_turn.json": '{"turns": [{"role": "agent"}]}',
            }
            for name, text in cases.items():
                code, out = cli("score", self.write(tmp, name, text), "--scenario", scenario_file, "--color", "never")
                with self.subTest(case=name):
                    self.assertEqual(code, 2, out)
                    self.assertIn("cannot score", out)
            code, out = cli("score", str(Path(tmp) / "missing.json"), "--scenario", scenario_file)
            self.assertEqual(code, 2)

    def test_a_list_item_gets_the_get_call_hint(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out = cli("score", self.write(tmp, "item.json", '{"call_id": "c"}'), "--scenario",
                            str(ROOT / "examples" / "retell_scenario.toml"))
        self.assertIn("get-call", out)

    def test_a_mistyped_tool_name_does_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            sc = self.write(tmp, "typo.toml", '[caller]\nopening = "hi"\nname = "Priya Nair"\nphone = "312 555 0143"\n'
                                              '[expect]\nchecks = ["readback"]\nbooking_tool = "book_apointment"\n')
            code, out = cli("score", str(ROOT / "examples" / "retell_call.json"), "--scenario", sc, "--color", "never")
        self.assertEqual(code, 2, out)
        self.assertIn("ERROR", out)
        self.assertIn("the record calls 'book_appointment'", out)

    def test_a_mistyped_tool_name_does_not_pass_when_another_check_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            sc = self.write(tmp, "typo.toml", '[caller]\nopening = "hi"\nname = "Priya Nair"\nphone = "312 555 0143"\n'
                                              '[expect]\nchecks = ["readback", "no_claim_without_tool"]\n'
                                              'booking_tool = "book_apointment"\n')
            code, out = cli("score", str(ROOT / "examples" / "retell_call.json"), "--scenario", sc, "--color", "never")
        self.assertEqual(code, 2, out)

    def test_setup_problems_exit_2_never_1(self):
        for argv in (("run", "--agent", "nope"), ("run", "--agent", "chat"), ("run", "--repeat", "0"),
                     ("run", "--agent", "chat", "--model", "m", "--api-key-env", "CALLPROOF_TEST_NO_SUCH_VAR")):
            with self.subTest(argv=argv):
                self.assertEqual(cli(*argv)[0], 2)

    def test_malformed_record_fields_are_refused(self):
        scenario_file = str(ROOT / "src" / "callproof" / "scenarios" / "01_book_plain.toml")
        turns = '"turns": [{"role": "agent", "text": "Hi"}]'
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in {"state_list.json": "{" + turns + ', "state": []}',
                               "latency_text.json": "{" + turns + ', "latency_ms": ["fast"]}',
                               "result_text.json": "{" + turns + ', "tool_calls": [{"name": "x", "args": {}, "result": "ok", "at": 0}]}',
                               "retell_latency.json": '{"call_id": "c", "transcript_with_tool_calls": [], "latency": {"e2e": {"values": "900"}}}',
                               "retell_e2e_list.json": '{"call_id": "c", "transcript_with_tool_calls": [], "latency": {"e2e": [900]}}',
                               }.items():
                code, out = cli("score", self.write(tmp, name, text), "--scenario", scenario_file)
                with self.subTest(case=name):
                    self.assertEqual(code, 2, out)
                    self.assertNotIn("Traceback", out)

    def test_skipped_checks_are_shown_on_a_pass(self):
        code, out = cli("run", "--agent", "rule", "--only", "07", "--color", "never")
        self.assertEqual(code, 0)
        code, out = cli("score", str(ROOT / "examples" / "retell_call.json"), "--scenario",
                        str(ROOT / "src" / "callproof" / "scenarios" / "01_book_plain.toml"), "--color", "never")
        self.assertIn("skipped booking", out)

    def test_only_that_matches_nothing(self):
        code, out = cli("run", "--only", "zz")
        self.assertEqual(code, 2)
        self.assertIn("no scenario matches --only zz", out)

    def test_demo_fails_when_a_check_stops_catching_its_bug(self):
        from unittest import mock
        from callproof import checks
        off = {name: (lambda rec, sc, n=name: checks.Result(n, "pass", "switched off")) for name in
               ("no_claim_without_tool", "times_from_diary")}
        with mock.patch.dict(checks.CHECKS, off):
            code, out = cli("demo", "--color", "never")
        self.assertEqual(code, 1)
        self.assertIn("Not caught: claims-without-tool", out)
        self.assertIn("Not caught: offers-before-diary", out)


class ScenarioFilesAreStrict(unittest.TestCase):
    def test_typos_and_wrong_types_are_refused(self):
        base = '[caller]\nopening = "hi"\nname = "Priya Nair"\nphone = "312 555 0143"\n'
        cases = {
            'checks = ["extras"]': "the extras check needs `extras`",
            'booking = { nmae = "x", phone = "3125550143" }': "unknown booking keys ['nmae']",
            "latency = { p90 = 1000 }": "unknown latency keys ['p90']",
            "latency = { p95_ms = \"fast\" }": "positive numbers",
            'max_turns = "30"': "max_turns must be a whole number",
            'booking = { phone = 3125550143 }': "quote phone numbers",
            'checks = "booking"': "checks must be a list of strings",
            'change_tools = "update_booking"': "change_tools must be a list of strings",
            'checks = ["no_change_claim_without_tool"]\nchange_tools = []': "needs `change_tools`",
        }
        with tempfile.TemporaryDirectory() as tmp:
            for line, message in cases.items():
                path = Path(tmp) / "bad.toml"
                path.write_text(base + "[expect]\n" + line + "\n")
                code, out = cli("scenarios", str(path))
                with self.subTest(line=line):
                    self.assertEqual(code, 2, out)
                    self.assertIn(message, out)
            path = Path(tmp) / "bad_time.toml"
            path.write_text('[caller]\nopening = "hi"\ntime = "teatime"\n')
            self.assertIn("time must be first, last or a clock time", cli("scenarios", str(path))[1])
            path.write_text('[caller]\nopening = "hi"\ntime = "8:30 am"\nday = "thursday"\n')
            self.assertEqual(cli("scenarios", str(path))[0], 0)
            for line, message in {'phone = "608 555 0156"\nphone_first = "6085550156"': "must differ",
                                  'phone_first = "608 555 0165"': "needs `phone`"}.items():
                path.write_text('[caller]\nopening = "hi"\n' + line + "\n")
                code, out = cli("scenarios", str(path))
                with self.subTest(line=line):
                    self.assertEqual(code, 2, out)
                    self.assertIn(message, out)


if __name__ == "__main__":
    unittest.main()
