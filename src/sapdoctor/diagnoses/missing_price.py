"""Why does this sales order item have no price?

Follows the condition technique in the order SAP does: is the item priced at all, was a pricing procedure found, is
there a mandatory price condition, and does its access sequence lead to a valid record.
"""
from __future__ import annotations

from ..errors import ReadFailed
from ..report import FAULT, HEALTHY, NOT_APPLICABLE, UNKNOWN, Evidence, Report
from .common import Budget, guarded, nonzero, same, to_date

NAME = "missing_price"
SEQUENCE = {"KVEWE": "A", "KAPPL": "V"}
NOT_KEYS = {"MANDT", "KFRST", "KBSTAT"}
FIELD_TEXT = {"VKORG": "sales organization", "VTWEG": "distribution channel", "SPART": "division",
              "KUNNR": "customer", "MATNR": "material", "WERKS": "plant", "MATKL": "material group",
              "KONDA": "price group", "PLTYP": "price list type", "KDGRP": "customer group", "WAERK": "currency",
              "VRKME": "sales unit"}


def run(reader, order: str, item: str = "", max_reads: int = 25) -> Report:
    rep = Report(NAME, order, "sales order")
    return guarded(lambda sap, r: _run(sap, r, item), reader, rep, max_reads)


def _run(sap: Budget, rep: Report, item: str) -> Report:
    orders, e_head = sap.read("VBAK", {"VBELN": rep.document}, [
        "VBELN", "AUART", "VKORG", "VTWEG", "SPART", "KUNNR", "KNUMV", "KALSM", "NETWR", "WAERK", "ERDAT"])
    if not orders.rows:
        return rep.finish(UNKNOWN, "NOT_FOUND", f"Sales order {rep.document} does not exist in this client.",
                          "Check the number in VA03.")
    head = orders.rows[0]
    e_head.shows = (f"order type {head['AUART']}, sales area {head['VKORG']}/{head['VTWEG']}/{head['SPART']}, pricing "
                    f"procedure {head['KALSM'] or 'blank'}, net {head['NETWR']} {head['WAERK']}")
    items, e_items = sap.read("VBAP", {"VBELN": rep.document}, [
        "POSNR", "MATNR", "PMATN", "PSTYV", "NETWR", "ABGRU", "WERKS", "MATKL", "VRKME"])
    prices, e_price = sap.read("PRCD_ELEMENTS", {"KNUMV": head["KNUMV"]}, [
        "KPOSN", "STUNR", "KSCHL", "KOAID", "KWERT", "KSTAT", "KINAK"])
    if items.truncated or prices.truncated:
        raise ReadFailed("TRUNCATED", "The order has more lines than one read returns.")
    chosen = [i for i in items.rows if not item or same(i["POSNR"], item)]
    if not chosen:
        return rep.finish(UNKNOWN, "ITEM_NOT_FOUND", f"The order has no item {item or 'at all'}.",
                          "Check the item number in VA03.")

    def has_price(row: dict) -> bool:
        return any(same(p["KPOSN"], row["POSNR"]) and p["KOAID"] == "B" and nonzero(p["KWERT"])
                   and not p["KSTAT"].strip() and not p["KINAK"].strip() for p in prices.rows)

    open_items = [i for i in chosen if not i["ABGRU"].strip()]
    if not open_items:
        return rep.finish(NOT_APPLICABLE, "REJECTED", "Every item asked about is rejected, so it needs no price.")
    unpriced = [i for i in open_items if not has_price(i)]
    if not unpriced:
        zero = [i["POSNR"] for i in open_items if not nonzero(i["NETWR"])]
        if zero:
            rep.add("fail", f"Item {', '.join(zero)} has a price, but its net value is zero.", e_items.id, e_price.id)
            return rep.finish(UNKNOWN, "NET_VALUE_ZERO", "The price was found, so this is not a missing price. A "
                              "discount or a setting takes the value to zero.",
                              "Open the item conditions in VA03 and look at the discounts below the price.")
        rep.add("pass", f"All {len(open_items)} open item(s) have an active price.", e_items.id, e_price.id)
        return rep.finish(HEALTHY, "", "No price is missing in this order.")
    row = unpriced[0]
    rep.add("fail", f"Item {', '.join(i['POSNR'] for i in unpriced)} has no active price condition.", e_price.id)
    if len(unpriced) > 1:
        rep.add("note", f"The checks below are for item {row['POSNR']}. Run the diagnosis again for the other items.")

    category, e_cat = sap.read("TVAP", {"PSTYV": row["PSTYV"]}, ["PSTYV", "PRSFD"])
    if not category.rows:
        raise ReadFailed("NO_ITEM_CATEGORY", f"Item category {row['PSTYV']} was not found in TVAP.")
    e_cat.shows = f"pricing indicator '{category.rows[0]['PRSFD']}'"
    if not category.rows[0]["PRSFD"].strip():
        rep.add("fail", f"Item category {row['PSTYV']} is not relevant for pricing.", e_cat.id)
        rep.proposed_fix = {"decision": f"Every order with item category {row['PSTYV']} depends on this setting (VOV7). "
                                        "If the item should have a price, a different item category is usually right "
                                        "(VOV4)"}
        return rep.finish(FAULT, "ITEM_NOT_PRICED", f"Item category {row['PSTYV']} is set to no pricing, so SAP never "
                          "looks for a price.")
    rep.add("pass", f"Item category {row['PSTYV']} is relevant for pricing.", e_cat.id)

    if not head["KALSM"].strip():
        return _no_procedure(sap, rep, head, e_head)
    rep.add("pass", f"Pricing procedure {head['KALSM']} was found.", e_head.id)
    return _find_record(sap, rep, head, row, unpriced)


