"""Why did this billing document not reach accounting?

The order of checks is the one an SD consultant follows: posting status, FI document, billing type, priced lines without
a G/L account, then the account determination (VKOA) access by access.
"""
from __future__ import annotations

from ..errors import NO_FURTHER, DoctorError, ReadFailed
from ..report import FAULT, HEALTHY, NOT_APPLICABLE, UNKNOWN, Evidence, Report
from .common import Budget, guarded, nonzero, same, to_date

NAME = "billing_to_accounting"

# Domain RFBSK, texts of S/4HANA
STATUS = {
    "": "Error in Accounting Interface",
    "A": "Billing document blocked for forwarding to FI",
    "B": "Journal entry not created (account determination error)",
    "C": "Journal entry has been created",
    "D": "Billing document is not relevant for accounting",
    "E": "Billing document canceled",
    "F": "Journal entry not created (pricing error)",
    "G": "Journal entry not created (export data missing)",
    "H": "Posted via invoice list",
    "I": "Posted via invoice list (account determination error)",
    "K": "Journal entry not created (no authorization)",
}
NEXT_CHECK = {
    "": "Choose Release to accounting in VF02 and read the message it gives, then check the posting period and "
        "the number range for the FI document type.",
    "F": "Open the item conditions in VF03 and look for a missing or inactive mandatory condition.",
    "G": "Check the foreign trade data of the billing document in VF03.",
    "K": "Ask your security team to check the user's FI posting authorization (SU53 right after a new attempt).",
    "I": "Run the same diagnosis on the invoice list.",
}
VBRK_FIELDS = ["VBELN", "FKART", "VKORG", "VTWEG", "SPART", "FKDAT", "KNUMV", "BUKRS", "RFBSK", "KTGRD", "NETWR",
               "WAERK", "FKSTO", "BELNR", "KUNRG"]
VBRP_FIELDS = ["POSNR", "MATNR", "WERKS", "PSTYV", "KTGRM", "NETWR"]
PRICE_FIELDS = ["KPOSN", "STUNR", "KSCHL", "KOAID", "KWERT", "KVSL1", "SAKN1", "KSTAT", "KINAK"]
FIELD_TEXT = {"KTGRD": "customer account assignment group", "KTGRM": "material account assignment group",
              "KVSL1": "account key", "VKORG": "sales organization", "PSTYV": "item category",
              "KTOPL": "chart of accounts", "KSCHL": "condition type"}


def run(reader, billing_document: str, max_reads: int = 25) -> Report:
    return guarded(_run, reader, Report(NAME, billing_document), max_reads)


def _run(sap: Budget, rep: Report) -> Report:
    vbeln = rep.document
    vbrk, e_head = sap.read("VBRK", {"VBELN": vbeln}, VBRK_FIELDS)
    if not vbrk.rows:
        return rep.finish(UNKNOWN, "NOT_FOUND", f"Billing document {vbeln} does not exist in this client.",
                          "Check the number in VF03.")
    head = vbrk.rows[0]
    status = head["RFBSK"].strip()
    e_head.shows = f"posting status '{status}', net {head['NETWR']} {head['WAERK']}, sales org {head['VKORG']}"
    text = STATUS.get(status, "Status not known to SAP Doctor")
    rep.add("pass" if status in ("C", "D", "E", "H") else "fail", f"Posting status is {status or 'blank'}: {text}.",
            e_head.id)

    if head["FKSTO"].strip() or status == "E":
        return rep.finish(NOT_APPLICABLE, "CANCELLED", "The billing document is cancelled.")
    if status == "D":
        return rep.finish(NOT_APPLICABLE, "NOT_RELEVANT",
                          f"Billing type {head['FKART']} is not relevant for accounting.")
    if status == "H":
        return rep.finish(HEALTHY, "", "The document was posted through an invoice list.")
    if status == "C":
        return _confirm_posting(sap, rep, head, e_head)

    tvfk, e_type = sap.read("TVFK", {"FKART": head["FKART"]}, ["FKART", "KALSMC", "RFBFK", "BLART"])
    if not tvfk.rows:
        raise ReadFailed("NO_BILLING_TYPE", f"Billing type {head['FKART']} was not found in TVFK.")
    btype = tvfk.rows[0]
    e_type.shows = f"account determination procedure {btype['KALSMC'] or 'blank'}, posting block '{btype['RFBFK']}'"

    if status == "A":
        blocked = bool(btype["RFBFK"].strip())
        rep.add("note", f"Billing type {head['FKART']} has {'the' if blocked else 'no'} posting block set.", e_type.id)
        rep.finish(FAULT if blocked else UNKNOWN, "POSTING_BLOCK",
                   "The document waits for a manual release: the billing type has a posting block." if blocked else
                   "The document is blocked for FI, but its billing type no longer has a posting block.",
                   "" if blocked else "Try Release to accounting in VF02 and read the message.")
        if blocked:
            rep.proposed_fix = {"transaction": "VF02", "action": f"Release {vbeln} to accounting",
                                "decision": "Someone set this block on purpose: ask the billing team first"}
            rep.retest = _retest(head, vbeln)
        return rep
    if not status:
        return _interface_error(sap, rep, head, btype)
    if status != "B":
        return rep.finish(UNKNOWN, f"STATUS_{status or 'BLANK'}", f"SAP reports: {text}. This diagnosis has no deeper "
                          "checks for that status yet.", NEXT_CHECK.get(status, "Open the document in VF03."))
    return _account_determination(sap, rep, head, e_head, btype, e_type)


