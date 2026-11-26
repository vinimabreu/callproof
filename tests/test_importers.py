import json
import unittest

from helpers import ROOT
from callproof.importers import from_retell, load_record
from callproof.runner import score
from callproof.scenario import load

EXAMPLE = ROOT / "examples" / "retell_call.json"


class Retell(unittest.TestCase):
    def test_turns_tools_and_latency(self):
        rec = load_record(EXAMPLE)
        self.assertEqual(rec.source, "retell:call_example_tidewater_0001")
        self.assertEqual([t.role for t in rec.turns[:3]], ["agent", "caller", "agent"])
        self.assertEqual([c.name for c in rec.tool_calls], ["check_slots", "book_appointment"])
        self.assertEqual(rec.tool_calls[0].at, 4)          # it belongs to the agent turn that follows it
        self.assertEqual(rec.tool_calls[0].result["slots"], ["08:30", "09:30", "10:00"])
        self.assertTrue(rec.tool_calls[1].ok)              # Retell's "successful" flag, no ok field in the content
        self.assertEqual(rec.latency_ms, [820.0, 940.0, 1010.0, 1180.0, 2650.0])
        self.assertIsNone(rec.state)

    def test_scoring_a_real_call_with_its_own_tool_names(self):
        rec = load_record(EXAMPLE)
        outcome = score(rec, load(ROOT / "examples" / "retell_scenario.toml"), rec.source)
        by = {r.check: r for r in outcome.results}
        self.assertEqual(by["readback"].status, "pass")
        self.assertEqual(by["no_claim_without_tool"].status, "pass")
        self.assertEqual(by["times_from_diary"].status, "fail")
        self.assertIn("before any check_slots", by["times_from_diary"].detail)
        self.assertEqual(by["latency"].status, "fail")
        self.assertEqual(outcome.verdict, "FAIL")

    def test_a_failed_tool_result(self):
        call = {"call_id": "c", "transcript_with_tool_calls": [
            {"role": "user", "content": "book it"},
            {"role": "tool_call_invocation", "tool_call_id": "a", "name": "book", "arguments": "not json"},
            {"role": "tool_call_result", "tool_call_id": "a", "successful": False, "content": "slot taken"}]}
        rec = from_retell(call)
        self.assertEqual(rec.tool_calls[0].args, {"text": "not json"})
        self.assertFalse(rec.tool_calls[0].ok)
        self.assertIsNone(rec.latency_ms)

    def test_a_list_endpoint_object_is_refused_with_a_hint(self):
        with self.assertRaisesRegex(ValueError, "get-call"):
            from_retell({"call_id": "c", "latency": {}})

    def test_callproof_records_round_trip(self):
        rec = load_record(EXAMPLE)
        again = load_record_from_text(rec.to_json())
        self.assertEqual(again.latency_ms, rec.latency_ms)
        self.assertEqual([c.name for c in again.tool_calls], [c.name for c in rec.tool_calls])


def load_record_from_text(text):
    from callproof.record import CallRecord
    return CallRecord.from_dict(json.loads(text))


if __name__ == "__main__":
    unittest.main()
