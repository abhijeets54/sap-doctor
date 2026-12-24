"""What was changed, when and by whom. Something that worked before and fails now often has its reason here."""
from __future__ import annotations

from .errors import NO_FURTHER, DoctorError, Refused
from .values import to_date

STATUS = {"D": "open", "L": "open", "O": "being released", "R": "released", "N": "released"}
KIND = {"I": "added", "U": "changed", "D": "deleted", "E": "deleted", "J": "added"}
DETAILS = 5                                             # change documents that are read with their fields


def _period(first: str, last: str):
    return first if first == last else {"from": first, "to": last}


def _day(text: str) -> str:
    return to_date(text).isoformat()


def settings(reader, first: str, last: str, table: str, user: str, not_checked: list) -> dict:
    """Customizing: transport requests changed in the period, and the entries of one table in them."""
    flt = {"AS4DATE": _period(first, last), **({"AS4USER": user} if user else {})}
    found = reader.read("E070", flt, ["TRKORR", "TRFUNCTION", "TRSTATUS", "AS4USER", "AS4DATE", "AS4TIME", "STRKORR"])
    requests = {r["TRKORR"].strip(): r for r in found.rows}
    out = {}
    if requests:
        span = {"from": min(requests), "to": max(requests)} if len(requests) > 1 else min(requests)
        if table:
            keys = reader.read("E071K", {"OBJNAME": table, "TRKORR": span}, ["TRKORR", "MASTERNAME", "TABKEY"])
            requests = {k: requests[k] for k in dict.fromkeys(r["TRKORR"].strip() for r in keys.rows) if k in requests}
            out["entries"] = [{"request": r["TRKORR"].strip(), "view": r["MASTERNAME"].strip(), "key": r["TABKEY"].strip()}
                              for r in keys.rows if r["TRKORR"].strip() in requests][:60]
            out["evidence_entries"] = keys.evidence
        texts = reader.read("E07T", {"TRKORR": span}, ["TRKORR", "AS4TEXT"]).rows if requests else []
        names = {r["TRKORR"].strip(): r["AS4TEXT"].strip() for r in texts}
        out["requests"] = [{"request": k, "text": names.get(k, ""), "changed": f"{_day(r['AS4DATE'])} {r['AS4TIME']}",
                            "user": r["AS4USER"], "status": STATUS.get(r["TRSTATUS"].strip(), r["TRSTATUS"]),
                            **({"part_of": r["STRKORR"].strip()} if r["STRKORR"].strip() else {})}
                           for k, r in sorted(requests.items(), key=lambda i: (_day(i[1]["AS4DATE"]), i[1]["AS4TIME"]),
                                              reverse=True)][:40]
    out.setdefault("requests", [])
    if found.truncated:
        not_checked.append({"what": "older transport requests", "reason": "the list is longer than one read returns"})
    return out


def table_log(reader, first: str, last: str, table: str) -> list[dict]:
    rows = reader.read("DBTABLOG", {"TABNAME": table, "LOGDATE": _period(first, last)},
                       ["LOGDATE", "LOGTIME", "USERNAME", "TCODE", "OPTYPE", "LOGKEY"]).rows
    return [{"when": f"{_day(r['LOGDATE'])} {r['LOGTIME']}", "user": r["USERNAME"], "transaction": r["TCODE"],
             "change": KIND.get(r["OPTYPE"].strip(), r["OPTYPE"]), "key": r["LOGKEY"].strip()} for r in rows][:60]


def documents(reader, first: str, last: str, object_class: str, object_id: str, user: str) -> list[dict]:
    """Change documents: master data and documents, field by field, for the newest changes."""
    base = {"UDATE": _period(first, last), **({"OBJECTCLAS": object_class} if object_class else {}),
            **({"USERNAME": user} if user else {})}
    ids = [object_id]
    if object_id.isdigit():                              # SAP stores most numbers with leading zeros here
        ids = [object_id.zfill(10), object_id.zfill(18)] if len(object_id) < 10 else [object_id, object_id.zfill(18)]
    heads: list[dict] = []
    for one in ids:
        heads = reader.read("CDHDR", {**base, **({"OBJECTID": one} if one else {})},
                            ["OBJECTCLAS", "OBJECTID", "CHANGENR", "USERNAME", "UDATE", "UTIME", "TCODE"]).rows
        if heads:
            break
    heads.sort(key=lambda r: (_day(r["UDATE"]), r["UTIME"]), reverse=True)
    out = []
    for n, r in enumerate(heads[:30]):
        change = {"when": f"{_day(r['UDATE'])} {r['UTIME']}", "user": r["USERNAME"], "transaction": r["TCODE"],
                  "object": f"{r['OBJECTCLAS']} {r['OBJECTID'].strip()}"}
        if n < DETAILS:
            rows = reader.read("CDPOS", {"OBJECTCLAS": r["OBJECTCLAS"], "OBJECTID": r["OBJECTID"].strip(),
                                         "CHANGENR": r["CHANGENR"]},
                               ["TABNAME", "TABKEY", "FNAME", "CHNGIND", "VALUE_OLD", "VALUE_NEW"]).rows
            change["fields"] = [{"table": p["TABNAME"], "key": p["TABKEY"].strip(), "field": p["FNAME"],
                                 "change": KIND.get(p["CHNGIND"].strip(), p["CHNGIND"]),
                                 "old": p["VALUE_OLD"].strip(), "new": p["VALUE_NEW"].strip()} for p in rows][:40]
        out.append(change)
    return out


def scan(reader, first: str, last: str, table: str = "", object_class: str = "", object_id: str = "",
         user: str = "") -> dict:
    table, object_class, user = table.strip().upper(), object_class.strip().upper(), user.strip().upper()
    if not (table or object_class or user):
        raise Refused("WHAT_CHANGED", "Name a customizing table, or an object class with its number, or a user.")
    out: dict = {"from": first, "to": last}
    not_checked: list[dict] = []

    def attempt(what: str, action):
        try:
            return action()
        except DoctorError as exc:
            if exc.code in NO_FURTHER:
                raise
            not_checked.append({"what": what, "reason": str(exc)})

    if table or user:
        out.update(attempt("transport requests", lambda: settings(reader, first, last, table, user, not_checked)) or {})
    if table:
        out["table_log"] = attempt("table log", lambda: table_log(reader, first, last, table)) or []
    if object_class or user:
        out["documents"] = attempt("change documents", lambda: documents(reader, first, last, object_class,
                                                                         object_id.strip(), user)) or []
    limits = ["A request counts from its last change, so an entry can also sit in a request with an earlier date."]
    if table and not out.get("table_log"):
        limits.append("The table log is only written when the system has it switched on, so an empty log proves nothing.")
    return {**out, "not_checked": not_checked, "limits": limits if table or user else []}
