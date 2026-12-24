"""sap-doctor setup: the two questions, the folder for the remote desktop, and the entry in Claude Desktop."""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

from . import __version__
from .errors import DoctorError, Refused
from .link import connect, prepare_share
from .sap import place
from .settings import RDP, SYSTEM, THIS_PC, Settings, home, write

NAME = "sap-doctor"
CONFIG = "claude_desktop_config.json"


# -- Claude Desktop and other programs that use MCP servers ------------------------------
def entry() -> dict:
    """How another program starts SAP Doctor on this PC."""
    source = Path(__file__).resolve().parents[1]
    env = {} if "site-packages" in source.parts else {"PYTHONPATH": str(source)}
    if folder := os.environ.get("SAP_DOCTOR_HOME"):
        env["SAP_DOCTOR_HOME"] = str(Path(folder).resolve())
    return {"command": sys.executable, "args": ["-m", "sapdoctor", "serve"], **({"env": env} if env else {})}


def entry_text() -> str:
    return json.dumps({"mcpServers": {NAME: entry()}}, indent=2, ensure_ascii=False)


def claude_files(platform: str = sys.platform) -> list[Path]:
    """The settings of Claude Desktop. The version from the Microsoft Store keeps its own, so there may be two."""
    env = os.environ
    if platform == "win32":
        folders = [Path(env["APPDATA"], "Claude")] if env.get("APPDATA") else []
        if env.get("LOCALAPPDATA"):
            folders += sorted(Path(env["LOCALAPPDATA"], "Packages").glob("Claude_*/LocalCache/Roaming/Claude"))
    elif platform == "darwin":
        folders = [Path.home() / "Library" / "Application Support" / "Claude"]
    else:
        folders = [Path.home() / ".config" / "Claude"]
    return [f / CONFIG for f in folders if f.is_dir()]


def _content(file: Path) -> dict:
    try:
        data = json.loads(file.read_text(encoding="utf-8-sig") or "{}") if file.exists() else {}
    except ValueError as exc:
        raise Refused("BAD_CLAUDE_SETTINGS", f"{file} is not valid JSON ({exc}). Repair it first; nothing was changed.") from None
    if not isinstance(data, dict) or not isinstance(data.setdefault("mcpServers", {}), dict):
        raise Refused("BAD_CLAUDE_SETTINGS", f"{file} is written in another way than expected. Nothing was changed.")
    return data


def connected(file: Path) -> bool:
    try:
        return _content(file)["mcpServers"].get(NAME) == entry()
    except DoctorError:
        return False


def connect_claude(file: Path) -> Path | None:
    """Add SAP Doctor and leave everything else as it is. Returns the copy of the old file, if there was one."""
    data, copy = _content(file), None
    if file.exists():
        copy = file.with_name(f"{file.stem}.before-sap-doctor-{datetime.now():%Y%m%d-%H%M%S}.json")
        copy.write_bytes(file.read_bytes())
    data["mcpServers"][NAME] = entry()
    new = file.with_name(file.name + ".new")
    new.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(new, file)
    return copy


def store_python() -> bool:
    """Python from the Microsoft Store: Windows gives it a private copy of AppData, so Claude would not see the entry."""
    return sys.platform == "win32" and any(p in ("WindowsApps",) or p.startswith("PythonSoftwareFoundation") for p in
                                           Path(sys.executable).parts + Path(sys.base_prefix).parts)


# -- the remote desktop ------------------------------------------------------------------
def seen_from_rdp(folder: Path) -> str:
    """The same folder inside the remote desktop: C:\\Users\\Me is \\\\tsclient\\C\\Users\\Me there."""
    text = str(folder)
    return rf"\\tsclient\{text[0].upper()}{text[2:]}" if re.match(r"[A-Za-z]:\\", text) else text


