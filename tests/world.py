"""A small simulated SAP system, for tests without SAP and without Windows.

FakeLink answers like worker.ps1 does. The same world, written as JSON, also drives the simulated SAP GUI in tests/standin, which
the real worker works on; test_worker.py compares the two, so that this file cannot drift away from the worker.

A page describes one screen in the form in which the worker reports it (controls, buttons, tables, lists ...). "go" says where an
action leads: {"key 11": "saved"} or {"press <id>": {"to": .., "code": .., "bar": .., "do": [table changes]}}. With "ends", SAP
closes the window.
"""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime
from fnmatch import fnmatchcase

from sapdoctor.errors import ReadFailed, Refused
from sapdoctor.link import REFUSALS, WORKER_VERSION, Link
from tests.layouts import FIELDS

MENU = "SESSION_MANAGER"
KIND = re.compile(r"^(okcd|ctxt|txt|pwd|lbl|btn|chk|rad|cmb)")
CELL = re.compile(r"^(.*/tbl[^/]*(?:/[A-Z0-9_]+)*)/([a-z]+)([^\[/]*)\[(\d+),(\d+)\]$")


class Table:
    """fields: "MANDT* BUKRS* OPVAR WRBTR:CURR"; a star marks the key, the type follows the colon."""

    def __init__(self, fields: str, rows=(), delivery="C", kind="TRANSP", texts=None, locked=(), all_clients=False):
        self.names, self.keys, self.types, self.locked = [], set(), {}, locked
        for spec in fields.split():
            name, _, kind_of = spec.partition(":")
            if name.endswith("*"):
                name = name[:-1]
                self.keys.add(name)
            self.names.append(name)
            client = name in ("MANDT", "CLIENT", "MANDANT", "RCLNT") and len(self.names) == 1 and not all_clients
            self.types[name] = "CLNT" if client else kind_of or "CHAR"
            if client:
                self.locked = (*self.locked, name)               # SE16N shows the client without an input
        self.delivery, self.kind, self.texts, self.rows = delivery, kind, texts or {}, []
        for r in rows:
            self.add(**r)

    def add(self, **values) -> dict:
        unknown = set(values) - set(self.names)
        assert not unknown, f"unknown fields {unknown}"
        self.rows.append({n: "" for n in self.names} | {k: str(v) for k, v in values.items()})
        return self.rows[-1]


def shown(value: str) -> str:
    return datetime.strptime(value, "%Y-%m-%d").strftime("%d.%m.%Y") if re.fullmatch(r"\d{4}-\d\d-\d\d", value) else value


def stored(value: str) -> str:
    return datetime.strptime(value, "%d.%m.%Y").strftime("%Y-%m-%d") if re.fullmatch(r"\d\d\.\d\d\.\d{4}", value) else value


def fits(value: str, low: str, high: str) -> bool:
    low, high = stored(low), stored(high)
    if "*" in low:
        return fnmatchcase(value, low)
    if high and value.isdigit() and low.isdigit() and high.isdigit():
        return int(low) <= int(value) <= int(high)
    return low <= value <= high if high else value == low


