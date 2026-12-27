"""The user's decision about a fix: in a window of its own, or in a terminal. No tool of the assistant can decide.

A decision belongs to exactly one version of a fix. If a single value changes, it does not count any more.
"""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import sys
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path

from .away import Away
from .cases import HEADLINE
from .errors import Refused
from .plans import USER, describe
from .settings import Settings
from .sources import NOTHING, lines

APPROVED, REJECTED, WAITING, EXPIRED = "approved", "rejected", "waiting", "expired"
HOURS = 12
# The two answers of SAP's questions. Their buttons carry these names whatever the text on them says.
ANSWERS = {"yes": ("OPTION1", "BUTTON_1"), "no": ("OPTION2", "BUTTON_2")}
IGNORED = ("run", "done", "extension")                # what happened to a fix, not what was approved


def merged(plan: dict) -> dict:
    """The fix together with its extension, which is what the user decides about."""
    more = plan.get("extension")
    if not more:
        return plan
    return {**plan, "other_values": [*plan["other_values"], *more["other_values"]], "buttons": [*plan["buttons"], *more["buttons"]],
            "saves": plan["saves"] + more["saves"], "transport": more["transport"] or plan["transport"],
            "transactions": list(dict.fromkeys([*plan["transactions"], *more["transactions"]]))}


