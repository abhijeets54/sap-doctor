"""The real worker (worker.ps1) on a simulated SAP GUI: through a pipe, and through the shared folder of a remote desktop.

The first class also holds the simulated SAP of the other tests to what the real worker answers.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from sapdoctor.app import Doctor
from sapdoctor.approval import APPROVED
from sapdoctor.errors import DoctorError
from sapdoctor.link import WORKER, WORKER_VERSION, FolderLink, PipeLink, connect, prepare_share
from sapdoctor.settings import RDP, Settings
from tests.company import FAULTY, REQUEST, T001B, world
from tests.test_screens import ST22
from tests.world import FakeLink

# On Windows this is Windows PowerShell 5.1, which SAP Doctor uses there. Elsewhere PowerShell 7 takes its place.
SHELL = shutil.which("powershell") or shutil.which("pwsh")
STAND_IN = Path(__file__).parent / "standin" / "standin.ps1"


class WithWorker(unittest.TestCase):
    windows: list | None = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.sap = world(windows=self.windows)
        self.sap.pages["ST22"] = ST22
        self.env = {**os.environ, "POWERSHELL_TELEMETRY_OPTOUT": "1", "SAP_DOCTOR_WORLD": str(self.tmp / "world.json"),
                    "LOCALAPPDATA": str(self.tmp / "local")}

    @staticmethod
    def powershell(script: Path, *arguments: str) -> list[str]:
        return [SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *arguments]

    def pipe(self) -> PipeLink:
        (self.tmp / "world.json").write_text(self.sap.json(), encoding="utf-8")
        link = PipeLink(self.powershell(WORKER, "-StandIn", str(STAND_IN)), self.env)
        self.addCleanup(link.close)
        return link


@unittest.skipUnless(SHELL, "needs PowerShell")
class SameAnswers(WithWorker):
    """Everything the simulated link of the other tests says is what the worker says."""
    maxDiff = None

    def compare(self, script) -> None:
        real, pretended = script(self.pipe()), script(FakeLink(self.sap))
        for n, (one, other) in enumerate(zip(real, pretended, strict=True)):
            with self.subTest(n):
                self.assertEqual(self.plain(one), self.plain(other))

    @staticmethod
    def plain(answer):
        """Keys of windows, versions, the order of the buttons and the words of SAP GUI for a fault may differ."""
        text = re.sub(r'con\[0\]/\d+/\d+', "KEY", json.dumps(answer, sort_keys=True))
        answer = json.loads(re.sub(r'"(powershell|sap_gui)": "[^"]*"', r'"\1": ""', text))
        for screen in (answer, answer.get("screen")) if isinstance(answer, dict) else ():
            for part in screen.get("parts", []) if isinstance(screen, dict) else ():
                part["buttons"].sort(key=lambda b: b["id"] + b["tool"])
        return answer

    @staticmethod
    def asking(link, asks) -> list:
        """Every answer; {window} and {mine} stand for the user's window and our own."""
        keys = {"{window}": link.ask("windows")["windows"][0]["key"]}
        out = [link.ask("hello"), link.ask("windows")]
        for op, args in asks:
            args = {k: keys.get(v, v) if isinstance(v, str) else v for k, v in args.items()}
            try:
                out.append(link.ask(op, **args))
            except DoctorError as exc:
                out.append([type(exc).__name__, exc.code, exc.unsure, str(exc) if exc.code != "SAP_GUI" else ""])
            if op == "open":
                keys["{mine}"] = out[-1]["key"]
        return out

    def test_every_screen(self):
        grid = {"id": "wnd[0]/usr/cntlLOG/shellcont/shell", "columns": ["NO"], "first": 12, "cells": [[str(n)] for n in range(60)]}
        self.sap.pages["LONG"] = {"start": {"title": "A list that the user has scrolled", "lists": [grid]}}
        self.sap.windows = [{"transaction": code, "page": page} for code, pages in self.sap.pages.items() for page in pages]
        self.compare(lambda link: [link.ask("look", window=w["key"], wish={"menus": True}) for w in link.ask("windows")["windows"] * 2])

    def test_versions_of_sap_gui_that_know_less(self):
        self.sap.quirks = {"only_item": True, "text_only_choices": True}
        self.compare(lambda link: self.asking(link, [
            ("open", {"from": "{window}"}), ("steps", {"window": "{mine}", "when": {}, "look": {"rows": 5}, "steps": [
                {"do": "goto", "code": "ST22"}, {"do": "choices", "id": "wnd[0]/usr/cmbSTATUS"},
                {"do": "choose", "id": "wnd[0]/usr/cmbSTATUS", "key": "A"}]})]))

    def test_sap_closes_the_window(self):
        """What was sent may have been saved all the same, and the answer says so."""
        self.sap.pages["VF02"]["start"]["go"]["key 11"] = {"ends": True}
        save = {"do": "key", "key": 11, "window": "wnd[0]"}
        self.compare(lambda link: self.asking(link, [
            ("open", {"from": "{window}"}), ("steps", {"window": "{mine}", "steps": [{"do": "goto", "code": "VF02"}, save]}),
            ("steps", {"window": "{mine}", "steps": [save]}), ("windows", {})]))

    def test_tables(self):
        asks = [("open", {"from": "{window}"})]
        for table, filters, columns in (
                ("T001B", [("BUKRS", "1000", "")], None), ("T001B", [("BUKRS", "2000", "")], ["BUKRS", "TOPE1"]),
                ("T001B", [("BUKRS", "9999", "")], ["BUKRS"]), ("WIDE", [("DOC", "1", "9"), ("F30", "X", "")], ["DOC", "F30", "LASTDATE"]),
                ("WIDE", [("LASTDATE", "02.12.2026", "05.12.2026")], ["DOC"]), ("NIX", [("A", "1", "")], None),
                ("USR02", [("A", "1", "")], None), ("SNAP", [("SEQNO", "000", "")], None), ("T001", [("NOFIELD", "1", "")], None), ("T001", [("BUKRS", "1000", "")], ["NOFIELD"]),
                ("CDHDR", [("OBJECTCLAS", "DEBI", ""), ("OBJECTID", "1", "")], ["USERNAME"]), ("CDHDR", [("OBJECTID", "1", "")], None)):
            asks.append(("table", {"window": "{mine}", "transaction": "SE16N", "table": table, "columns": columns, "rows": 5, "hits": 8,
                                   "filters": [{"field": f, "low": a, "high": b} for f, a, b in filters]}))
        self.sap.tables["CDHDR"].locked = ("OBJECTID",)
        self.sap.quirks = {"hidden_tables": ["SNAP"]}
        self.sap.closed.append("USR02")
        self.compare(lambda link: self.asking(link, asks))

    def test_steps(self):
        def steps(*steps, when=None, window="{mine}", look=None):
            return ("steps", {"window": window, "steps": list(steps), "when": when or {}, "look": look or {"rows": 5}})

        def goto(code):
            return {"do": "goto", "code": code}
        enter = {"do": "key", "key": 0, "window": "wnd[0]"}
        variant = "wnd[1]/usr/sub:SAPLSPO4:0300/ctxtSVALD-VALUE[0,21]"
        self.compare(lambda link: self.asking(link, [
            ("open", {"from": "{window}"}), ("steps", {"window": "{window}", "steps": [goto("OB52")], "when": {}, "look": {}}),
            steps(goto("OB52")), steps({"do": "press", "id": "wnd[0]/usr/btnVIM_POSI_PUSH", "text": "Position...", "tip": ""}, enter),
            steps({"do": "type", "id": variant, "text": "1000"}, {"do": "key", "key": 0, "window": "wnd[1]"}),
            steps({"do": "type", "id": f"{T001B}/ctxtV_T001B-TOPE1[5,0]", "text": "012"}, {"do": "key", "key": 11, "window": "wnd[0]"}),
            steps(enter, when={"transaction": "OB52", "windows": 1}), steps(enter, when={"transaction": "VF02"}),
            steps({"do": "type", "id": "wnd[1]/usr/ctxtKO008-TRKORR", "text": REQUEST}, {"do": "key", "key": 0, "window": "wnd[1]"}),
            steps({"do": "type", "id": f"{T001B}/ctxtV_T001B-BUKRS[0,0]", "text": "3000"}), steps({"do": "focus", "id": "wnd[0]/usr/ctxtNO"}),
            steps(goto("VF02"), {"do": "press", "id": "wnd[0]/tbar[1]/btn[16]", "text": "Other", "tip": ""}),
            steps({"do": "pick", "id": "wnd[0]/mbar/menu[0]/menu[4]"}), steps(goto("SM37")),
            steps({"do": "tick", "id": "wnd[0]/usr/chkBTCH2170-ABORTED", "on": True}, {"do": "key", "key": 8, "window": "wnd[0]"}),
            steps({"do": "focus", "id": "wnd[0]/usr/lbl[4,12]"}, {"do": "key", "key": 2, "window": "wnd[0]"}),
            steps({"do": "cell", "id": "wnd[0]/usr/cntlLOG/shellcont/shell", "row": 0, "column": "TIME", "act": "open"}),
            steps(goto("SLG1"), {"do": "key", "key": 8, "window": "wnd[0]"}),
            steps({"do": "node", "id": "wnd[0]/usr/cntlT/shellcont/shell", "key": "          1", "act": "expand"}),
            steps(goto("SLG1"), {"do": "key", "key": 8, "window": "wnd[0]"}),
            steps({"do": "node", "id": "wnd[0]/usr/cntlT/shellcont/shell", "key": "          1", "act": "open"}),
            steps(goto("ST22"), {"do": "choices", "id": "wnd[0]/usr/cmbSTATUS"}, {"do": "choose", "id": "wnd[0]/usr/cmbSTATUS", "key": "A"}),
            steps(goto("ZNIX")), steps({"do": "leave"}), ("hold", {"window": "{mine}", "on": True}), ("open", {"from": "{window}"}),
            ("picture", {"window": "{window}"}),
            ("close", {"window": "{mine}"}), ("close", {"window": "{window}"}), ("look", {"window": "con[0]/9/9", "wish": {}})]))


