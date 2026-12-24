"""One SAP screen: what a person would read on it, and how to type, press or open something there.

Everything has a name that people and assistants can use: fields by SAP's technical name (T001B-FRPE1, or T001B-FRPE1[3] in
row 3 of a table), buttons, tabs and menus by their text, lines by their row.
"""
from __future__ import annotations

import re

from .errors import Refused
from .tables import HIDDEN, MASKED

CONTROL = re.compile(r"^(txt|ctxt|chk|rad|cmb|pwd|lbl)(.*?)(?:\[(\d+),(\d+)\])?$")
SHORTCUT = re.compile(r"\s*\((?:(?:ctrl|shift|alt)\+)*(?:f\d{1,2}|enter|esc|[a-z])\)$", re.I)
CELL = re.compile(r"^(.+?)\[(\d+)\]$")
CHANGES = re.compile(r"change|edit|creat|delet|post|process|repeat|release|cancel|revers", re.I)
MOST_FIELDS, MOST_LINES, MOST_TEXT = 90, 120, 4000
KINDS = {"E": "error", "A": "abort", "X": "dump", "W": "warning", "I": "information", "S": "success"}
KEYS = {"enter": 0, "choose": 2, "back": 3, "execute": 8, "save": 11, "cancel": 12, "exit": 15, "page_up": 81, "page_down": 82}
ACTIONS = (*(k for k in KEYS if k != "choose"), "press", "menu", "tab", "open", "expand", "mark", "scroll")
SYSTEM_BAR = "/tbar[0]/btn["                      # Enter, Save, Back, Exit, Cancel: the same on every screen
WEB = ("A part of this screen is a web page that cannot be read. Look for a button that shows the text as a list, or look at the "
       "picture of the screen.")


def label_of(button: dict) -> str:
    """The text of a button. If its tooltip says that it changes something, that is part of the label."""
    text, tip = (SHORTCUT.sub("", str(button.get(k) or "").strip()).strip() for k in ("text", "tip"))
    return f"{text} / {tip}" if text and CHANGES.search(tip) and not CHANGES.search(text) else text or tip


def numbered(pairs: list[tuple[str, dict]]) -> dict[str, dict]:
    """Every label once: a second Details button becomes Details #2."""
    out: dict[str, dict] = {}
    for label, item in pairs:
        name, n = label, 1
        while name in out:
            n += 1
            name = f"{label} #{n}"
        if label:
            out[name] = item
    return out


def tail(name: str) -> str:
    return name.rsplit("-", 1)[-1].upper()


def safe(name: str, value: str) -> str | None:
    """None for a password, and only a hint for a bank account."""
    if HIDDEN.search(tail(name)):
        return None
    return "(filled)" if tail(name) in MASKED and value else value


