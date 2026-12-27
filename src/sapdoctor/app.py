"""What SAP Doctor offers, shared by the MCP server, the chat and the command line."""
from __future__ import annotations

import json
import re
import threading
import time
from datetime import date, timedelta
from pathlib import Path

from . import __version__, history, logs, messages
from .approval import Approvals, addition, digest, fix_text
from .audit import Audit
from .cases import LIKELY, NOT_SOLVED, PARKED, PROVEN, SOLVED, Case, similar, stored
from .diagnoses import billing_to_accounting, missing_price
from .errors import NO_FURTHER, DoctorError, ReadFailed, Refused
from .fixes import Fixer
from .link import connect
from .memory import Memory
from .plans import Planner, describe
from .reader import Reader
from .report import FAULT, HEALTHY, NOT_APPLICABLE
from .sap import FIXING, Sap, place
from .settings import Settings
from .sources import lines
from .tables import filter_text
from .viewer import Viewer, described, look, look_at_own

GUIDES = Path(__file__).with_name("guides")
MOST_ROWS = 50                          # rows shown to the assistant; the case keeps all of them
READS_AT_ONCE = 6
SETTLES = 3                             # how often a check after a fix looks again, because SAP is still writing


def document_number(text: str) -> str:
    number = str(text).strip()
    if not (number.isascii() and number.isdigit() and len(number) <= 10):
        raise Refused("BAD_NUMBER", "A document number has up to 10 digits.")
    return number.lstrip("0") or "0"


def day(text: str, otherwise: date) -> str:
    text = str(text or "").strip()
    if not text:
        return otherwise.isoformat()
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise Refused("BAD_DATE", f"'{text}' is not a date like 2026-12-24.") from None


def guide(area: str = "") -> dict:
    """How to work in one area, written for the assistant."""
    names = sorted(p.stem for p in GUIDES.glob("*.md"))
    name = area.strip().lower() or "start"
    if name not in names:
        raise Refused("NO_SUCH_GUIDE", f"The guides are {', '.join(names)}.")
    return {"text": (GUIDES / f"{name}.md").read_text(encoding="utf-8")}


def without_blanks(row: dict) -> dict:
    return {k: v for k, v in row.items() if (v or "").strip()}


class CaseReader:
    """Reads for a case: every answer becomes numbered evidence. The reads the assistant chooses ("table") are limited; a log
    search, a full diagnosis and a check after a fix have their own fixed size."""

    def __init__(self, reader, case: Case, limit: int, kind: str = "table"):
        self.reader, self.case, self.limit, self.kind = reader, case, limit, kind

    def __getattr__(self, name: str):              # fields, about, typed, typed_amount, key_fields, find_messages
        return getattr(self.reader, name)

    def read(self, table: str, filters: dict, fields: list[str] | None = None, limit: int | None = None):
        if self.kind == "table" and self.case.reads() >= self.limit:
            raise ReadFailed("READ_LIMIT", f"This case has used its {self.limit} reads. Conclude with what is known, or ask the user "
                                           "before you open a new case for the same error.")
        rows = self.reader.read(table, filters, fields, limit)
        rows.evidence = self.case.add(self.kind, rows.table, rows.rows, rows.filters, fields, not rows.truncated)
        return rows


