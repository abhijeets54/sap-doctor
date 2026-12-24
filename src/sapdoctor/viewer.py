"""Looks at SAP screens: the window with the error as it is, and display transactions in a window of our own."""
from __future__ import annotations

import re

from .errors import ReadFailed, Refused
from .sap import MENU, READING, Sap, place
from .screens import ACTIONS, Screen, acting, typing

# Transactions that only show something. Whatever can change data on its first screen stays out.
DISPLAY = {
    "SLG1": "application log: messages of programs and interfaces", "ST22": "short dumps",
    "SM37": "background jobs and their logs", "SM13": "failed updates", "SM12": "locks", "SM21": "system log",
    "SU53": "the last authorization check that failed", "SMQ1": "outbound queues", "SMQ2": "inbound queues",
    "SM58": "transactional RFC errors", "WE02": "IDocs", "WE05": "IDoc lists",
    "/IWFND/ERROR_LOG": "Fiori and OData errors",
    "VA03": "sales order", "VA23": "quotation", "VL03N": "delivery", "VF03": "billing document", "VT03N": "shipment",
    "VK13": "condition records", "MB51": "material documents", "MB52": "stock list", "MMBE": "stock overview",
    "MM03": "material", "ME23N": "purchase order", "ME53N": "purchase requisition", "ME33K": "contract",
    "ME33L": "scheduling agreement", "ME13": "purchasing info record", "MIR4": "supplier invoice",
    "MD04": "stock and requirements", "CO03": "production order", "CS03": "bill of material", "CA03": "routing",
    "CR03": "work center", "FB03": "accounting document", "FBL1N": "supplier items", "FBL3N": "G/L account items",
    "FBL5N": "customer items", "FS03": "G/L account", "AS03": "asset", "AW01N": "asset values", "KSB1": "cost center items",
    "KS03": "cost center", "KE53": "profit center", "KO03": "internal order", "KOB1": "order items", "CK13N": "cost estimate",
    "CJ03": "project", "QA03": "inspection lot", "QM03": "quality notification", "IW33": "maintenance order",
    "IW23": "maintenance notification", "IE03": "equipment", "LT21": "transfer order", "LS26": "warehouse stock",
}
VIEW_BUTTON = re.compile(
    r"^(?!.*(change|edit|maintain|create|modif|process|repeat|delet|post|reset|cancel|release|save))"
    r"(job log|job details|step|spool|long ?text|display( .*)?|details?|messages?|message text|analysis|incompletion log|log|"
    r"error(s| log)?|search|header( details?)?|item details?|item|conditions|status( info(rmation)?)?|document flow|accounting documents?|"
    r"account determination( analysis)?|continue|execute|start|refresh|reread system log|technical information|"
    r"active calls/events|chosen variables|source code extract|user view|abap developer view|today|yesterday|"
    r"expand all|collapse all|find.*|next (item|entry)|previous (item|entry)|choose|other .*)( #\d+)?$", re.I)
SHOWS = tuple(a for a in ACTIONS if a not in ("save", "menu"))


def look(sap: Sap, window: int | None = None) -> tuple[str, dict]:
    """(key, what a window of the user shows right now). Nothing is typed, pressed or left. No key: it is not clear which one."""
    found = sap.windows()
    readable = [w for w in found["windows"] if not w["busy"] and sap.readable(place(w))]
    if window is not None:
        chosen = [w for w in readable if w["number"] == window and (not sap.system or place(w) == sap.system)] or \
                 [w for w in readable if w["number"] == window]
        if not chosen:
            raise Refused("NO_SUCH_WINDOW", f"Windows that can be read: {', '.join(str(w['number']) for w in readable) or 'none'}.")
    else:
        chosen = [w for w in readable if not w["mine"] and w["transaction"] not in MENU]
    if not readable:
        sap.choose()                                         # raises with the reason
    if len(chosen) != 1:
        return "", {"windows": [described(w) for w in readable if not w["mine"]], "next_step": (
            "Several windows are in use. Call this again with the window number the user means." if chosen else
            "Every window is on the SAP menu, so there is no error on a screen. Ask the user to repeat the step until the error "
            "shows and to leave it open, or use doctor_recent_errors for an earlier error.")}
    one = chosen[0]
    screen = Screen(sap.link.ask("look", window=one["key"], wish={}))
    sap.look_at(place(one))
    return one["key"], {**described(one), **screen.shown()}