def _interface_error(sap: Budget, rep: Report, head: dict, btype: dict) -> Report:
    """Finance refused the document and SAP kept no reason. These are the usual ones that tables can show."""
    vbeln, company, payer = rep.document, head["BUKRS"], head["KUNRG"]
    rep.retest = _retest(head, vbeln)
    fix = {"then": f"Release {vbeln} to accounting in VF02"}

    account, e_account = sap.read("KNB1", {"KUNNR": payer, "BUKRS": company}, ["KUNNR", "BUKRS", "AKONT", "SPERR"])
    general, e_general = sap.read("KNA1", {"KUNNR": payer}, ["KUNNR", "SPERR"])
    if not account.rows:
        rep.add("fail", f"Payer {payer} has no data for company code {company}.", e_account.id)
        rep.proposed_fix = {**fix, "transaction": "BP", "object": f"Customer {payer}, company code {company}",
                            "decision": "Finance gives the reconciliation account"}
        return rep.finish(FAULT, "CUSTOMER_NOT_IN_COMPANY_CODE", f"Payer {payer} was never extended to company code {company}.")
    if account.rows[0]["SPERR"].strip() or any(r["SPERR"].strip() for r in general.rows):
        rep.add("fail", f"Payer {payer} is blocked for posting.", (e_account if account.rows[0]["SPERR"].strip() else e_general).id)
        rep.proposed_fix = {**fix, "transaction": "BP", "object": f"Customer {payer}", "field": "Posting block",
                            "decision": "Someone set this block on purpose: ask finance first"}
        return rep.finish(FAULT, "CUSTOMER_BLOCKED", f"Payer {payer} is blocked for posting in finance.")
    rep.add("pass", f"Payer {payer} exists in company code {company} and is not blocked.", e_account.id, e_general.id)

    kind = btype["BLART"].strip() or "RV"
    types, e_types = sap.read("T003", {"BLART": kind}, ["BLART", "NUMKR"])
    interval = types.rows[0]["NUMKR"].strip() if types.rows else ""
    if interval:
        numbers, e_numbers = sap.read("NRIV", {"OBJECT": "RF_BELEG", "SUBOBJECT": company, "NRRANGENR": interval},
                                      ["NRRANGENR", "TOYEAR", "TONUMBER", "NRLEVEL"])
        year = to_date(head["FKDAT"]).year
        # A fiscal year may end a year earlier or later than the calendar year, so only a clear gap counts.
        valid = [r for r in numbers.rows if int(r["TOYEAR"] or 0) >= year - 1]
        if not numbers.truncated and not valid:
            rep.add("fail", f"Document type {kind} uses number range {interval}, which company code {company} does not have for {year}.",
                    e_types.id, e_numbers.id)
            rep.proposed_fix = {**fix, "transaction": "FBN1", "object": f"Company code {company}, number range {interval}, {year}",
                                "decision": "Finance gives the interval"}
            return rep.finish(FAULT, "NO_NUMBER_RANGE", f"Number range {interval} for document type {kind} is missing in company code "
                                                        f"{company} for {year}.")
        rep.add("pass", f"Number range {interval} for document type {kind} exists in company code {company}.", e_types.id, e_numbers.id)
    rep.retest = []
    return rep.finish(UNKNOWN, "STATUS_BLANK", "Finance refused the document. The payer and the number range are not the reason today; it "
                      "may have been repaired since.", NEXT_CHECK[""])


