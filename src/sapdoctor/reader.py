"""Rows of SAP tables, read through SE16N in a window of our own.

A read never answers "no rows" unless SAP said so: every doubt is an error with its reason.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from datetime import date

from .errors import ReadFailed, Refused
from .memory import Memory
from .sap import Sap
from .tables import check_request, filter_text, shown
from .values import DATE_FORMATS, ISO_DATE, amount, date_format, fits

HIT_LIMIT = 500            # the default of SE16N; more rows are not asked for
ALL_COLUMNS_ROWS = 10      # rows returned when every column is wanted
NO_RIGHT = re.compile(r"authori[sz]|berechtigung|autoriza|autoris", re.I)


@dataclass
class Rows:
    table: str
    filters: dict
    rows: list[dict[str, str]]
    truncated: bool = False          # True: more rows exist, so absence proves nothing
    evidence: str = ""               # the id in the open case, if there is one


class Reader:
    def __init__(self, sap: Sap, memory: Memory | None = None, note=None):
        self.sap, self.memory, self.note = sap, memory or Memory(), note or (lambda text: None)
        self.max_rows = sap.settings.max_rows

    # -- one read -------------------------------------------------------------
    def read(self, table: str, filters: dict, fields: list[str] | None = None, limit: int | None = None) -> Rows:
        own = self.sap.settings
        table, wanted = check_request(table, filters, fields, own.blocked_tables, "hr_data" in own.extras)
        wanted = {name: self.typed(value) for name, value in wanted.items()}
        self.note(f"reading {table} with {filter_text(wanted)}")
        return self._rows(table, wanted, fields, limit or (self.max_rows if fields else ALL_COLUMNS_ROWS))

    def _rows(self, table: str, wanted: dict, fields: list[str] | None, limit: int) -> Rows:
        limit = min(limit, HIT_LIMIT)
        blank = [name for name, value in wanted.items() if value == ""]     # SE16N reads an empty input as "any value"
        most = HIT_LIMIT if blank else limit
        given = [{"field": name, "low": value[0], "high": value[1]} if isinstance(value, tuple)
                 else {"field": name, "low": value, "high": ""} for name, value in wanted.items() if value != ""]
        columns = list(dict.fromkeys([*fields, *wanted])) if fields else None
        out = self.sap.ask("table", transaction=self.sap.settings.table_transaction, table=table, filters=given,
                           columns=columns, rows=most, hits=min(most + 1, HIT_LIMIT))
        bar = self.sap.checked(out["screen"])["status"]
        if out["problem"]:
            raise self._reason(table, out, bar)
        rows = [shown(dict(zip(out["columns"], cells))) for cells in out["cells"]]
        rest = {name: wanted[name] for name in out["locked"]}               # SE16N takes no filter on these, so we compare
        if any("*" in value for value in rest.values()):
            raise ReadFailed("FILTER_LOCKED", f"This system does not search in {', '.join(rest)} of {table}.")
        rows = [r for r in rows if all(fits(r.get(k, ""), v) for k, v in rest.items())]
        rows = [r for r in rows if not any((r.get(k) or "").strip() for k in blank)]
        cut = len(rows) > limit
        rows = rows[:limit]
        if fields:
            rows = [{k: r[k] for k in [*fields, *(n for n in [*rest, *blank] if n not in fields)]} for r in rows]
        return Rows(table, wanted, rows, cut or out["total"] > len(out["cells"]) or out["total"] >= out["limit"])

    def _reason(self, table: str, out: dict, bar: dict) -> Exception:
        """Why SAP gave no rows, as an error that says what to do."""
        problem, said = out["problem"], bar["text"]
        code = self.sap.settings.table_transaction
        if NO_RIGHT.search(said):
            return ReadFailed("NOT_AUTHORIZED", f"SAP says: {said}. The SAP user may not read {table} with {code}.")
        if problem == "NOT_OPEN":
            return ReadFailed("TABLES_NOT_OPEN", f"Transaction {code} did not open, so tables cannot be read. "
                                                 f"{'SAP says: ' + said if said else ''} The user needs it for display.")
        if problem == "POPUP":
            return ReadFailed("POPUP", f"{table}: SAP asked something: {out['screen']['windows'][-1]['title']}")
        if problem == "TABLE_NOT_SHOWN":
            return ReadFailed("TABLE_NOT_SHOWN", f"{code} does not show {table}{': ' + said if said else ', and SAP gave no reason'}.")
        if problem == "NO_SUCH_FIELD":
            return self._no_field(table, [f for f in out["missing"]], [n for n in out["fields"]])
        if problem == "FILTER_LOCKED":
            return Refused("FILTER_LOCKED", f"{code} does not accept a filter on {', '.join(out['locked'])} of {table}. Add a "
                                            "filter on another field; this one is then applied to the rows.")
        return ReadFailed("READ_FAILED", f"{table}: {said or 'SAP showed no list and gave no reason.'}")

    @staticmethod
    def _no_field(table: str, missing: list[str], names: list[str]) -> Refused:
        near = sorted({n for m in missing for n in difflib.get_close_matches(m, names, 4, 0.5)})
        listed = f"Similar fields: {', '.join(near)}." if near else f"Its first fields: {', '.join(names[:20])}."
        return Refused("NO_SUCH_FIELD", f"{table} has no field {', '.join(missing)}. {listed}")

    # -- values -----------------------------------------------------------------
    def settings(self) -> dict:
        """How this SAP user sees dates and amounts. A date typed in the wrong format could find the wrong rows."""
        if not self.sap.user:
            self.sap.choose()
        known = self.memory.users
        if self.sap.user not in known:
            try:
                rows = self._rows("USR01", {"BNAME": self.sap.user}, ["DATFM", "DCPFM"], 1).rows
            except ReadFailed as exc:
                if exc.code not in ("NOT_AUTHORIZED", "READ_FAILED", "TABLE_NOT_SHOWN"):
                    raise
                rows = []
            own = rows[0] if rows else {"DATFM": "", "DCPFM": ""}
            number = own["DATFM"].strip()
            form = DATE_FORMATS[int(number) - 1] if number in tuple("123456") else self._format_on_screen()
            known[self.sap.user] = {"date": form, "decimal": ("." if own["DCPFM"].strip() == "X" else ",") if rows else ""}
            self.memory.save()
        return known[self.sap.user]

    def _format_on_screen(self) -> str:
        rows = self._rows("DD02L", {"TABNAME": "T000", "AS4LOCAL": "A"}, ["AS4DATE"], 1).rows
        form = date_format(rows[0]["AS4DATE"]) if rows else ""
        if not form:
            raise ReadFailed("NO_DATE_FORMAT", "SAP Doctor could not find out how this SAP user writes dates. Search without "
                                               "a date.")
        return form

    def typed(self, value):
        """2026-12-24 becomes the date as this SAP user has to type it. Everything else stays as it is."""
        if isinstance(value, tuple):
            return tuple(self.typed(v) for v in value)
        return date.fromisoformat(value).strftime(self.settings()["date"]) if ISO_DATE.match(value) else value

    def typed_amount(self, value: str) -> str:
        """1200.50 becomes 1200,50 for a user with a decimal comma."""
        plain = amount(value, "." if re.fullmatch(r"-?\d+(\.\d+)?", value.strip()) else "")
        if not plain:
            raise Refused("BAD_VALUE", f"Write the amount '{value}' plainly, such as 1200.50.")
        if "." not in plain:
            return plain
        sign = self.settings()["decimal"]
        if not sign:
            raise Refused("BAD_VALUE", "SAP Doctor could not find out how this SAP user writes decimals. Ask the user to enter "
                                       "this amount.")
        return plain.replace(".", sign)

    # -- the dictionary -----------------------------------------------------------
    def fields(self, table: str) -> list[dict]:
        """Every field of a table as the ABAP Dictionary describes it."""
        table = table.strip().upper()
        if table not in self.memory.fields:
            fields = [{"name": r["FIELDNAME"].strip(), "key": bool(r["KEYFLAG"].strip()), "text": r.get("DDTEXT", "").strip(),
                       "type": r["DATATYPE"].strip(), "length": r["LENG"].strip().lstrip("0"), "domain": r["DOMNAME"].strip(),
                       "check_table": r["CHECKTABLE"].strip("* "), "at": int(r["POSITION"].strip() or 0)}
                      for r in self._dictionary(table) if not r["FIELDNAME"].startswith(".")]
            if not fields:
                raise Refused("NO_SUCH_TABLE", f"The ABAP Dictionary of this system has no active table or view {table}.")
            self.memory.fields[table] = sorted(fields, key=lambda f: f["at"])
            self.memory.save()
        return self.memory.fields[table]

    def _dictionary(self, table: str) -> list[dict]:
        wanted = ["FIELDNAME", "POSITION", "KEYFLAG", "CHECKTABLE", "DOMNAME", "DATATYPE", "LENG"]

        def every(source: str, filters: dict, fields: list[str]) -> list[dict]:
            found = self.read(source, filters, fields, HIT_LIMIT)
            if not found.truncated:
                return found.rows
            return [r for low in range(1, 1600, 400) for r in self.read(       # ACDOCA has more than 500 fields
                source, {**filters, "POSITION": {"from": f"{low:04d}", "to": f"{low + 399:04d}"}}, fields, HIT_LIMIT).rows]
        try:
            rows = every("DD03M", {"TABNAME": table, "DDLANGUAGE": "EN"}, [*wanted, "DDTEXT"])
        except (ReadFailed, Refused) as exc:
            if exc.code not in ("READ_FAILED", "TABLE_NOT_SHOWN", "NOT_AUTHORIZED", "NO_SUCH_FIELD", "FILTER_LOCKED"):
                raise
            rows = []                                    # the view with the texts is not usable here
        return rows or every("DD03L", {"TABNAME": table, "AS4LOCAL": "A"}, wanted)

    def about(self, table: str) -> dict:
        """What kind of table it is: per client or for all clients, and SAP's delivery class (C = customizing)."""
        table = table.strip().upper()
        if table not in self.memory.tables:
            rows = self.read("DD02L", {"TABNAME": table, "AS4LOCAL": "A"}, ["TABCLASS", "CLIDEP", "CONTFLAG"]).rows
            if not rows:
                raise Refused("NO_SUCH_TABLE", f"The ABAP Dictionary of this system has no active table or view {table}.")
            self.memory.tables[table] = {"kind": rows[0]["TABCLASS"].strip(), "per_client": bool(rows[0]["CLIDEP"].strip()),
                                         "delivery_class": rows[0]["CONTFLAG"].strip()}
            self.memory.save()
        return self.memory.tables[table]

    def key_fields(self, table: str) -> list[str]:
        """The fields of a condition table in the order of the table."""
        return [f["name"] for f in self.fields(table)]

    def find_messages(self, words: list[str], language: str = "EN") -> Rows:
        """Message texts that contain these words in this order. Good for ideas; no hit proves nothing."""
        if not words or any(not re.fullmatch(r"[^\W\d_]{2,20}", w) for w in words):
            raise Refused("BAD_VALUE", "Search message texts with one to four plain words.")
        self.note(f"searching message texts for {' '.join(words[:4])}")
        return self._rows("T100", {"SPRSL": language, "TEXT": "*" + "*".join(words[:4]) + "*"}, ["ARBGB", "MSGNR", "TEXT"], 200)
