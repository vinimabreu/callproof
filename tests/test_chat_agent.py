"""The chat driver against a local fake of the /chat/completions endpoint. No network, no key."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading
import unittest

from helpers import scenario
from callproof.agents.chat import ChatAgent
from callproof.record import ToolBox
from callproof.runner import run_one
from callproof.shop import Shop, prompt, tool_schema


class FakeModel(BaseHTTPRequestHandler):
    replies: list = []
    seen: list = []
    status = 200

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeModel.seen.append({"auth": self.headers.get("Authorization"), "body": body})
        if FakeModel.status != 200:
            self.send_response(FakeModel.status)
            self.end_headers()
            self.wfile.write(b'{"error": {"message": "bad key"}}')
            return
        msg = FakeModel.replies.pop(0)
        out = json.dumps({"choices": [{"message": msg}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


def tool_call(cid, name, args):
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


class ChatDriver(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeModel)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeModel.replies, FakeModel.seen, FakeModel.status = [], [], 200
        self.shop = Shop()
        self.box = ToolBox(self.shop.call)
        self.agent = ChatAgent(self.box, model="fake-1", base_url=self.base, api_key="k", prompt=prompt(),
                               schema=tool_schema())

    def test_tool_loop_runs_against_the_shop_and_is_recorded(self):
        FakeModel.replies = [
            {"role": "assistant", "content": None,
             "tool_calls": [tool_call("c1", "check_availability", {"date": "2026-12-03", "job": "brake service"})]},
            {"role": "assistant", "content": "Thursday I have 8:30 am or 9:30 am. Which works?"},
        ]
        self.box.at = 2
        said = self.agent.respond("Thursday, please.")
        self.assertEqual(said, "Thursday I have 8:30 am or 9:30 am. Which works?")
        self.assertEqual([(c.name, c.at) for c in self.box.calls], [("check_availability", 2)])
        self.assertEqual(self.box.calls[0].result["open_times"][0], "08:30")
        second = FakeModel.seen[1]["body"]["messages"]
        self.assertEqual(second[-1]["role"], "tool")
        self.assertEqual(second[-1]["tool_call_id"], "c1")
        self.assertEqual(FakeModel.seen[0]["auth"], "Bearer k")
        self.assertEqual(FakeModel.seen[0]["body"]["model"], "fake-1")
        self.assertNotIn("temperature", FakeModel.seen[0]["body"])

    def test_bad_json_arguments_reach_the_shop_as_an_error(self):
        FakeModel.replies = [
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "book_service", "arguments": "{oops"}}]},
            {"role": "assistant", "content": "Sorry, something went wrong."},
        ]
        self.agent.respond("Yes.")
        self.assertIn("bad arguments", self.box.calls[0].result["error"])

    def test_an_http_error_becomes_an_error_verdict_not_a_crash(self):
        FakeModel.status = 401
        sc = scenario(checks=["booking"])
        outcome = run_one(sc, lambda box: ChatAgent(box, model="m", base_url=self.base, api_key="bad",
                                                    prompt="p", schema=tool_schema()), "fake")
        self.assertEqual(outcome.verdict, "ERROR")
        self.assertIn("401", outcome.error)


if __name__ == "__main__":
    unittest.main()