class World:
    def __init__(self, tables: dict[str, Table] | None = None, pages: dict | None = None, windows: list[dict] | None = None,
                 system="S4D", client="100", user="TESTER", client_kind="T", changes="1"):
        self.tables, self.pages = dict(tables or {}), pages or {}
        self.windows = windows or [{"transaction": MENU}]
        self.system, self.client, self.user, self.closed = system, client, user, []
        self.quirks: dict[str, bool] = {}               # what the simulated SAP GUI does as some of its versions do
        self.tables.setdefault("USR01", Table("MANDT* BNAME* DATFM DCPFM", [{"BNAME": user, "DATFM": "1"}], "A"))
        self.tables.setdefault("T000", Table("MANDT* MTEXT CCCATEGORY CCCORACTIV", [
            {"MANDT": client, "MTEXT": "Test", "CCCATEGORY": client_kind, "CCCORACTIV": changes}], "C", all_clients=True))
        self.dictionary()

    def dictionary(self) -> None:
        """The ABAP Dictionary describes every table of this world."""
        own = {"DD02L": Table(FIELDS["DD02L"], (), "S"), "DD03M": Table(FIELDS["DD03M"], (), "S", "VIEW"),
               "DD03L": Table(FIELDS["DD03L"], (), "S")}
        for name, t in {**self.tables, **own}.items():
            own["DD02L"].add(TABNAME=name, AS4LOCAL="A", TABCLASS=t.kind, CONTFLAG=t.delivery, AS4DATE="2026-01-31",
                             CLIDEP="X" if t.types[t.names[0]] == "CLNT" else "")
            for n, f in enumerate(t.names, 1):
                text, check, domain = (*t.texts.get(f, ("", "", "")), "", "", "")[:3]
                same = {"TABNAME": name, "FIELDNAME": f, "POSITION": f"{n:04d}", "KEYFLAG": "X" if f in t.keys else "",
                        "DATATYPE": t.types[f], "LENG": "000040", "CHECKTABLE": check, "DOMNAME": domain or f}
                own["DD03M"].add(**same, DDLANGUAGE="EN", DDTEXT=text or f.title())
                own["DD03L"].add(**same, AS4LOCAL="A")
        self.tables.update(own)

    def json(self) -> str:
        tables = {n: {"fields": t.names, "locked": list(t.locked), "rows": [list(r.values()) for r in t.rows]}
                  for n, t in self.tables.items()}
        return json.dumps({"system": self.system, "client": self.client, "user": self.user, "tables": tables, "pages": self.pages,
                           "windows": self.windows, "closed_tables": self.closed, **self.quirks})


class Window:
    def __init__(self, number: int, handle: int):
        self.number, self.handle, self.key = number, handle, f"con[0]/{number}/{handle}"
        self.code, self.name, self.page, self.focus, self.busy = MENU, "", {}, "", False
        self.typed, self.tops, self.chosen, self.list = {}, {}, [], None


class Trouble(Exception):
    def __init__(self, code: str, text: str, acted: bool = False):
        super().__init__(text)
        self.code, self.acted = code, acted