def digest(plan: dict) -> str:
    kept = {k: v for k, v in merged(plan).items() if k not in IGNORED}
    return hashlib.sha256(json.dumps(kept, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def fix_text(plan: dict, case: dict) -> str:
    """Everything the user approves, in the order in which it matters."""
    conclusion = case["conclusion"]
    out = [f"SAP system   {plan['system']}, {plan['client']}, SAP user {plan['user']}", f"What         {plan['summary']}",
           f"Problem      {case['symptom']}", f"{HEADLINE[conclusion['verdict']]}: {conclusion['cause']}"]
    if plan.get("extension"):
        out += ["", "NEW: SAP asked for more than you approved. Only this is added:", *addition(plan["extension"], case), "",
                "What you approved before:"]
    if looked_up := lines(plan):
        out += ["", *looked_up]
    if plan["entries"]:
        out += ["", "Changes"]
        for e in plan["entries"]:
            out.append(f"  - {describe(e)}")
            for f, source in e["sources"].items():
                out.append(f"      {f}, {e['names'][f]}: {origin(source, case)}")
            if e["action"] == "delete" and e["before"]:
                out.append("      The entry today: " + ", ".join(f"{f} = {v}" for f, v in list(e["before"].items())[:12]))
    if plan["other_values"]:
        out += ["", "Also typed", *(value_text(v, case) for v in plan["other_values"])]
    if plan["buttons"]:
        out += ["", "Buttons that do something at once", *(button_text(b) for b in plan["buttons"])]
    if plan["steps"]:
        out += ["", "Steps", *(f"  {n}. {s}" for n, s in enumerate(plan["steps"], 1))]
    out += ["", f"Transactions {', '.join(plan['transactions'])}", f"Saves        at most {plan['saves']}",
            f"Transport    {plan['transport'] or 'none'}", f"Undo         {plan['undo']}",
            f"Test after   {plan['retest']}"]
    return "\n".join(out)


def origin(source: str, case: dict) -> str:
    if source.lower() == USER:
        return "you gave this value"
    ev = next((e for e in case["evidence"] if e["id"] == source.upper()), None)
    return f"read in SAP ({ev['id']}, {ev['source']})" if ev else "SUGGESTED BY THE ASSISTANT, please check it"


def value_text(v: dict, case: dict) -> str:
    return f"  - {v['value'] or 'blank'}{' in ' + v['field'] if v['field'] else ''}: {v['why']} ({origin(v['source'], case)})"


def button_text(b: dict) -> str:
    times = "once" if b["times"] == 1 else f"{b['times']} times"
    own_words = " (SAP may use other words for it on the button)" if b["when"] and b["label"].casefold() in ANSWERS else ""
    return f"  - {b['label']}, {times}" + (f", when SAP shows: {b['when']}{own_words}" if b["when"] else "")


def addition(more: dict, case: dict) -> list[str]:
    out = [f"  Why: {more['why']}"] + [value_text(v, case) for v in more["other_values"]] + [button_text(b) for b in more["buttons"]]
    out += [f"  - {more['saves']} more save(s)"] if more["saves"] else []
    out += [f"  - transport request {more['transport']}"] if more["transport"] else []
    return out + [f"  - transaction {t}" for t in more["transactions"]]


class Approvals:
    def __init__(self, settings: Settings):
        self.settings, self.folder = settings, settings.folder / "fixes"
        self.window: subprocess.Popen | None = None
        self.away = Away(settings, self._key)
        self.not_covered = ""                         # why the away period of the user does not cover the fix that was asked last

    # -- the file that the window reads -------------------------------------------------
    def ask(self, plan: dict, case: dict) -> str:
        """Put the fix in front of the user. Returns how: window, terminal, or away if the user approved it beforehand."""
        self.folder.mkdir(parents=True, exist_ok=True)
        brief = {"symptom": case["symptom"], "conclusion": {k: case["conclusion"][k] for k in ("verdict", "cause")},
                 "evidence": [{"id": e["id"], "source": e["source"]} for e in case["evidence"]]}
        self._file(plan["id"]).write_text(json.dumps({"plan": plan, "case": brief}, ensure_ascii=False, indent=1), encoding="utf-8")
        if self._covered(plan, case):
            return "away"
        if self.settings.approval == "terminal" or not window_possible():
            return "terminal"
        quiet = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
        env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p), "SAP_DOCTOR_HOME": str(self.settings.folder)}
        self.window = subprocess.Popen([sys.executable, "-m", "sapdoctor", "approve", plan["id"], "--window"], stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, **quiet)
        return "window"

    def _covered(self, plan: dict, case: dict) -> bool:
        """Did the user start an away period, and is this fix within its limits?"""
        self.not_covered, grant = "", self.away.grant()
        if grant is None:
            return False
        self.not_covered = self.away.outside(grant, merged(plan), case, self.folder)
        if not self.not_covered:
            self.window = None
            self.decide(plan, APPROVED, grant["from"])
        return not self.not_covered

    def closed(self) -> bool:
        """Was a window shown that is gone now?"""
        return self.window is not None and self.window.poll() is not None

    def _file(self, fix_id: str) -> Path:
        if not fix_id or not all(c.isalnum() or c == "-" for c in fix_id):
            raise Refused("NO_SUCH_FIX", f"There is no fix {fix_id}.")
        return self.folder / f"{fix_id}.json"

    def stored(self, fix_id: str) -> dict:
        try:
            return json.loads(self._file(fix_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise Refused("NO_SUCH_FIX", f"There is no fix {fix_id}.") from None

    def newest(self) -> str:
        files = sorted((p for p in self.folder.glob("*.json") if not p.name.endswith(".decision.json")),
                       key=lambda p: p.stat().st_mtime) if self.folder.exists() else []
        return files[-1].stem if files else ""

    # -- the decision ---------------------------------------------------------------------
    def _key(self) -> bytes:
        file = self.settings.folder / "approval.key"
        if not file.exists():
            self.settings.folder.mkdir(parents=True, exist_ok=True)
            file.write_bytes(secrets.token_bytes(32))
        return file.read_bytes()

    def _sign(self, record: dict) -> str:
        text = json.dumps({k: record[k] for k in ("fix", "sha256", "decision", "at", "away") if k in record}, sort_keys=True)
        return hmac.new(self._key(), text.encode(), hashlib.sha256).hexdigest()

    def _records(self, fix_id: str) -> list[dict]:
        try:
            return json.loads(self._file(fix_id).with_suffix(".decision.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def decide(self, plan: dict, decision: str, away: str = "") -> None:
        record = {"fix": plan["id"], "sha256": digest(plan), "decision": decision,
                  "at": datetime.now().isoformat(timespec="seconds"), **({"away": away} if away else {})}
        record["signature"] = self._sign(record)
        file = self._file(plan["id"]).with_suffix(".decision.json")
        file.write_text(json.dumps([*self._records(plan["id"]), record], indent=1), encoding="utf-8")

    def decision(self, plan: dict) -> str:
        """What the user decided last about exactly this version of the fix."""
        for record in reversed(self._records(plan["id"])):
            try:
                if (record["fix"], record["sha256"]) != (plan["id"], digest(plan)) or \
                        not hmac.compare_digest(record["signature"], self._sign(record)):
                    continue
                late = datetime.now() - datetime.fromisoformat(record["at"]) > timedelta(hours=HOURS)
            except (KeyError, TypeError, ValueError):
                continue
            return EXPIRED if late and record["decision"] == APPROVED else record["decision"]
        return WAITING


def window_possible() -> bool:
    try:
        import tkinter        # noqa: F401
    except ImportError:
        return False
    return sys.platform in ("win32", "darwin") or bool(os.environ.get("DISPLAY"))


def in_window(approvals: Approvals, fix_id: str) -> int:
    """A small window on top of the others. Closing it decides nothing."""
    import tkinter as tk
    from tkinter import scrolledtext
    kept = approvals.stored(fix_id)
    if sys.platform == "win32":
        import ctypes
        with contextlib.suppress(AttributeError, OSError):
            ctypes.windll.shcore.SetProcessDpiAwareness(1)                    # sharp letters on a screen with zoom
    root = tk.Tk()
    root.title(f"SAP Doctor: approve this fix? ({fix_id})")
    zoom = max(1.0, root.winfo_fpixels("1i") / 96)
    root.geometry(f"{int(860 * zoom)}x{int(620 * zoom)}")
    root.attributes("-topmost", True)
    tk.Label(root, text="SAP Doctor wants to do this in SAP. Nothing happens until you approve it.", anchor="w",
             font=("Segoe UI", 11, "bold"), padx=14, pady=10).pack(fill="x")
    bar = tk.Frame(root, padx=14, pady=12)
    bar.pack(side="bottom", fill="x")
    box = scrolledtext.ScrolledText(root, wrap="word", font=("Consolas", 10), padx=12, pady=10, relief="flat")
    box.insert("1.0", fix_text(kept["plan"], kept["case"]))
    for word in ("SUGGESTED BY THE ASSISTANT, please check it", "PRODUCTIVE client", "NEW: SAP asked for more", NOTHING):
        at = "1.0"
        while at := box.search(word, at, "end"):
            box.tag_add("care", at, f"{at}+{len(word)}c")
            at = f"{at}+{len(word)}c"
    box.tag_config("care", foreground="#b00020", font=("Consolas", 10, "bold"))
    for n, source in enumerate(kept["plan"].get("sources") or []):                # a click opens the page in the browser
        if at := box.search(source["url"], "1.0", "end"):
            box.tag_add(f"page{n}", at, f"{at}+{len(source['url'])}c")
            box.tag_config(f"page{n}", foreground="#0b57d0", underline=True)
            box.tag_bind(f"page{n}", "<Button-1>", lambda _, url=source["url"]: webbrowser.open(url))
    box.config(state="disabled")
    box.pack(fill="both", expand=True, padx=14)
    chosen = []

    def choose(decision: str):
        def act() -> None:
            approvals.decide(kept["plan"], decision)
            chosen.append(decision)
            root.destroy()
        return act
    tk.Button(bar, text="Approve this fix", command=choose(APPROVED), width=20, takefocus=False).pack(side="right", padx=(8, 0))
    tk.Button(bar, text="Reject", command=choose(REJECTED), width=12, takefocus=False).pack(side="right")
    tk.Label(bar, text="To decide later, close this window and use: sap-doctor approve", fg="#555555").pack(side="left")
    root.after(300, lambda: root.attributes("-topmost", True))
    root.mainloop()
    return 0 if chosen else 1


def forget_typed() -> None:
    """Whatever was typed before the fix was shown is no answer to it."""
    if not sys.stdin or not sys.stdin.isatty():
        return
    if sys.platform == "win32":
        import msvcrt
        while msvcrt.kbhit():
            msvcrt.getwch()
    else:
        import termios
        termios.tcflush(sys.stdin, termios.TCIFLUSH)


def in_terminal(approvals: Approvals, fix_id: str, ask=input) -> int:
    kept = approvals.stored(fix_id)
    print(fix_text(kept["plan"], kept["case"]), "\n")
    forget_typed()
    answer = ask("Type YES to approve exactly this, NO to reject it: ").strip().upper()
    if answer not in ("YES", "NO"):
        print("Nothing was decided.")
        return 1
    approvals.decide(kept["plan"], APPROVED if answer == "YES" else REJECTED)
    print("Approved. SAP Doctor may do this now." if answer == "YES" else "Rejected.")
    return 0


__all__ = ["Approvals", "fix_text", "digest", "in_window", "in_terminal", "window_possible"]