def _confirm_posting(sap: Budget, rep: Report, head: dict, e_head: Evidence) -> Report:
    vbeln = head["VBELN"]
    if head["BELNR"].strip():
        flt = {"BUKRS": head["BUKRS"], "BELNR": head["BELNR"]}
    else:
        flt = {"BUKRS": head["BUKRS"], "BLART": "RV", "BUDAT": head["FKDAT"]}
    fi, e_fi = sap.read("BKPF", flt, ["BELNR", "GJAHR", "AWTYP", "AWKEY", "STBLG"])
    mine = [r for r in fi.rows if r["AWTYP"] == "VBRK" and same(r["AWKEY"], vbeln)]
    if not mine:
        rep.add("fail", "The status says posted, but no FI document pointing back to the invoice was found.",
                e_head.id, e_fi.id)
        return rep.finish(UNKNOWN, "FI_DOCUMENT_NOT_FOUND", "Status and FI documents do not match.",
                          "Open the accounting documents from VF03.")
    e_fi.shows = f"FI document {mine[0]['BELNR']}/{mine[0]['GJAHR']} belongs to {vbeln}"
    if all(r["STBLG"].strip() for r in mine):
        rep.add("note", f"FI document {mine[0]['BELNR']} was reversed with {mine[0]['STBLG']}.", e_fi.id)
        return rep.finish(UNKNOWN, "FI_REVERSED", "The invoice was posted, but its FI document was reversed later.",
                          "Ask FI why the document was reversed.")
    rep.add("pass", f"FI document {mine[0]['BELNR']} in {mine[0]['GJAHR']} points back to this invoice.", e_fi.id)
    return rep.finish(HEALTHY, "", f"The invoice reached accounting as FI document {mine[0]['BELNR']}.")


