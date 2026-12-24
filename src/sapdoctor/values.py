"""Comparing and writing values the way SAP shows them."""
from __future__ import annotations

import re
from datetime import date, datetime

from .errors import ReadFailed

DATE_FORMATS = ("%d.%m.%Y", "%m/%d/%Y", "%m-%d-%Y", "%Y.%m.%d", "%Y/%m/%d", "%Y-%m-%d")     # USR01-DATFM 1 to 6
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NUMBER = re.compile(r"^-?\d[\d., ]*-?$")


def to_date(text: str) -> date:
    """A date as SAP shows it, in any of the user profile's date formats."""
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime((text or "").strip(), fmt).date()
        except ValueError:
            continue
    raise ReadFailed("BAD_DATE", f"'{text}' is not a date that SAP Doctor can read.")


def date_format(shown: str) -> str:
    """The user's date format, told from one date on the screen: each format has its own sign or its own order."""
    text = (shown or "").strip()
    return next((f for f in DATE_FORMATS if re.fullmatch(re.sub("%Y", r"\\d{4}", re.sub("%[dm]", r"\\d\\d", re.escape(f))), text)), "")


def same(a: str, b: str) -> bool:
    """SAP shows numbers with or without leading zeros depending on the field."""
    a, b = (a or "").strip(), (b or "").strip()
    return a == b or (a.isdigit() and b.isdigit() and a.lstrip("0") == b.lstrip("0"))


def amount(text: str, decimal: str = "") -> str:
    """1.200,50 and 1,200.50- in one form, without needless zeros. Empty if the text is not a number, or if it could mean two
    different ones and the user's decimal sign is not known."""
    text = (text or "").strip()
    if not NUMBER.match(text):
        return ""
    minus, digits = "-" in text, text.strip("- ")
    signs = [c for c in digits if c in ".,"]
    if not decimal and signs:
        last = signs[-1]
        whole = re.fullmatch(r"\d{1,3}(?:[., ]\d{3})+", digits)
        if len(set(signs)) > 1 or not whole:
            decimal = last
        elif len(signs) == 1:
            return ""                                   # 1.200 is 1200 or 1.2
    if digits.count(decimal or "?") > 1:
        return ""
    whole, _, part = digits.partition(decimal) if decimal else (digits, "", "")
    whole, part = re.sub(r"\D", "", whole).lstrip("0") or "0", part.rstrip("0")
    if part and not part.isdigit():
        return ""
    out = whole + (f".{part}" if part else "")
    return f"-{out}" if minus and out != "0" else out


def nonzero(text: str) -> bool:
    """Works for 1.200,00 and 1,200.00 alike."""
    return any(c in "123456789" for c in text or "")


def fits(shown: str, wanted: str | tuple[str, str]) -> bool:
    """A filter value or a range, compared here because SE16N does not take it."""
    if not isinstance(wanted, tuple):
        return same(shown, wanted)
    texts = [(t or "").strip() for t in (shown, *wanted)]
    if all(t.isdigit() for t in texts):
        texts = [t.zfill(40) for t in texts]
    else:
        try:
            texts = [to_date(t).isoformat() for t in texts]
        except ReadFailed:
            pass
    return texts[1] <= texts[0] <= texts[2]