def _no_procedure(sap: Budget, rep: Report, head: dict, e_head: Evidence) -> Report:
    area = f"{head['VKORG']}/{head['VTWEG']}/{head['SPART']}"
    rep.add("fail", "The order has no pricing procedure.", e_head.id)
    otype, e_type = sap.read("TVAK", {"AUART": head["AUART"]}, ["AUART", "KALVG"])
    customer, e_cust = sap.read("KNVV", {"KUNNR": head["KUNNR"], "VKORG": head["VKORG"]},
                                ["VTWEG", "SPART", "KALKS"])
    rules, e_rules = sap.read("T683V", {"VKORG": head["VKORG"], "VTWEG": head["VTWEG"], "SPART": head["SPART"]},
                              ["KALVG", "KALKS", "KALSM"])
    if not otype.rows:
        raise ReadFailed("NO_ORDER_TYPE", f"Order type {head['AUART']} was not found in TVAK.")
    doc = otype.rows[0]["KALVG"].strip()
    e_type.shows = f"document pricing procedure '{doc}'"
    e_rules.shows = "; ".join(f"document {r['KALVG'] or 'blank'} + customer {r['KALKS'] or 'blank'} = {r['KALSM']}"
                              for r in rules.rows[:6])
    rep.retest = _retest(rep)
    if not doc:
        rep.add("fail", f"Order type {head['AUART']} has no document pricing procedure.", e_type.id)
        rep.proposed_fix = {"transaction": "VOV8", "object": f"Order type {head['AUART']}",
                            "field": "Document pricing procedure", "decision": "You choose the value"}
        return rep.finish(FAULT, "DOCUMENT_PROCEDURE_BLANK", f"Order type {head['AUART']} has no document pricing "
                          "procedure, so SAP cannot choose a pricing procedure.")
    own = [c for c in customer.rows if c["VTWEG"] == head["VTWEG"] and c["SPART"] == head["SPART"]]
    if not own:
        rep.add("note", f"Customer {head['KUNNR']} has no sales data exactly for {area}.", e_cust.id)
        return rep.finish(UNKNOWN, "CUSTOMER_AREA_NOT_FOUND", "The customer's sales data for this sales area was not "
                          "found. It may come from a shared channel or division.",
                          "Check the common distribution channel and division in VOR1 and VOR2.")
    cust = own[0]["KALKS"].strip()
    e_cust.shows = f"customer pricing procedure '{cust}' in {area}"
    hit = [r for r in rules.rows if same(r["KALVG"], doc) and same(r["KALKS"], cust) and r["KALSM"].strip()]
    if hit:
        rep.add("note", f"OVKK now gives procedure {hit[0]['KALSM']} for this order.", e_rules.id)
        rep.proposed_fix = {"transaction": "VA02", "action": "Update prices on the item conditions (pricing type C)"}
        return rep.finish(FAULT, "REPRICE_PENDING", "The settings are complete now, but the order was created before "
                          "that and has not been priced again.")
    if not cust:
        rep.add("fail", f"Customer {head['KUNNR']} has no customer pricing procedure in {area}.", e_cust.id, e_rules.id)
        rep.proposed_fix = {"transaction": "BP", "object": f"Customer {head['KUNNR']}, sales area {area}",
                            "field": "Customer pricing procedure", "decision": "You choose the value"}
        return rep.finish(FAULT, "CUSTOMER_PROCEDURE_BLANK", f"The customer pricing procedure of {head['KUNNR']} is "
                          "blank, and OVKK has no entry for a blank value.")
    rep.add("fail", f"OVKK has no entry for {area}, document {doc}, customer {cust}.", e_type.id, e_cust.id, e_rules.id)
    rep.proposed_fix = {"transaction": "OVKK", "new entry": f"{area}, document {doc}, customer {cust}",
                        "decision": "You choose the pricing procedure"}
    return rep.finish(FAULT, "NO_OVKK_ENTRY", f"Pricing procedure determination (OVKK) has no entry for sales area "
                      f"{area} with document procedure {doc} and customer procedure {cust}.")


