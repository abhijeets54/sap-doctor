"""The MCP server: conversations over stdio, and work that takes longer than a client waits."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from sapdoctor.app import GUIDES, Doctor
from sapdoctor.server import META, Server
from sapdoctor.tools import TOOLS
from tests.base import SapTest
from tests.company import FAULTY

ROOT = Path(__file__).resolve().parents[1]


def data(answer: dict) -> dict:
    return json.loads(answer["content"][-1]["text"])


def call(number: int, name: str, **arguments) -> dict:
    return {"id": number, "method": "tools/call", "params": {"name": name, "arguments": arguments}}


class Conversation(unittest.TestCase):
    def talk(self, *messages) -> dict:
        with tempfile.TemporaryDirectory() as home:
            env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)]), "SAP_DOCTOR_HOME": home}
            lines = "".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" if isinstance(m, dict) else m for m in messages)
            done = subprocess.run([sys.executable, "-m", "tests.pretend", "serve"], input=lines.encode(), capture_output=True,
                                  env=env, cwd=home, timeout=60)
        replies = {r["id"]: r for r in map(json.loads, done.stdout.decode().splitlines())}
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        return replies

    def test_with_a_handshake(self):
        got = self.talk(
            {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list"},
            call(3, "doctor_diagnose_billing", billing_document=FAULTY),
            call(4, "doctor_read_tables", reads=[{"table": "USR02", "filters": {"BNAME": "X"}}]),
            {"id": 5, "method": "resources/list"}, {"id": 6, "method": "nonsense"}, call(7, "doctor_diagnose_billing"),
            call(8, "doctor_guide", area="finance"), {"id": 9, "method": "resources/read", "params": {"uri": "guide://interfaces"}},
            {"id": 10, "method": "ping"}, "this is no JSON\n", {"id": 11, "method": "server/discover"})
        self.assertEqual(got[1]["result"]["protocolVersion"], "2025-06-18")
        self.assertIn("doctor_open_case", got[1]["result"]["instructions"])
        self.assertEqual([t["name"] for t in got[2]["result"]["tools"]], list(TOOLS))
        report, facts = (part["text"] for part in got[3]["result"]["content"])
        self.assertIn("VKOA", report)
        self.assertEqual(json.loads(facts)["cause_code"], "NO_VKOA_ENTRY")
        self.assertEqual(data(got[4]["result"])["results"][0]["error"], "TABLE_NOT_ALLOWED")
        self.assertEqual(len(got[5]["result"]["resources"]), len(list(GUIDES.glob("*.md"))))
        self.assertEqual(got[6]["error"]["code"], -32601)
        self.assertTrue(got[7]["result"]["isError"])
        self.assertIn("T001B", got[8]["result"]["content"][0]["text"])
        self.assertIn("IDoc", got[9]["result"]["contents"][0]["text"])
        self.assertEqual((got[10]["result"], got[None]["error"]["code"], got[11]["error"]["code"]), ({}, -32700, -32601))

    def test_without_a_handshake(self):
        """Protocol 2026-07-28: every request carries its version."""
        def new(version="2026-07-28", **msg):
            msg["params"] = {**msg.get("params", {}), "_meta": {META + "protocolVersion": version, META + "clientCapabilities": {}}}
            return msg
        got = self.talk(new(id=1, method="server/discover"), new(id=2, method="tools/list"), new(**call(3, "doctor_status")),
                        new(id=4, method="initialize"), new(id=5, method="tools/list", version="2031-01-01"),
                        new(id=6, method="resources/read", params={"uri": "guide://nothing"}))
        self.assertEqual(got[1]["result"]["supportedVersions"][0], "2026-07-28")
        for n in 1, 2, 3:
            self.assertEqual(got[n]["result"]["resultType"], "complete")
            self.assertEqual(got[n]["result"]["_meta"][META + "serverInfo"]["name"], "sap-doctor")
        self.assertEqual((got[2]["result"]["cacheScope"], len(got[2]["result"]["tools"])), ("public", len(TOOLS)))
        self.assertEqual(data(got[3]["result"])["windows"][0]["system"], "S4D/100")
        self.assertEqual([got[n]["error"]["code"] for n in (4, 5, 6)], [-32601, -32022, -32602])
        self.assertIn("2026-07-28", got[5]["error"]["data"]["supported"])

    def test_every_tool_and_guide_is_there(self):
        for name, (description, schema, _) in TOOLS.items():
            self.assertTrue(name in ("doctor_wait", "doctor_guide") or hasattr(Doctor, name.removeprefix("doctor_")), name)
            self.assertLess(len(description), 400, name)
            self.assertTrue(set(schema["required"]) <= set(schema["properties"]), name)
        named = TOOLS["doctor_guide"][0]
        self.assertEqual([p.stem for p in GUIDES.glob("*.md") if p.stem not in named], [])


class LongWork(SapTest):
    def setUp(self):
        super().setUp()
        self.server = Server(self.doctor, answer_within=0.3)
        self.addCleanup(self.server.worker.finish, 5)
        self.gate = threading.Event()
        self.addCleanup(self.gate.set)
        self.before = lambda: None
        ask = self.link.ask

        def slowly(op, **args):
            self.before()
            return ask(op, **args)
        self.link.ask = slowly

    def wait(self, job: str) -> dict:
        for _ in range(60):
            answer = self.server.tool("doctor_wait", {"job": job})
            if data(answer).get("status") != "still_working":
                return data(answer)
        self.fail("the work did not end")

    def test_a_long_search_is_fetched_later(self):
        self.before = lambda: self.gate.wait(10)
        args = {"since": "2026-12-23", "until": "2026-12-24"}
        first = data(self.server.tool("doctor_recent_errors", args))
        self.assertEqual(first["status"], "still_working")
        self.assertEqual(data(self.server.tool("doctor_recent_errors", args))["job"], first["job"])       # not started twice
        self.assertEqual(data(self.server.tool("doctor_status", {}))["status"], "busy")
        self.assertIn("text", self.server.tool("doctor_guide", {"area": "system"})["content"][0])
        waiting = data(self.server.tool("doctor_read_tables", {"reads": [
            {"table": "T001", "filters": {"BUKRS": "1000"}, "fields": ["OPVAR"]}]}))
        self.assertIn("waiting", waiting["doing"][0])
        self.gate.set()
        self.assertGreater(self.wait(first["job"])["errors_found"], 5)
        self.assertEqual(self.wait(waiting["job"])["results"][0]["rows"], [{"OPVAR": "1000"}])
        self.assertTrue(self.server.tool("doctor_wait", {"job": "J99"})["isError"])

    def test_a_fault_in_one_tool_does_not_end_the_server(self):
        self.server.given = 60                           # a slow computer may need longer than the 0.3 s of the other tests
        def broken():
            raise RuntimeError("cable")
        self.before = broken
        self.assertTrue(self.server.tool("doctor_describe_table", {"table": "T001"})["isError"])
        self.before = lambda: None
        self.assertEqual(data(self.server.tool("doctor_describe_table", {"table": "T001"}))["table"], "T001")

    def test_reading_stops_when_the_client_is_gone(self):
        self.before = lambda: time.sleep(0.05)
        job = data(self.server.tool("doctor_recent_errors", {}))["job"]
        started = time.monotonic()
        self.server.worker.finish(patience=0.1)
        self.assertLess(time.monotonic() - started, 5)
        self.assertTrue(self.server.worker.find(job).done.is_set())

    def test_new_settings_are_used_at_once(self):
        self.server.given = 60                           # a slow computer may need longer than the 0.3 s of the other tests
        self.server.tool("doctor_status", {})
        old = self.server.doctor
        (self.tmp / "settings.toml").write_text("[limits]\nrows = 100\n", encoding="utf-8")
        self.assertFalse(self.server.tool("doctor_status", {})["isError"])
        self.assertIsNot(self.server.doctor, old)


if __name__ == "__main__":
    unittest.main()
