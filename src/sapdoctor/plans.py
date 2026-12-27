"""A fix as a plan: the exact entries, values and buttons, checked against SAP before the user sees it.

Nothing here changes anything. fixes.py carries a plan out, and only after the user approved it.
"""
from __future__ import annotations

import json
import re

from .cases import NOT_FOUND, Case, agrees
from .errors import ReadFailed, Refused
from .screens import tail
from .sources import checked
from .tables import VALUE, check_request, filter_text

TRANSPORT = re.compile(r"^[A-Z0-9]{3}K[A-Z0-9]\d{5}$")
CUSTOMIZING, OWN_DATA = {"C", "G", "E"}, {"A"}          # delivery classes: settings, and master or document data
AMOUNTS = {"CURR", "QUAN", "DEC", "FLTP", "D16D", "D34D", "D16R", "D34R"}
ACCOUNTS = {"SKA1", "SKB1"}
USER = "user"
MOST_ENTRIES, MOST_VALUES, MOST_SAVES = 10, 25, 10

# Transactions that are never used for a fix, approved or not: programs, direct table edits, the system itself.
NEVER = re.compile(
    r"^(SE(0[36]|1[1-9]|2\d|3\d|4\d|5\d|7\d|8\d|9\d).*|SA3[89]|START_REPORT|SMOD|CMOD|SPAU|SPDD|SNOTE|SAINT|SPAM|SGEN|"
    r"SEGW|SICF|SOAMANAGER|/IWFND/MAINT_SERVICE|LSMW|SHDB|SECATT|SCAT|SQVI|SQ0\d|"
    r"SM(01|02|04|18|19|20|28|49|5[0-79]|6\d)|RZ\d\d.*|STMS.*|SCC.*|SCU.*|STRUST.*|SECSTORE|SSF.*|DB\w*|ST\d\d\w*|AL\d\d|"
    r"SPRO|SARA|SARI|TAANA|OS\d\d|SMLT|SPAD|SP12)$")
CLOSED = (("users_and_roles", re.compile(r"^(SU\d\w*|SUIM|SUGR|SUPC|SUPO|PFCG\w*|OPF0)$")),
          ("transport_release", re.compile(r"^SE(01|09|10)$")),
          ("hr_data", re.compile(r"^(PA|PB|PC|PE|PO|PP|PQ|PT|PU)\d\d\w*$")))
VIEW_EDITORS = {"SM30", "SM31", "SM34"}


def is_users_choice(field: dict) -> bool:
    """Prices, amounts, quantities, rates and G/L accounts are business decisions. SAP Doctor never fills them in."""
    return field["type"] in AMOUNTS or field["check_table"] in ACCOUNTS or field["domain"] == "SAKNR"


def typable(name: str, value) -> str:
    """A value to type. Unlike a filter it may hold signs such as +, which means "all" in some settings."""
    text = str(value if value is not None else "").strip()
    if not re.fullmatch(r"[^\x00-\x1f]{0,132}", text):
        raise Refused("BAD_VALUE", f"{name}: this value cannot be typed into SAP.")
    return text


def key_text(e: dict) -> str:
    return " ".join(f"{k}={v or 'blank'}" for k, v in e["key"].items())


def describe(e: dict) -> str:
    if e["action"] == "delete":
        return f"Delete from {e['table']}: {key_text(e)}"
    if e["action"] == "add":
        return f"Add to {e['table']}: {key_text(e)}" + "".join(f", {f} = {v or 'blank'}" for f, v in e["values"].items())
    return f"Change in {e['table']} ({key_text(e)}): " + ", ".join(
        f"{f} from {e['before'][f] or 'blank'} to {v or 'blank'}" for f, v in e["values"].items())