def _find_record(sap: Budget, rep: Report, head: dict, row: dict, unpriced: list) -> Report:
    steps, e_steps = sap.read("T683S", {**SEQUENCE, "KALSM": head["KALSM"]},
                              ["STUNR", "KSCHL", "KOBLI", "KSTAT", "KOBED"])
    mandatory = list(dict.fromkeys(s["KSCHL"] for s in steps.rows
                                   if s["KSCHL"].strip() and s["KOBLI"].strip() and not s["KSTAT"].strip()))
    price_types = []
    for ctype in mandatory:
        kind, e_kind = sap.read("T685A", {"KAPPL": "V", "KSCHL": ctype}, ["KSCHL", "KOAID"])
        if kind.rows and kind.rows[0]["KOAID"] == "B":
            e_kind.shows = "a price condition"
            price_types.append(ctype)
    if len(price_types) != 1:
        return rep.finish(UNKNOWN, "PRICE_TYPE_UNCLEAR", f"Procedure {head['KALSM']} has {len(price_types)} mandatory "
                          "price conditions, so the expected one is unclear.",
                          "Open the item's pricing analysis in VA03.")
    ctype = price_types[0]
    e_steps.shows = f"mandatory price condition {ctype}"
    rep.add("pass", f"The procedure expects price condition {ctype}.", e_steps.id)
    kind, _ = sap.read("T685", {**SEQUENCE, "KSCHL": ctype}, ["KSCHL", "KOZGF"])
    if not kind.rows or not kind.rows[0]["KOZGF"].strip():
        return rep.finish(UNKNOWN, "MANUAL_PRICE", f"{ctype} has no access sequence: it is entered by hand.",
                          f"Enter {ctype} on the item, or check with pricing why it is manual.")
    access, e_acc = sap.read("T682I", {**SEQUENCE, "KOZGF": kind.rows[0]["KOZGF"]}, ["KOLNR", "KOTABNR"])
    tables = [f"A{int(r['KOTABNR']):03d}" for r in sorted(access.rows, key=lambda r: int(r["KOLNR"] or 0))]
    e_acc.shows = "tables searched in order: " + ", ".join(t[1:] for t in tables)
    if not tables:
        raise ReadFailed("EMPTY_ACCESS_SEQUENCE", f"The access sequence of {ctype} names no table.")

    terms, e_terms = sap.read("VBKD", {"VBELN": head["VBELN"]}, ["POSNR", "PRSDT", "KONDA", "PLTYP", "KDGRP"])
    own = next((t for t in terms.rows if same(t["POSNR"], row["POSNR"])), None) or \
        next((t for t in terms.rows if not nonzero(t["POSNR"])), None)
    if own is None:
        raise ReadFailed("NO_PRICING_DATE", "The order's pricing date was not found.")
    pricing_date = to_date(own["PRSDT"])
    e_terms.shows = f"pricing date {own['PRSDT']}"
    material = row["PMATN"].strip() or row["MATNR"]
    values = {"KAPPL": "V", "KSCHL": ctype, "VKORG": head["VKORG"], "VTWEG": head["VTWEG"], "SPART": head["SPART"],
              "KUNNR": head["KUNNR"], "MATNR": material, "WERKS": row["WERKS"], "MATKL": row["MATKL"],
              "WAERK": head["WAERK"], "VRKME": row["VRKME"], "KONDA": own["KONDA"], "PLTYP": own["PLTYP"],
              "KDGRP": own["KDGRP"]}
    e_ids, near, dated, unchecked = [], [], [], []
    for table in tables:
        fields = sap.reader.key_fields(table)
        if not {"DATBI", "DATAB", "KNUMH"} <= set(fields):
            unchecked.append(table)
            continue
        keys = [f for f in fields[:fields.index("DATBI")] if f not in NOT_KEYS]
        # Filter as widely as is useful, so that records for another customer or sales org show up as near misses.
        flt = {k: values[k] for k in ("KAPPL", "KSCHL", "MATNR") if k in keys and values[k].strip()}
        if "MATNR" not in keys:
            flt.update({k: values[k] for k in ("VKORG",) if k in keys})
        found, ev = sap.read(table, flt, keys + ["DATBI", "DATAB", "KNUMH"])
        ev.shows = ev.shows or ("no record" if not found.rows else f"{len(found.rows)} record(s) before date and key checks")
        e_ids.append(ev.id)
        if found.truncated or any(k not in values for k in keys):
            unchecked.append(table)
            continue
        for r in found.rows:
            wrong = [k for k in keys if not same(r[k], values[k])]
            valid = to_date(r["DATAB"]) <= pricing_date <= to_date(r["DATBI"])
            if not wrong and valid:
                return _record_exists(sap, rep, head, table, r, ev, ctype)
            (dated if not wrong else near).append((table, r, wrong, ev.id))
    if unchecked:
        rep.add("note", f"Not fully checked: {', '.join(t[1:] for t in unchecked)}.", *e_ids)
        return rep.finish(UNKNOWN, "ACCESS_NOT_CHECKED", "No matching price record was found, but not every price table "
                          "could be checked.", "Open the item's pricing analysis in VA03.")

    rep.retest = _retest(rep)
    if dated:
        table, r, _, ev = min(dated, key=lambda d: min(abs((to_date(d[1][f]) - pricing_date).days)
                                                       for f in ("DATAB", "DATBI")))
        expired = to_date(r["DATBI"]) < pricing_date
        rep.add("fail", f"The {ctype} record in table {table[1:]} is valid from {r['DATAB']} to {r['DATBI']}, but the "
                        f"pricing date is {own['PRSDT']}.", ev, e_terms.id)
        rep.proposed_fix = {"transaction": "VK12", "record": f"{ctype}, table {table[1:]}, material {material}",
                            "decision": "You choose: extend the validity, create a new period with your price, or "
                                        "correct the pricing date on the order",
                            "then": f"Update prices in order {head['VBELN']} (VA02)"}
        if expired:
            return rep.finish(FAULT, "RECORD_EXPIRED", f"The price record for material {material} expired on "
                              f"{r['DATBI']}, before the pricing date {own['PRSDT']}.")
        return rep.finish(FAULT, "BEFORE_VALIDITY", f"The price record for material {material} starts on {r['DATAB']}, "
                          f"after the pricing date {own['PRSDT']}.")
    if near:
        table, r, wrong, ev = min(near, key=lambda n: len(n[2]))
        text = ", ".join(f"{FIELD_TEXT.get(k, k)} {r[k] or 'blank'} instead of {values[k] or 'blank'}" for k in wrong)
        rep.add("fail", f"The closest {ctype} record in table {table[1:]} has {text}.", ev)
        rep.proposed_fix = {"transaction": "VK11", "record": f"{ctype} for material {material} with this order's key",
                            "decision": "You give the price; SAP Doctor never picks one",
                            "then": f"Update prices in order {head['VBELN']} (VA02)"}
        return rep.finish(FAULT, "RECORD_FOR_OTHER_KEY", f"Material {material} has a {ctype} price record, but not for "
                          f"this order: it has {text}.")
    rep.add("fail", f"None of the {len(tables)} price tables has a {ctype} record for material {material}.", *e_ids)
    rep.proposed_fix = {"transaction": "VK11", "record": f"{ctype} for material {material}",
                        "decision": "You give the price; SAP Doctor never picks one",
                        "then": f"Update prices in order {head['VBELN']} (VA02)"}
    return rep.finish(FAULT, "NO_PRICE_RECORD", f"There is no {ctype} price record for material {material} in any table "
                      "SAP searches.")


