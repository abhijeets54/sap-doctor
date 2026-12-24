"""Errors that already happened. SAP keeps most of them in ordinary tables, so one scan covers every module.

Each source is read on its own. One that cannot be read is reported as not checked; it never counts as "no errors".
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta

from .errors import NO_FURTHER, DoctorError
from .reader import HIT_LIMIT
from .values import nonzero, to_date

MOST_SHOWN = 40
VARIES = re.compile(r"\([0-9A-Z]{8}\)|\d{4,}|\b[0-9A-F]{20,}\b")       # job numbers have letters too
DAYS_BACK = 5                                      # how many days are read one by one if a list is too long
NUMBERED = {"dump", "job", "application_log"}      # the numbers in their texts differ every time, but it is the same error

IDOC_ERRORS = {"02": "could not be sent to the port", "04": "error in the EDI control data", "05": "translation error",
               "26": "syntax error, outbound", "29": "error in the ALE service", "51": "application document not posted",
               "52": "application document posted only in part", "56": "added with errors", "60": "syntax error, inbound",
               "61": "processing despite syntax error", "63": "error passing to the application",
               "65": "error in the ALE service, inbound"}
QUEUE_ERRORS = {"SYSFAIL", "CPICERR", "RETRY", "ARETRY", "ANORETRY", "VBERROR", "STOP", "SYSLOAD"}
NOT_POSTED = {"A": "blocked for posting", "B": "account determination error", "F": "pricing error",
              "G": "export data missing", "K": "no authorization", "I": "account determination error in the invoice list",
              "": "error in the accounting interface"}


def dump_parts(text: str) -> dict[str, str]:
    """The start of a dump is stored as tagged pieces: two letters, three digits of length, then the value."""
    parts, at = {}, 0
    while at + 5 <= len(text) and text[at:at + 2].isalnum() and text[at + 2:at + 5].isdigit():
        size = int(text[at + 2:at + 5])
        parts.setdefault(text[at:at + 2], text[at + 5:at + 5 + size].strip())
        at += 5 + size
    return {k: re.sub(r"={2,}\w*$", "", v) for k, v in parts.items()}             # CL_SOME_CLASS=======CP


def _dump(r: dict) -> dict:
    p = dump_parts(r["FLIST"])
    error = p.get("FC") or r["FLIST"][:40]
    where = f" in {p.get('AP') or p.get('AM')}" if p.get("AP") or p.get("AM") else ""
    return {"what": f"Short dump {error}{where}" + (f", line {p['AL']}" if p.get("AL") else ""),
            "exception": p.get("XC", ""), "transaction": p.get("TC", ""), "program": p.get("AP") or p.get("AM", "")}


def _update(r: dict) -> dict:
    return {"what": f"Update of {r['VBTCODE'] or r['VBREPORT']} was not completed (state {r['VBSTATE'] or r['VBRC']})",
            "transaction": r["VBTCODE"], "program": r["VBREPORT"]}


def _idoc(r: dict) -> dict | None:
    if r["STATUS"] not in IDOC_ERRORS:
        return None
    way = {"1": "outbound", "2": "inbound"}.get(r["DIRECT"], "")
    return {"what": f"IDoc {r['DOCNUM'].lstrip('0')} {r['MESTYP']} {way}: status {r['STATUS']}, "
                    f"{IDOC_ERRORS[r['STATUS']]}"}


def _queue(name: str, state: str, module: str, text: str) -> dict | None:
    if state.strip() not in QUEUE_ERRORS:
        return None
    return {"what": f"{name} stands on {state.strip()} at function {module}: {text.strip()}"}


def _confirmation(r: dict) -> dict:
    return {"what": f"Goods movement {r['BWART']} of material {r['MATNR'].lstrip('0')} for order "
                    f"{r['AUFNR'].lstrip('0')} failed in plant {r['WERKS']}",
            "message": {"class": r["MSGID"], "number": r["MSGNO"],
                        "variables": [r[f"MSGV{n}"] for n in range(1, 5) if r[f"MSGV{n}"].strip()]}}


def _invoice(r: dict) -> dict | None:
    if r["RFBSK"].strip() not in NOT_POSTED or r["FKSTO"].strip():
        return None
    return {"what": f"Billing document {r['VBELN'].lstrip('0')} ({r['FKART']}, {r['VKORG']}) has no accounting document: "
                    f"{NOT_POSTED[r['RFBSK'].strip()]}", "document": r["VBELN"].lstrip("0")}


@dataclass(frozen=True)
class Source:
    kind: str
    title: str
    table: str
    day: str                                       # the date field that limits the scan; "" if the table has none
    clock: str
    user: str
    fields: tuple[str, ...]
    incident: Callable[[dict], dict | None]
    fixed: dict = field(default_factory=dict)      # filters that never change
    client: str = ""                               # the client field, where it is not the first key field
    follow: str = ""                               # where the details are
    older: str = ""                                # the same rows in a system that does not show the first table


SOURCES = (
    Source("dump", "Short dumps", "SNAP_BEG", "DATUM", "UZEIT", "UNAME", ("DATUM", "UZEIT", "UNAME", "MANDT", "FLIST"),
           _dump, {"SEQNO": "000"}, "MANDT", "doctor_display ST22", "SNAP"),
    Source("update", "Failed updates", "VBHDR", "", "", "VBUSR",
           ("VBKEY", "VBUSR", "VBREPORT", "VBTCODE", "VBRC", "VBSTATE", "VBDATE"), _update, {}, "VBMANDT",
           "read VBERROR with the VBKEY"),
    Source("job", "Aborted background jobs", "TBTCO", "ENDDATE", "ENDTIME", "SDLUNAME",
           ("JOBNAME", "JOBCOUNT", "SDLUNAME", "ENDDATE", "ENDTIME", "AUTHCKMAN"),
           lambda r: {"what": f"Background job {r['JOBNAME']} ({r['JOBCOUNT']}) was cancelled"
                              + (f" in client {r['AUTHCKMAN']}" if r["AUTHCKMAN"].strip() else "")}, {"STATUS": "A"}, "",
           "read TBTCP for the program, doctor_display SM37 for the job log"),
    Source("application_log", "Application logs with errors", "BALHDR", "ALDATE", "ALTIME", "ALUSER",
           ("LOGNUMBER", "OBJECT", "SUBOBJECT", "EXTNUMBER", "ALDATE", "ALTIME", "ALUSER", "ALTCODE", "MSG_CNT_E"),
           lambda r: {"what": f"Application log {r['OBJECT']} {r['SUBOBJECT']} {r['EXTNUMBER']}: {r['MSG_CNT_E'].strip()} "
                              "error message(s)", "transaction": r["ALTCODE"]},
           {"MSG_CNT_E": {"from": "1", "to": "999999"}}, "", "doctor_display SLG1 with this object and date"),
    Source("idoc", "IDocs in error", "EDIDC", "UPDDAT", "UPDTIM", "",
           ("DOCNUM", "STATUS", "DIRECT", "MESTYP", "IDOCTP", "SNDPRN", "RCVPRN", "UPDDAT", "UPDTIM"), _idoc, {}, "",
           "read EDIDS with the DOCNUM for the message"),
    Source("queue", "Stuck outbound queues", "TRFCQOUT", "QRFCDATUM", "QRFCUZEIT", "QRFCUSER",
           ("QNAME", "DEST", "QSTATE", "QRFCUSER", "QRFCFNAM", "QRFCDATUM", "QRFCUZEIT", "ERRMESS"),
           lambda r: _queue(f"Outbound queue {r['QNAME']} to {r['DEST']}", r["QSTATE"], r["QRFCFNAM"], r["ERRMESS"])),
    Source("queue", "Stuck inbound queues", "TRFCQIN", "QRFCDATUM", "QRFCUZEIT", "QRFCUSER",
           ("QNAME", "QSTATE", "QRFCUSER", "QRFCFNAM", "QRFCDATUM", "QRFCUZEIT", "ERRMESS"),
           lambda r: _queue(f"Inbound queue {r['QNAME']}", r["QSTATE"], r["QRFCFNAM"], r["ERRMESS"])),
    Source("queue", "Failed remote calls", "ARFCSSTATE", "ARFCDATUM", "ARFCUZEIT", "ARFCUSER",
           ("ARFCDEST", "ARFCSTATE", "ARFCFNAM", "ARFCDATUM", "ARFCUZEIT", "ARFCUSER", "ARFCMSG"),
           lambda r: _queue(f"Remote call to {r['ARFCDEST']}", r["ARFCSTATE"], r["ARFCFNAM"], r["ARFCMSG"])),
    Source("batch_input", "Batch input sessions with errors", "APQI", "CREDATE", "CRETIME", "CREATOR",
           ("GROUPID", "PROGID", "QSTATE", "CREATOR", "CREDATE", "CRETIME"),
           lambda r: {"what": f"Batch input session {r['GROUPID']} has errors", "program": r["PROGID"]}
           if r["QSTATE"] == "E" else None, {}, "MANDANT"),
    Source("output", "Output that failed", "NAST", "DATVR", "UHRVR", "USNAM",
           ("KAPPL", "OBJKY", "KSCHL", "PARNR", "USNAM", "DATVR", "UHRVR", "CMFPNR"),
           lambda r: {"what": f"Output {r['KSCHL']} (application {r['KAPPL']}) for {r['OBJKY'].lstrip('0')} failed"},
           {"VSTAT": "2"}, "", "read CMFP with APLID=WFMC and NR=the CMFPNR"),
    Source("collective_run", "Delivery and billing runs with errors", "VBSK", "ERDAT", "UZEIT", "ERNAM",
           ("SAMMG", "SMART", "ERNAM", "ERDAT", "UZEIT", "VBNUM", "ERNUM"),
           lambda r: {"what": f"Collective run {r['SAMMG']} (type {r['SMART']}): {r['ERNUM'].strip()} error(s), "
                              f"{r['VBNUM'].strip()} document(s) created"} if nonzero(r["ERNUM"]) else None,
           follow="read VBFS with the SAMMG"),
    Source("billing", "Invoices without accounting document", "VBRK", "ERDAT", "ERZET", "ERNAM",
           ("VBELN", "FKART", "VKORG", "RFBSK", "FKSTO", "ERNAM", "ERDAT", "ERZET"), _invoice,
           follow="doctor_diagnose_billing with the number"),
    Source("production", "Goods movements that failed at confirmation", "AFFW", "ERSDA", "ERZET", "ERNAM",
           ("AUFNR", "MATNR", "WERKS", "LGORT", "BWART", "ERNAM", "ERSDA", "ERZET", "MSGID", "MSGNO", "MSGV1", "MSGV2",
            "MSGV3", "MSGV4"), _confirmation),
    Source("workflow", "Workflow items in error", "SWWWIHEAD", "WI_CD", "WI_CT", "",
           ("WI_ID", "WI_TYPE", "WI_TEXT", "WI_CD", "WI_CT"),
           lambda r: {"what": f"Workflow item {r['WI_ID'].lstrip('0')}: {r['WI_TEXT']}"}, {"WI_STAT": "ERROR"}, "",
           "read SWWLOGHIST with the WI_ID"),
)
KINDS = tuple(dict.fromkeys(s.kind for s in SOURCES))


def sortable(day: str, clock: str) -> str:
    try:
        return f"{to_date(day).isoformat()} {clock}"
    except DoctorError:
        return f"{day} {clock}"


def scan(reader, first: str, last: str, client: str, user: str = "", kinds: list[str] | None = None) -> dict:
    """All errors between two dates (2026-12-24), newest first, and what could not be checked. The same error is listed once."""
    incidents, checked, not_checked = [], [], []
    for source in SOURCES:
        if kinds and source.kind not in kinds:
            continue
        filters = dict(source.fixed)
        if source.day:
            filters[source.day] = first if first == last else {"from": first, "to": last}
        if source.client:
            filters[source.client] = client
        if user and source.user:
            filters[source.user] = user.upper()
        try:
            rows = _rows(reader, source, filters)
            covered = {}
            if rows.truncated and first != last and source.day:            # SAP cut the list anywhere, so the last days come first
                reads, since = _day_by_day(reader, source, filters, first, last)
                covered = {"read_from": since, "note": f"Too many entries for one list, so only {since} to {last} was read."
                                                       + (" Even there a day is incomplete." if any(r.truncated for r in reads) else "")}
            else:
                reads = [rows]
        except DoctorError as exc:
            if exc.code in NO_FURTHER:
                raise
            on_screen = {"instead": source.follow} if "doctor_display" in source.follow else {}
            not_checked.append({"what": source.title, "reason": str(exc), **on_screen})
            continue
        if user and not source.user:
            not_checked.append({"what": source.title, "reason": "it has no user, so errors of all users are listed"})
        hits = 0
        for rows, row in ((r, one) for r in reads for one in r.rows):
            found = source.incident(row)
            stamp = _stamp(row) if source.table == "VBHDR" else sortable(row[source.day], row[source.clock])
            if found is None or (source.table == "VBHDR" and not first <= stamp[:10] <= last):
                continue
            hits += 1
            incidents.append({"when": stamp, "kind": source.kind, "user": row.get(source.user, ""),
                              **{k: v for k, v in found.items() if v}, "evidence": rows.evidence,
                              **({"details": source.follow} if source.follow else {})})
        checked.append({"what": source.title, "table": rows.table, "errors": hits,
                        "complete": not covered and not rows.truncated, **covered})
    incidents.sort(key=lambda i: i["when"], reverse=True)
    return {"from": first, "to": last, "errors_found": len(incidents), "different_errors": len(different := once(incidents)),
            "errors": different[:MOST_SHOWN], "checked": checked, "not_checked": not_checked}


def _day_by_day(reader, source: Source, filters: dict, first: str, last: str) -> tuple[list, str]:
    """The newest days one by one, because a list that is too long is cut anywhere. Returns the reads and the oldest day read."""
    reads, day = [], date.fromisoformat(last)
    for _ in range(DAYS_BACK):
        reads.append(_rows(reader, source, {**filters, source.day: day.isoformat()}))
        if day.isoformat() == first:
            break
        day -= timedelta(days=1)
    return reads, (date.fromisoformat(last) - timedelta(days=len(reads) - 1)).isoformat()


def _rows(reader, source: Source, filters: dict):
    try:
        return reader.read(source.table, filters, list(source.fields), HIT_LIMIT)
    except DoctorError as exc:
        if exc.code != "TABLE_NOT_SHOWN" or not source.older:
            raise
        return reader.read(source.older, filters, list(source.fields), HIT_LIMIT)


def once(incidents: list[dict]) -> list[dict]:
    """The newest of every error, with how often it came. A job that fails every five minutes must not hide the others."""
    groups: dict[tuple, list[dict]] = {}
    for one in incidents:
        what = VARIES.sub("#", one["what"]) if one["kind"] in NUMBERED else one["what"]
        groups.setdefault((one["kind"], one["user"], what), []).append(one)
    return [{**same[0], **({"times": len(same), "first": same[-1]["when"]} if len(same) > 1 else {})} for same in groups.values()]


def _stamp(row: dict) -> str:
    digits = "".join(c for c in row.get("VBDATE", "") if c.isdigit())
    if len(digits) < 14:
        return row.get("VBDATE", "")
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]} {digits[8:10]}:{digits[10:12]}:{digits[12:14]}"
