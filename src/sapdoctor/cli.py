"""The commands in a terminal: sap-doctor setup, check, chat, approve, and every way to look and read without an assistant."""
from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .app import Doctor, filters_from
from .approval import Approvals, in_terminal, in_window
from .errors import DoctorError
from .install import CHOICES, entry_text, setup
from .logs import KINDS
from .settings import RDP, THIS_PC, Settings


class Progress(list):
    """Shows what is being read, because over a remote desktop a search takes minutes."""

    def append(self, text: str) -> None:
        super().append(text)
        print(f"  {text}", file=sys.stderr, flush=True)


def arguments() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="sap-doctor", description="Finds out why something went wrong in SAP, and fixes it after you "
                                                                "approved the fix. Start with: sap-doctor setup")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="command")
    p = sub.add_parser("setup", help="where SAP runs, where fixes are allowed, and which AI you use")
    p.add_argument("--where", choices=[THIS_PC, RDP], default="", help="instead of the question")
    p.add_argument("--fixes-in", metavar="S4D/100,S4Q/200", help="instead of the question; \"\" for no system")
    p.add_argument("--ai", choices=[*CHOICES.values(), "none"], default="", help="instead of the question; none: leave all apps as they are")
    p.add_argument("--no-claude", action="store_true", help="the same as --ai none")
    p.add_argument("--show-entry", action="store_true", help="only show what another program needs to start SAP Doctor")
    sub.add_parser("check", help="is everything in place, from the settings to a table read in SAP?")
    sub.add_parser("chat", help="talk to SAP Doctor in this window, with your own key of Claude, OpenAI, Gemini or another service")
    p = sub.add_parser("approve", help="read a fix, then approve or reject it")
    p.add_argument("fix", nargs="?", default="", help="leave out for the newest one")
    p.add_argument("--window", action="store_true", help="in a window instead of this terminal")
    p = sub.add_parser("away", help="let SAP Doctor carry out its fixes for a few hours without asking, within limits that you set")
    p.add_argument("--words", default="", metavar="ZTEST", help="what your own data starts with; you can change it in the window")
    p.add_argument("--transport", default="")
    p.add_argument("--hours", type=float, default=3)
    sub.add_parser("status", help="which SAP windows are open, and which case")
    sub.add_parser("look", help="what an SAP window shows right now").add_argument("window", nargs="?", type=int)
    p = sub.add_parser("recent", help="errors that already happened, in all modules")
    p.add_argument("--since", default="", metavar="2026-12-23")
    p.add_argument("--until", default="", metavar="2026-12-24")
    p.add_argument("--user", default="")
    p.add_argument("--only", default="", metavar="idoc,job", help=f"only these kinds, which is faster: {', '.join(KINDS)}")
    p = sub.add_parser("explain", help="a message: explain F5 201, or: explain \"the message as it was shown\"")
    p.add_argument("message", nargs="+")
    p = sub.add_parser("describe", help="the fields of a table, for example: describe T001B period")
    p.add_argument("table")
    p.add_argument("words", nargs="*")
    p = sub.add_parser("read", help="rows of a table, for example: read VBRK VBELN=90001234 --fields VBELN,RFBSK")
    p.add_argument("table")
    p.add_argument("filters", nargs="+", metavar="FIELD=VALUE")
    p.add_argument("--fields", default="", metavar="FIELD,FIELD")
    sub.add_parser("diagnose", help="why did an invoice not reach accounting?").add_argument("billing_document")
    p = sub.add_parser("price", help="why does a sales order have no price?")
    p.add_argument("sales_order")
    p.add_argument("item", nargs="?", default="")
    sub.add_parser("cases", help="all cases so far")
    sub.add_parser("serve", help="the server for Claude Desktop and other programs; they start it themselves")
    return ap


def run(doctor: Doctor, args: argparse.Namespace):
    match args.cmd:
        case "status":
            return doctor.status()
        case "look":
            return doctor.look_at_screen(args.window)
        case "recent":
            kinds = [k.strip() for k in args.only.split(",") if k.strip()]
            return doctor.recent_errors(args.since, args.until, args.user, kinds or None)
        case "explain":
            first, *rest = args.message
            if rest and rest[0].isdigit() and len(rest[0]) <= 3 and len(first) <= 20:
                return doctor.explain_message(first, rest[0], text=" ".join(rest[1:]))
            return doctor.explain_message(text=" ".join(args.message))
        case "describe":
            return doctor.describe_table(args.table, " ".join(args.words))
        case "read":
            fields = [f.strip().upper() for f in args.fields.split(",") if f.strip()]
            return doctor.read_tables([{"table": args.table, "filters": filters_from(args.filters),
                                        "fields": fields or None}])["results"][0]
        case "diagnose":
            return doctor.diagnose_billing(args.billing_document)
        case "price":
            return doctor.diagnose_price(args.sales_order, args.item)
        case "cases":
            return doctor.list_cases() or {"cases": "none so far"}


def show(result) -> None:
    if isinstance(result, dict) and "text" in result:
        print(result["text"])
        return
    for item in result if isinstance(result, list) else [result]:
        for key, value in item.items():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                print(f"{key}:")
                for line in value:
                    print("  " + json.dumps(line, ensure_ascii=False))
            else:
                print(f"{key}: {value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}")
        print()


def approve(settings: Settings, fix_id: str, window: bool) -> int:
    approvals = Approvals(settings)
    fix_id = fix_id or approvals.newest()
    if not fix_id:
        print("There is no fix to approve.")
        return 1
    if window:
        return in_window(approvals, fix_id)
    if not sys.stdin.isatty():
        print("Only a person can approve a fix. Open a terminal and type: sap-doctor approve", file=sys.stderr)
        return 1
    return in_terminal(approvals, fix_id)


def main(argv: list[str] | None = None) -> int:
    args = arguments().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        match args.cmd:
            case "serve":
                from .server import Server
                Server(lambda: Doctor(Settings.load())).serve()
                return 0
            case "setup":
                if args.show_entry:
                    print(entry_text())
                    return 0
                given = None if args.fixes_in is None else [s for s in args.fixes_in.replace(",", " ").split()]
                return setup(args.where, given, "none" if args.no_claude else args.ai)
            case "check":
                from .check import check
                return check(Settings.load())
            case "approve":
                return approve(Settings.load(), args.fix, args.window)
            case "away":
                from .away import in_window as away_window
                approvals = Approvals(Settings.load())
                return away_window(approvals.away, approvals.folder, args.words, args.transport, args.hours)
            case "chat":
                from .chat import chat
                return chat(Settings.load())
        doctor = Doctor(Settings.load())
        doctor.notes = Progress()
        try:
            show(run(doctor, args))
        finally:
            doctor.close()
    except DoctorError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.", file=sys.stderr)
        return 1
    return 0