def rdp_text(settings: Settings, code: str) -> str:
    drive = f"drive {str(settings.share)[:2]}" if re.match(r"[A-Za-z]:\\", str(settings.share)) else "this folder"
    return f"""In the remote desktop
  1. Share {drive} when you connect: Remote Desktop Connection, Show Options, Local Resources, More, Drives.
     If you are connected without it, disconnect and connect again.
  2. Log on to SAP there.
  3. Open this folder there, in the File Explorer:  {seen_from_rdp(settings.share)}
  4. Start start-worker.cmd in it and leave its window open. It asks once for this pairing code:

         {code}

     The code makes sure that only your SAP Doctor can use the worker. Keep it to yourself."""


# -- the conversation ----------------------------------------------------------------------
def ask_where(now: str, ask) -> str:
    print("\nWhere does SAP GUI run?\n  1  on this PC\n  2  in a remote desktop (RDP)")
    while True:
        answer = ask(f"Type 1 or 2 [{2 if now == RDP else 1}]: ").strip()
        if answer in ("", "1", "2"):
            return {"": now, "1": THIS_PC, "2": RDP}[answer]


def logged_on(settings: Settings) -> list[str]:
    """Systems that are open right now, if SAP GUI runs on this PC. Only a help for the question."""
    try:
        link = connect(settings)
        try:
            return sorted({place(w) for w in link.ask("windows", patience=30)["windows"] if place(w)})
        finally:
            link.close()
    except (DoctorError, OSError):
        return []


def ask_systems(now: tuple[str, ...], open_now: list[str], ask) -> list[str]:
    print("\nIn which SAP systems may SAP Doctor change something, after you approved each fix? Write system ID and client, such as\n"
          "S4D/100, with commas between several. Use a development or test system. Diagnosis works in every system.")
    if open_now:
        print(f"You are logged on to {', '.join(open_now)}.")
    while True:
        answer = ask(f"Systems for fixes [{', '.join(now) or 'none'}]: ").strip().upper()
        given = [s for s in re.split(r"[\s,;]+", answer) if s]
        if not answer:
            return list(now)
        if given in (["NONE"], ["-"]):
            return []
        if all(SYSTEM.match(s) for s in given):
            return given
        print("That is not a system and client such as S4D/100.")


def setup(where: str = "", fixes_in: list[str] | None = None, claude: bool = True, ask=input) -> int:
    """Asks only for what was not given. Running it again changes the answers and keeps every other setting."""
    folder = home()
    before = Settings.load(folder)
    print(f"SAP Doctor {__version__}")
    where = where or ask_where(before.where, ask)
    if fixes_in is None:
        now = logged_on(Settings(folder)) if where == THIS_PC and sys.platform == "win32" else []
        fixes_in = ask_systems(before.change_systems, now, ask)
    settings = write(folder, where, fixes_in)
    print(f"\nSettings    {settings.file}\n            fixes allowed in {', '.join(settings.change_systems) or 'no system'}")
    if where == RDP:
        code = prepare_share(settings)
        print(f"\n{rdp_text(settings, code)}")
    if claude:
        print()
        _claude(ask)
    print("\nNext: log on to SAP" + (", start the worker in the remote desktop" if where == RDP else "") + ", then run  sap-doctor check")
    return 0


def _claude(ask) -> None:
    files = claude_files()
    if files and store_python():
        print("Claude Desktop: your Python comes from the Microsoft Store, which cannot change Claude's settings. In Claude Desktop,\n"
              "open Settings, Developer, Edit Config, and add this. If there are other servers, add only the part \"sap-doctor\":\n\n"
              f"{entry_text()}")
        return
    if not files:
        print("Claude Desktop was not found on this PC. Install it and run this again, or use  sap-doctor chat  or another\n"
              f"program that works with MCP servers. It needs this:\n\n{entry_text()}")
        return
    if all(connected(f) for f in files):
        print("Claude Desktop is connected already.")
        return
    ask("Claude Desktop: quit it completely if it is open (right-click its icon next to the clock, Quit), then press Enter: ")
    for file in files:
        if not connected(file):
            copy = connect_claude(file)
            print(f"Connected   {file}" + (f"\n            the old file is kept as {copy.name}" if copy else ""))
    print("            Start Claude Desktop again now.")