def _account_determination(sap: Budget, rep: Report, head: dict, e_head: Evidence, btype: dict,
                           e_type: Evidence) -> Report:
    vbeln, procedure = rep.document, btype["KALSMC"].strip()
    if not procedure:
        rep.add("fail", f"Billing type {head['FKART']} has no account determination procedure.", e_type.id)
        rep.proposed_fix = {"transaction": "VOFA", "object": f"Billing type {head['FKART']}",
                            "field": "Account determination procedure", "decision": "You choose the procedure"}
        rep.retest = _retest(head, vbeln)
        return rep.finish(FAULT, "NO_ACCOUNT_PROCEDURE",
                          f"Billing type {head['FKART']} has no account determination procedure, so SAP cannot find "
                          "any revenue account.")
    rep.add("pass", f"Billing type {head['FKART']} uses account determination procedure {procedure}.", e_type.id)

    # Which priced lines have no account?
    price, e_price = sap.read("PRCD_ELEMENTS", {"KNUMV": head["KNUMV"]}, PRICE_FIELDS)
    if price.truncated:
        raise ReadFailed("TRUNCATED", "The document has more condition lines than one read returns.")
    # Tax lines (class D) get their account from the FI tax settings, not from VKOA.
    active = [r for r in price.rows if not r["KSTAT"].strip() and not r["KINAK"].strip() and r["KOAID"] != "D"]
    open_lines = [r for r in active if nonzero(r["KWERT"]) and not r["SAKN1"].strip()]
    if not open_lines:
        rep.add("pass", "Every priced line with a value has a G/L account.", e_price.id)
        return rep.finish(UNKNOWN, "OTHER_ACCOUNT", "The revenue accounts are complete, so another account is missing "
                          "(tax, customer or cash clearing).",
                          "In VF03, open Environment, Account determination analysis, and look at the tax and "
                          "reconciliation account lines.")
    e_price.shows = "; ".join(f"item {r['KPOSN']} {r['KSCHL']} {r['KWERT']} key {r['KVSL1'] or 'blank'} "
                              "has no G/L account" for r in open_lines)
    rep.add("fail", f"{len(open_lines)} priced line(s) have a value but no G/L account.", e_price.id)

    no_key = [r for r in open_lines if not r["KVSL1"].strip()]
    if no_key:
        names = ", ".join(sorted({r["KSCHL"] for r in no_key}))
        rep.proposed_fix = {"transaction": "V/08", "object": "Pricing procedure of the document",
                            "field": f"Account key of condition type {names}", "decision": "You choose the account key",
                            "then": f"Update the conditions and release {vbeln} in VF02"}
        rep.retest = _retest(head, vbeln)
        return rep.finish(FAULT, "NO_ACCOUNT_KEY", f"Condition type {names} posts a value but has no account key in "
                          "the pricing procedure.")

    items, e_items = sap.read("VBRP", {"VBELN": vbeln}, VBRP_FIELDS)
    if items.truncated:
        raise ReadFailed("TRUNCATED", "The document has more items than one read returns.")
    company, e_comp = sap.read("T001", {"BUKRS": head["BUKRS"]}, ["BUKRS", "KTOPL"])
    if not company.rows:
        raise ReadFailed("NO_COMPANY_CODE", f"Company code {head['BUKRS']} was not found in T001.")
    chart = company.rows[0]["KTOPL"]
    e_comp.shows = f"chart of accounts {chart}"
    e_items.shows = "; ".join(f"item {i['POSNR']} material group {i['KTGRM'] or 'blank'}, category {i['PSTYV']}"
                              for i in items.rows)
    types, accesses = _access_sequence(sap, rep, procedure)

    wanted = []          # one entry per distinct key SAP had to look up
    for line in open_lines:
        item = next((i for i in items.rows if same(i["POSNR"], line["KPOSN"])), None)
        if item is None:
            raise ReadFailed("ITEM_NOT_FOUND", f"Condition item {line['KPOSN']} has no billing item.")
        key = {"KAPPL": "V", "KTOPL": chart, "VKORG": head["VKORG"], "VTWEG": head["VTWEG"], "SPART": head["SPART"],
               "FKART": head["FKART"], "KTGRD": head["KTGRD"], "KTGRM": item["KTGRM"], "PSTYV": item["PSTYV"],
               "WERKS": item["WERKS"], "MATNR": item["MATNR"], "KVSL1": line["KVSL1"]}
        if key not in wanted:
            wanted.append(key)

    tables = {}          # access table -> (rows, evidence, key fields)
    unchecked = []
    for name in accesses:
        try:
            rows, ev, keys = _read_access(sap, name, chart, head["VKORG"])
        except DoctorError as exc:
            if exc.code in {*NO_FURTHER, "WRONG_SYSTEM", "POPUP"}:
                raise
            unchecked.append(f"{name} ({exc})")
            continue
        if rows.truncated or any(k not in wanted[0] and k != "KSCHL" for k in keys):
            unchecked.append(f"{name} (incomplete list or a key field SAP Doctor does not know)")
            continue
        ev.shows = f"{len(rows.rows)} entries for sales org {head['VKORG']}" if rows.rows else \
                   f"no entry at all for sales org {head['VKORG']}"
        tables[name] = (rows, ev, keys)

    missing, found = [], []
    for key in wanted:
        hit = next(((n, r) for n, (rows, _, keys) in tables.items() for r in rows.rows
                    if r["KSCHL"] in types and r["SAKN1"].strip() and
                    all(same(r[k], key[k]) for k in keys if k != "KSCHL")), None)
        (found if hit else missing).append((key, hit))
    proof = [ev.id for _, ev, _ in tables.values()]
    if unchecked:
        rep.add("note", "Not checked: " + "; ".join(unchecked) + ".")
    if missing and unchecked:
        return rep.finish(UNKNOWN, "ACCESS_NOT_CHECKED", "No matching entry was found, but not every account "
                          "determination table could be checked.", "Open these tables in VKOA by hand.")
    if not missing:
        n, row = found[0][1]
        rep.add("note", f"VKOA table {n[1:]} now has a matching entry with account {row['SAKN1']}.", tables[n][1].id)
        rep.proposed_fix = {"transaction": "VF02", "action": f"Release {vbeln} to accounting"}
        rep.retest = _retest(head, vbeln)
        return rep.finish(FAULT, "RELEASE_PENDING", "The missing account entry exists by now, but the invoice was "
                          "billed before that and has not been released again.")

    keys_missing = sorted({k["KVSL1"] for k, _ in missing})
    rep.add("fail", f"None of the {len(tables)} account determination tables has an entry for sales organization "
                    f"{head['VKORG']}, chart {chart}, account key {', '.join(keys_missing)}.", *proof)

    blank = _blank_group(missing, tables, types)
    rep.retest = _retest(head, vbeln)
    if blank:
        fld, where = blank
        rep.add("fail", f"The {FIELD_TEXT[fld]} is blank, while VKOA has entries that need it.",
                e_items.id if fld == "KTGRM" else e_head.id)
        rep.proposed_fix = {"transaction": where, "field": FIELD_TEXT[fld],
                            "decision": "You choose the group", "then": f"Cancel {vbeln} in VF11 and bill again, so "
                                                                        "the invoice picks up the group"}
        return rep.finish(FAULT, "BLANK_ASSIGNMENT_GROUP", f"The {FIELD_TEXT[fld]} is blank on the invoice, so no "
                          "revenue account entry matches.")

    _compare(sap, rep, tables, chart, keys_missing[0], head["VKORG"])
    simplest = min(tables, key=lambda n: (("KVSL1" not in tables[n][2]), len(tables[n][2])))
    rep.proposed_fix = {
        "transaction": "VKOA", "table": simplest[1:],
        "new entry": f"application V, condition type {types[0]}, chart {chart}, sales org {head['VKORG']}, "
                     f"account key {', '.join(keys_missing)}",
        "G/L account": "You choose it; SAP Doctor never picks an account",
        "then": f"Release {vbeln} to accounting in VF02",
    }
    if simplest == "C005":
        rep.fix_data = {"kind": "vkoa_entry", "chart": chart, "condition_type": types[0], "sales_org": head["VKORG"],
                        "company_code": head["BUKRS"], "account_keys": keys_missing, "document": vbeln}
    _zero_value_warning(rep, active, keys_missing, tables, types, head)
    return rep.finish(FAULT, "NO_VKOA_ENTRY",
                      f"Revenue account determination (VKOA) has no entry for sales organization {head['VKORG']} with "
                      f"account key {', '.join(keys_missing)}, so SAP cannot find the revenue account and creates no "
                      "FI document.")