def _record_exists(sap: Budget, rep: Report, head: dict, table: str, r: dict, ev: Evidence, ctype: str) -> Report:
    ev.shows = f"record {r['KNUMH']} matches the key and the pricing date"
    price, e_price = sap.read("KONP", {"KNUMH": r["KNUMH"]}, ["KSCHL", "KBETR", "KONWA", "LOEVM_KO"])
    mine = [p for p in price.rows if p["KSCHL"] == ctype]
    if not mine:
        raise ReadFailed("NO_RECORD_ITEM", f"Record {r['KNUMH']} has no {ctype} line.")
    e_price.shows = f"{mine[0]['KBETR']} {mine[0]['KONWA']}, deletion flag '{mine[0]['LOEVM_KO']}'"
    rep.retest = _retest(rep)
    if mine[0]["LOEVM_KO"].strip():
        rep.add("fail", f"The matching {ctype} record is marked for deletion.", ev.id, e_price.id)
        rep.proposed_fix = {"transaction": "VK12", "record": f"{ctype}, table {table[1:]}, record {r['KNUMH']}",
                            "action": "Take the deletion flag off", "decision": "Ask pricing why it was set",
                            "then": f"Update prices in order {head['VBELN']} (VA02)"}
        return rep.finish(FAULT, "RECORD_MARKED_FOR_DELETION", "A matching price record exists, but it is marked for "
                          "deletion, so SAP ignores it.")
    created, e_made = sap.read("KONH", {"KNUMH": r["KNUMH"]}, ["KNUMH", "ERDAT"])
    if created.rows and to_date(created.rows[0]["ERDAT"]) > to_date(head["ERDAT"]):
        e_made.shows = f"created on {created.rows[0]['ERDAT']}, the order on {head['ERDAT']}"
        rep.add("fail", "The price record was created after the order.", e_made.id)
        rep.proposed_fix = {"transaction": "VA02", "action": "Update prices on the item conditions (pricing type C)"}
        return rep.finish(FAULT, "REPRICE_PENDING", "A valid price record exists by now, but the order was created "
                          "before it and has not been priced again.")
    rep.retest = []
    rep.add("note", f"A valid {ctype} record exists, and it is not newer than the order.", ev.id, e_price.id, e_made.id)
    return rep.finish(UNKNOWN, "RECORD_EXISTS", "A valid price record exists, yet the order has no price. A requirement, "
                      "an exclusion or a later change can cause this.",
                      "Open the item's pricing analysis in VA03 and read the message at " + ctype + ".")


def _retest(rep: Report) -> list[str]:
    return [f"Update prices in order {rep.document} (VA02), then run this diagnosis again.",
            "The item shows an active price and a net value above zero."]