class FixOnce:
    """One fix from the first look to the check, the same in both ways to SAP GUI."""

    def fix(self, doc: Doctor) -> None:
        self.assertEqual(doc.diagnose_billing(FAULTY)["cause_code"], "NO_VKOA_ENTRY")
        doc.propose_fix("Add the revenue account", f"Release {FAULTY} in VF02", undo="Delete the entry", transactions=["VKOA"],
                        transport=REQUEST, entries=[{"action": "add", "table": "C005", "key": {
                            "KAPPL": "V", "KSCHL": "KOFI", "KTOPL": "INT", "VKORG": "2000", "KVSL1": "ERL"},
                            "values": {"SAKN1": "800000"}, "sources": {"SAKN1": "user"}}],
                        no_sources="The tests have no web search")
        doc.fixer.approvals.decide(doc.case.data["fix"], APPROVED)
        doc.start_fix()
        doc.fix_step(then="open", row="1")
        doc.fix_step(then="press", button="New Entries")
        seen = doc.fix_step(fill={"KAPPL[0]": "V", "KSCHL[0]": "KOFI", "KTOPL[0]": "INT", "VKORG[0]": "2000", "KVSL1[0]": "ERL",
                                  "SAKN1[0]": "800000"}, then="save")
        self.assertIn("then=transport", seen["next_step"])
        self.assertEqual(doc.fix_step(then="transport")["message"]["text"], "Data was saved")
        done = doc.check_fix()
        self.assertEqual((done["entries"][0]["in_sap"], done["cause_gone"]), (True, True), done)
        doc.close()