class FakeLink(Link):
    def __init__(self, world: World):
        super().__init__()
        self.world, self.windows, self.handles = world, [], 4000
        self.mine, self.hold, self.asked, self.fail = set(), set(), [], {}
        for w in world.windows:
            self._add(w["transaction"], w.get("page", "start"))

    def ask(self, op: str, patience: float = 0, **args) -> dict:
        args = json.loads(json.dumps(args))
        self.asked.append((op, args))
        try:
            if op in self.fail:
                raise self.fail.pop(op)
            answer = getattr(self, "do_" + op)(args)
        except Trouble as exc:
            error = (Refused if exc.code in REFUSALS else ReadFailed)(exc.code, str(exc))
            error.unsure = exc.acted
            raise error from None
        return json.loads(json.dumps(answer))

    # -- windows ------------------------------------------------------------------
    def _add(self, code: str, page: str) -> Window:
        self.handles += 1
        number = next(n for n in range(1, 99) if all(w.number != n for w in self.windows))
        w = Window(number, self.handles)
        self.windows.append(w)
        self.show(w, code, page)
        return w

    def facts(self, w: Window) -> dict:
        if w.busy:
            return {"key": "", "connection": "con[0]", "busy": True}
        return {"key": w.key, "connection": "con[0]", "busy": False, "number": w.number, "system": self.world.system,
                "client": self.world.client, "user": self.world.user, "language": "EN", "transaction": w.code,
                "program": w.page.get("program", ""), "screen": str(w.page.get("screen", 100)), "title": self.title(w),
                "mine": w.key in self.mine, "look_only": False}

    def do_hello(self, _) -> dict:
        return {"version": WORKER_VERSION, "powershell": "7", "sap_gui": "8000.1.5", "problem": None}

    def do_windows(self, _) -> dict:
        return {"windows": [self.facts(w) for w in self.windows], "notes": []}

    def _find(self, key: str, mine: bool = False) -> Window:
        if mine and key not in self.mine:
            raise Trouble("NOT_MY_WINDOW", "SAP Doctor works only in a window that it opened itself.")
        for w in self.windows:
            if w.key == key:
                return w
        self.mine.discard(key)
        raise Trouble("WINDOW_GONE", "This SAP window is not open any more.")

    def do_open(self, a: dict) -> dict:
        self._find(a["from"])
        for w in self.windows:
            if w.key in self.mine - self.hold:
                return self.facts(w)
        if len(self.windows) >= 6:
            raise Trouble("TOO_MANY_WINDOWS", "All 6 SAP windows of this logon are open. Close one that you do not need.")
        w = self._add(MENU, "")
        self.mine.add(w.key)
        return self.facts(w)

    def do_hold(self, a: dict) -> dict:
        self._find(a["window"], True)
        (self.hold.add if a["on"] else self.hold.discard)(a["window"])
        return {}

    def do_close(self, a: dict) -> dict:
        w = self._find(a["window"], True)
        if len(self.windows) < 2:
            return {"closed": False}
        self.windows.remove(w)
        self.mine.discard(w.key)
        return {"closed": True}

    def do_picture(self, a: dict) -> dict:
        self._find(a["window"])
        return {"png": "iVBORwECAw=="}

    # -- what a window shows ---------------------------------------------------------
    @staticmethod
    def title(w: Window) -> str:
        return w.page.get("title", "SAP Easy Access")

    def show(self, w: Window, code: str, page: str) -> None:
        w.code, w.name, w.typed, w.tops, w.chosen, w.list = code, page, {}, {}, [], None
        if code in self.world.pages:
            w.page = copy.deepcopy(self.world.pages[code][page])
        else:
            w.page = {}
            if code == "SE16N":
                w.page = {"title": "General Table Display", "program": "SAPLSE16N", "screen": 100}
            elif code != MENU:
                w.code, w.page = MENU, {"title": "SAP Easy Access", "bar": {
                    "type": "E", "class": "S#", "number": "343", "text": f"Transaction {code} does not exist"}}

    def go(self, w: Window, what: str) -> None:
        where = w.page.get("go", {})
        if what not in where:
            raise Trouble("SAP_GUI", f"{w.code} {w.name}: '{what}' leads nowhere")
        to = where[what] if isinstance(where[what], dict) else {"to": where[what]}
        for effect in to.get("do", []):
            self._effect(w, effect)
        if to.get("ends"):
            self.windows.remove(w)
            raise Trouble("SAP_GUI", "The object has disconnected from its clients.", acted=True)
        code, page = to.get("code") or w.code, to.get("to") or w.name
        kept = dict(w.typed) if self.under(code, page) == self.under(w.code, w.name) else {}
        self.show(w, code, page)
        w.typed.update(kept)
        if "bar" in to:
            w.page["bar"] = to["bar"]

    def under(self, code: str, page: str) -> tuple[str, str]:
        """A popup page lies "over" the page it belongs to. What was typed there is still there when the popup is gone."""
        return code, self.world.pages.get(code, {}).get(page, {}).get("over") or page

    def _effect(self, w: Window, effect: dict) -> None:
        def value(v):
            return stored(w.typed.get(v[1:], "")) if str(v).startswith("=") else str(v)
        table = self.world.tables[effect["table"]]
        where = {k: value(v) for k, v in effect.get("where", {}).items()}
        values = {k: value(v) for k, v in effect.get("values", {}).items()}
        if effect["change"] == "add":
            table.add(**{**where, **values})
            return
        hits = [r for r in table.rows if all(r[k] == v for k, v in where.items())]
        for r in hits:
            r.update(values)
        if effect["change"] == "delete":
            table.rows = [r for r in table.rows if r not in hits]

    def status(self, w: Window) -> dict:
        bar = w.page.get("bar") or {}
        out = {k: str(bar.get(k, "")) for k in ("type", "class", "number", "text")}
        told = [str(v) for v in bar.get("values", [])]
        return {**out, "values": (told + [""] * 4)[:4] if out["type"] or out["text"] else []}

    def state(self, w: Window) -> dict:
        return {"system": self.world.system, "client": self.world.client, "user": self.world.user, "transaction": w.code,
                "program": w.page.get("program", ""), "screen": str(w.page.get("screen", 100)),
                "windows": [{"id": f"wnd[{n}]", "title": p.get("title", "SAP Easy Access")} for n, p in enumerate(self.layers(w))],
                "status": self.status(w)}

    @staticmethod
    def layers(w: Window) -> list[dict]:
        return [w.page, *w.page.get("popups", [])]

    def place(self, w: Window, cid: str) -> str:
        m = CELL.match(cid)
        return f"{m[1]}/{m[2]}{m[3]}[{m[4]},{int(m[5]) + w.tops.get(m[1], 0)}]" if m else cid

    def control(self, w: Window, c: dict) -> dict:
        last = c["id"].rsplit("/", 1)[-1]
        kind = KIND.match(last)[0]
        if kind in ("lbl", "pwd"):
            return {"id": c["id"], "kind": kind, "text": c.get("text", "") if kind == "lbl" else ""}
        out = {"id": c["id"], "kind": kind, "text": c.get("text", ""), "input": c.get("input", False), "tip": c.get("tip", "")}
        was = w.typed.get(c["id"])
        if kind in ("chk", "rad"):
            out["on"] = c.get("on", False) if was is None else was == "X"
        elif kind == "cmb":
            out["key"] = c.get("key", "") if was is None else was
            out["text"] = dict(map(tuple, c.get("choices", []))).get(out["key"], out["text"])
        elif was is not None:
            out["text"] = was
        if out["input"] and not out["text"].strip("_ ?"):
            out["need"] = c.get("need", False)
        if kind not in ("chk", "rad") and not last.endswith("]"):
            out["label"] = c.get("label", "")
        return out

    def table(self, w: Window, t: dict) -> dict:
        cells, top = t.get("cells", []), w.tops.get(t["id"], 0)
        seen = t.get("seen", len(cells))
        columns = [{"at": n, "kind": c["kind"], "name": c["name"], "title": c.get("title", ""), "input": c.get("input", False)}
                   for n, c in enumerate(t["columns"]) if cells and cells[top][n] is not None]
        rows = []
        for r, line in enumerate(cells[top:top + seen]):
            row = [w.typed.get(f"{t['id']}/{c['kind']}{c['name']}[{c['at']},{top + r}]", line[c["at"]]) for c in columns]
            rows.append(row)
        return {"id": t["id"], "rows": t.get("rows", len(cells)), "seen": seen, "top": top, "columns": columns, "cells": rows}

    def screen(self, w: Window, wish: dict | None) -> dict:
        wish, out = wish or {}, self.state(w)
        out["parts"] = []
        for n, p in enumerate(self.layers(w)):
            texts = [{"id": t["id"], "text": w.typed.get(t["id"], t["text"]), "input": t.get("input", False)} for t in p.get("texts", [])]
            trees = [{"id": t["id"], "total": len(t["nodes"]), "nodes": [
                {"key": k["key"], "text": k["text"], **({"folder": True, "open": k.get("open", False)} if k.get("folder") else {}),
                 "level": k.get("level", 0)} for k in t["nodes"]]} for t in p.get("trees", [])]
            out["parts"].append({
                "id": f"wnd[{n}]", "title": p.get("title", "SAP Easy Access"), "dialog": p.get("dialog", "") if n else "", "cut": False,
                "scroll": p.get("scroll"), "controls": [self.control(w, c) for c in p.get("controls", [])],
                "buttons": [{"id": b["id"], "tool": b.get("tool", ""), "text": b.get("text", ""), "tip": b.get("tip", "")}
                            for b in p.get("buttons", [])],
                "tabs": [{"id": t["id"], "text": t["text"], "on": t.get("on", False)} for t in p.get("tabs", [])],
                "tables": [self.table(w, t) for t in p.get("tables", [])],
                "lists": [self._list(w, g, g.get("first", 0), wish.get("rows", 25)) for g in p.get("lists", [])], "trees": trees, "texts": texts,
                "menus": [{"id": m["id"], "text": m["text"]} for m in p.get("menus", [])] if wish.get("menus") and not n else [],
                "unread": ["web page"] * len(p.get("unread", []))})
        return out

    @staticmethod
    def _list(w: Window, g: dict, first: int, count: int) -> dict:
        rows = [[w.typed.get(f"{g['id']} {first + r} {c}", v) for c, v in zip(g["columns"], line)]
                for r, line in enumerate(g["cells"][first:first + count])]
        return {"id": g["id"], "rows": len(g["cells"]), "first": first, "columns": g["columns"], "cells": rows,
                "titles": g.get("titles") or [""] * len(g["columns"])}

    def do_look(self, a: dict) -> dict:
        return self.screen(self._find(a["window"]), a.get("wish"))

    # -- steps --------------------------------------------------------------------------
    def do_steps(self, a: dict) -> dict:
        w, done, stopped, problem = self._find(a["window"], True), [], "", None
        now, when = self.state(w), a.get("when") or {}
        for name in ("transaction", "program", "screen"):
            if name in when and when[name] != now[name]:
                raise Trouble("SCREEN_CHANGED", "The SAP window shows another screen now.")
        if "windows" in when and when["windows"] != len(now["windows"]):
            raise Trouble("SCREEN_CHANGED", "A popup was opened or closed in the SAP window.")
        count = len(now["windows"])
        for n, step in enumerate(a["steps"]):
            try:
                done.append(self.act(w, step) or {})
            except Trouble as exc:
                if exc.acted:
                    raise
                stopped, problem = "problem", {"code": exc.code, "text": str(exc)}
                break
            if step["do"] in ("type", "tick", "choose", "choices", "focus", "list", "write") or n == len(a["steps"]) - 1:
                continue
            now = self.state(w)
            if len(now["windows"]) > count or now["status"]["type"] in ("E", "A", "X"):
                stopped = "popup" if len(now["windows"]) > count else "message"
                break
            count = len(now["windows"])
        screen = self.screen(w, a["look"]) if a.get("look") else self.state(w)
        return {"done": done, "stopped": stopped, "problem": problem, "screen": screen}

    def _items(self, w: Window) -> dict[str, dict]:
        """Every control on the screen by its id."""
        out = {}
        for p in self.layers(w):
            out.update({c["id"]: {**c, **self.control(w, c)} for c in p.get("controls", [])})
            for name in ("tabs", "lists", "trees", "texts", "menus"):
                out.update({i["id"]: i for i in p.get(name, [])})
            out.update({b["id"]: b for b in p.get("buttons", []) if not b.get("tool")})
            for t in p.get("tables", []):
                seen = self.table(w, t)
                out[t["id"]] = t
                for r, row in enumerate(seen["cells"]):
                    for c, v in zip(seen["columns"], row):
                        out[f"{t['id']}/{c['kind']}{c['name']}[{c['at']},{r}]"] = {
                            "text": v, "on": v == "X", "input": c["input"] and v is not None}
        return out

    def act(self, w: Window, s: dict) -> dict | None:
        cid, do = s.get("id", ""), s["do"]
        if do in ("goto", "leave"):
            for _ in range(4):
                if len(self.layers(w)) > 1:
                    self.go(w, "key 12")
            self.show(w, s["code"] if do == "goto" else MENU, "start")
            return None
        if do == "key":
            if s["window"] != f"wnd[{len(self.layers(w)) - 1}]":
                raise Trouble("SAP_GUI", "The window is not active.")
            self.go(w, f"choose {w.focus}" if s["key"] == 2 else f"key {s['key']}")
            return None
        if do == "tool":
            self.go(w, f"tool {cid} {s['tool']}")
            return None
        if do == "scroll" and cid.endswith("/usr"):
            self.go(w, f"scroll {s['to']}")
            return {"now": s["to"]}
        item = self._items(w).get(cid)
        if item is None:
            raise Trouble("NOT_ON_SCREEN", f"{cid} is not on the screen.")
        return getattr(self, "act_" + do)(w, cid, item, s)

    def _put(self, w: Window, cid: str, item: dict, value: str, was) -> dict:
        if not item.get("input"):
            raise Trouble("NO_INPUT", f"{cid} does not take a value.")
        w.typed[self.place(w, cid)] = value
        return {"was": was, "now": value}

    def act_type(self, w, cid, item, s):
        return self._put(w, cid, item, s["text"], item["text"])

    def act_tick(self, w, cid, item, s):
        return {**self._put(w, cid, item, "X" if s["on"] else "", item["on"]), "now": s["on"]}

    def act_choose(self, w, cid, item, s):
        return self._put(w, cid, item, s["key"], item["key"])

    def act_choices(self, w, cid, item, s):
        return {"choices": [{"key": k, "text": t} for k, t in item["choices"]]}

    def act_pick(self, w, cid, item, s):
        self.go(w, f"pick {cid}")

    def act_press(self, w, cid, item, s):
        if (item.get("text", ""), item.get("tip", "")) != (s["text"], s["tip"]):
            raise Trouble("SCREEN_CHANGED", f"The button is now '{item.get('text', '')}', not '{s['text']}'.")
        self.go(w, f"press {cid}")

    def act_focus(self, w, cid, item, s):
        w.focus = cid

    def act_write(self, w, cid, item, s):
        return {"now": self._put(w, cid, item, s["text"], item["text"])["now"]}

    def act_scroll(self, w, cid, item, s):
        w.tops[cid] = s["to"]
        return {"now": s["to"]}

    def act_row(self, w, cid, item, s):
        w.chosen = [r for r in w.chosen if r != s["row"]] + ([s["row"]] if s["on"] else [])

    def act_cell(self, w, cid, item, s):
        if s["act"] == "select":
            w.chosen = [s["row"]]
        elif s["act"] == "type":
            if s["column"] not in item.get("inputs", []):
                raise Trouble("NO_INPUT", f"{s['column']} in row {s['row']} does not take a value.")
            was = item["cells"][s["row"]][item["columns"].index(s["column"])]
            w.typed[f"{cid} {s['row']} {s['column']}"] = s["text"]
            return {"was": was, "now": s["text"]}
        else:
            self.go(w, f"enter {cid}" if s["act"] == "enter" else f"{s['act']} {cid} {s['row']}")

    def act_node(self, w, cid, item, s):
        if s["act"] != "select":
            self.go(w, f"{s['act']} {cid} {s['key']}")

    def act_list(self, w, cid, item, s):
        return self._list(w, item, s["first"], s["count"])

    # -- tables --------------------------------------------------------------------------------
    def do_table(self, a: dict) -> dict:
        w, name = self._find(a["window"], True), a["table"]
        self.show(w, a["transaction"], "start")
        if w.code != a["transaction"]:
            return {"problem": "NOT_OPEN", "screen": self.state(w)}
        if name in self.world.closed or name not in self.world.tables:
            text = f"You are not authorized to view table {name}" if name in self.world.closed else \
                f"Table {name} is not active in the Dictionary"
            w.page["bar"] = {"type": "E", "class": "MO", "number": "417" if name in self.world.closed else "007", "text": text}
            return {"problem": "TABLE_NOT_SHOWN", "screen": self.state(w)}
        if name in self.world.quirks.get("hidden_tables", ()):            # SE16N keeps showing the table from before
            return {"problem": "TABLE_NOT_SHOWN", "screen": self.state(w)}
        t = self.world.tables[name]
        if missing := [f["field"] for f in a["filters"] if f["field"] not in t.names]:
            return {"problem": "NO_SUCH_FIELD", "screen": self.state(w), "missing": missing, "fields": t.names}
        locked = [f for f in t.names if f in t.locked and any(g["field"] == f for g in a["filters"])]
        typed = [f for f in a["filters"] if f["field"] not in locked]
        if not typed:
            return {"problem": "FILTER_LOCKED", "screen": self.state(w), "locked": locked}
        hits = [r for r in t.rows if all(fits(r[f["field"]], f["low"], f["high"]) for f in typed if f["low"] or f["high"])][:a["hits"]]
        out = {"problem": "", "locked": locked, "limit": a["hits"], "total": len(hits), "columns": [], "cells": []}
        if not hits:
            w.page["bar"] = {"type": "E", "class": "WUSL", "number": "002", "text": "No values found"}
            return {**out, "screen": self.state(w)}
        w.page.update(title=f"{name}: Display of Entries Found", screen=200)
        columns = a["columns"] or t.names
        if missing := [c for c in columns if c not in t.names]:
            return {**out, "problem": "NO_SUCH_FIELD", "total": 0, "missing": missing, "fields": t.names, "screen": self.state(w)}
        return {**out, "screen": self.state(w), "columns": columns,
                "cells": [[shown(r[c]) for c in columns] for r in hits[:a["rows"]]]}
