"""Which tables may be read, and how a request for rows must look.

Every table may be read except the ones that hold passwords and keys, card numbers, or personnel data. Columns that hold
a password are left out of every answer, and bank account numbers are only shown as "(filled)".
"""
from __future__ import annotations

import re

from .errors import Refused

BLOCKED = re.compile(
    r"^(USR02.*|USH02.*|USRPWDHISTORY.*|VUSR02.*|RSECTAB.*|RSECACTB.*|RSECKEY.*|SECSTORE.*|DBCON.*|RFCDES.*|"
    r"ICFSECPASSWD|SSF_PSE.*|OA2C_.*|"                                  # passwords, keys and secrets
    r"CCARD.*|CCSEC.*|VCNUM|VCKUN|BUT0CC|FPLTC|BSEGC)$")                # card numbers
PERSONNEL = re.compile(r"^(P[AB]\d{4}|HRP\d{4}|HRT\d{4}|PCL\d)$")
HIDDEN = re.compile(r"PASSW|PASSCODE|^BCODE|PWD|SECRET|^OCOD\d$")
MASKED = {"BANKN", "IBAN", "ZBNKN", "ZIBAN", "KOINH"}

TABLE = re.compile(r"^(/[A-Z0-9_]{1,10}/)?[A-Z][A-Z0-9_]{1,29}$")
FIELD = re.compile(r"^(/[A-Z0-9_]{1,10}/)?_?[A-Z][A-Z0-9_]{0,29}$")
# SE16N reads * + = ! < > as operators, so a value with one of them would not be an exact filter.
VALUE = re.compile(r"^[\w .,:;/()&%$§@|#-]{1,60}$")

Filter = str | tuple[str, str]


def plain(name: str, value) -> str:
    text = str(value if value is not None else "").strip()
    if not VALUE.match(text):
        raise Refused("BAD_VALUE", f"{name}: '{text}' must be one exact value without wildcards, or '' for blank.")
    return text


def check_request(table: str, filters: dict, fields: list[str] | None = None, also_blocked: tuple[str, ...] = (),
                  personnel: bool = False) -> tuple[str, dict[str, Filter]]:
    """The table and its filters in one form: an exact value ('' for blank), or a (from, to) pair."""
    table = str(table or "").strip().upper()
    if not TABLE.match(table):
        raise Refused("BAD_TABLE", f"'{table}' is not a table name.")
    if BLOCKED.match(table) or table in also_blocked or PERSONNEL.match(table) and not personnel:
        raise Refused("TABLE_NOT_ALLOWED", f"SAP Doctor does not read {table}: tables with passwords, card numbers or "
                                           "personnel data are closed, and so are those that the settings block.")
    if not isinstance(filters, dict) or not filters:
        raise Refused("FILTER_REQUIRED", "Give at least one filter; whole tables are never read.")
    if len(filters) > 10:
        raise Refused("BAD_ARGUMENTS", "Give at most 10 filters.")
    wanted: dict[str, Filter] = {}
    for name, value in filters.items():
        name = str(name).strip().upper()
        if not FIELD.match(name):
            raise Refused("BAD_FIELD", f"'{name}' is not a field name.")
        if isinstance(value, dict):
            if set(value) != {"from", "to"}:
                raise Refused("BAD_VALUE", f"{name}: a range needs both 'from' and 'to'.")
            value = (value["from"], value["to"])
        if isinstance(value, (tuple, list)):
            wanted[name] = tuple(plain(name, v) for v in value)
        else:
            wanted[name] = plain(name, value) if str(value if value is not None else "").strip() else ""
    if closed := [name for name, value in wanted.items() if value == "" and HIDDEN.search(name)]:
        raise Refused("FIELD_NOT_ALLOWED", f"SAP Doctor never shows {closed[0]}.")
    if not any(wanted.values()):
        raise Refused("FILTER_REQUIRED", "A filter for blank values needs another filter with a value beside it.")
    if fields is None and "" in wanted.values():
        raise Refused("FIELDS_REQUIRED", "Name the fields to return when you search for blank values.")
    if fields is not None and not 0 < len(fields) <= 40:
        raise Refused("FIELDS_REQUIRED", "Name between 1 and 40 fields, or leave the fields out to get all of them.")
    for name in fields or []:
        if not FIELD.match(name):
            raise Refused("BAD_FIELD", f"'{name}' is not a field name.")
        if HIDDEN.search(name):
            raise Refused("FIELD_NOT_ALLOWED", f"SAP Doctor never shows {name}.")
    return table, wanted


def shown(row: dict[str, str]) -> dict[str, str]:
    """A row without passwords, and with bank account numbers hidden."""
    return {k: "(filled)" if k in MASKED and (v or "").strip() else v for k, v in row.items() if not HIDDEN.search(k)}


def filter_text(filters: dict[str, Filter]) -> str:
    return ", ".join(f"{k}={v[0]}..{v[1]}" if isinstance(v, (tuple, list)) else f"{k}={v or 'blank'}" for k, v in filters.items())