@unittest.skipUnless(SHELL, "needs PowerShell")
class OnThisPc(WithWorker, FixOnce):
    def test_a_fix(self):
        self.fix(Doctor(Settings(self.tmp / "home", change_systems=("S4D/100",), approval="terminal"), self.pipe()))

    def test_our_windows_are_closed_at_the_end_and_a_fix_stays_open(self):
        link = self.pipe()
        window = link.ask("windows")["windows"][0]["key"]
        link.ask("open", **{"from": window})
        process = link.process
        link.close()
        self.assertEqual(process.returncode, 0)

    def test_a_window_with_a_popup(self):
        """Such a window may not be able to open another one. A second window of the user does it then."""
        self.sap.quirks = {"popup_blocks": True}
        popup = {"transaction": "OB52", "page": "position"}
        for windows, expected in (([popup, {"transaction": "SESSION_MANAGER"}], ""), ([popup], "NO_NEW_WINDOW")):
            self.sap.windows = windows
            link = self.pipe()
            try:
                found = link.ask("open", **{"from": link.ask("windows")["windows"][0]["key"]})
                self.assertEqual((expected, found["number"]), ("", 3))
            except DoctorError as exc:
                self.assertEqual(exc.code, expected)

    def test_a_worker_that_ends(self):
        link = self.pipe()
        link.ask("hello")
        link.process.kill()
        link.process.wait()
        self.assertTrue(link.ask("hello")["version"])                          # started again