def _access_sequence(sap: Budget, rep: Report, procedure: str) -> tuple[list[str], list[str]]:
    """Condition types and tables SAP searches, in order."""
    base = {"KVEWE": "C", "KAPPL": "V"}
    steps, e_steps = sap.read("T683S", {**base, "KALSM": procedure}, ["STUNR", "ZAEHK", "KSCHL", "KOBED"])
    if not steps.rows:
        raise ReadFailed("EMPTY_PROCEDURE", f"Account determination procedure {procedure} has no steps.")
    defs, e_defs = sap.read("T685", base, ["KSCHL", "KOZGF"])
    sequence_of = {r["KSCHL"]: r["KOZGF"].strip() for r in defs.rows}
    always = [r["KSCHL"] for r in steps.rows if not r["KOBED"].strip()] or [r["KSCHL"] for r in steps.rows]
    sequences = list(dict.fromkeys(sequence_of.get(t, "") for t in always))
    if "" in sequences:
        raise ReadFailed("NO_ACCESS_SEQUENCE", f"A condition type of {procedure} has no access sequence.")
    types = always + [r["KSCHL"] for r in steps.rows
                      if r["KSCHL"] not in always and sequence_of.get(r["KSCHL"]) in sequences]
    skipped = [r["KSCHL"] for r in steps.rows if r["KSCHL"] not in types]
    accesses, ids = [], []
    for seq in sequences:
        acc, e_acc = sap.read("T682I", {**base, "KOZGF": seq}, ["KOZGF", "KOLNR", "KOTABNR"])
        ordered = sorted(acc.rows, key=lambda r: int(r["KOLNR"] or 0))
        accesses += [f"C{int(r['KOTABNR']):03d}" for r in ordered]
        e_acc.shows = "tables searched in order: " + ", ".join(r["KOTABNR"] for r in ordered)
        ids.append(e_acc.id)
    e_steps.shows = "condition types " + ", ".join(r["KSCHL"] for r in steps.rows)
    if not accesses:
        raise ReadFailed("EMPTY_ACCESS_SEQUENCE", f"The access sequence of {procedure} names no table.")
    rep.add("note", f"SAP searches {len(accesses)} VKOA tables in this order: {', '.join(a[1:] for a in accesses)}.",
            e_steps.id, e_defs.id, *ids)
    if skipped:
        rep.add("note", f"Condition types {', '.join(skipped)} run only under a special requirement and were not "
                        "searched.", e_steps.id)
    return types, list(dict.fromkeys(accesses))


