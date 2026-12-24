"""An away period: the user starts it in a window, and for a few hours their fixes count as approved, within limits they set.

Only a person can start one; no tool of the assistant can. Whatever is outside the limits waits for the user as always.
"""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from .errors import Refused
from .settings import Settings

MOST_HOURS, MOST_FIXES = 8, 60
SIGNED = ("system", "words", "transport", "fixes", "from", "until")
CLOSED = {"production", "users_and_roles", "transport_release"}      # settings that do not go together with being away


class Away:
    def __init__(self, settings: Settings, key):
        self.settings, self.key, self.file = settings, key, settings.folder / "away.json"

    def _sign(self, grant: dict) -> str:
        text = "away " + json.dumps({k: grant[k] for k in SIGNED}, sort_keys=True)
        return hmac.new(self.key(), text.encode(), hashlib.sha256).hexdigest()

    # -- the user's side --------------------------------------------------------------
    def begin(self, system: str, words: str, transport: str, hours: float, fixes: int) -> dict:
        found = [w for w in re.split(r"[\s,;]+", words.upper()) if w]
        if system not in self.settings.change_systems:
            raise Refused("SYSTEM", f"Fixes are not allowed in {system or 'this system'}. Allowed: "
                                    f"{', '.join(self.settings.change_systems) or 'none'}.")
        if opened := CLOSED & self.settings.extras:
            raise Refused("SETTINGS", f"This is not possible while the settings allow {', '.join(sorted(opened))}.")
        if not found or min(map(len, found)) < 3:
            raise Refused("WORDS", "Say what your own data starts with, at least three characters, such as ZTEST.")
        if not 0 < hours <= MOST_HOURS or not 0 < fixes <= MOST_FIXES:
            raise Refused("LIMITS", f"At most {MOST_HOURS} hours and {MOST_FIXES} approvals.")
        now = datetime.now().replace(microsecond=0)
        grant = {"system": system, "words": found, "transport": transport.strip().upper(), "fixes": fixes, "from": now.isoformat(),
                 "until": (now + timedelta(hours=hours)).isoformat()}
        self.file.write_text(json.dumps({**grant, "signature": self._sign(grant)}, indent=1), encoding="utf-8")
        return grant

    def end(self) -> None:
        with contextlib.suppress(OSError):
            self.file.unlink()

    # -- what it covers ---------------------------------------------------------------
    def grant(self) -> dict | None:
        """The period that runs now, if the user really started it and it is not over."""
        try:
            grant = json.loads(self.file.read_text(encoding="utf-8"))
            if not hmac.compare_digest(grant["signature"], self._sign(grant)):
                return None
            begun, until = datetime.fromisoformat(grant["from"]), datetime.fromisoformat(grant["until"])
            fits = until - begun <= timedelta(hours=MOST_HOURS)
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return grant if fits and begun <= datetime.now() < until else None

    def used(self, grant: dict, folder: Path) -> int:
        count = 0
        for file in folder.glob("*.decision.json"):
            with contextlib.suppress(OSError, ValueError):
                count += sum(r.get("away") == grant["from"] for r in json.loads(file.read_text(encoding="utf-8")))
        return count

    def outside(self, grant: dict, plan: dict, case: dict, folder: Path) -> str:
        """Why this fix is not covered; empty if it is."""
        def own(values) -> bool:
            return any(str(v).strip().upper().startswith(tuple(grant["words"])) for v in values)
        if plan["system"] != grant["system"]:
            return f"it is for {plan['system']}"
        if not re.match(r"(test|customizing|demo|training|education|sap reference)", plan["client"], re.IGNORECASE):
            return f"the client is not a test client ({plan['client']})"
        if any(e["action"] == "delete" for e in plan["entries"]) or any("delete" in b["label"].casefold() for b in plan["buttons"]):
            return "it deletes something"
        if plan["transport"] and plan["transport"].upper() != grant["transport"]:
            return f"it uses the transport request {plan['transport']}"
        for e in plan["entries"]:
            if not own(e["key"].values()):
                return f"the entry in {e['table']} is not one of your own data"
        if not plan["entries"] and not own(v["value"] for v in plan["other_values"]) and \
                not any(own(row.values()) for ev in case["evidence"] for row in ev.get("rows") or []):
            return "nothing in it belongs to your own data"
        if self.used(grant, folder) >= grant["fixes"]:
            return f"the {grant['fixes']} approvals are used up"
        return ""


def in_window(away: Away, folder: Path, words: str = "", transport: str = "", hours: float = 3) -> int:
    """The user sets the limits and starts the period. Closing the window ends it."""
    import tkinter as tk
    root = tk.Tk()
    root.title("SAP Doctor: work while I am away")
    root.attributes("-topmost", True)
    tk.Label(root, justify="left", wraplength=560, padx=16, pady=12, font=("Segoe UI", 10), text=(
        "For the time you set here, SAP Doctor carries out its fixes without asking you. It stays within these limits. It deletes "
        "nothing and works in no productive client. Everything else waits for you, and every fix is kept in the log.")).pack(anchor="w")
    form = tk.Frame(root, padx=16)
    form.pack(fill="x")
    allowed = away.settings.change_systems
    given = {"SAP system": allowed[0] if len(allowed) == 1 else "", "Your own data starts with": words, "Transport request": transport,
             "Hours (at most 8)": f"{hours:g}", "Approvals (at most 60)": "40"}
    fields = {}
    for n, (label, value) in enumerate(given.items()):
        tk.Label(form, text=label, font=("Segoe UI", 10)).grid(row=n, column=0, sticky="w", pady=3)
        fields[label] = tk.Entry(form, width=36, font=("Segoe UI", 10))
        fields[label].insert(0, value)
        fields[label].grid(row=n, column=1, padx=12)
    says = tk.Label(root, padx=16, pady=10, justify="left", wraplength=560, font=("Segoe UI", 10, "bold"))
    says.pack(anchor="w")
    bar = tk.Frame(root, padx=16, pady=12)
    bar.pack(fill="x")
    begun = []

    def begin() -> None:
        try:
            system, own, request, time, most = (f.get().strip() for f in fields.values())
            begun.append(away.begin(system.upper(), own, request, float(time.replace(",", ".")), int(most)))
        except (Refused, ValueError) as exc:
            says.config(text=str(exc), fg="#b00020")
            return
        for f in fields.values():
            f.config(state="disabled")
        go.pack_forget()
        stop.config(text="End now")
        root.attributes("-topmost", False)
        look()

    def look() -> None:
        grant = away.grant()
        if grant is None:
            says.config(text="The time is over. SAP Doctor asks you again for every fix.", fg="#333333")
            stop.config(text="Close")
            return
        says.config(fg="#1b6e2c", text=f"Running until {grant['until'][11:16]}. {away.used(grant, folder)} of {grant['fixes']} approvals "
                                       "used. Leave this window open: closing it ends the time.")
        root.after(5000, look)

    def leave() -> None:
        if begun:
            away.end()
        root.destroy()
    go = tk.Button(bar, text="Start", width=16, command=begin, takefocus=False)
    go.pack(side="right", padx=(8, 0))
    stop = tk.Button(bar, text="Cancel", width=12, command=leave, takefocus=False)
    stop.pack(side="right")
    root.protocol("WM_DELETE_WINDOW", leave)
    root.mainloop()
    return 0