class Part:
    """One window of the screen: the main window, or a popup on top of it."""

    def __init__(self, raw: dict):
        self.raw, self.id, self.title = raw, raw["id"], raw["title"]
        self.fields: dict[str, dict] = {}            # name -> control, for everything outside tables
        self.lines: dict[int, list[tuple[int, str, dict]]] = {}
        seen: dict[str, int] = {}
        for c in raw["controls"]:
            m = CONTROL.match(c["id"].rsplit("/", 1)[-1])
            if not m or c["kind"] == "pwd":
                continue
            c = {**c, "name": m[2]}
            if m[3] is not None:                          # a printed list has [column,line], repeated fields [line,column]
                line, column = (int(m[3]), int(m[4])) if m[2] else (int(m[4]), int(m[3]))
                self.lines.setdefault(line, []).append((column, m[2], c))
            elif c["kind"] != "lbl":
                seen[m[2]] = seen.get(m[2], 0) + 1
                self.fields[m[2] if seen[m[2]] == 1 else f"{m[2]} #{seen[m[2]]}"] = c
        self.buttons = numbered([(label_of(b), b) for b in raw["buttons"] if self.id != "wnd[0]" or SYSTEM_BAR not in b["id"]])
        self.tabs = numbered([(t["text"].strip(), t) for t in raw["tabs"]])
        self.menus = numbered([(m["text"], m) for m in raw["menus"]])
        self.tables = {t["id"]: t for t in raw["tables"]}
        self.lists = {g["id"]: g for g in raw["lists"]}
        self.trees = {t["id"]: t for t in raw["trees"]}

    # -- what a person would read -------------------------------------------------
    def shown(self) -> dict:
        filled, blank = [], []
        for name, c in self.fields.items():
            value = safe(name, self.value(c))
            if value is None:
                continue
            tick = c["kind"] in ("chk", "rad")
            label = str(c.get("label") or (c["text"] if tick else "") or c.get("tip") or "").strip()
            one = {"field": name, **({"label": label} if label else {})}
            if value:
                filled.append({**one, "value": value, **({"input": True} if c["input"] else {})})
            elif c["input"]:
                blank.append({**one, **({"required": True} if c.get("need") else {}), **({"tick": True} if tick else {})})
        texts = [t["text"].strip()[:MOST_TEXT] for t in self.raw["texts"] if t["text"].strip()]
        out = {"dialog": self.raw["dialog"].strip(), "fields": filled[:MOST_FIELDS], "blank_inputs": blank[:MOST_FIELDS],
               "tables": [t for t in map(self._table, self.tables.values()) if t],
               "lines": [self._line(n) for n in sorted(self.lines)[:MOST_LINES]],
               "lists": [self._list(g) for g in self.lists.values()],
               "trees": [{"id": t["id"], "nodes": [self._node(n) for n in t["nodes"] if n["text"].strip()],
                          **({"more_nodes": t["total"] - len(t["nodes"])} if t["total"] > len(t["nodes"]) else {})}
                         for t in self.trees.values()],
               "texts": texts, "tabs": [f"{n} (open)" if t["on"] else n for n, t in self.tabs.items()],
               "buttons": list(self.buttons)[:60], "menus": list(self.menus),
               "scroll": self.raw["scroll"], "not_readable": WEB if "web page" in self.raw["unread"] else "",
               "shortened": self.raw["cut"] or len(filled) > MOST_FIELDS or len(self.lines) > MOST_LINES}
        return {k: v for k, v in out.items() if v}

    @staticmethod
    def value(c: dict) -> str:
        if c["kind"] in ("chk", "rad"):
            return "X" if c.get("on") else ""
        text = str(c["text"] or "").strip()
        if c["kind"] == "cmb" and c.get("key"):
            return f"{c['key']} {text}".strip() if c["key"] not in text.split() else text
        return text.strip("_") if set(text) <= {"_"} else text

    def _table(self, t: dict) -> dict:
        columns = [c for c in t["columns"] if c["kind"] != "btn" and c["name"] and not HIDDEN.search(tail(c["name"]))]
        at = {c["name"]: t["columns"].index(c) for c in columns}
        rows, blank = [], []
        for n, cells in enumerate(t["cells"]):
            row = {name: safe(name, str(cells[i] or "").strip("_ ")) for name, i in at.items()}
            row = {k: v for k, v in row.items() if v}
            if row and set(row.values()) != {"%"}:       # a unit sign stands in empty rows as well
                rows.append({"row": t["top"] + n, **row})
            else:
                blank.append(t["top"] + n)
        out = {"id": t["id"], "columns": {c["name"]: c["title"] for c in columns}, "rows": rows,
               "takes_input": [c["name"] for c in columns if c["input"]]}
        if blank and out["takes_input"]:
            out["blank_rows"] = f"{blank[0]} to {blank[-1]}"
        if t["rows"] > t["top"] + t["seen"] or t["top"]:
            out["shows"] = f"rows {t['top']} to {t['top'] + t['seen'] - 1} of {t['rows']}; use scroll for others"
        return {k: v for k, v in out.items() if v} if rows or out["takes_input"] else {}

    def _line(self, n: int) -> dict:
        parts = sorted(self.lines[n], key=lambda p: p[0])
        text = "  ".join(f"[{self.value(c) or ' '}]" if c["kind"] in ("chk", "rad") else str(safe(name, c["text"]) or "").rstrip()
                         for _, name, c in parts)
        inputs = [name for _, name, c in parts if c.get("input") and name]
        marks = any(c["kind"] == "chk" and c.get("input") for _, _, c in parts)
        return {"line": n, "text": text, **({"inputs": inputs} if inputs else {}), **({"can_be_marked": True} if marks else {})}

    @staticmethod
    def _list(g: dict) -> dict:
        names = [c for c in g["columns"] if not HIDDEN.search(tail(c))]
        rows = [{"row": g["first"] + n, **{c: safe(c, v.strip()) for c, v in zip(g["columns"], cells) if c in names and v.strip()}}
                for n, cells in enumerate(g["cells"])]
        used = {c for r in rows for c in r}
        titles = {c: t for c, t in zip(g["columns"], g.get("titles") or []) if c in used and t and t.upper() != c}
        return {"id": g["id"], "total_rows": g["rows"], **({"columns": titles} if titles else {}), "rows": rows}

    @staticmethod
    def _node(n: dict) -> dict:
        return {"key": n["key"].strip(), "text": n["text"], **({"closed_folder": True} if n.get("folder") and not n.get("open") else {})}

    # -- finding things by name -----------------------------------------------------
    def input(self, name: str, list_id: str = "") -> dict:
        """The control behind a field name, with everything a step and its check need."""
        wanted = name.strip().upper()
        plain = {n: c for n, c in self.fields.items() if wanted in (n.upper(), tail(n))}
        exact = [c for n, c in plain.items() if n.upper() == wanted]
        if exact or len(plain) == 1:
            c = (exact or list(plain.values()))[0]
            return {**c, "at": "field"}
        if m := CELL.match(wanted):
            found = self._cells(m[1], int(m[2]), list_id)
            if len(found) == 1:
                return found[0]
        labelled = [c for c in self.fields.values() if c["input"] and str(c.get("label") or "").strip().upper() == wanted]
        if not plain and wanted and len(labelled) == 1:                       # as a person would name it: Material, Plant
            return {**labelled[0], "at": "field"}
        takes = [n for n, c in self.fields.items() if c["input"]] + \
                [f"{c['name']}[row]" for t in self.tables.values() for c in t["columns"] if c["input"] and c["name"]]
        raise Refused("NO_SUCH_FIELD", f"The screen has {len(plain) or 'no'} field{'s' if plain else ''} named {name}. Fields that "
                                       f"take a value: {', '.join(takes[:60]) or 'none'}.")

    def _cells(self, name: str, row: int, list_id: str) -> list[dict]:
        found = []
        for t in self.tables.values():
            hits = [c for c in t["columns"] if name in (c["name"].upper(), tail(c["name"]))]
            exact = [c for c in hits if c["name"].upper() == name] or hits
            if len(exact) != 1 or list_id and t["id"] != list_id:
                continue
            c = exact[0]
            if not t["top"] <= row < t["top"] + t["seen"]:
                raise Refused("NOT_ON_SCREEN", f"Row {row} is not on the screen. It shows rows {t['top']} to "
                                               f"{t['top'] + t['seen'] - 1}. Use then=scroll with the row first.")
            cells = t["cells"][row - t["top"]] if row - t["top"] < len(t["cells"]) else []
            value = cells[t["columns"].index(c)] if cells else ""
            found.append({"id": f"{t['id']}/{c['kind']}{c['name']}[{c['at']},{row - t['top']}]", "kind": c["kind"], "name": c["name"],
                          "text": value or "", "on": value == "X", "input": c["input"], "label": c["title"], "at": "cell"})
        for at, own, c in self.lines.get(row, []):
            if name in (own.upper(), tail(own)):
                found.append({**c, "at": "field"})
        for g in self.lists.values():
            if name in g["columns"] and (not list_id or g["id"] == list_id):
                line = row - g["first"]
                value = g["cells"][line][g["columns"].index(name)] if 0 <= line < len(g["cells"]) else ""
                found.append({"id": g["id"], "kind": "grid", "name": name, "row": row, "text": value, "input": True,
                              "label": dict(zip(g["columns"], g.get("titles") or [])).get(name, ""), "at": "list"})
        return found

    @staticmethod
    def named(known: dict[str, dict], label: str, what: str) -> tuple[str, dict]:
        wanted = label.strip().casefold()
        found = [(n, item) for n, item in known.items() if n.casefold() == wanted]
        if not found:                                     # "Display / Change" may be named by its first part, a menu by its end
            found = [(n, item) for n, item in known.items() if wanted and
                     wanted in (n.casefold().split(" / ")[0], n.casefold().rsplit(" > ", 1)[-1])]
        if len(found) != 1:
            raise Refused("NOT_FOUND", f"The screen has {len(found) or 'no'} {what} named '{label}'. There are: "
                                       f"{', '.join(known) or 'none'}")
        return found[0]