class Doctor:
    def __init__(self, settings: Settings, link=None):
        self.settings = settings
        self.sap = Sap(link or connect(settings), settings)
        self.audit = Audit(settings.folder / "log.txt")
        self.cases = settings.folder / "cases"
        self.case = Case.latest_open(self.cases) or Case(self.cases)
        self.viewer = Viewer(self.sap)
        self.fixer = Fixer(self.sap, Approvals(settings), self.audit)
        self.memories: dict[str, Memory] = {}
        self.fixer.note = self.note
        self.notes: list[str] = []                 # what is being done right now, for answers that take longer
        self.closing = threading.Event()           # set when the client is gone
        self.settle = 2.0                          # seconds between two looks after a fix
        self.stamp = settings.stamp()

    def note(self, text: str) -> None:
        """Called before every table read."""
        if self.closing.is_set():
            raise ReadFailed("CLOSING", "SAP Doctor is closing, so it stopped reading.")
        self.notes.append(text)

    def outdated(self) -> bool:
        """The settings file was changed since. An open fix is finished with the old ones."""
        return not self.fixer.open and self.settings.stamp() != self.stamp

    def close(self) -> None:
        self.sap.close()

    def _tables(self) -> Reader:
        if not self.sap.system:
            self.sap.choose()
        system = self.sap.system
        if system not in self.memories:
            self.memories[system] = Memory(self.settings.folder / "systems" / f"{system.replace('/', '-')}.json")
        return Reader(self.sap, self.memories[system], self.note)

    def _reader(self, kind: str = "table") -> CaseReader:
        return CaseReader(self._tables(), self.case, self.settings.max_reads_per_case, kind)

    # -- where things stand -------------------------------------------------
    def status(self) -> dict:
        found = self.sap.windows()
        out = {"version": __version__, "sap_gui": "this PC" if self.settings.where != "rdp" else "remote desktop",
               "windows": [described(w) for w in found["windows"] if not w["busy"] and not w["mine"]],
               "busy_windows": sum(w["busy"] for w in found["windows"]), "notes": found["notes"],
               "working_in": self.sap.system, "fixes_allowed_in": list(self.settings.change_systems) or "no system",
               "web": "" if self.settings.look_up else "The user switched looking up off. Do not search the web about this system."}
        if grant := self.fixer.approvals.away.grant():
            out["user_is_away"] = {k: grant[k] for k in ("until", "system", "words", "transport", "fixes")}
        d = self.case.data
        if self.case.id:
            fix = d["fix"] or {}
            out["case"] = {"id": self.case.id, "symptom": d["symptom"], "state": d["state"], "reads": self.case.reads(),
                           "reads_allowed": self.settings.max_reads_per_case,
                           **({"cause": d["conclusion"]["cause"]} if d["conclusion"] else {}),
                           **({"fix": fix["id"], "what": fix["summary"], "fix_window_open": self.fixer.open} if fix else {})}
        else:
            out["next_step"] = "Read doctor_guide with area start once, then get the error."
        return {k: v for k, v in out.items() if v not in ("", [], 0)}

    def use_system(self, system: str) -> dict:
        if self.fixer.open:
            raise Refused("FIX_IS_OPEN", "A fix is open. Finish it with doctor_check_fix first.")
        self.sap.choose(system)
        self.audit.write("use_system", system=self.sap.system)
        return {"working_in": self.sap.system, "sap_user": self.sap.user}

    def list_cases(self) -> list[dict]:
        return [{"case": d["id"], "state": d["state"], "symptom": d["symptom"], "cause": (d["conclusion"] or {}).get("cause", "")}
                for d in reversed(stored(self.cases))]

    # -- the error ------------------------------------------------------------
    def look_at_screen(self, window: int | None = None, picture: bool = False) -> dict:
        """The window with the error, exactly as it is. Nothing is typed, pressed or left. During a fix it is the window of the fix."""
        fixing = window is None and self.fixer.open
        key, seen = look_at_own(self.sap, FIXING) if fixing else look(self.sap, window)
        self.audit.write("look_at_screen", window=window, transaction=seen.get("transaction"), message=seen.get("message"))
        if not key:
            return seen
        seen["evidence"] = self.case.add("screen", f"SAP window, transaction {seen['transaction']}", [],
                                         text=json.dumps(seen, ensure_ascii=False))
        if seen.get("message", {}).get("class"):
            seen["next_step"] = "Open a case with this message, then explain it with its class, number and text."
        if picture:
            seen["_png"] = self.sap.link.ask("picture", window=key)["png"]
        return seen

    def recent_errors(self, since: str = "", until: str = "", user: str = "", kinds: list[str] | None = None) -> dict:
        last = day(until, date.today())
        first = day(since, date.fromisoformat(last) - timedelta(days=1))
        if first > last:
            raise Refused("BAD_DATE", "The first day is after the last day.")
        if (date.fromisoformat(last) - date.fromisoformat(first)).days > 31:
            raise Refused("BAD_DATE", "Search at most 31 days at once.")
        if wrong := [k for k in kinds or [] if k not in logs.KINDS]:
            raise Refused("BAD_KIND", f"{', '.join(wrong)}: the kinds are {', '.join(logs.KINDS)}.")
        self.audit.write("recent_errors", since=first, until=last, user=user, kinds=kinds)
        reader = self._reader("log")
        return logs.scan(reader, first, last, self.sap.system.split("/")[1], user.strip(), kinds)

    # -- the case ---------------------------------------------------------------
    def open_case(self, symptom: str, message_class: str = "", message_number: str = "", variables: list[str] | None = None,
                  document: str = "", area: str = "") -> dict:
        if len(symptom.strip()) < 10:
            raise Refused("SYMPTOM_REQUIRED", "Describe in one sentence what the user did and what went wrong.")
        if self.fixer.open:
            raise Refused("FIX_IS_OPEN", "A fix is open. Finish it with doctor_check_fix first.")
        if self.case.id:
            fresh = Case(self.cases)
            carried = self.case.latest(("screen", "log"))       # looked at just before, so it belongs to the new error
            for ev in carried:                                  # each keeps its id, which the assistant already knows
                self.case.evidence.remove(ev)
                fresh.evidence.append(ev)
            if self.case.data["state"] not in (SOLVED, NOT_SOLVED):
                self.case.update(state=PARKED, note="another case was opened")
            self.case = fresh
        message = {"class": message_class.strip().upper(), "number": str(message_number).strip(),
                   "variables": variables or []} if message_class.strip() else {}
        self.case.name(symptom, message, document, area)
        self.audit.write("case_opened", case=self.case.id, symptom=symptom, message=message)
        out = {"case": self.case.id, "evidence": [{"id": e["id"], "source": e["source"]} for e in self.case.evidence],
               "next_step": "Explain the message, read the guide of the area, then name at most three possible causes and the row that "
                            "proves or rules out each."}
        if known := similar(self.cases, message, symptom):
            out["similar_solved_cases"] = known
        return out

    def explain_message(self, message_class: str = "", number: str = "", variables: list[str] | None = None, text: str = "",
                        owner: bool = False) -> dict:
        if text.strip() and not str(number).strip():
            self.audit.write("find_message", text=text, message_class=message_class)
            return messages.find(self._tables(), text, message_class)
        self.audit.write("explain_message", message=f"{message_class} {number}")
        return messages.explain(self._reader(), message_class, number, variables, owner, text)

    def close_case(self, outcome: str, confirmed_by: str = "", note: str = "") -> dict:
        if not self.case.id:
            raise Refused("NO_CASE", "There is no open case.")
        if self.fixer.open:
            raise Refused("FIX_IS_OPEN", "A fix is open. Finish it with doctor_check_fix first.")
        if outcome not in (SOLVED, NOT_SOLVED, PARKED):
            raise Refused("BAD_OUTCOME", f"The outcome is {SOLVED}, {NOT_SOLVED} or {PARKED}.")
        if outcome == SOLVED:
            if not self.case.data["conclusion"]:
                raise Refused("NO_CAUSE", "Conclude first, so that the next person finds the cause in this case.")
            newer = self.case.find(confirmed_by)
            if confirmed_by.strip().lower() != "user" and not (newer and newer["at"] >= self.case.data["conclusion"]["at"]):
                raise Refused("NOT_CONFIRMED", "Solved means the failed step was repeated and worked. Give 'user' if the user says so, "
                                               "or the id of evidence read after the fix that shows it.")
        self.case.update(state=outcome, note=note.strip() or self.case.data["note"])
        self.audit.write("case_closed", case=self.case.id, outcome=outcome)
        path = self._report()
        closed, self.case = self.case, Case(self.cases)
        return {"case": closed.id, "outcome": outcome, "report": path}

    def _report(self) -> str:
        if not self.case.id:
            return ""
        path = self.cases / f"{self.case.id}.md"
        path.write_text(self.case.report(), encoding="utf-8")
        return str(path)

    # -- evidence -----------------------------------------------------------------
    def describe_table(self, table: str, search: str = "") -> dict:
        fields = self._tables().fields(table)
        self.audit.write("describe_table", table=table)
        words = [w.casefold() for w in search.split()]
        hits = [f for f in fields if f["key"] or not words or any(w in f"{f['name']} {f['text']}".casefold() for w in words)]
        out = {"table": table.strip().upper(), "fields_in_table": len(fields), "fields": [
            {"field": f["name"], "text": f["text"], "type": f"{f['type']} {f['length']}".strip(), **({"key": True} if f["key"] else {}),
             **{k: f[k] for k in ("domain", "check_table") if f[k]}} for f in hits[:80]]}
        if len(hits) > 80:
            out["note"] = f"{len(hits) - 80} more fields. Search with a word from their name or text."
        return out

    def read_tables(self, reads: list[dict]) -> dict:
        if not reads or len(reads) > READS_AT_ONCE:
            raise Refused("BAD_ARGUMENTS", f"Give 1 to {READS_AT_ONCE} reads at once.")
        reader, answers = self._reader(), []
        for one in reads:
            table = str(one.get("table", ""))
            self.audit.write("read_table", table=table, filters=one.get("filters"))
            try:
                answers.append(self._shown(reader.read(table, one.get("filters") or {}, one.get("fields"))))
            except DoctorError as exc:
                if exc.code in NO_FURTHER and not answers:
                    raise
                answers.append({"table": table, "error": exc.code, "message": str(exc)})
                if exc.code in NO_FURTHER:
                    break
        return {"results": answers}

    @staticmethod
    def _shown(rows) -> dict:
        out = {"evidence": rows.evidence, "table": rows.table, "filters": filter_text(rows.filters), "rows_found": len(rows.rows),
               "complete": not rows.truncated, "rows": [without_blanks(r) for r in rows.rows[:MOST_ROWS]]}
        blank = [f for f in (rows.rows[0] if rows.rows else {}) if not any((r[f] or "").strip() for r in rows.rows)]
        if blank:
            out["blank_in_every_row"] = blank
        if len(rows.rows) > MOST_ROWS:
            out["note"] = f"{len(rows.rows) - MOST_ROWS} more rows are in the case. Filter more to see them."
        return out

    def compare(self, table: str, faulty: dict, healthy: dict, fields: list[str] | None = None) -> dict:
        """What is different between the case that fails and one that works."""
        reader = self._reader()
        self.audit.write("compare", table=table, faulty=faulty, healthy=healthy)
        bad, good = reader.read(table, faulty, fields), reader.read(table, healthy, fields)
        out = {"table": bad.table, "evidence": {"faulty": bad.evidence, "healthy": good.evidence},
               "rows": {"faulty": len(bad.rows), "healthy": len(good.rows)}, "complete": not (bad.truncated or good.truncated)}
        asked = {str(k).upper() for k in [*faulty, *healthy]}
        if len(bad.rows) == len(good.rows) == 1:
            one, other = bad.rows[0], good.rows[0]
            out["differences"] = {f: {"faulty": one[f].strip(), "healthy": other[f].strip()} for f in one
                                  if f not in asked and one[f].strip() != other.get(f, "").strip()}
            return out

        def lines(rows: list[dict]) -> list[dict]:
            return [{k: v for k, v in without_blanks(r).items() if k not in asked} for r in rows]
        left, right = lines(bad.rows), lines(good.rows)
        out["only_in_faulty"] = [r for r in left if r not in right][:MOST_ROWS]
        out["only_in_healthy"] = [r for r in right if r not in left][:MOST_ROWS]
        return out

    def what_changed(self, since: str, until: str = "", table: str = "", object_class: str = "", object_id: str = "",
                     user: str = "") -> dict:
        last = day(until, date.today())
        self.audit.write("what_changed", since=since, table=table, object=f"{object_class} {object_id}".strip(), user=user)
        return history.scan(self._reader("log"), day(since, date.fromisoformat(last)), last, table, object_class, object_id, user)

    def display(self, transaction: str = "", fill: dict | None = None, then: str = "", button: str = "", row: str = "",
                list_id: str = "") -> dict:
        """One step in a display or log transaction, in a window of our own."""
        self.audit.write("display", transaction=transaction, fill=fill, then=then, button=button, row=row)
        seen = self.viewer.step(transaction, fill, then, button, row, list_id)
        return {**seen, "evidence": self.case.add("screen", f"Display of {seen.get('transaction')}", [],
                                                  text=json.dumps(seen, ensure_ascii=False))}

    # -- full diagnoses -----------------------------------------------------------
    def diagnose_billing(self, billing_document: str) -> dict:
        number = document_number(billing_document)
        self._case_for(f"Invoice {number} did not reach accounting.", number, "SD")
        report = billing_to_accounting.run(self._reader("diagnosis"), number, self.settings.max_reads_per_diagnosis)
        return self._diagnosed(report, {"tool": "billing", "document": number})

    def diagnose_price(self, sales_order: str, item: str = "") -> dict:
        number, item = document_number(sales_order), document_number(item) if str(item).strip() else ""
        self._case_for(f"Sales order {number} has no price.", number, "SD")
        report = missing_price.run(self._reader("diagnosis"), number, item, self.settings.max_reads_per_diagnosis)
        return self._diagnosed(report, {"tool": "price", "document": number, "item": item})

    def _case_for(self, symptom: str, document: str, area: str) -> None:
        """A full diagnosis belongs to the open case, unless that one is about another document."""
        self.sap.choose()
        about = self.case.data["document"].lstrip("0")
        if not self.case.id or (self.case.data["conclusion"] and about != document) or (about and about != document):
            self.open_case(symptom, document=document, area=area)

    def _diagnosed(self, report, diagnosis: dict) -> dict:
        self.audit.write("diagnosis", document=report.document, name=report.name, verdict=report.verdict, cause=report.cause_code,
                         reads=len(report.evidence))
        proofs = [{"evidence": eid, "means": f.text} for f in report.findings if f.result == "fail" for eid in f.evidence[:1]]
        if report.verdict == FAULT:
            self.case.update(state="concluded", conclusion={
                "verdict": PROVEN, "cause": report.cause, "symptom": [], "because": proofs, "ruled_out": [], "next_check": "",
                "at": self.case.evidence[-1]["at"], "diagnosis": diagnosis})
        else:
            self.case.data["checks"].append({"diagnosis": diagnosis, "verdict": report.verdict, "cause": report.cause})
            self.case.save()
        self._report()
        return {**report.to_dict(), "case": self.case.id, "text": report.to_text()}

    # -- conclusion and fix ---------------------------------------------------------
    def conclude(self, verdict: str, cause: str = "", symptom: list | None = None, because: list | None = None,
                 ruled_out: list | None = None, next_check: str = "") -> dict:
        if not self.case.id:
            raise Refused("NO_CASE", "Open a case first.")
        conclusion = self.case.conclude(verdict, cause, symptom, because, ruled_out, next_check)
        self.audit.write("concluded", case=self.case.id, verdict=verdict, cause=cause)
        return {"case": self.case.id, "verdict": conclusion["verdict"], "report": self._report(), "text": self.case.report(),
                "next_step": "Tell the user the cause with its evidence ids. " +
                ("If they want it fixed, look the fix up on the web (doctor_guide, area sources), then call doctor_propose_fix."
                 if self.settings.look_up else "If they want it fixed, call doctor_propose_fix.")
                if verdict in (PROVEN, LIKELY) else "Tell the user what is missing and what to check next."}

    def _planner(self) -> Planner:
        reader = self._reader("check")
        return Planner(self.sap, reader, self.case)

    def propose_fix(self, what: str, retest: str, how: str = "sap_doctor", undo: str = "", transactions: list[str] | None = None,
                    entries: list[dict] | None = None, other_values: list[dict] | None = None, buttons: list[dict] | None = None,
                    saves: int | None = None, transport: str = "", expect: list[dict] | None = None, steps: list[str] | None = None,
                    who: str = "", sources: list[dict] | None = None, no_sources: str = "") -> dict:
        if self.fixer.open:
            raise Refused("FIX_IS_OPEN", "A fix is open. Finish it with doctor_check_fix, or add to it with doctor_extend_fix.")
        if how == "by_hand":
            plan = self._planner().by_hand(what, steps or [], retest, who, sources or [], no_sources)
            then = "Give these steps to the user. When they are done, call doctor_check_fix."
        elif how == "sap_doctor":
            plan = self._planner().for_sap(what, retest, undo, transactions or [], entries or [], other_values or [], buttons or [],
                                           saves, transport, expect or [], steps or [], sources or [], no_sources)
            then = self.fixer.ask(self.case)
        else:
            raise Refused("BAD_ARGUMENTS", "'how' is sap_doctor or by_hand.")
        self.audit.write("fix_proposed", case=self.case.id, fix=plan["id"], how=how, what=what,
                         sha256=digest(plan) if how == "sap_doctor" else "")
        self._report()
        return {"fix": plan["id"], "applied": False, "cause_is": self.case.data["conclusion"]["verdict"],
                **({"changes": [describe(e) for e in plan["entries"]]} if plan["entries"] else {}), "summary": plan["summary"],
                **({"who": plan["who"], "steps": plan["steps"], **({"looked_up": lines(plan)} if lines(plan) else {})} if how == "by_hand" else {"status": "waiting_for_approval"}),
                "next_step": then}

    def _fix_case(self, fix_id: str) -> Case:
        """The case of a fix, also after a restart or when another case was opened in between."""
        fix = self.case.data["fix"]
        if fix and fix_id in ("", fix["id"]):
            return self.case
        owner = next((d for d in stored(self.cases) if fix_id and (d["fix"] or {}).get("id") == fix_id), None)
        if owner is None:
            raise Refused("NO_SUCH_FIX", f"There is no fix proposal {fix_id}.".replace(" .", "."))
        if self.fixer.open:
            raise Refused("FIX_IS_OPEN", "Another fix is open. Finish it with doctor_check_fix first.")
        if self.case.id and self.case.data["state"] not in (SOLVED, NOT_SOLVED):
            self.case.update(state=PARKED, note="another case was opened")
        self.case = Case(self.cases, owner)
        return self.case

    def start_fix(self, fix: str = "") -> dict:
        case = self._fix_case(fix.strip())
        return self.fixer.start(case, self._planner())

    def fix_step(self, transaction: str = "", fill: dict | None = None, then: str = "", button: str = "", row: str = "",
                 list_id: str = "", menus: bool = False) -> dict:
        self.note(f"fix step {then or transaction or 'look'}")
        return self.fixer.step(transaction, fill, then, button, row, list_id, menus)

    def extend_fix(self, why: str, other_values: list[dict] | None = None, buttons: list[dict] | None = None, saves: int = 0,
                   transport: str = "", transactions: list[str] | None = None) -> dict:
        case = self._fix_case("")
        return self.fixer.extend(case, self._planner(), why, other_values or [], buttons or [], saves, transport, transactions or [])

    def check_fix(self) -> dict:
        """Close the window of the fix, then read the entries and the cause again."""
        fix, conclusion = self.case.data["fix"], self.case.data["conclusion"]
        if not fix:
            raise Refused("NO_FIX", "This case has no fix.")
        if waiting := self.fixer.unfinished():
            raise Refused("SAP_WAITS", waiting)
        run = self.fixer.end() if self.fixer.open else fix.get("run") or {}
        self.audit.write("check_fix", case=self.case.id, fix=fix["id"])
        if again := (conclusion or {}).get("diagnosis"):
            args = [again["document"], *([again["item"]] if again.get("item") else [])]
            found = getattr(self, f"diagnose_{again['tool']}")(*args)
            self.case.data["conclusion"] = conclusion                 # the cause of this case stays what it was
            gone = found["verdict"] in (HEALTHY, NOT_APPLICABLE)
            planner = self._planner()
            entries = planner.verify({**fix, "expect": fix.get("expect", [])}).get("entries", []) if fix["kind"] != "by_hand" else []
            out = {**({"entries": entries} if entries else {}), "cause_gone": gone or found["cause"] != conclusion["cause"],
                   "error_gone": gone, "verdict": found["verdict"], "cause_now": found["cause"], "next_check": found["next_check"]}
            if self.case.evidence:
                out["evidence"] = self.case.evidence[-1]["id"]           # read just now, so it can confirm the case
        else:
            out = self._planner().verify(fix)
            for _ in range(SETTLES if run.get("changed") else 0):         # SAP writes some rows a few seconds after the save
                if all(e["in_sap"] for e in out.get("entries", [])):
                    break
                time.sleep(self.settle)
                out = self._planner().verify(fix)
        there = all(e["in_sap"] for e in out.get("entries", []))
        good = there and out["cause_gone"] is not False
        self.case.data["checks"].append(out)
        self.case.update(state="fixed" if good else "fix_not_working")
        self._report()
        if not there and fix["kind"] == "sap_doctor" and not run.get("changed"):
            then = "Nothing was saved, so SAP is as it was before. The same fix can be started again with doctor_start_fix."
        elif not there:
            then = "SAP does not show the new values. Find out whether the change was saved before you try anything else."
        elif not good and fix["kind"] == "sap_doctor" and not fix["entries"] and not again:
            then = (f"What the fix was to do is done. The setting that caused the error is as before, because the fix did not change it. "
                    f"The retest decides: {fix['retest'].rstrip('.')}. If it works, close the case as solved.")
        elif not good:
            then = "The change is in SAP, but the cause is not gone. Do not repeat the fix; look for what is still missing."
        elif out.get("error_gone"):
            seen = out.get("evidence") or next((e["evidence"] for e in out.get("error", []) if e.get("evidence")), "")
            then = "The error is gone. Tell the user, and close the case as solved" + (f", confirmed_by {seen}." if seen else ".")
        else:
            then = f"Ask the user to repeat the failed step: {fix['retest'].rstrip('.')}. If it works, close the case as solved."
        return {**out, "saved": run.get("saves", 0), "next_step": then}


def filters_from(words: list[str]) -> dict:
    """VBELN=90001234 ERDAT=2026-12-01..2026-12-24"""
    out: dict = {}
    for word in words:
        name, sign, value = word.partition("=")
        if not sign or not name:
            raise Refused("BAD_ARGUMENTS", f"Write a filter as FIELD=VALUE, not {word}")
        low, dots, high = value.partition("..")
        out[name] = {"from": low, "to": high} if dots and re.fullmatch(r"[\w-]+", low) else value
    return out


__all__ = ["Doctor", "guide", "filters_from", "fix_text", "addition", "place"]