def _read_access(sap: Budget, name: str, chart: str, vkorg: str):
    keys = sap.reader.key_fields(name)
    if "SAKN1" not in keys:
        raise ReadFailed("KEY_NOT_VISIBLE", "its key fields are not all visible")
    keys = [k for k in keys[:keys.index("SAKN1")] if k != "MANDT"]
    flt = {k: v for k, v in (("KTOPL", chart), ("VKORG", vkorg)) if k in keys}
    if not flt:
        raise ReadFailed("NO_FILTER", "it has neither chart of accounts nor sales organization in its key")
    rows, ev = sap.read(name, flt, keys + ["SAKN1"])
    return rows, ev, keys


def _blank_group(missing: list, tables: dict, types: list[str]) -> tuple[str, str] | None:
    """An entry that would match if only the assignment group were filled."""
    for fld, where in (("KTGRD", "BP (customer, sales area, billing)"), ("KTGRM", "MM02 (Sales: sales org. 2)")):
        for key, _ in missing:
            if key[fld].strip():
                continue
            for rows, _, keys in tables.values():
                if fld in keys and any(r["KSCHL"] in types and
                                       all(same(r[k], key[k]) for k in keys if k not in ("KSCHL", fld))
                                       for r in rows.rows):
                    return fld, where
    return None


def _compare(sap: Budget, rep: Report, tables: dict, chart: str, account_key: str, vkorg: str) -> None:
    """Does another sales organization have what this one lacks? Shown for comparison only."""
    names = [n for n, (_, _, keys) in tables.items() if {"KVSL1", "KTOPL"} <= set(keys)]
    if not names:
        return
    name = min(names, key=lambda n: len(tables[n][2]))
    rows, ev = sap.read(name, {"KTOPL": chart, "KVSL1": account_key}, ["VKORG", "KVSL1", "SAKN1"])
    others = [r for r in rows.rows if r["VKORG"] != vkorg and r["SAKN1"].strip()]
    if others:
        listed = ", ".join(f"{r['VKORG']} (account {r['SAKN1']})" for r in others[:5])
        ev.shows = f"entries exist for {listed}"
        rep.add("note", f"For comparison, table {name[1:]} has key {account_key} for: {listed}.", ev.id)


def _zero_value_warning(rep: Report, active: list, keys_missing: list, tables: dict, types: list, head: dict) -> None:
    covered = {r["KVSL1"] for rows, _, keys in tables.values() if "KVSL1" in keys for r in rows.rows
               if r["KSCHL"] in types}
    if any("KVSL1" not in keys and rows.rows for rows, _, keys in tables.values()):
        return          # a general entry may cover every key
    later = sorted({(r["KVSL1"], r["KSCHL"]) for r in active
                    if r["KVSL1"].strip() and not nonzero(r["KWERT"]) and r["KVSL1"] not in covered
                    and r["KVSL1"] not in keys_missing})
    if rep.fix_data:
        rep.fix_data["optional_account_keys"] = sorted({key for key, _ in later})
    for key, ctype in later:
        rep.warnings.append(f"Account key {key} (condition {ctype}) has no entry for {head['VKORG']} either. Its value "
                            "is zero here, so it did not cause this error, but the first invoice with a value will "
                            "fail the same way.")


def _retest(head: dict, vbeln: str) -> list[str]:
    return [f"Posting status (VBRK-RFBSK) of {vbeln} changes to C.",
            f"An FI document for {head['NETWR']} {head['WAERK']} net exists and points back to {vbeln} (BKPF-AWKEY)."]
