"""SAP as SAP Doctor uses it: which system, windows of its own, and one request at a time.

The window you work in is only looked at. Everything that is typed or pressed happens in windows that SAP Doctor opened
itself: one for reading, and another one for a fix, so that reading never disturbs a change that is not saved yet.
"""
from __future__ import annotations

from .errors import DoctorError, ReadFailed, Refused
from .settings import Settings

MENU = {"", "SESSION_MANAGER", "S000", "SMEN"}
READING, FIXING = "reading", "fixing"


def place(facts: dict) -> str:
    """S4D/100: the system and the client of a window or a screen."""
    return f"{facts.get('system')}/{str(facts.get('client')).zfill(3)}" if facts.get("system") else ""


class Sap:
    def __init__(self, link, settings: Settings):
        self.link, self.settings = link, settings
        self.system, self.user = "", ""
        self.own: dict[str, str] = {}                   # what for -> key of the window

    # -- which system ---------------------------------------------------------
    def windows(self) -> dict:
        return self.link.ask("windows", patience=60)

    def choose(self, system: str = "") -> str:
        """The system to work in. Only when several are open does someone have to say which."""
        found = self.windows()
        wanted = system.strip().upper()
        usable = [w for w in found["windows"] if not w["busy"] and self.readable(place(w))]
        systems = sorted({place(w) for w in usable})
        if wanted and wanted not in systems:
            raise Refused("NOT_LOGGED_ON", f"There is no window of {wanted} to read. Open: {', '.join(systems) or 'none'}.")
        if not systems:
            raise ReadFailed("NOT_LOGGED_ON", self._why_none(found))
        if not wanted and self.system not in systems and len(systems) > 1:
            raise Refused("WHICH_SYSTEM", f"You are logged on to {', '.join(systems)}. Ask the user which one has the "
                                          "problem, then call doctor_use_system.")
        chosen = wanted or (self.system if self.system in systems else systems[0])
        if chosen != self.system:
            self.own.pop(READING, None)
        self.system = chosen
        window = min((w for w in usable if place(w) == chosen), key=lambda w: w["mine"])       # the user's own, if there is one
        self.user = window["user"]
        if window["look_only"]:
            raise Refused("LOOK_ONLY", f"{chosen} allows scripts only to look (profile parameter "
                                       "sapgui/user_scripting_set_readonly). SAP Doctor can read the open screen there, but "
                                       "it cannot read tables or fix anything.")
        return window["key"]

    def readable(self, system: str) -> bool:
        return bool(system) and (not self.settings.read_systems or system in self.settings.read_systems)

    def look_at(self, system: str) -> None:
        """The user showed a window of this system, so this is the one the questions are about."""
        if system != self.system and FIXING not in self.own:
            self.own.pop(READING, None)
            self.system, self.user = system, ""

    def _why_none(self, found: dict) -> str:
        if any(w["busy"] for w in found["windows"]):
            return "SAP is still working in the open window. Try again when it is done."
        if found["windows"]:
            return (f"The settings allow only {', '.join(self.settings.read_systems)}, and no window of it is open. Open: "
                    f"{', '.join(sorted({place(w) for w in found['windows'] if place(w)}))}.")
        return " ".join(found["notes"]) or "Nobody is logged on to SAP. Log on to the system with the problem first."

    # -- working in a window of our own -----------------------------------------
    def ask(self, op: str, use: str = READING, **args) -> dict:
        """One request in our own window. Reading opens a new window if the old one is gone; a fix never does."""
        if use not in self.own:
            if use == FIXING:
                raise Refused("NO_FIX_OPEN", "No fix is open. Start one with doctor_start_fix.")
            self.open(use)
        try:
            return self.link.ask(op, window=self.own[use], **args)
        except DoctorError as exc:
            if use == FIXING or exc.code not in ("WINDOW_GONE", "NOT_MY_WINDOW"):
                raise
        self.open(use)
        return self.link.ask(op, window=self.own[use], **args)

    def open(self, use: str) -> str:
        facts = self.link.ask("open", **{"from": self.choose()})
        if place(facts) != self.system:
            raise ReadFailed("WRONG_SYSTEM", f"The new window belongs to {place(facts)}, not to {self.system}.")
        self.own = {other: key for other, key in self.own.items() if key != facts["key"]}    # a window has one use at a time
        self.own[use], self.user = facts["key"], facts["user"]
        if use == FIXING:
            self.link.ask("hold", window=facts["key"], on=True)
        return facts["key"]

    def give_back(self, use: str) -> None:
        """Close our window. A window that is already gone is fine."""
        key = self.own.pop(use, "")
        if key:
            try:
                self.link.ask("hold", window=key, on=False)
                self.link.ask("close", window=key)
            except DoctorError:
                pass

    def checked(self, screen: dict) -> dict:
        """Every answer names the system it comes from. A wrong one is never used."""
        if place(screen) != self.system:
            raise ReadFailed("WRONG_SYSTEM", f"The window shows {place(screen)}, not {self.system}.")
        return screen

    def close(self) -> None:
        if self.own.pop(FIXING, ""):
            pass                                            # an unsaved fix stays on the screen for the user
        self.give_back(READING)
        self.link.close()