@unittest.skipUnless(sys.platform == "win32", "needs Windows")
class AsOnARealPc(SameAnswers, OnThisPc):
    """The worker as SAP Doctor starts it. It finds the simulated SAP GUI as it finds a real one, and uses it through COM."""
    gui: subprocess.Popen | None = None
    worker: list[str] | None = None                            # the command that SAP Doctor uses by itself

    def pipe(self) -> PipeLink:
        self.end()                                             # one SAP GUI at a time
        (self.tmp / "world.json").write_text(self.sap.json(), encoding="utf-8")
        self.gui = subprocess.Popen(self.gui_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=self.env)
        self.addCleanup(self.end)
        while b"ready" not in (line := self.gui.stdout.readline()):
            self.assertTrue(line, "The simulated SAP GUI did not start.")
        self.link = PipeLink(self.worker, self.env)
        return self.link

    def gui_command(self) -> list[str]:
        return [SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-MTA", "-File", str(STAND_IN.with_name("serve.ps1"))]

    def end(self) -> None:
        if self.gui:
            self.link.close()
            self.gui.stdin.close()
            self.gui.wait(30)
            self.gui.stdout.close()
            self.gui = None


@unittest.skipUnless(SHELL, "needs PowerShell")
class OverRdp(WithWorker, FixOnce):
    def setUp(self):
        super().setUp()
        (self.tmp / "world.json").write_text(self.sap.json(), encoding="utf-8")
        self.settings = Settings(self.tmp / "home", where=RDP, change_systems=("S4D/100",), approval="terminal")
        self.code = prepare_share(self.settings)
        self.link = connect(self.settings)
        self.link.taken_within = 2

    def start(self, *codes) -> subprocess.Popen:
        process = subprocess.Popen(self.powershell(self.settings.share / "worker.ps1", "-Folder", str(self.settings.share),
                                                   "-StandIn", str(STAND_IN)), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, env=self.env, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.stdin.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        process.stdin.write("".join(c + "\n" for c in codes))
        process.stdin.flush()
        self.said = ""
        for line in process.stdout:
            self.said += line
            if "is ready" in line:
                return process
        self.fail(self.said)

    def problem(self, link) -> str:
        with self.assertRaises(DoctorError) as err:
            link.ask("hello")
        return err.exception.code

    def test_a_fix(self):
        self.start(self.code)
        self.fix(Doctor(self.settings, self.link))

    def test_pairing(self):
        self.assertEqual(self.problem(self.link), "NOT_RUNNING")
        process = self.start("AAAA-BBBB", self.code.lower())
        self.assertIn("does not fit", self.said)
        self.assertEqual(self.link.ask("hello")["version"], WORKER_VERSION)
        self.assertEqual(self.problem(FolderLink(self.settings.share, "ANOTHER")), "WRONG_CODE")
        self.assertEqual(connect(self.settings).ask("hello")["version"], WORKER_VERSION)        # a second program takes its turn
        process.kill()
        process.wait()
        self.assertEqual(self.problem(self.link), "NOT_RUNNING")
        self.assertEqual(self.link._read("request.txt"), {})                   # nobody does it later

    def test_an_answer_from_somewhere_else_is_not_used(self):
        self.start(self.code)
        self.link.ask("hello")
        answer = self.settings.share / "answer.txt"
        sign, content = answer.read_text(encoding="utf-8").split("\n", 1)
        self.assertIsNotNone(self.link._read("answer.txt"))
        answer.write_text(f"{sign}\n{content.replace('version', 'versiom')}", encoding="utf-8")
        self.assertIsNone(self.link._read("answer.txt"))
        started, size = time.monotonic(), (self.settings.share / "request.txt").stat().st_size
        self.assertTrue(self.link.ask("windows"))
        self.assertEqual((self.settings.share / "request.txt").stat().st_size, size)
        self.assertLess(time.monotonic() - started, 5)

    def test_the_connection_is_interrupted(self):
        """The worker cannot write for a moment. It keeps the answer and does not do the work again."""
        self.start(self.code)
        answer = self.settings.share / "answer.txt"
        answer.mkdir()
        threading.Timer(1, answer.rmdir).start()
        self.assertEqual(self.link.ask("open", **{"from": "con[0]/1/4001"})["number"], 2)
        self.assertEqual(len(self.link.ask("windows")["windows"]), 2)

    def test_somebody_deletes_the_files(self):
        script = self.settings.share / "worker.ps1"
        script.write_text(script.read_text(encoding="utf-8").replace("TotalSeconds -gt 10", "TotalSeconds -gt 0"), encoding="utf-8")
        self.start(self.code)
        self.link.ask("hello")
        for name in ("request.txt", "taken.txt", "answer.txt"):
            (self.settings.share / name).unlink()
        time.sleep(1.5)
        self.assertEqual(self.link.ask("hello")["version"], WORKER_VERSION)

    def test_an_old_worker(self):
        script = self.settings.share / "worker.ps1"
        script.write_text(WORKER.read_text(encoding="utf-8").replace(f"'{WORKER_VERSION}'", "'0.1.0'"), encoding="utf-8")
        old = self.start(self.code)
        self.link.starts_within = 3
        self.assertEqual(self.problem(self.link), "OLD_WORKER")                # it ended, but nothing started it again
        self.assertEqual(old.wait(10), 7)
        self.assertEqual(self.problem(self.link), "OLD_WORKER")

    def test_an_old_worker_renews_itself(self):
        script = self.settings.share / "worker.ps1"
        script.write_text(WORKER.read_text(encoding="utf-8").replace(f"'{WORKER_VERSION}'", "'0.1.0'"), encoding="utf-8")
        old = self.start(self.code)
        link = connect(self.settings)
        self.assertEqual(script.read_bytes(), WORKER.read_bytes())
        again = threading.Thread(target=lambda: old.wait(20) == 7 and self.start(self.code))      # as start-worker.cmd does
        again.start()
        self.assertEqual(link.ask("hello")["version"], WORKER_VERSION)
        again.join()


class Script(unittest.TestCase):
    def test_the_worker_is_plain_ascii(self):
        """Windows PowerShell 5.1 reads a script without a byte order mark in the codepage of the PC."""
        self.assertTrue(WORKER.read_bytes().isascii())


if __name__ == "__main__":
    unittest.main()