class Planner:
    def __init__(self, sap, reader, case: Case):
        self.sap, self.reader, self.case = sap, reader, case

    # -- the whole plan -------------------------------------------------------------
    def by_hand(self, what: str, steps: list[str], retest: str, who: str, sources: list[dict], no_sources: str) -> dict:
        looked_up = self._ready(what, retest, sources, no_sources)
        if not steps:
            raise Refused("STEPS_REQUIRED", "Give the steps the person has to do, one by one.")
        return self._keep({"id": self._number(), "kind": "by_hand", "summary": what.strip(), "who": who.strip() or "you",
                           "steps": steps, "retest": retest.strip(), "entries": [], "expect": [], **looked_up})

    def for_sap(self, what: str, retest: str, undo: str, transactions: list[str], entries: list[dict], other_values: list[dict],
                buttons: list[dict], saves: int | None, transport: str, expect: list[dict], steps: list[str],
                sources: list[dict], no_sources: str) -> dict:
        looked_up = self._ready(what, retest, sources, no_sources)
        if not undo.strip():
            raise Refused("UNDO_REQUIRED", "Say how the user gets back to today's state, or that it cannot be undone.")
        client = self.client()
        codes = [self.transaction(t) for t in transactions]
        if not codes:
            raise Refused("NOTHING_PROPOSED", "Name the transaction, for example OB52.")
        if len(entries) > MOST_ENTRIES or len(other_values) > MOST_VALUES:
            raise Refused("TOO_MUCH", f"One fix has at most {MOST_ENTRIES} entries and {MOST_VALUES} other values. Split it.")
        if set(codes) & VIEW_EDITORS and not entries:
            raise Refused("ENTRIES_REQUIRED", "For a table view, name the table entries that change.")
        checked = [self._entry(n, e) for n, e in enumerate(entries, 1)]
        if any(e["customizing"] for e in checked):
            if client["changes"] == "2":
                raise Refused("CLIENT_CLOSED", f"{self.sap.system} does not allow changes to settings. They are made in the "
                                               "development system and transported.")
            if not transport.strip() and client["changes"] in ("1", "?"):
                raise Refused("TRANSPORT_REQUIRED", "This changes settings. Ask the user which transport request to use.")
        plan = {"id": self._number(), "kind": "sap_doctor", "system": self.sap.system, "user": self.sap.user,
                "client": client["text"], "summary": what.strip(), "undo": undo.strip(), "retest": retest.strip(),
                "transactions": codes, "entries": checked, "other_values": [], "buttons": [], "transport": "",
                "saves": min(saves if saves is not None else max(1, len(checked)), MOST_SAVES), "steps": steps,
                "expect": [self._expected(n, e) for n, e in enumerate(expect, 1)], **looked_up}
        self.add(plan, other_values, buttons, transport)
        deletions = sum(e["action"] == "delete" for e in checked)
        if deletions and not any(b["label"].casefold() == "delete" for b in plan["buttons"]):
            plan["buttons"].append({"label": "Delete", "times": deletions, "when": ""})
        if not checked and not plan["expect"]:
            raise Refused("EXPECT_REQUIRED", "Say in 'expect' which row will show that it worked, for example VBRK with VBELN, "
                                             "field RFBSK, is C.")
        return self._keep(plan)

    def add(self, plan: dict, other_values: list[dict], buttons: list[dict], transport: str = "") -> None:
        """Values, buttons and the transport request, in the first plan or in an extension of it."""
        for v in other_values:
            value, field = typable("other value", v.get("value")), str(v.get("field") or "").strip().upper()
            why, source = str(v.get("why") or "").strip(), str(v.get("source") or "").strip()
            if not why:
                raise Refused("BAD_VALUE", f"Say in 'why' what the value '{value}' is.")
            if len(value) < 2 and not field:
                raise Refused("BAD_VALUE", f"Name the field for the value '{value or 'blank'}', because it is so short.")
            if source and source.lower() != USER and self.case.find(source) is None:
                raise Refused("NO_SOURCE", f"There is no evidence {source} in this case. Give 'user', an evidence id, or nothing.")
            plan["other_values"].append({"value": self.reader.typed(value), "field": field, "why": why, "source": source})
        for b in buttons:
            label, times = str(b.get("label") or "").strip(), int(b.get("times") or 1)
            if not label or not 0 < times <= 20:
                raise Refused("BAD_BUTTON", "Name each button with its label, and how often it is pressed (1 to 20).")
            plan["buttons"].append({"label": label, "times": times, "when": str(b.get("when") or "").strip()})
        transport = transport.strip().upper()
        if transport:
            if not TRANSPORT.match(transport):
                raise Refused("BAD_TRANSPORT", f"'{transport}' is not a transport request such as S4DK900123.")
            plan["transport"] = transport

    def transaction(self, code: str) -> str:
        code = str(code).strip().upper().removeprefix("/N")
        if not re.fullmatch(r"[A-Z0-9_/-]{2,20}", code):
            raise Refused("BAD_TRANSACTION", f"'{code}' is not a transaction code.")
        if NEVER.match(code):
            raise Refused("TRANSACTION_NOT_ALLOWED", f"SAP Doctor never uses {code} for a fix. Name the transaction of the setting "
                                                     "or document itself, or propose the steps by_hand.")
        for extra, pattern in CLOSED:
            if pattern.match(code) and extra not in self.sap.settings.extras:
                raise Refused("TRANSACTION_NOT_ALLOWED", f"{code} is closed unless the user sets {extra} = true in "
                                                         f"{self.sap.settings.file}. Otherwise propose the steps by_hand.")
        return code

    def client(self) -> dict:
        """May this client be changed at all? Productive clients need the user's own setting."""
        settings, system = self.sap.settings, self.sap.system
        if not system:
            self.sap.choose()
            system = self.sap.system
        if system not in settings.change_systems:
            raise Refused("SYSTEM_NOT_OPEN", f"Fixes are not allowed in {system}. The user can add \"{system}\" under [fixes] in "
                                             f"{settings.file}, or do the steps by hand.")
        try:
            rows = self.reader.read("T000", {"MANDT": system.split("/")[1]}, ["CCCATEGORY", "CCCORACTIV"]).rows
        except (ReadFailed, Refused) as exc:
            if exc.code not in ("NOT_AUTHORIZED", "READ_FAILED", "TABLE_NOT_SHOWN", "NO_SUCH_FIELD", "FILTER_LOCKED"):
                raise
            rows = []
        if not rows:
            return {"changes": "?", "text": "SAP Doctor could not see whether this client is productive"}
        kind = rows[0]["CCCATEGORY"].strip()
        if kind == "P" and "production" not in settings.extras:
            raise Refused("PRODUCTION", f"{system} is a productive client. The user can allow fixes there with production = true "
                                        f"in {settings.file}, or do the steps by hand.")
        names = {"P": "PRODUCTIVE client", "T": "test client", "C": "customizing client", "D": "demo client",
                 "E": "training client", "S": "SAP reference client"}
        return {"changes": rows[0]["CCCORACTIV"].strip(), "text": names.get(kind, "client of unknown kind")}

    def _ready(self, what: str, retest: str, sources: list[dict], no_sources: str) -> dict:
        conclusion = self.case.data["conclusion"]
        if not conclusion or conclusion["verdict"] == NOT_FOUND:
            raise Refused("NO_CAUSE", "Conclude first. A fix needs a cause that is proven, or at least likely.")
        if not what.strip() or not retest.strip():
            raise Refused("RETEST_REQUIRED", "Say what the fix does, and which step the user repeats to test it.")
        return checked(sources, no_sources, self.sap.settings.look_up)

    def _number(self) -> str:
        self.case.data["plans"] = self.case.data.get("plans", 0) + 1
        return f"{self.case.id}-{self.case.data['plans']}"

    def _keep(self, plan: dict) -> dict:
        self.case.update(state="fix_proposed", fix=plan)
        return plan

    # -- one entry --------------------------------------------------------------------
    def _entry(self, n: int, entry: dict) -> dict:
        action, table = str(entry.get("action", "")).lower(), str(entry.get("table", "")).strip().upper()
        if action not in ("add", "change", "delete"):
            raise Refused("BAD_ENTRY", f"Entry {n}: the action is add, change or delete.")
        check_request(table, {"X": "X"}, None, self.sap.settings.blocked_tables, "hr_data" in self.sap.settings.extras)
        about = self.reader.about(table)
        if about["kind"] not in ("TRANSP", "POOL", "CLUSTER"):
            raise Refused("NOT_A_TABLE", f"Entry {n}: {table} is a {about['kind'].lower()}. Name the table behind it.")
        if not about["per_client"]:
            raise Refused("ALL_CLIENTS", f"Entry {n}: {table} is the same for all clients of the system, so a change would affect "
                                         "everyone. Propose it by_hand for the system administrator.")
        if about["delivery_class"] not in CUSTOMIZING | OWN_DATA and table != "NRIV":
            raise Refused("SYSTEM_TABLE", f"Entry {n}: {table} belongs to SAP's own system tables. It is not changed.")
        fields = {f["name"]: f for f in self.reader.fields(table)}
        key = self._values(n, table, entry.get("key"), fields)
        values = self._values(n, table, entry.get("values"), fields)
        needed = [f["name"] for f in fields.values() if f["key"] and f["type"] != "CLNT"]
        wrong = [f"{f} is missing (give it, even if blank)" for f in needed if f not in key] + \
                [f"{f} is not a key field" for f in key if f not in needed] + \
                [f"{f} is a key field, not a value" for f in values if fields[f]["key"]]
        if action == "delete" and values:
            wrong.append("a deletion has only a key")
        if wrong or not values and action == "change":
            raise Refused("BAD_ENTRY", f"Entry {n}, {table}: {'; '.join(wrong) or 'no value to change'}.")
        sources = {str(k).strip().upper(): str(v).strip() for k, v in (entry.get("sources") or {}).items()}
        for name, value in values.items():
            self._source(n, name, value, fields[name], sources.get(name, ""))
        before = self._before(n, action, table, key, values, fields)
        return {"action": action, "table": table, "key": key, "values": values, "before": before,
                "sources": {f: sources.get(f, "") for f in values if values[f]}, "customizing": about["delivery_class"] in CUSTOMIZING,
                "names": {f: fields[f]["text"] or f for f in [*key, *values]}}

    def _values(self, n: int, table: str, given: dict | None, fields: dict) -> dict[str, str]:
        out = {}
        for name, value in (given or {}).items():
            name = str(name).strip().upper()
            if name not in fields:
                raise Refused("BAD_ENTRY", f"Entry {n}: {table} has no field {name}.")
            text = typable(name, value)
            out[name] = text = self.reader.typed_amount(text) if text and fields[name]["type"] in AMOUNTS else self.reader.typed(text)
            length = int(fields[name]["length"] or 0)
            if fields[name]["type"] == "CHAR" and len(text) > length:
                raise Refused("BAD_ENTRY", f"Entry {n}: '{text}' is longer than {name} allows ({length}).")
        return out

    def _source(self, n: int, name: str, value: str, field: dict, source: str) -> None:
        if source.lower() == USER:
            return
        if is_users_choice(field):
            raise Refused("USER_DECIDES", f"Entry {n}: {name} ({field['text']}) is a price, amount, quantity or G/L account. Ask the "
                                          "user for it and give 'user' as its source.")
        if not value:
            return                                   # nothing to look up: the user sees the old value and that it goes away
        ev = self.case.find(source)
        if ev is None:
            raise Refused("NO_SOURCE", f"Entry {n}: say where the value of {name} comes from: 'user' if the user gave it, or the "
                                       "evidence id that shows it.")
        if not any(agrees(shown or "", value) for row in ev["rows"] for shown in row.values()) and \
                value.casefold() not in ev["text"].casefold():
            raise Refused("NO_SOURCE", f"Entry {n}: {ev['id']} does not show the value '{value}' for {name}.")

    def matching(self, table: str, key: dict, more: list[str]) -> list[dict]:
        filters = {k: v for k, v in key.items() if VALUE.match(v)}       # the rest is compared below
        if not filters:
            raise Refused("BAD_ENTRY", f"{table}: at least one key field needs a value.")
        rows = self.reader.read(table, filters, list(dict.fromkeys([*key, *more])))
        if rows.truncated:
            raise Refused("TOO_MANY_ROWS", f"{table}: too many entries share this key to check it.")
        return [r for r in rows.rows if all(agrees(r[k], v) for k, v in key.items())]

    def _before(self, n: int, action: str, table: str, key: dict, values: dict, fields: dict) -> dict:
        whole = [f for f in fields if fields[f]["type"] != "CLNT"][:38]
        rows = self.matching(table, key, whole if action == "delete" else list(values))
        if action == "add":
            if rows:
                raise Refused("ENTRY_EXISTS", f"Entry {n}: {table} already has this entry: {json.dumps(rows[0])}. Propose a change "
                                              "instead, or look again at the cause.")
            return {}
        if len(rows) != 1:
            raise Refused("ENTRY_NOT_FOUND", f"Entry {n}: {table} has {len(rows)} entries with this key, not one.")
        if action == "delete":                                   # kept, so that the entry can be entered again
            return {f: v.strip() for f, v in rows[0].items() if f not in key and v.strip()}
        before = {f: rows[0][f].strip() for f in values}
        if all(agrees(before[f], v) for f, v in values.items()):
            raise Refused("NOTHING_TO_CHANGE", f"Entry {n}: {table} already shows these values, so they cannot be the cause.")
        return before

    # -- afterwards ---------------------------------------------------------------------
    def _expected(self, n: int, e: dict) -> dict:
        table, where = check_request(str(e.get("table", "")), e.get("where") or {}, [str(e.get("field", "")).strip().upper()])
        if "is" not in e:
            raise Refused("EXPECT_REQUIRED", f"expect {n}: say what the field is afterwards.")
        return {"table": table, "where": where, "field": str(e["field"]).strip().upper(), "is": str(e["is"]).strip()}

    def moved(self, plan: dict) -> list[str]:
        """Entries that changed in SAP since the plan was written."""
        changed = []
        for e in plan["entries"]:
            rows = self.matching(e["table"], e["key"], list(e["before"]))
            now = {f: rows[0][f].strip() for f in e["before"]} if len(rows) == 1 else {}
            if (e["action"] == "add" and rows) or (e["action"] != "add" and (len(rows) != 1 or now != e["before"])):
                changed.append(f"{e['table']} {key_text(e)}: {now or f'{len(rows)} entries'}")
        return changed

    def verify(self, plan: dict) -> dict:
        """Is the change in SAP, and is the cause gone? Everything is read again; nothing is taken from the first reading."""
        out: dict = {}
        results = []
        for e in plan["entries"]:
            rows = self.matching(e["table"], e["key"], list(e["values"]))
            now = {f: rows[0][f].strip() for f in e["values"]} if len(rows) == 1 else {}
            done = not rows if e["action"] == "delete" else \
                len(rows) == 1 and all(agrees(now[f], v) for f, v in e["values"].items())
            results.append({"entry": describe(e), "in_sap": done, **({"now": now} if now and not done else {})})
        for e in plan["expect"]:
            rows = self.reader.read(e["table"], e["where"], [e["field"]]).rows
            now = sorted({r[e["field"]].strip() for r in rows})
            results.append({"entry": f"{e['table']} ({filter_text(e['where'])}): {e['field']} is {e['is'] or 'blank'}",
                            "in_sap": bool(rows) and all(agrees(v, e["is"]) for v in now), "now": ", ".join(v or "blank" for v in now) or "no row"})
        if results:
            out["entries"] = results
        for part, name in (("because", "cause"), ("symptom", "error")):
            checks = [self._again(s) for s in self.case.data["conclusion"][part]]
            known = [c["still_true"] for c in checks if c["still_true"] is not None]
            out[name] = checks
            out[f"{name}_gone"] = not all(known) if known else None
        return out

    def _again(self, statement: dict) -> dict:
        ev = self.case.find(statement.get("evidence"))
        if ev is None or ev["kind"] == "screen" or not {"no_row", "is", "is_not", "where"} & set(statement):
            return {"statement": self.case.say(statement), "still_true": None, "note": "seen once, cannot be read again"}
        rows = self.reader.read(ev["source"], ev["filters"], ev["fields"])
        return {"statement": self.case.say(statement), "evidence": rows.evidence,
                "still_true": not self.case.problem(statement, rows.rows, not rows.truncated)}


def own_fields(plan: dict) -> dict[str, set[str]]:
    """Field name -> the values that the entries of the plan put there."""
    out: dict[str, set[str]] = {}
    for e in plan["entries"]:
        for name, value in {**e["key"], **e["values"]}.items():
            out.setdefault(tail(name), set()).add(value)
    return out