class Screen:
    """Everything SAP shows at one moment."""

    def __init__(self, raw: dict):
        self.raw, self.parts = raw, [Part(p) for p in raw["parts"]]

    @property
    def top(self) -> Part:
        return self.parts[-1]

    @property
    def transaction(self) -> str:
        return self.raw["transaction"].upper()

    @property
    def popup(self) -> bool:
        return len(self.parts) > 1

    def message(self) -> dict:
        bar = self.raw["status"]
        found = {"kind": KINDS.get(bar["type"].upper(), ""), "class": bar["class"], "number": bar["number"], "text": bar["text"],
                 "variables": [v for v in bar["values"] if v]}
        return {k: v for k, v in found.items() if v}

    def shown(self) -> dict:
        out = {"transaction": self.raw["transaction"], "program": self.raw["program"], "screen": self.raw["screen"],
               "title": self.parts[0].title if self.parts else "", "message": self.message()}
        if self.popup:
            out["popups"] = [{"title": p.title, **p.shown()} for p in self.parts[1:]]
        if self.parts:
            main = self.parts[0].shown()
            if self.popup:                               # behind a popup only the values matter
                main = {k: v for k, v in main.items() if k in ("fields", "tables", "lines", "lists")}
            out.update(main)
        return {k: v for k, v in out.items() if v not in ("", None, [], {})}

    def same_place(self) -> dict:
        """What must still be true when the next step arrives, because the user can reach this window too."""
        return {"transaction": self.raw["transaction"], "program": self.raw["program"], "screen": self.raw["screen"],
                "windows": len(self.raw["windows"])}


