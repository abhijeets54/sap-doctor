"""Explains any SAP message: short text from T100, SAP's own long text from DOKTL, and a first place to look."""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

from .errors import ReadFailed, Refused

HEADINGS = {"&CAUSE&": "Cause", "&SYSTEM_RESPONSE&": "What the system does", "&WHAT_TO_DO&": "What to do",
            "&SYS_ADMIN&": "For the system administrator"}
HINTS = Path(__file__).with_name("guides") / "message_hints.toml"
PLACE = re.compile(r"&\d?")


def clean(lines: list[tuple[str, str]], variables: list[str]) -> str:
    """SAPscript lines to plain text. Lines without a format continue the paragraph before them."""
    out: list[str] = []
    for fmt, text in lines:
        heading = HEADINGS.get(text.strip())
        text = heading or re.sub(r"<[^<>]*>", "", text).strip()
        for n, value in enumerate(variables, start=1):
            text = text.replace(f"&V{n}&", value)
        if fmt.strip() in ("", "=") and out:
            out[-1] = f"{out[-1]} {text}".strip()
        elif text:
            out.append(f"\n{text}:" if heading else text)
    return "\n".join(out).strip()


def filled(text: str, variables: list[str]) -> str:
    """&1 to &4, or plain & signs from left to right."""
    for n, value in enumerate(variables, start=1):
        text = text.replace(f"&{n}", value) if f"&{n}" in text else re.sub(r"&(?!\d)", lambda _: value, text, count=1)
    return text


def taken_from(template: str, shown: str) -> list[str]:
    """The values in a message as SAP showed it. 'Posting period & & is not open' and 'Posting period 012 2026 is not
    open' give 012 and 2026. SAP GUI does not always hand them over on their own."""
    parts = re.split(r"(&\d?)", " ".join(template.split()))
    texts, places = [t.strip() for t in parts[::2]], parts[1::2]
    pattern = re.escape(texts[0])
    for i, text in enumerate(texts[1:]):
        neighbour = (i > 0 and not texts[i]) or (i < len(places) - 1 and not text)       # only a space between two values
        pattern += r"\s*" + (r"(\S+)" if neighbour else r"(.*?)") + r"\s*" + re.escape(text)
    fit = re.fullmatch(pattern, " ".join(shown.split()), re.I)
    if not fit or not places:
        return []
    values = {int(place[1:] or i): value for i, (place, value) in enumerate(zip(places, fit.groups()), start=1)}
    return [values.get(n, "") for n in range(1, max(values) + 1)]


def explain(reader, message_class: str, number: str, variables: list[str] | None = None, owner: bool = False,
            shown: str = "") -> dict:
    cls, num, variables = message_class.strip().upper(), str(number).strip().zfill(3), variables or []
    if not re.fullmatch(r"[A-Z0-9_/#$)(% -]{1,20}", cls) or not re.fullmatch(r"\d{3}", num):
        raise Refused("BAD_MESSAGE", "Give the message class and number, for example VF and 051. A class with a sign such "
                                     "as + or * cannot be searched exactly: open the message's long text in SAP and use "
                                     "doctor_look_at_screen.")
    short = reader.read("T100", {"SPRSL": "EN", "ARBGB": cls, "MSGNR": num}, ["TEXT"])
    if not short.rows:
        return {"message": f"{cls} {num}", "found": False,
                "next_check": "No such message in English. Check the class and number (F1 on the message shows both)."}
    variables = variables or taken_from(short.rows[0]["TEXT"], shown)
    long = reader.read("DOKTL", {"ID": "NA", "OBJECT": cls + num, "LANGU": "EN"},
                       ["TYP", "DOKVERSION", "LINE", "DOKFORMAT", "DOKTEXT"])
    text = ""
    if long.rows:
        newest = max((int(r["DOKVERSION"] or 0), r["TYP"]) for r in long.rows)
        lines = sorted((r for r in long.rows if (int(r["DOKVERSION"] or 0), r["TYP"]) == newest),
                       key=lambda r: int(r["LINE"] or 0))
        text = clean([(r["DOKFORMAT"], r["DOKTEXT"]) for r in lines], variables)
    out = {"message": f"{cls} {num}", "found": True, "short_text": filled(short.rows[0]["TEXT"], variables),
           "variables": variables, "long_text": text, "evidence": [e for e in (short.evidence, long.evidence) if e],
           "source": "SAP tables T100 and DOKTL", "long_text_complete": not long.truncated}
    if not text:
        out["note"] = "SAP has no long text for this message."
    if owner:
        out["owner"] = who_owns(reader, cls)
    found = hints(cls, num, short.rows[0]["TEXT"])
    if found:
        out["where_to_look"] = found
    return out


