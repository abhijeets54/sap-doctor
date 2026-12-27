"""Carries out an approved fix, one action at a time, in a window of its own.

The assistant finds the way through the screens. This file decides what it may do there: only the values, buttons, saves and
the transport request that the user approved, in the right row, and nothing after the user's window or SAP's data moved.
"""
from __future__ import annotations

import re
import time

from .approval import ANSWERS, APPROVED, EXPIRED, REJECTED, Approvals, digest, merged
from .cases import Case, agrees
from .errors import DoctorError, ReadFailed, Refused
from .plans import MOST_SAVES, Planner, describe, own_fields
from .sap import FIXING, MENU, Sap
from .screens import ACTIONS, KEYS, Part, Screen, acting, tail, typing
from .viewer import DISPLAY, VIEW_BUTTON

# Buttons that change nothing in SAP by themselves: what they do is only stored with Save.
QUIET = re.compile(
    r"^(new entries|other entry|position|choose( detail)?|(de)?select( all| block)?|undo( change)?|copy as|change|edit|maintain|"
    r"display ?(->|<->|/|to)? ?change|(goto )?overview|key combination|condition (information|supplements|records?)|combination|"
    r"check|simulate|communication( method)?|further data|processing log|determin\. ?analysis|back|enter|customize|set filter|sort .*|expand(; ?enlarge)?|compress(; ?reduce)?|more|table view|save variant)$", re.I)
CONFIRMS = re.compile(r"^(continue|ok|enter|close|cancel|help|details?|(display )?long text|technical info(rmation)?|find.*|"
                      r"performance assistant|copy|choose|transfer|sort.*|print|filter.*|information|value list.*)( #\d+)?$", re.I)
RISKY = re.compile(r"really|sure|delet|\bpost|releas|overwrit|\blos[et]|cancel|revers|irrevoc|\bsave\b", re.I)
GOES_ON = re.compile(r"^(continue|ok|enter)$", re.I)
HARMLESS_MENU = re.compile(r"^(goto|environment|view|selection|system > (status|own data))\b", re.I)
ROW = re.compile(r"\[(\d+)\]$")
# The screen that asks for one document or record. SAP fills in what this user typed last, such as a material that does not belong here.
ASKS_FOR_ONE = re.compile(r"\binitial screen\b|\beinstieg", re.I)
WIDE = re.compile(r"^(MD0|MDB|MASS|MEMASS|XD99|XK99|F110|F150|F13|F\.|CO41|CO4[03]|VL10|MRBR|MM06|[XVMF][DK]0[56])")
#                         here a blank field means "all of them", or blocks and deletes on a higher level
SAME_ERROR = 3
CONDITION_SELECTION = "RV13"            # programs that SAP generates for the selection of condition records
MOVES = (*ACTIONS, "transport")
MOVED = "The window had changed since your last step, so nothing was typed or pressed. This is what it shows now."


def plain(label: str) -> str:
    return re.sub(r"\s*(\.\.\.|…)$", "", label.split(" #")[0].strip()).casefold()


def _same_field(approved: str, shown: str) -> bool:
    """KNB1-SPERR is approved, and the screen has GS_KNB1-SPERR: a copy of the same field."""
    if approved == shown:
        return True
    table, dash, field = approved.rpartition("-")
    copy, _, name = shown.rpartition("-")
    return bool(dash and table) and field == name and table in re.split(r"[^A-Z0-9/]+", copy)


def _counted(number: int, button: dict) -> str:
    """Each approved button is counted by itself: the same Yes can be the answer to two questions."""
    return f"{number + 1} {plain(button['label'])}"