# -- one action as steps for the worker -------------------------------------------
def typing(part: Part, name: str, value, list_id: str, choices) -> tuple[dict, dict]:
    """One field as (step, what it does). `choices(id)` asks SAP for the entries of a dropdown list."""
    c, text = part.input(name, list_id), str(value if value is not None else "").strip()
    about = {"what": "fill", "field": c["name"], "label": str(c.get("label") or c.get("tip") or "").strip(), "value": text,
             "was": Part.value(c) if c["kind"] != "grid" else c["text"], "kind": c["kind"]}
    if not c["input"]:
        raise Refused("NO_INPUT", f"{c['name']} does not take a value on this screen.")
    if not re.fullmatch(r"[^\x00-\x1f]{0,255}", text) or HIDDEN.search(tail(c["name"])):
        raise Refused("BAD_VALUE", f"{c['name']}: this value cannot be typed.")
    if c["kind"] == "chk":
        on = text.casefold() not in ("", "false", "0", "no", "off")
        return {"do": "tick", "id": c["id"], "on": on}, {**about, "value": "X" if on else ""}
    if c["kind"] == "rad":
        return {"do": "pick", "id": c["id"]}, {**about, "value": "X"}
    if c["kind"] == "cmb":
        offered = choices(c["id"])
        hits = [o for o in offered if text.casefold() in (o["key"].strip().casefold(), o["text"].strip().casefold(),
                                                          f"{o['key']} {o['text']}".strip().casefold())]
        if len(hits) != 1:
            raise Refused("BAD_VALUE", f"{c['name']} offers: " + ", ".join(f"{o['key']} {o['text']}".strip() for o in offered[:60]))
        return {"do": "choose", "id": c["id"], "key": hits[0]["key"]}, {**about, "value": hits[0]["key"].strip(),
                                                                        "text": hits[0]["text"]}
    if c["kind"] == "grid":
        return {"do": "cell", "id": c["id"], "row": c["row"], "column": c["name"], "act": "type", "text": text}, about
    return {"do": "type", "id": c["id"], "text": text}, about


def acting(screen: Screen, then: str, button: str, row: str, list_id: str) -> tuple[list[dict], dict]:
    """The steps of one action on the top window, and what it does."""
    part = screen.top
    if then in KEYS:
        window = "wnd[0]" if then == "save" else part.id
        return [{"do": "key", "key": KEYS[then], "window": window}], {"what": "key", "key": then}
    if then == "press":
        name, b = part.named(part.buttons, button, "button")
        step = {"do": "tool", "id": b["id"], "tool": b["tool"]} if b["tool"] else \
            {"do": "press", "id": b["id"], "text": b["text"], "tip": b["tip"]}
        return [step], {"what": "press", "button": name}
    if then in ("tab", "menu"):
        name, item = part.named(getattr(part, then + "s"), button, then)
        return [{"do": "pick", "id": item["id"]}], {"what": then, "button": name}
    return _on_line(part, then, str(row).strip(), list_id)