def who_owns(reader, cls: str) -> dict:
    """The package and application component of a message class. Tells which area to look in, also for custom messages."""
    entry = reader.read("TADIR", {"PGMID": "R3TR", "OBJECT": "MSAG", "OBJ_NAME": cls}, ["DEVCLASS", "AUTHOR"]).rows
    if not entry:
        return {"found": False}
    package = entry[0]["DEVCLASS"].strip()
    out = {"package": package, "custom": cls[0] in "ZY" or package[:1] in "ZY$"}
    if out["custom"]:
        return {**out, "author": entry[0]["AUTHOR"], "note": "A customer-specific program raises this message. Its "
                                                             "developer knows the condition."}
    home = reader.read("TDEVC", {"DEVCLASS": package}, ["COMPONENT"]).rows
    if home and home[0]["COMPONENT"].strip():
        area = reader.read("DF14L", {"FCTR_ID": home[0]["COMPONENT"].strip(), "AS4LOCAL": "A"}, ["PS_POSID"]).rows
        out["component"] = area[0]["PS_POSID"].strip() if area else ""
    return out


def hints(cls: str, num: str, text: str) -> dict:
    """What usually causes this message. Shown only when this system's own text fits the hint."""
    if not HINTS.exists():
        return {}
    for hint in tomllib.loads(HINTS.read_text(encoding="utf-8"))["hint"]:
        if (hint["class"], hint["number"]) == (cls, num) and hint["if_text_has"].casefold() in text.casefold():
            return {"area": hint["area"], "check": hint["check"],
                    "note": "A usual cause, not a finding: prove it with the rows."}
    return {}


ASK = "Ask for the message class and number: double-click the message in SAP, or press F1 on it."


def find(reader, text: str, message_class: str = "") -> dict:
    """The message class and number behind a text, when the user has only the text."""
    text, cls = " ".join(text.split()), message_class.strip().upper()
    if cls:                                       # SE16N returns at most 500 rows, and a class can have 999 messages
        rows = [r for low, high in (("000", "499"), ("500", "999")) for r in reader.read(
            "T100", {"SPRSL": "EN", "ARBGB": cls, "MSGNR": {"from": low, "to": high}}, ["ARBGB", "MSGNR", "TEXT"], 500).rows]
        if (found := _best(text, rows, ""))["messages"]:
            return found                          # otherwise the class was a wrong guess, so look in all of them
    words = [w for w in re.findall(r"[^\W\d_]+", text) if 3 < len(w) <= 20]
    ranked = sorted(words, key=lambda w: (w[:1].isupper() and w != words[0], -len(w)))   # names are often variables
    tried = []
    for count in (3, 2, 1):
        chosen = [w for w in words if w in ranked[:count]][:count]
        if not chosen or chosen in tried:
            continue
        tried.append(chosen)
        try:
            found = _best(text, reader.find_messages(chosen).rows, f"No English message text fits. {ASK}")
        except ReadFailed as exc:
            if exc.code not in ("FILTER_LOCKED", "VALUE_CUT", "READ_FAILED"):
                raise
            return {"searched_for": text, "messages": [], "next_step": (
                "This system does not search in message texts. If you know which class it should be, call this again with "
                f"message_class and text. {ASK}")}
        if found["messages"] or count == 1:
            return found
    return {"searched_for": text, "messages": [], "next_step": f"The text has no words to search for. {ASK}"}


def _best(text: str, rows: list[dict], nothing: str) -> dict:
    hits = sorted((r for r in rows if _fits(r["TEXT"], text)), key=lambda r: -len(PLACE.sub("", r["TEXT"])))[:8]
    return {"searched_for": text, "messages": [{"class": r["ARBGB"], "number": r["MSGNR"], "text": r["TEXT"]} for r in hits],
            "next_step": "Explain the message that fits best." if hits else nothing}


def _fits(template: str, text: str) -> bool:
    """'Posting period & & is not open' fits 'Posting period 012 2026 is not open'."""
    parts = [re.escape(" ".join(part.split())) for part in PLACE.split(template)]
    return len(PLACE.sub("", template).strip()) > 5 and bool(re.search(r"\s*.*?\s*".join(parts), text, re.I))
