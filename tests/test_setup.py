"""The setup, the check, the commands in a terminal and the approval window."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path, PureWindowsPath
from unittest import mock

from sapdoctor import approval, cli, install
from sapdoctor.approval import APPROVED, REJECTED, WAITING, Approvals, window_possible
from sapdoctor.audit import Audit
from sapdoctor.check import check
from sapdoctor.errors import ReadFailed, Refused
from sapdoctor.services import key_for, save_key
from sapdoctor.settings import RDP, THIS_PC, Settings, write, write_chat
from tests.company import world
from tests.test_fixes import Fixing
from tests.world import FakeLink

ROOT = Path(__file__).resolve().parents[1]


class Home(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "home"
        env = mock.patch.dict(os.environ, {"SAP_DOCTOR_HOME": str(self.home), "APPDATA": str(self.tmp / "Roaming"),
                                           "LOCALAPPDATA": str(self.tmp / "Local"), "HOME": str(self.tmp / "me"),
                                           "USERPROFILE": str(self.tmp / "me"), "CODEX_HOME": ""})
        env.start()
        self.addCleanup(env.stop)

    def said(self, action, *args, **kw) -> tuple[object, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = action(*args, **kw)
        return result, out.getvalue()


class Log(Home):
    def test_a_change_is_noticed(self):
        file = self.tmp / "log.txt"
        one, other = Audit(file), Audit(file)                  # two programs at once, such as Claude Desktop and a terminal
        for n in range(3):
            one.write("read", table="T001", n=n)
            other.write("äß", text="x" * 70_000)
        self.assertEqual(([e["event"] for e in one.events()], one.first_wrong_line()), (["read", "äß"] * 3, 0))
        lines = file.read_text(encoding="utf-8").splitlines(keepends=True)
        for changed, wrong in ((lines[:2] + [lines[2].replace('"n": 1', '"n": 7')] + lines[3:], 3), (lines[:3] + lines[4:], 4), (lines[1:], 1)):
            file.write_text("".join(changed), encoding="utf-8", newline="\n")
            self.assertEqual(one.first_wrong_line(), wrong)


class SettingsFile(Home):
    def test_a_new_file(self):
        found = write(self.home, RDP, ["s4d/100", "S4Q/200"])
        self.assertEqual((found.where, found.change_systems, found.table_transaction), (RDP, ("S4D/100", "S4Q/200"), "SE16N"))
        self.assertEqual(Settings.load().extras, frozenset())

    def test_everything_else_stays(self):
        self.home.mkdir()
        file = self.home / "settings.toml"
        file.write_text('[sap]\nwhere = "this-pc"   # mine\nread_systems = ["S4D/100"]\n[fixes]\nsystems = [\n  "S4D/100",\n]\n'
                        'hr_data = true\n[limits]\nrows = 50\n', encoding="utf-8")
        write(self.home, RDP, [])
        text = file.read_text(encoding="utf-8")
        self.assertIn('where = "rdp"   # mine\nread_systems = ["S4D/100"]\n', text)
        self.assertIn("systems = []\nhr_data = true\n[limits]\nrows = 50\n", text)

    def test_what_it_cannot_change_it_says(self):
        self.home.mkdir()
        (self.home / "settings.toml").write_text("[sap]\nwhere = 'this-pc'\n", encoding="utf-8")
        with self.assertRaises(Refused):
            write(self.home, RDP, [])
        with self.assertRaises(Refused):
            write(self.home, THIS_PC, ["S4D"])


class Setup(Home):
    def answers(self, *lines):
        lines = list(lines)
        return lambda question: lines.pop(0)

    def test_on_this_pc(self):
        code, text = self.said(install.setup, ai="none", ask=self.answers("3", "1", "s4d", "S4D/100, s4q/200"))
        self.assertEqual(code, 0)
        self.assertIn("not a system and client", text)
        self.assertEqual(Settings.load().change_systems, ("S4D/100", "S4Q/200"))
        self.assertFalse((self.home / "rdp").exists())

    def test_over_rdp(self):
        _, text = self.said(install.setup, ai="none", ask=self.answers("2", ""))
        code = (self.home / "pairing-code.txt").read_text(encoding="utf-8").strip()
        self.assertIn(code, text)
        self.assertTrue((self.home / "rdp" / "worker.ps1").exists())
        _, again = self.said(install.setup, ai="none", ask=self.answers("", "none"))      # Enter keeps the answer
        self.assertEqual((Settings.load().where, code in again), (RDP, True))

    def test_the_folder_as_the_remote_desktop_sees_it(self):
        self.assertEqual(install.seen_from_rdp(PureWindowsPath(r"C:\Users\Me\.sap-doctor\rdp")), r"\\tsclient\C\Users\Me\.sap-doctor\rdp")

    def test_claude_desktop(self):
        old = self.tmp / "Roaming" / "Claude"
        store = self.tmp / "Local" / "Packages" / "Claude_abc123" / "LocalCache" / "Roaming" / "Claude"
        for folder in old, store:
            folder.mkdir(parents=True)
        other = {"mcpServers": {"other": {"command": "x"}}, "preferences": {"a": "ü"}}
        (old / install.CONFIG).write_text(json.dumps(other), encoding="utf-8-sig")
        files = install.claude_files("win32")
        self.assertEqual(files, [old / install.CONFIG, store / install.CONFIG])
        with mock.patch.object(install, "claude_files", lambda: files):
            _, text = self.said(install.setup, THIS_PC, [], "claude", ask=self.answers(""))
            self.assertIn("Connected", text)
            for file in files:
                data = json.loads(file.read_text(encoding="utf-8"))
                self.assertEqual(data["mcpServers"]["sap-doctor"], install.entry())
            self.assertEqual((data := json.loads(files[0].read_text(encoding="utf-8")))["preferences"], {"a": "ü"})
            self.assertEqual(data["mcpServers"]["other"], {"command": "x"})
            kept = list(old.glob("*.before-sap-doctor-*"))
            self.assertEqual(json.loads(kept[0].read_text(encoding="utf-8-sig")), other)
            _, text = self.said(install.setup, THIS_PC, [], "claude", ask=self.answers())                 # nothing to ask or to change
            self.assertIn("connected already", text)

    def test_a_broken_file_of_claude_stays_as_it_is(self):
        file = self.tmp / install.CONFIG
        for text in '{"mcpServers": {', '["x"]', '{"mcpServers": []}':
            file.write_text(text, encoding="utf-8")
            with self.assertRaises(Refused):
                install.connect_claude(file)
            self.assertEqual((file.read_text(encoding="utf-8"), install.connected(file)), (text, False))

    def test_the_chatgpt_app(self):
        file = install.codex_file()
        file.parent.mkdir(parents=True)
        old = 'model = "x"\n[mcp_servers.other]\ncommand = "y"'
        file.write_text(old, encoding="utf-8")
        _, text = self.said(install.setup, THIS_PC, [], ask=self.answers("9", "2", ""))
        data = tomllib.loads(file.read_text(encoding="utf-8"))
        own = data["mcp_servers"]["sap-doctor"]
        self.assertEqual({k: own[k] for k in install.entry()}, install.entry())
        self.assertEqual((data["model"], data["mcp_servers"]["other"]), ("x", {"command": "y"}))
        self.assertEqual(next(file.parent.glob("*.before-sap-doctor-*")).read_text(encoding="utf-8"), old)
        self.assertIn("web search", text)
        self.assertIn("already", self.said(install.setup, THIS_PC, [], "chatgpt", ask=self.answers())[1])
        for text, said in (("[mcp_servers.sap-doctor]\ncommand = 'old'\n", "Replace it"), ("[broken", "not valid")):
            file.write_text(text, encoding="utf-8")
            self.assertIn(said, self.said(install.setup, THIS_PC, [], "chatgpt", ask=self.answers(""))[1])
            self.assertEqual(file.read_text(encoding="utf-8"), text)

    def test_cursor_gemini_cli_and_every_other_app(self):
        for name, folder, more in (("cursor", ".cursor/mcp.json", install.STDIO), ("gemini-cli", ".gemini/settings.json", {})):
            self.said(install.setup, THIS_PC, [], name, ask=self.answers(""))
            data = json.loads((Path.home() / folder).read_text(encoding="utf-8"))
            self.assertEqual(data["mcpServers"]["sap-doctor"], {**more, **install.entry()})
        _, text = self.said(install.setup, THIS_PC, [], ask=self.answers("5"))
        self.assertIn('"servers"', text)

    def test_a_key_for_the_own_chat(self):
        asked = []

        def models(service, address, key):
            asked.append((service, address, key))
            if key == "wrong":
                raise ReadFailed("NO_ANSWER", "The service did not accept your key.")
            return ["gemini-3.5-flash-lite", "gemini-3.8-flash", "other"]
        keys = iter(["wrong", "\x16AIza-secret-key-1234 "])
        with mock.patch.object(install, "models", models), mock.patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            _, text = self.said(install.setup, THIS_PC, [], ask=self.answers("6", "3", "", "lite", "gemini-3.5-flash-lite"),
                                ask_hidden=lambda _: next(keys))
            chat = Settings.load().chat
            self.assertEqual((chat["provider"], chat["model"], key_for(chat, self.home)), ("gemini", "gemini-3.5-flash-lite", "AIza-secret-key-1234"))
            self.assertNotIn("AIza", text)
            self.assertNotIn("AIza", (self.home / "settings.toml").read_text(encoding="utf-8"))
            self.assertEqual(key_for({**chat, "provider": "openai"}, self.home), "")              # never the key of another service
            with mock.patch("sapdoctor.check.claude_files", lambda: []):
                self.assertRegex(self.said(check, Settings.load(), FakeLink(world()))[1], r"OK +Own chat +Gemini")
        self.assertEqual(asked[1], ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "AIza-secret-key-1234"))

    def test_the_key_file_is_locked(self):
        file = save_key(self.home, "openai", "sk-1234567890")
        if sys.platform == "win32":
            self.assertNotIn(b"sk-1234567890", file.read_bytes())
        else:
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "", "ANTHROPIC_API_KEY": "claude"}):
            self.assertEqual(key_for({"provider": "openai", "key_from": "ANTHROPIC_API_KEY"}, self.home), "sk-1234567890")

    def test_the_chat_settings_of_an_old_file(self):
        self.home.mkdir()
        file = self.home / "settings.toml"
        file.write_text('[chat]\nprovider = "anthropic"   # mine\neffort = "low"\n[limits]\nrows = 50\n', encoding="utf-8")
        write_chat(self.home, provider="other", address="http://localhost:1/v1")
        text = file.read_text(encoding="utf-8")
        self.assertIn('provider = "other"   # mine\neffort = "low"\n[limits]\nrows = 50\n', text)
        self.assertEqual(Settings.load().chat["address"], "http://localhost:1/v1")

    def test_the_entry_starts_sap_doctor(self):
        entry = install.entry()
        done = subprocess.run([entry["command"], *entry["args"]], input=b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n',
                              capture_output=True, cwd=self.tmp, env={**os.environ, "PYTHONPATH": "", **entry["env"]}, timeout=60)
        self.assertIn("doctor_status", json.loads(done.stdout)["result"]["tools"][0]["name"])


class Check(Home):
    def run_check(self, link, **more) -> tuple[int, str]:
        write(self.home, more.pop("where", THIS_PC), more.pop("change", ["S4D/100"]))
        with mock.patch("sapdoctor.check.claude_files", lambda: more.pop("claude", [])):
            code, text = self.said(check, Settings.load(), link)
        return code, text

    def test_everything_works(self):
        link = FakeLink(world())
        code, text = self.run_check(link)
        self.assertEqual(code, 0, text)
        self.assertIn("S4D/100, SAP user TESTER", text)
        self.assertRegex(text, r"OK +Fixes +allowed in S4D/100 \(test client\)")
        self.assertEqual(link.mine, set())                          # our own window is closed again

    def test_fixes_are_not_allowed(self):
        code, text = self.run_check(FakeLink(world()), change=[])
        self.assertEqual(code, 0)
        self.assertRegex(text, r"NOTE +Fixes +Fixes are not allowed in S4D/100")

    def test_no_settings(self):
        self.assertEqual(self.said(check, Settings(self.home), FakeLink(world()))[0], 1)

    def test_what_is_missing_is_said(self):
        link = FakeLink(world())
        link.fail["hello"] = ReadFailed("NOT_RUNNING", "The worker is not running.")
        code, text = self.run_check(link)
        self.assertEqual((code, "The worker is not running." in text, "Approval" in text), (1, True, True))
        link.do_hello = lambda _: {"version": "1", "powershell": "5.1", "sap_gui": "",
                                   "problem": {"code": "SCRIPTING_OFF", "text": "Scripting is switched off in SAP GUI."}}
        self.assertIn("tick Enable scripting", self.run_check(link)[1])
        link = FakeLink(world())
        link.do_windows = lambda _: {"windows": [], "notes": ["Scripting is switched off on the server of 'Test'."]}
        self.assertIn("sapgui/user_scripting", self.run_check(link)[1])
        link.do_windows = lambda _: {"windows": [], "notes": []}
        self.assertIn("Nobody is logged on", self.run_check(link)[1])

    def test_claude_forgot_the_entry(self):
        file = self.tmp / install.CONFIG
        code, text = self.run_check(FakeLink(world()), claude=[file])
        self.assertEqual(code, 1)
        self.assertRegex(text, r"PROBLEM +Claude Desktop")


class Commands(Home):
    def sap_doctor(self, *args) -> subprocess.CompletedProcess:
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)]), "PYTHONIOENCODING": "ascii"}
        return subprocess.run([sys.executable, "-m", "tests.pretend", *args], input="YES\n", capture_output=True, env=env,
                              encoding="utf-8", timeout=60)

    def test_reading_without_an_assistant(self):
        for args, wanted in ((["status"], "S4D/100"), (["explain", "F5", "201"], "Posting period"), (["cases"], "none so far"),
                             (["explain", "Posting period 12 2026 is not open"], "F5"), (["describe", "T001", "opvar"], "OPVAR"),
                             (["read", "T001", "BUKRS=1000", "--fields", "OPVAR"], '"OPVAR": "1000"'),
                             (["diagnose", "90001234"], "VKOA"), (["cases"], "90001234")):
            with self.subTest(args):
                done = self.sap_doctor(*args)
                self.assertEqual((done.returncode, wanted in done.stdout), (0, True), done.stdout + done.stderr)
        done = self.sap_doctor("read", "USR02", "BNAME=X")
        self.assertIn("TABLE_NOT_ALLOWED", done.stdout + done.stderr)

    def test_only_a_person_approves(self):
        self.assertIn("no fix", self.sap_doctor("approve").stdout)
        (self.home / "fixes").mkdir(parents=True)
        (self.home / "fixes" / "C1-1.json").write_text("{}", encoding="utf-8")
        done = self.sap_doctor("approve")
        self.assertEqual((done.returncode, "Only a person" in done.stderr), (1, True))


class Deciding(Fixing):
    def setUp(self):
        super().setUp()
        self.period_case()
        self.propose_period()
        self.fix = self.doc.case.data["fix"]
        self.approvals = Approvals(self.doc.settings)

    def test_in_a_terminal(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            for typed, wanted in (("maybe", WAITING), ("no", REJECTED), ("yes", APPROVED)):
                approval.in_terminal(self.approvals, self.approvals.newest(), lambda question: typed)
                self.assertEqual(self.approvals.decision(self.fix), wanted)
        self.assertIn("T001B", out.getvalue())

    @unittest.skipUnless(window_possible(), "needs a screen")
    def test_in_a_window(self):
        import tkinter as tk
        seen = []

        def press(label):
            def mainloop(root, n=0):
                root.update()
                parts = [root]
                for w in parts:
                    parts += w.winfo_children()
                seen.append(next(w for w in parts if isinstance(w, tk.Text)).get("1.0", "end"))
                if label:
                    next(w for w in parts if isinstance(w, tk.Button) and w["text"] == label).invoke()
                else:
                    root.destroy()
            return mainloop
        for label, wanted in (("", WAITING), ("Reject", REJECTED), ("Approve this fix", APPROVED)):
            with mock.patch.object(tk.Tk, "mainloop", press(label)):
                approval.in_window(self.approvals, self.fix["id"])
            self.assertEqual(self.approvals.decision(self.fix), wanted)
        self.assertIn(self.fix["summary"], seen[0])


if __name__ == "__main__":
    unittest.main()