def _on_line(part: Part, then: str, row: str, list_id: str) -> tuple[list[dict], dict]:
    """Open, mark, expand or scroll: works on a line of a list, a table, a tree or a printed list."""
    places = {**{i: "list" for i in part.lists}, **{i: "tree" for i in part.trees}, **{i: "table" for i in part.tables},
              **({"lines": "lines"} if part.lines else {})}
    if not list_id and then == "scroll" and part.raw["scroll"] and not part.tables:
        list_id = "page"
    if not list_id and then == "expand":
        list_id = next(iter(part.trees), "")
    if not list_id and len(places) == 1:
        list_id = next(iter(places))
    about = {"what": then, "row": row}
    if list_id == "page" and then == "scroll" and row.isdigit():
        return [{"do": "scroll", "id": f"{part.id}/usr", "to": int(row)}], about
    kind = places.get(list_id)
    if kind is None:
        raise Refused("WHICH_LIST", f"Name the list with list_id: {', '.join(places) or 'this screen has none'}.")
    if kind == "tree":
        nodes = part.trees[list_id]["nodes"]
        hits = [n for n in nodes if row and row.casefold() in (n["key"].strip().casefold(), n["text"].strip().casefold())]
        if len(hits) != 1 or then == "scroll":
            raise Refused("NO_SUCH_ROW", f"The tree has {len(hits) or 'no'} node '{row}'. Use the key of a node.")
        act = {"open": "open", "expand": "expand", "mark": "select"}[then]
        return [{"do": "node", "id": list_id, "key": hits[0]["key"], "act": act}], {**about, "row": hits[0]["text"]}
    if kind == "table" and not row.isdigit():
        t = part.tables[list_id]
        hits = [t["top"] + i for i, cells in enumerate(t["cells"]) if row and any(str(v or "").strip().casefold() == row.casefold() for v in cells)]
        if len(hits) == 1:
            row = str(hits[0])
    if then == "expand" or not row.isdigit():
        raise Refused("NO_SUCH_ROW", f"There is not exactly one row '{row}' here. Give the row number as it is shown, such as 5.")
    n = int(row)
    if kind == "lines":
        if n not in part.lines or then not in ("open", "mark"):
            raise Refused("NO_SUCH_ROW", f"There is no line {row}. Lines: {', '.join(map(str, sorted(part.lines)))}.")
        parts = sorted(part.lines[n], key=lambda p: p[0])
        ticks = [c for _, _, c in parts if c["kind"] == "chk" and c.get("input")]
        if then == "mark":
            if not ticks:
                raise Refused("NO_INPUT", f"Line {row} cannot be marked.")
            return [{"do": "tick", "id": ticks[0]["id"], "on": True}], about
        target = next((c for _, _, c in parts if c["kind"] in ("lbl", "txt", "ctxt") and c["text"].strip()), parts[0][2])
        return [{"do": "focus", "id": target["id"]}, {"do": "key", "key": KEYS["choose"], "window": part.id}], about
    if kind == "list":
        g = part.lists[list_id]
        if n >= g["rows"] or then == "scroll":
            raise Refused("NO_SUCH_ROW", f"The list has rows 0 to {g['rows'] - 1}. It does not need scrolling.")
        if then == "mark":
            return [{"do": "cell", "id": list_id, "row": n, "column": "", "act": "select"}], about
        line = g["cells"][n - g["first"]] if 0 <= n - g["first"] < len(g["cells"]) else []
        column = next((c for c, v in zip(g["columns"], line) if v.strip()), g["columns"][0])
        return [{"do": "cell", "id": list_id, "row": n, "column": column, "act": "open"}], about
    t = part.tables[list_id]
    if then == "scroll":
        return [{"do": "scroll", "id": list_id, "to": min(n, max(0, t["rows"] - t["seen"]))}], about
    if not t["top"] <= n < t["top"] + len(t["cells"]):
        raise Refused("NO_SUCH_ROW", f"The table shows rows {t['top']} to {t['top'] + t['seen'] - 1}. Use then=scroll first.")
    if then == "mark":
        return [{"do": "row", "id": list_id, "row": n, "on": True}], about
    cells = t["cells"][n - t["top"]]
    column = next((c for c, v in zip(t["columns"], cells) if v and c["kind"] in ("txt", "ctxt")), None)
    if column is None:
        raise Refused("NO_SUCH_ROW", f"Row {row} is blank.")
    return [{"do": "focus", "id": f"{list_id}/{column['kind']}{column['name']}[{column['at']},{n - t['top']}]"},
            {"do": "key", "key": KEYS["choose"], "window": part.id}], about
