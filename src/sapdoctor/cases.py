"""A case: one error, everything that was read about it, and a conclusion that the stored rows must support.

The model decides what to look at and what it means. This file keeps the evidence, and it refuses a conclusion with a
statement that does not match what was really read.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from .tables import filter_text
from .errors import DoctorError, Refused
from .sources import lines
from .values import amount, same, to_date

PROVEN, LIKELY, NOT_FOUND = "cause_proven", "cause_likely", "not_found"
HEADLINE = {PROVEN: "Cause proven", LIKELY: "Most likely cause, not proven", NOT_FOUND: "Cause not found"}
SOLVED, NOT_SOLVED, PARKED = "solved", "not_solved", "parked"


def now() -> str:
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def agrees(shown: str, claimed: str) -> bool:
    """The value in a row is the claimed one. A date may be written as 2026-12-24, and an amount as 1200.50."""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", claimed.strip()) and shown.strip():
        try:
            return to_date(shown).isoformat() == claimed.strip()
        except DoctorError:
            return False
    if same(shown, claimed):
        return True
    a, b = amount(shown), amount(claimed, "." if re.fullmatch(r"-?\d+\.\d+", claimed.strip()) else "")
    return bool(a) and a == b and any(c in ".," for c in shown + claimed)


def reported(statement: dict) -> bool:
    """The user saw the error themselves. That is enough to show an error, never to show its cause."""
    return str(statement.get("evidence")).lower() == "user" and bool(str(statement.get("means") or "").strip())


def message_key(message: dict | None) -> str:
    message = message or {}
    cls, number = str(message.get("class") or "").strip().upper(), str(message.get("number") or "").strip()
    return f"{cls} {number.zfill(3)}" if cls and number else ""


def _words(text: str) -> str:
    """For comparing: stored screens are JSON, so quotes are escaped there, and SAP adds blanks as it likes."""
    return " ".join(text.replace('\\"', '"').casefold().split())


class Case:
    def __init__(self, folder: Path | None = None, data: dict | None = None):
        self.folder = Path(folder) if folder else None
        self.data = data or {"id": "", "opened": now(), "state": "open", "symptom": "", "document": "", "area": "",
                             "message": {}, "evidence": [], "conclusion": None, "fix": None, "checks": [], "note": ""}

    # -- keeping it ---------------------------------------------------------
    @property
    def id(self) -> str:
        return self.data["id"]

    @property
    def evidence(self) -> list[dict]:
        return self.data["evidence"]

    def name(self, symptom: str, message: dict, document: str, area: str) -> None:
        first = new = datetime.now().strftime("%Y%m%d-%H%M%S")
        letters = iter("bcdefghijklmnopqrstuvwxyz")
        while self.folder and (self.folder / f"{new}.json").exists():       # two cases in the same second
            new = first + next(letters)
        self.data.update(id=new, symptom=symptom.strip(), message=message,
                         document=document.strip(), area=area.strip().upper())
        self.save()

    def update(self, **values) -> None:
        self.data.update(values)
        self.save()

    def save(self) -> None:
        if not self.id or not self.folder:
            return                                        # reads before a case is opened stay in memory
        self.folder.mkdir(parents=True, exist_ok=True)
        new = self.folder / f"{self.id}.new"
        new.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        new.replace(self.folder / f"{self.id}.json")

    @classmethod
    def latest_open(cls, folder: Path) -> "Case | None":
        for data in reversed(stored(folder)):
            if data["state"] not in (SOLVED, NOT_SOLVED, PARKED):
                return cls(folder, data)
        return None

    # -- evidence -------------------------------------------------------------
    def add(self, kind: str, source: str, rows: list[dict], filters: dict | None = None,
            fields: list[str] | None = None, complete: bool = True, text: str = "") -> str:
        eid = f"E{int(self.evidence[-1]['id'][1:]) + 1 if self.evidence else 1}"
        self.evidence.append({"id": eid, "kind": kind, "source": source, "filters": filters or {}, "fields": fields,
                              "rows": rows, "complete": complete, "text": text, "at": now()})
        self.save()
        return eid

    def reads(self) -> int:
        """Reads that the assistant chose itself."""
        return sum(e["kind"] == "table" for e in self.evidence)

    def latest(self, kinds: tuple[str, ...], minutes: int = 20) -> list[dict]:
        """The last pieces of evidence, as far back as they are of these kinds and fresh."""
        found, oldest = [], (datetime.now() - timedelta(minutes=minutes)).isoformat(sep=" ", timespec="seconds")
        for ev in reversed(self.evidence):
            if ev["kind"] not in kinds or ev["at"] < oldest:
                break
            found.insert(0, ev)
        return found

    def find(self, eid) -> dict | None:
        return next((e for e in self.evidence if e["id"] == str(eid).strip().upper()), None)

    # -- statements -------------------------------------------------------------
    def problem(self, statement: dict, rows: list[dict] | None = None, complete: bool | None = None) -> str:
        """Why the stored rows do not support a statement; empty if they do. `rows` can be a newer reading."""
        ev = self.find(statement.get("evidence"))
        if ev is None:
            return f"there is no evidence '{statement.get('evidence')}' in this case"
        rows = ev["rows"] if rows is None else rows
        complete = ev["complete"] if complete is None else complete
        eid, where, field = ev["id"], statement.get("where") or {}, statement.get("field")
        if "contains" in statement:
            text = ev["text"] or json.dumps(rows, ensure_ascii=False)
            wanted = str(statement["contains"])
            return "" if wanted.strip() and _words(wanted) in _words(text) else f"{eid} does not contain '{wanted}'"
        if ev["kind"] == "screen" and ev["text"]:
            return f"{eid} is a screen, so name words that it shows with 'contains' instead of a row or a field"
        asked = [f for f in [*where, field] if f]
        known = set(ev["fields"] or []) | {k for r in ev["rows"] for k in r}
        if known:                                         # what the rows were filtered by is known, returned or not
            given = {f: v for f, v in (ev["filters"] or {}).items() if isinstance(v, str)}
            known |= set(given)
            rows = [{**given, **r} for r in rows]
        if known and (absent := [f for f in asked if f not in known]):
            return f"{', '.join(absent)} was not read in {eid}"
        hits = [r for r in rows if all(agrees(r.get(k, ""), str(v)) for k, v in where.items())]
        if statement.get("no_row"):
            if hits:
                return f"{eid} does have {len(hits)} such row(s)"
            return "" if complete else f"{eid} is not complete, so a missing row proves nothing"
        if not hits:
            return f"{eid} has no such row"
        if not field or not {"is", "is_not"} & set(statement):
            return "" if where else "say what the evidence shows: field with is or is_not, no_row, or contains"
        values = sorted({(r.get(field) or "").strip() for r in hits})
        if "is" in statement:
            good = all(agrees(v, str(statement["is"])) for v in values)
        else:
            good = not any(agrees(v, str(statement["is_not"])) for v in values)
        return "" if good else (f"{eid} shows {field} = {', '.join(v or 'blank' for v in values[:6])}"
                                + ("; name the row with 'where'" if len(values) > 1 else ""))

    def say(self, statement: dict) -> str:
        """A statement in words, with its source."""
        if reported(statement):
            return f"{statement['means']} (reported by the user)"
        ev = self.find(statement.get("evidence")) or {}
        means = str(statement.get("means") or "").strip()
        if means and not {"contains", "no_row", "is", "is_not", "where"} & set(statement):
            return f"{means} [{ev.get('id')}]"
        where = " where " + filter_text(statement["where"]) if statement.get("where") else ""
        if "contains" in statement:
            fact = f"contains '{statement['contains']}'"
        elif statement.get("no_row"):
            fact = f"no row{where}"
        elif "is" in statement:
            fact = f"{statement.get('field')} = {statement['is'] or 'blank'}{where}"
        elif "is_not" in statement:
            fact = f"{statement.get('field')} is not {statement['is_not'] or 'blank'}{where}"
        else:
            fact = f"a row exists{where}"
        source = f"{ev.get('source')} ({filter_text(ev['filters'])})" if ev.get("filters") else ev.get("source", "")
        return f"{means} [{ev.get('id')}: {source}, {fact}]" if means else f"{source}: {fact} [{ev.get('id')}]"

    # -- conclusion -------------------------------------------------------------
    def conclude(self, verdict: str, cause: str = "", symptom: list | None = None, because: list | None = None,
                 ruled_out: list | None = None, next_check: str = "") -> dict:
        symptom, because, ruled_out = symptom or [], because or [], ruled_out or []
        if verdict not in HEADLINE:
            raise Refused("BAD_VERDICT", f"The verdict is one of {', '.join(HEADLINE)}.")
        problems = [f"{part} {n}: {p}" for part, statements in (("symptom", symptom), ("because", because))
                    for n, s in enumerate(statements, 1)
                    if not (part == "symptom" and reported(s)) and (p := self.problem(s))]
        for n, other in enumerate(ruled_out, 1):
            proofs = other.get("because") or []
            if not str(other.get("cause") or "").strip() or not proofs:
                problems.append(f"ruled_out {n}: name the other cause and what rules it out")
            problems += [f"ruled_out {n}: {p}" for s in proofs if (p := self.problem(s))]
        if verdict != NOT_FOUND and (not cause.strip() or not because):
            problems.append("name the cause and at least one statement that shows it")
        if verdict == PROVEN:
            if not symptom:
                problems.append("symptom: show that the error is real, for example the message on the screen or in a log")
            if because and {s.get("evidence") for s in because} <= {s.get("evidence") for s in symptom}:
                problems.append("because: the error itself does not prove its cause; cite something else")
            if not ruled_out:
                problems.append("ruled_out: name at least one other possible cause and the row that rules it out")
        elif not next_check.strip():
            problems.append("next_check: say what would settle it")
        if problems:
            raise Refused("NOT_SUPPORTED", "The evidence does not support this yet. " + "; ".join(problems) +
                          ". Read what is missing, correct the statement, or choose a weaker verdict.")
        self.update(state="concluded", conclusion={"verdict": verdict, "cause": cause.strip(), "symptom": symptom,
                                                   "because": because, "ruled_out": ruled_out,
                                                   "next_check": next_check.strip(), "at": now()})
        return self.data["conclusion"]

    def report(self) -> str:
        d, c = self.data, self.data["conclusion"] or {}
        out = [f"{HEADLINE.get(c.get('verdict'), 'Open case')}: {c.get('cause') or d['symptom']}", "",
               f"Case {self.id}: {d['symptom']}" + (f" ({message_key(d['message'])})" if message_key(d["message"]) else "")]
        for title, statements in (("What went wrong", c.get("symptom")), ("Why", c.get("because"))):
            if statements:
                out += ["", title] + [f"  - {self.say(s)}" for s in statements]
        if c.get("ruled_out"):
            out += ["", "Ruled out"]
            for other in c["ruled_out"]:
                out.append(f"  - {other['cause']}: " + "; ".join(self.say(s) for s in other["because"]))
        if c.get("next_check"):
            out += ["", f"Next check: {c['next_check']}"]
        if d["fix"]:
            out += ["", f"Fix: {d['fix'].get('summary')}", *lines(d["fix"])]
        out += ["", "Evidence"]
        for e in self.evidence:
            count = f"{len(e['rows'])} row{'' if len(e['rows']) == 1 else 's'}" if e["kind"] != "screen" else "screen"
            out.append(f"  {e['id']:<4} {e['source']}" + (f" ({filter_text(e['filters'])})" if e["filters"] else "")
                       + f": {count}{'' if e['complete'] else ', incomplete'}, read {e['at']}")
        return "\n".join(out) + "\n"


def stored(folder: Path) -> list[dict]:
    """All cases on disk, oldest first."""
    found = []
    for path in sorted(Path(folder).glob("*.json")):
        try:
            found.append(json.loads(path.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return found


def similar(folder: Path, message: dict, symptom: str, limit: int = 3) -> list[dict]:
    """Solved cases with the same message, or with much the same words. A hint where to look, never a proof."""
    key, words = message_key(message), set(re.findall(r"\w{4,}", symptom.lower()))
    scored = []
    for data in stored(folder):
        if data["state"] != SOLVED or not data["conclusion"]:
            continue
        theirs = set(re.findall(r"\w{4,}", data["symptom"].lower()))
        overlap = len(words & theirs) / max(len(words | theirs), 1)
        score = (2 if key and key == message_key(data["message"]) else 0) + overlap
        if score >= 0.4:
            scored.append((score, data))
    out = []
    for score, data in sorted(scored, key=lambda s: -s[0])[:limit]:
        reads = {s.get("evidence") for s in data["conclusion"]["because"]}
        fix = data["fix"] or {}
        out.append({"case": data["id"], "symptom": data["symptom"], "message": message_key(data["message"]),
                    "cause": data["conclusion"]["cause"], "fix": fix.get("summary", ""),
                    "look_first_at": [f"{e['source']} ({filter_text(e['filters'])})" for e in data["evidence"]
                                      if e["id"] in reads and e["filters"]],
                    **({"how_it_was_fixed": fix["done"]} if fix.get("done") else {})})
    return out