class Fixer:
    def __init__(self, sap: Sap, approvals: Approvals, audit, patience: float = 300):
        self.sap, self.approvals, self.audit, self.patience = sap, approvals, audit, patience
        self.wanted = lambda: False                   # is something else to be done, so that waiting for the user should end?
        self.note = lambda text: None
        self.case: Case | None = None
        self.screen: Screen | None = None             # what the window showed last; None: look before the next step
        self.saved_at, self.saving_again = [], False
        self.told = ""                                # the fix whose waiting warning was pointed out
        self.cleared = ""                             # the version of the fix that the user approved

    @property
    def plan(self) -> dict:
        return self.case.data["fix"]

    @property
    def open(self) -> bool:
        return FIXING in self.sap.own

    def _place(self) -> list[str]:
        return [str(self.screen.same_place()[k]) for k in ("transaction", "program", "screen")]

    def _save_waits(self) -> bool:
        """The last save ended in a warning on the same screen, so SAP has not saved yet and saving again is the same save."""
        return bool(self.screen) and self.plan["run"].get("waits") == self._place() and self.screen.message().get("kind") == "warning"

    def unfinished(self) -> str:
        """The last step ended in a warning, so what it was meant to do waits for Enter. Said once; the next call goes on."""
        if not self.open or self.screen is None or self.screen.message().get("kind") != "warning" or self.told == self.plan["id"]:
            return ""
        self.told = self.plan["id"]
        return (f"SAP shows a warning and waits: {self.screen.message()['text']}. What you pressed or saved last is not done yet. Go on "
                "with doctor_fix_step, then=enter. To stop the fix here, call doctor_check_fix again.")

    # -- approval ---------------------------------------------------------------------
    def ask(self, case: Case) -> str:
        """Show the fix to the user. Returns what the assistant should tell them."""
        how = self.approvals.ask(case.data["fix"], case.data)
        case.save()
        if how == "here":
            return "The user has read this fix and decided. Call doctor_start_fix now."
        if how == "away":
            self.audit.write("approved_while_away", fix=case.data["fix"]["id"])
            return ("The user is away and approved fixes like this one beforehand, so no window opens. Call doctor_start_fix now, in the "
                    "same turn, and work to the end.")
        if self.approvals.not_covered:
            return (f"The user is away, and this fix is outside the limits they set: {self.approvals.not_covered}. It waits for them. Do "
                    "not change the fix only to get around the limits. Go on with other work, or call doctor_start_fix to wait.")
        if how == "window":
            return ("A window with this fix is open on the user's screen. Call doctor_start_fix now, in the same turn. It waits for "
                    "their decision and starts at once. The window is the only question: do not ask in the chat whether to start or go on, "
                    "and do not ask them to tell you that they approved.")
        return ("The user reads and approves the fix in a terminal with: sap-doctor approve. Tell them that in one sentence, then call "
                "doctor_start_fix in the same turn. It waits for their decision and starts at once, so do not ask in the chat as well.")

    def _decision(self) -> str:
        """Wait for the user, then say where things stand. It ends early if they closed the window or want something else."""
        until, decided = time.monotonic() + self.patience, (APPROVED, REJECTED, EXPIRED)
        closed = self.approvals.closed()                                # asked first: a decision also closes the window
        if (found := self.approvals.decision(self.plan)) not in decided and closed:
            self.approvals.ask(self.plan, self.case.data)               # they closed it without a decision: show it again
        self.note("waiting for your decision about the fix")
        while found not in decided and time.monotonic() < until and not self.wanted():
            closed = self.approvals.closed()
            time.sleep(0.3)
            found = self.approvals.decision(self.plan)
            if closed:
                break
        return found

    # -- start and end ------------------------------------------------------------------
    def start(self, case: Case, planner: Planner) -> dict:
        self.case, plan = case, case.data["fix"]
        if plan["kind"] != "sap_doctor":
            raise Refused("BY_HAND", "The user does this fix by hand. When it is done, call doctor_check_fix.")
        run = plan.get("run") or {}
        if run.get("changed"):
            raise Refused("ALREADY_RUN", "This fix was started before and something was saved or pressed. Call doctor_check_fix. "
                                         "If anything is missing then, propose a new fix for it.")
        if waiting := self._extension():
            return waiting
        decision = self._decision()
        if decision != APPROVED:
            return self._not_approved(decision)
        self.sap.choose(plan["system"])
        if self.sap.user != plan["user"]:
            raise Refused("OTHER_USER", f"The fix was approved for SAP user {plan['user']}, but {self.sap.user} is logged on now.")
        if moved := planner.moved(plan):
            raise Refused("SAP_CHANGED", "SAP changed since this fix was proposed: " + "; ".join(moved) + ". Look at the cause again "
                                         "and propose a new fix.")
        self.cleared = digest(plan)
        plan["run"] = {"saves": 0, "pressed": {}, "typed": [], "changed": False, "errors": ["", 0]}
        plan["done"] = []
        if not self.open:
            self.sap.open(FIXING)
        case.update(state="fixing")
        self.audit.write("fix_started", fix=plan["id"], sha256=self.cleared, system=plan["system"])
        out = self.step(plan["transactions"][0])
        return {**out, "to_do": self._to_do(), "next_step": (
            "The user has approved all of this, so carry it out to the end without asking again in the chat. Go to the entry or "
            "document with doctor_fix_step, one action at a time, and read every answer. Type only what is in "
            "to_do. Save once, read SAP's answer, then call doctor_check_fix. If SAP asks for anything else, call doctor_extend_fix.")}

    def _not_approved(self, decision: str) -> dict:
        if decision == REJECTED:
            self.audit.write("fix_rejected", fix=self.plan["id"])
            return {"status": "rejected", "next_step": "The user rejected this fix. Ask what should be different; do not propose the "
                                                       "same again."}
        if decision == EXPIRED:
            return {"status": "expired", "next_step": self.ask(self.case)}
        if self.approvals.closed():
            return {"status": "waiting_for_approval", "next_step": "The user closed the window without a decision. Ask whether something "
                    "should be different. Calling this again shows the window again."}
        return {"status": "waiting_for_approval", "next_step": "The user has not decided yet. Call this again to go on waiting. If they "
                "still have not decided after that, say in one sentence that the window is waiting for them, and end your turn."}

    def _to_do(self) -> dict:
        plan = self.plan
        out = {"entries": [{k: e[k] for k in ("action", "table", "key", "values", "before") if e[k]} for e in plan["entries"]],
               "other_values": plan["other_values"], "buttons": plan["buttons"], "saves": plan["saves"],
               "transport": plan["transport"], "steps": plan["steps"]}
        return {k: v for k, v in out.items() if v}

    def end(self) -> dict:
        """Close the window of the fix. Whatever was not saved is dropped by SAP."""
        if self.open:
            try:
                self.sap.ask("steps", FIXING, steps=[{"do": "leave"}])
            except DoctorError:
                pass                                        # the window may be gone already
            self.sap.give_back(FIXING)
        self.screen, self.cleared = None, ""
        run = (self.case.data["fix"].get("run") if self.case and self.case.data["fix"] else None) or {}
        self.audit.write("fix_closed", saved=run.get("saves", 0), pressed=run.get("pressed", {}))
        return run

    # -- one action ------------------------------------------------------------------------
    def step(self, transaction: str = "", fill: dict | None = None, then: str = "", button: str = "", row: str = "",
             list_id: str = "", menus: bool = False) -> dict:
        if not self.open or not self.case:
            raise Refused("NO_FIX_OPEN", "No fix is open. Start one with doctor_start_fix.")
        waiting = self._extension()
        if waiting:
            return waiting
        plan, fill, then = self.plan, fill or {}, then.strip().lower()
        if digest(plan) != self.cleared:
            raise Refused("NOT_APPROVED", "This version of the fix is not the one the user approved.")
        if plan["run"]["errors"][1] >= SAME_ERROR:
            raise Refused("SAME_ERROR", f"SAP gave the same error {SAME_ERROR} times: {plan['run']['errors'][0]} Stop here, call "
                                        "doctor_check_fix and look at the cause again.")
        if then and then not in MOVES:
            raise Refused("BAD_ACTION", f"'then' is one of {', '.join(MOVES)}.")
        code = transaction.strip().upper().removeprefix("/N")
        if code and code not in plan["transactions"]:
            raise Refused("NOT_IN_FIX", f"{code} is not in the approved fix, which has {', '.join(plan['transactions'])}.")
        if code:
            self._run([{"do": "goto", "code": code}], {}, [f"open {code}"], menus)
        elif self.screen is None:
            return self._look_again(menus)
        if not (fill or then):
            return self._look_again(menus) if menus and not code else self._answer()
        if then == "menu" and not self.screen.top.menus:
            before = self.screen.same_place()               # the menu bar is only read when someone needs it
            seen = self._look_again(True)
            if self.screen.same_place() != before:
                return {**seen, "note": MOVED}
        steps, did, effects = self._typing(fill, list_id, then), [], []
        for step, about in steps:
            did.append(f"{about['field']} = {about['value'] or 'blank'}")
            effects.append(about)
        moves = [s for s, _ in steps]
        if then:
            more, about = self._moving(then, button, row, list_id)
            moves += more
            did.append(" ".join(str(x) for x in (then, about.get("button") or about.get("row") or "") if x))
            effects.append(about)
        self.saved_at, self.saving_again = self._place(), then == "save" and self._save_waits()
        try:
            self._run(moves, self.screen.same_place(), did, menus)
        except DoctorError as exc:
            if exc.code == "SCREEN_CHANGED":
                return {**self._look_again(menus), "note": MOVED}
            if exc.unsure:                                  # it may have happened, so it counts
                self._count(effects, sure=False)
            raise
        except KeyboardInterrupt:
            self._count(effects, sure=False)
            raise
        self._count(effects)
        return self._answer()

    def _run(self, steps: list[dict], when: dict, did: list[str], menus: bool = False) -> None:
        self.screen = None                                  # unknown until SAP answers
        out = self.sap.ask("steps", FIXING, steps=steps, when=when, look={"rows": 25, "menus": menus})
        problem = out["problem"] if out["stopped"] == "problem" else None
        if problem and problem["code"] == "SCREEN_CHANGED":
            raise ReadFailed("SCREEN_CHANGED", problem["text"])
        self.sap.checked(out["screen"])
        self.screen = Screen(out["screen"])
        message = self.screen.message()
        self.audit.write("fix_step", fix=self.plan["id"], did=did, stopped=out["stopped"], message=message.get("text", ""))
        if problem:
            raise ReadFailed(problem["code"], f"SAP did not take the step: {problem['text']} Done before it: "
                                              f"{', '.join(did[:len(out['done'])]) or 'nothing'}. Look again with doctor_fix_step.")
        self.stopped = {"popup": "SAP opened a window before all steps were done. The rest was not done.",
                        "message": "SAP gave an error before all steps were done. The rest was not done."}.get(out["stopped"], "")
        run = self.plan["run"]
        text = message.get("text", "") if message.get("kind") in ("error", "abort", "dump") else ""
        run["errors"] = [text, run["errors"][1] + 1 if text and text == run["errors"][0] else int(bool(text))]
        self.plan["done"] = [*self.plan["done"], "; ".join(did)][-60:]
        self.case.save()

    def _look_again(self, menus: bool = False) -> dict:
        self.stopped = ""
        self.screen = Screen(self.sap.checked(self.sap.ask("look", FIXING, wish={"rows": 25, "menus": menus})))
        return self._answer()

    def _count(self, effects: list[dict], sure: bool = True) -> None:
        run, again = self.plan["run"], bool(self.saving_again)
        failed = sure and self.screen is not None and self.screen.message().get("kind") in ("error", "abort")
        for about in effects:
            if about["what"] == "fill" and about["value"]:
                run["typed"] = sorted({*run["typed"], f"{tail(about['field'])}={about['value']}"})
            if about.get("saves"):
                run["changed"] = True
                run["saves"] += 0 if failed or again else 1     # an error means that nothing was saved
                waits = sure and self.screen is not None and self.screen.message().get("kind") == "warning" and self._place() == self.saved_at
                run["waits"] = self.saved_at if waits else []
            if about.get("counts"):
                run["changed"] = True
                run["pressed"][about["counts"]] = run["pressed"].get(about["counts"], 0) + (0 if failed else 1)
        self.case.save()

    def _answer(self) -> dict:
        plan, run = self.plan, self.plan["run"]
        left: dict = {}
        for i, b in enumerate(plan["buttons"]):
            if (n := b["times"] - run["pressed"].get(_counted(i, b), 0)) > 0:
                left[b["label"]] = left.get(b["label"], 0) + n
        open_values = [f"{f} = {v}" for e in plan["entries"] if e["action"] != "delete"
                       for f, v in ({**e["key"], **e["values"]} if e["action"] == "add" else e["values"]).items()
                       if v and f"{f}={v}" not in run["typed"]]
        state = {"saves_left": plan["saves"] - run["saves"], "buttons_left": left, "not_typed_yet": open_values[:20]}
        out = {**self.screen.shown(), "fix": {k: v for k, v in state.items() if v not in ({}, [])}}
        if getattr(self, "stopped", ""):
            out["note"] = self.stopped
        if self._asks_transport(self.screen.top):
            out["next_step"] = "SAP asks for the transport request: use then=transport." if plan["transport"] else (
                "SAP asks for a transport request, but the fix has none. Ask the user which one, then call doctor_extend_fix.")
        return out

    # -- what may be typed --------------------------------------------------------------------
    def _typing(self, fill: dict, list_id: str, then: str = "") -> list[tuple[dict, dict]]:
        if fill and self.screen.transaction not in self.plan["transactions"]:
            raise Refused("NOT_IN_FIX", f"The window is in {self.screen.transaction}, which is not in the approved fix. Go back first.")
        part, out = self.screen.top, []
        if fill and self._asks_transport(part):
            raise Refused("USE_TRANSPORT", "Use then=transport here; it enters the approved request.")
        for name, value in fill.items():
            step, about = typing(part, name, value, list_id, self._choices)
            row = ROW.findall(name)                          # what is typed into the same row together with it
            together = {tail(ROW.sub("", n)): str(v or "").strip() for n, v in fill.items() if ROW.findall(n) == row}
            text = "" if self._remembered(part, name, about, fill, then) else self._approved_text(part, name, about, together, list_id)
            if text != about["value"]:
                step, about = typing(part, name, text, list_id, self._choices)
            if about["kind"] in ("rad",) or about["value"] != str(about["was"] or ""):
                out.append((step, about))
        return out

    def _remembered(self, part: Part, name: str, about: dict, fill: dict, then: str) -> bool:
        """May this field be emptied without asking? Only what SAP filled in on an initial screen, beside a value that was approved, and
        only if the fix has no button that does something at once: a run would reach more than the user saw."""
        if any(not b.get("when") for b in self.plan["buttons"]):
            return False
        if str(about["value"] or "") or about["kind"] in ("chk", "rad") or ROW.search(name) or self.screen.popup or then not in ("", "enter"):
            return False
        if not ASKS_FOR_ONE.search(self.screen.top.title) or str(self.screen.raw["screen"]) == "1000" or WIDE.match(self.screen.transaction):
            return False
        mine = tail(about["field"])
        fixed = {(k, str(v)) for e in self.plan["entries"] for k, v in e["key"].items()} | \
                {(tail(v["field"]), v["value"]) for v in self.plan["other_values"] if v["field"]} | \
                {(k, str(v)) for x in self.plan["expect"] for k, v in x["where"].items()}
        if any(k == mine and v for k, v in fixed):                       # the approved fix wants a value here
            return False
        there = {**self._around(part, name, ""), **{tail(n): str(v or "").strip() for n, v in fill.items()}}
        return any(k in there and there[k] and agrees(v, there[k]) for k, v in fixed if v)

    def _choices(self, control: str) -> list[dict]:
        return self.sap.ask("steps", FIXING, steps=[{"do": "choices", "id": control}])["done"][0]["choices"]

    def _approved_text(self, part: Part, name: str, about: dict, together: dict, list_id: str) -> str:
        """The value exactly as it was approved, if it belongs in this field."""
        field, value = tail(about["field"]), about["value"]
        said = {value, about.get("text", value)}
        seen = {**self._around(part, name, list_id), **{k: v for k, v in together.items() if v}}
        wrong_row = ""
        for e in self.plan["entries"]:
            own = {**e["key"], **e["values"]}
            label = about["label"].casefold()
            mine = field if field in own else next((f for f, t in e["names"].items() if label and t.casefold() == label), "")
            if not mine or not any(agrees(own[mine], s) or own[mine] == s for s in said):
                continue
            other = [k for k, v in e["key"].items() if k != mine and seen.get(k) and not agrees(seen[k], v)]
            if other:
                wrong_row = f"{other[0]} is {seen[other[0]]} here, but the approved entry has {e['key'][other[0]] or 'blank'}"
                continue
            if e["action"] == "change" and mine in e["values"] and not agrees(str(about["was"] or ""), e["before"][mine]) \
                    and not agrees(str(about["was"] or ""), own[mine]):
                wrong_row = f"the field shows {about['was'] or 'blank'}, but the approved entry had {e['before'][mine] or 'blank'}"
                continue
            return own[mine]
        for v in self.plan["other_values"]:
            fits = v["field"] in ("", field) or _same_field(v["field"], about["field"].upper()) or \
                v["field"].casefold() == about["label"].casefold()
            if fits and any(v["value"] == s or agrees(v["value"], s) and s for s in said):
                return v["value"]
        for e in self.plan["entries"]:                       # a key is also typed to find the entry, for example with Position
            for key in e["key"].values():
                if value and agrees(key, value) and (len(key) > 2 or self.screen.popup):
                    return key
        if wrong_row:
            raise Refused("WRONG_PLACE", f"{about['field']}: {wrong_row}. Go to the right entry first.")
        raise Refused("NOT_IN_FIX", f"The approved fix has no value '{value or 'blank'}' for {about['field']}"
                                    f"{' (' + about['label'] + ')' if about['label'] else ''}. If SAP needs it, call doctor_extend_fix.")

    def _around(self, part: Part, name: str, list_id: str) -> dict[str, str]:
        """The other values of the same row, or of the same record on a detail screen."""
        out = {tail(n): Part.value(c) for p in (self.screen.parts[0], part) for n, c in p.fields.items() if Part.value(c)}
        if m := ROW.search(name):
            row = int(m[1])
            for t in part.tables.values():
                names = [tail(c["name"]) for c in t["columns"]]
                if tail(name[:m.start()].upper()) in names and (not list_id or t["id"] == list_id) and 0 <= row - t["top"] < len(t["cells"]):
                    out.update({n: str(v).strip("_ ") for n, v in zip(names, t["cells"][row - t["top"]]) if str(v or "").strip("_ ")})
        return out

    # -- what may be pressed ----------------------------------------------------------------------
    def _moving(self, then: str, button: str, row: str, list_id: str) -> tuple[list[dict], dict]:
        part, plan, run = self.screen.top, self.plan, self.plan["run"]
        if then == "transport":
            return self._transport(part)
        steps, about = acting(self.screen, then, button, row, list_id)
        if self._asks_transport(part) and then not in ("cancel",):
            raise Refused("USE_TRANSPORT", "SAP asks for the transport request. Use then=transport, or cancel.")
        if then == "save":
            self._in_fix(then)
            if self.screen.popup:
                raise Refused("POPUP_OPEN", "Answer the open window first.")
            if run["saves"] >= plan["saves"] and not self._save_waits():
                raise Refused("NO_SAVE_LEFT", f"The approved fix allows {plan['saves']} save(s), and they are used. Call "
                                              "doctor_check_fix, or doctor_extend_fix if SAP needs one more.")
            return steps, {**about, "saves": True}
        if then == "execute":
            label = next((n for n, b in part.buttons.items() if b["id"].endswith("/tbar[1]/btn[8]")), "Execute")
            return steps, self._press({**about, "button": label}, part)
        if then == "enter" and self.screen.popup and self.screen.raw["program"] != "SAPLSVIX" and self._question(part):
            raise Refused("ANSWER_BY_NAME", f"This window asks something: {part.title} {part.raw['dialog']}. Press the button by its "
                                            f"name, and only if the user approved it. Buttons: {', '.join(part.buttons)}.")
        if then == "menu" and not HARMLESS_MENU.match(about["button"]):
            return steps, self._press(about, part)
        if then == "press":
            return steps, self._press(about, part)
        return steps, about

    def _press(self, about: dict, part: Part) -> dict:
        """A button that only shows or prepares something is free. Every other one must be in the approved fix."""
        name, plan, run = about["button"], self.plan, self.plan["run"]
        pieces = [plain(p) for p in re.split(r" / | > ", name)]
        asks = self.screen.popup and self._question(part)
        if about["what"] != "menu" and not self.screen.popup and pieces[-1] == "execute" and \
                self.screen.raw["program"].upper().startswith(CONDITION_SELECTION):
            return about                                 # VK12 and VV12: it only lists the condition records
        free = [p for p in pieces if QUIET.match(p) or VIEW_BUTTON.match(p) and p not in ("execute", "start")]
        if about["what"] != "menu" and len(free) == len(pieces) and not asks:
            return about
        if self.screen.popup and (pieces[-1] == "cancel" or pieces[-1] in ("exit", "close") and len(part.buttons) == 1):
            return about                                 # a window that only informs has nothing to decide
        if self.screen.popup and self.screen.raw["program"] == "SAPLSVIX" and pieces[-1] in ("apply", "append"):
            return about                                 # SM30 asks which entries to show
        shown = " ".join([part.title, part.raw["dialog"], *(str(c["text"]) for c in part.raw["controls"])]).casefold()
        hidden = asks and "web page" in part.raw["unread"]          # SAP asks something that only the user can read
        used = None
        for i, b in enumerate(plan["buttons"]):
            fits = plain(b["label"]) in (plain(name), pieces[0], pieces[-1]) or self._same_answer(b, name, part)
            if not fits or (not b.get("read_by_user") if hidden else b["when"] and b["when"].casefold() not in shown):
                continue
            if run["pressed"].get(_counted(i, b), 0) >= b["times"]:
                used = b                             # the same button may be approved for another question as well
                continue
            self._in_fix(name)
            return {**about, "counts": _counted(i, b)}
        if used:
            raise Refused("BUTTON_USED", f"The approved fix presses '{used['label']}' {used['times']} time(s), and that is done.")
        if hidden:
            raise Refused("QUESTION_NOT_READABLE", "SAP asks something that SAP Doctor cannot read. Ask the user in the chat what the "
                                                   "window says. Then call doctor_extend_fix with the button and words of the question.")
        raise Refused("NOT_IN_FIX", f"The button '{name}' is not in the approved fix. If it is needed, say what it does and call "
                                    "doctor_extend_fix.")

    def _same_answer(self, approved: dict, name: str, part: Part) -> bool:
        """The user approved Yes to a question, and SAP's own window calls it Redetermine: the first of its two answers."""
        answer = plain(approved["label"])
        if not self.screen.popup or not approved["when"] or answer not in ANSWERS or RISKY.search(name):
            return False
        return not any(plain(n) == answer for n in part.buttons) and part.buttons[name]["id"].endswith(ANSWERS[answer])

    def _in_fix(self, what: str) -> None:
        if self.screen.transaction not in self.plan["transactions"]:
            raise Refused("NOT_IN_FIX", f"'{what}' is not used here: {self.screen.transaction} is not in the approved fix.")

    @staticmethod
    def _question(part: Part) -> bool:
        said = f"{part.title} {part.raw['dialog']}"
        if part.raw["dialog"]:
            return bool(RISKY.search(said)) or any(not CONFIRMS.match(plain(n)) for n in part.buttons)
        chooses = bool(part.tables) or any(c["input"] for c in part.fields.values())
        words = " ".join([said, *(str(c.get("label") or c["text"]) for c in part.fields.values())])
        if chooses and not RISKY.search(words) and any(GOES_ON.match(plain(n)) for n in part.buttons):
            return False                             # a window to choose or type something, such as the views in MM01
        return any(not CONFIRMS.match(plain(n)) for n in part.buttons)

    @staticmethod
    def _asks_transport(part: Part) -> bool:
        return part.id != "wnd[0]" and any(tail(n) == "TRKORR" and c["input"] for n, c in part.fields.items())

    def _transport(self, part: Part) -> tuple[list[dict], dict]:
        if not self._asks_transport(part):
            raise Refused("NO_TRANSPORT_WINDOW", "SAP does not ask for a transport request on this screen.")
        if not self.plan["transport"]:
            raise Refused("TRANSPORT_REQUIRED", "The fix has no transport request. Ask the user, then call doctor_extend_fix.")
        control = next(c for n, c in part.fields.items() if tail(n) == "TRKORR" and c["input"])
        return [{"do": "type", "id": control["id"], "text": self.plan["transport"]}, {"do": "key", "key": KEYS["enter"], "window": part.id}], \
            {"what": "transport", "button": self.plan["transport"]}

    # -- more than was approved ----------------------------------------------------------------------
    def extend(self, case: Case, planner: Planner, why: str, other_values: list[dict], buttons: list[dict], saves: int, transport: str,
               transactions: list[str]) -> dict:
        """SAP asked for something that was not foreseen. The user sees only the addition, and the fix stays where it is."""
        self.case, plan = case, case.data["fix"]
        if plan["kind"] != "sap_doctor":
            raise Refused("BY_HAND", "The user does this fix by hand.")
        if not why.strip():
            raise Refused("WHY_REQUIRED", "Say in one sentence what SAP asked for.")
        more = {"why": why.strip(), "other_values": [], "buttons": [], "transport": "",
                "saves": min(max(int(saves or 0), 0), MOST_SAVES), "transactions": [planner.transaction(t) for t in transactions]}
        planner.add(more, other_values, buttons, transport)
        if self.screen is not None and self.screen.popup and "web page" in self.screen.parts[-1].raw["unread"]:
            for b in more["buttons"]:
                if not b["when"]:
                    raise Refused("WHEN_REQUIRED", "SAP Doctor cannot read this window. Give the words of the question, as the user read them.")
                b["read_by_user"] = True
        if not any(more[k] for k in ("other_values", "buttons", "transport", "saves", "transactions")):
            raise Refused("NOTHING_PROPOSED", "Say what to add: a value, a button, a save, the transport request or a transaction.")
        plan["extension"] = more
        self.audit.write("fix_extended", fix=plan["id"], more=more)
        return {"fix": plan["id"], "adds": more, "status": "waiting_for_approval",
                "next_step": self.ask(case).replace("doctor_start_fix", "doctor_fix_step" if self.open else "doctor_start_fix")}

    def _extension(self) -> dict | None:
        plan = self.plan
        if not plan.get("extension"):
            return None
        decision = self._decision()
        if decision not in (APPROVED, REJECTED):
            return self._not_approved(decision)
        if decision == APPROVED:
            plan.update(merged(plan))
        del plan["extension"]
        if decision == APPROVED:
            self.cleared = digest(plan)
        self.case.save()
        self.audit.write("extension_decided", fix=plan["id"], decision=decision)
        return None if decision == APPROVED else {
            "status": "rejected", "next_step": "The user rejected the addition. The fix as approved before is still open: go on without "
                                               "it, or call doctor_check_fix to close it."}


__all__ = ["Fixer", "describe", "own_fields", "DISPLAY", "MENU"]