def look_at_own(sap: Sap, use: str) -> tuple[str, dict]:
    """The same for a window of our own, such as the one that a fix works in."""
    return sap.own[use], Screen(sap.checked(sap.ask("look", use, wish={}))).shown()


def described(w: dict) -> dict:
    return {"window": w["number"], "system": place(w), "user": w["user"], "transaction": w["transaction"], "title": w["title"]}


class Viewer:
    """Display transactions, one action per call. The last screen is kept, so a button must have been seen first."""

    def __init__(self, sap: Sap):
        self.sap, self.screen = sap, None
        self.transactions = {**DISPLAY, **{t: "" for t in sap.settings.display_transactions}}

    def step(self, transaction: str = "", fill: dict | None = None, then: str = "", button: str = "", row: str = "",
             list_id: str = "") -> dict:
        transaction, then = transaction.strip().upper().removeprefix("/N"), then.strip().lower()
        if transaction and transaction not in self.transactions:
            raise Refused("TRANSACTION_NOT_ALLOWED", f"{transaction} is not on the display list: "
                                                     f"{', '.join(sorted(self.transactions))}.")
        if then and then not in SHOWS:
            raise Refused("BAD_ACTION", f"'then' is one of {', '.join(SHOWS)}.")
        if not transaction and self.screen is None:
            raise Refused("NOTHING_OPEN", "Name the display transaction to open first.")
        if transaction:
            self.screen = None
            self.run([{"do": "goto", "code": transaction}], {})
            if self.screen.transaction in MENU:
                said = self.screen.message().get("text", "")
                self.screen = None
                raise ReadFailed("NOT_OPENED", f"{transaction} did not open. {'SAP says: ' + said if said else ''}".strip())
        if fill or then:
            steps = [typing(self.screen.top, name, value, list_id, self._choices)[0] for name, value in (fill or {}).items()]
            if then:
                more, about = acting(self.screen, then, button, row, list_id)
                self._only_shows(about)
                steps += more
            self.run(steps, self.screen.same_place())
        return self.screen.shown()

    def _only_shows(self, about: dict) -> None:
        if about["what"] == "press" and not VIEW_BUTTON.match(about["button"]):
            raise Refused("BUTTON_NOT_ALLOWED", f"'{about['button']}' is not a button that only shows something.")
        if about.get("key") == "execute":
            labels = [n for n, b in self.screen.top.buttons.items() if b["id"].endswith("/tbar[1]/btn[8]")]
            if labels and not VIEW_BUTTON.match(labels[0]):
                raise Refused("KEY_NOT_ALLOWED", f"On this screen F8 means '{labels[0]}', so it is not used.")

    def _choices(self, control: str) -> list[dict]:
        return self.sap.ask("steps", steps=[{"do": "choices", "id": control}])["done"][0]["choices"]

    def run(self, steps: list[dict], when: dict) -> None:
        """Our window is used for table reads too, so the screen that was seen last may be gone."""
        try:
            out = self.sap.ask("steps", steps=steps, when=when, look={"rows": 25})
            if out["stopped"] == "problem":
                raise ReadFailed(out["problem"]["code"], out["problem"]["text"])
        except ReadFailed as exc:
            if exc.code != "SCREEN_CHANGED":
                raise
            self.screen = None
            raise ReadFailed(exc.code, "The display window shows something else by now. Open the transaction again.") from None
        self.sap.checked(out["screen"])
        self.screen = Screen(out["screen"])
