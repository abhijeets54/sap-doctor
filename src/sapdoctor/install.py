"""sap-doctor setup: the questions, the folder for the remote desktop, and the connection to the AI."""
from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from dataclasses import dataclass
from datetime import datetime
from getpass import getpass
from pathlib import Path

from . import __version__
from .errors import DoctorError, Refused
from .link import connect, prepare_share
from .sap import place
from .services import CLAUDE, OTHER, SERVICES, models, save_key
from .settings import RDP, SYSTEM, THIS_PC, Settings, home, write, write_chat

NAME = "sap-doctor"
CONFIG = "claude_desktop_config.json"
STDIO = {"type": "stdio"}                  # some apps want the kind of server too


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


def connected(file: Path, more: dict | None = None) -> bool:
    try:
        return _content(file)["mcpServers"].get(NAME) == {**(more or {}), **entry()}
    except DoctorError:
        return False


def connect_claude(file: Path, more: dict | None = None) -> Path | None:
    """Add SAP Doctor and leave everything else as it is. Returns the copy of the old file, if there was one."""
    data, copy = _content(file), None
    if file.exists():
        copy = file.with_name(f"{file.stem}.before-sap-doctor-{datetime.now():%Y%m%d-%H%M%S}.json")
        copy.write_bytes(file.read_bytes())
    data["mcpServers"][NAME] = {**(more or {}), **entry()}
    file.parent.mkdir(parents=True, exist_ok=True)
    new = file.with_name(file.name + ".new")
    new.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(new, file)
    return copy


# -- other AI apps that start MCP servers on this PC -------------------------------------
def codex_text() -> str:
    """For the ChatGPT desktop app and Codex. A text in JSON is also a text in TOML."""
    def text(value) -> str:
        return json.dumps(value, ensure_ascii=False)
    own = entry()
    env = "".join(f"{k} = {text(v)}\n" for k, v in own.get("env", {}).items())
    return (f"[mcp_servers.{NAME}]\ncommand = {text(own['command'])}\nargs = {text(own['args'])}\n"
            f"startup_timeout_sec = 60\ntool_timeout_sec = 300\n" + (f"\n[mcp_servers.{NAME}.env]\n{env}" if env else ""))


def connect_codex(file: Path) -> Path | None:
    """Add SAP Doctor at the end of the file. A part that is there already is not touched."""
    old = file.read_text(encoding="utf-8-sig") if file.exists() else ""
    try:
        servers = tomllib.loads(old).get("mcp_servers", {})
        new = old + ("\n" if old.endswith("\n") or not old else "\n\n") + codex_text()
        if NAME in servers:
            raise Refused("CONNECTED_BEFORE", f"{file} has another part [mcp_servers.{NAME}] already. Replace it with this:\n\n{codex_text()}")
        tomllib.loads(new)
    except tomllib.TOMLDecodeError as exc:
        raise Refused("BAD_APP_SETTINGS", f"{file} is not valid ({exc}). Repair it first; nothing was changed.") from None
    copy = None
    if file.exists():
        copy = file.with_name(f"{file.stem}.before-sap-doctor-{datetime.now():%Y%m%d-%H%M%S}{file.suffix}")
        copy.write_bytes(file.read_bytes())
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(new, encoding="utf-8")
    return copy


def codex_connected(file: Path) -> bool:
    try:
        found = tomllib.loads(file.read_text(encoding="utf-8-sig"))["mcp_servers"][NAME]
        return {k: found.get(k) for k in ("command", "args", "env")} == {"env": None, **entry()}
    except (OSError, ValueError, LookupError, TypeError):
        return False


def codex_file() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"


@dataclass(frozen=True)
class App:
    label: str
    file: object                                # where its settings are
    connect: object
    connected: object


APPS = {
    "chatgpt": App("the ChatGPT desktop app or Codex", codex_file, connect_codex, codex_connected),
    "cursor": App("Cursor", lambda: Path.home() / ".cursor" / "mcp.json", lambda f: connect_claude(f, STDIO), lambda f: connected(f, STDIO)),
    "gemini-cli": App("Gemini CLI", lambda: Path.home() / ".gemini" / "settings.json", lambda f: connect_claude(f), lambda f: connected(f)),
}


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


CHOICES = {"1": "claude", "2": "chatgpt", "3": "cursor", "4": "gemini-cli", "5": "other", "6": "key"}


def ask_ai(ask) -> str:
    print("\nWhich AI do you want to use?\n  1  Claude Desktop (the one that is tested most)\n  2  the ChatGPT desktop app or Codex\n  3  Cursor\n"
          "  4  Gemini CLI\n  5  another app that can start MCP servers on this PC, such as VS Code or LM Studio\n"
          "  6  no app: a key of Claude, OpenAI, Gemini, OpenRouter or another service, in SAP Doctor's own chat")
    while True:
        answer = ask("Type a number from 1 to 6 [1]: ").strip() or "1"
        if answer in CHOICES:
            return CHOICES[answer]


def _ask_key(ask_hidden, service: str) -> str:
    """The key is not shown, so its length and end are said."""
    while True:
        key = "".join(c for c in ask_hidden("Paste the key (it is not shown), then press Enter: ") if "!" <= c <= "~")
        if key or service == OTHER:
            print(f"            a key with {len(key)} characters, ending in {key[-4:]}" if len(key) > 12 else "            no key" if not key else "")
            return key


def _ask_model(ask, names: list[str], suggested: str) -> str:
    fits = [n for n in names if n == suggested]
    suggested = suggested if fits or not names else ""
    while True:
        answer = ask(f"Model{f' [{suggested}]' if suggested else ''}, or a part of its name to search: ").strip()
        if not answer and suggested:
            return suggested
        if answer in names or (answer and not names):
            return answer
        found = [n for n in names if answer.casefold() in n.casefold()]
        print("  " + "\n  ".join(found[:40]) + (f"\n  and {len(found) - 40} more" if len(found) > 40 else "") if found else
              "The service has no such model for your key.")


def _own_chat(folder: Path, ask, ask_hidden) -> None:
    names = list(SERVICES)
    print("\nWhose key do you have?\n" + "\n".join(f"  {n}  {SERVICES[s].label}" for n, s in enumerate(names, 1)))
    while not (answer := ask(f"Type a number from 1 to {len(names)}: ").strip()).isdigit() or not 1 <= int(answer) <= len(names):
        pass
    service = names[int(answer) - 1]
    about, address = SERVICES[service], ""
    if service == OTHER:
        print("It needs the interface of OpenAI's chat completions. Most services and programs for local models have it.")
        while not re.match(r"https?://[^/\s]+", address := ask("Address, such as http://localhost:11434/v1: ").strip().rstrip("/")):
            pass
    else:
        print(f"You get a key here:  {about.key_page}" + (f"\n{about.note}" if about.note else ""))
    while True:
        key = _ask_key(ask_hidden, service)
        try:
            found = models(service, address or about.address, key)
            break
        except DoctorError as exc:
            print(f"That did not work. {exc}")
            if ask("Enter: try another key. s: save it anyway: ").strip().casefold() == "s":
                found = []
                break
    model = _ask_model(ask, found, about.model)
    file = save_key(folder, service, key) if key else None
    write_chat(folder, provider=service, model=model, key_from="", address=address)
    print(f"\nSaved       {about.label}, model {model}" + (f"\n            the key is in {file}. Keep it to yourself" if file else ""))
    if service == CLAUDE:
        print(f"            Claude needs one more package, once:  \"{sys.executable}\" -m pip install anthropic")
    print("            Start the chat with a double-click on chat.cmd, or with  sap-doctor chat")


def _app(name: str, ask) -> None:
    app = APPS[name]
    file, shown = app.file(), codex_text() if name == "chatgpt" else entry_text()
    if app.connected(file):
        print(f"SAP Doctor is connected to {app.label} already.")
        return
    ask(f"Quit {app.label} if it is open, then press Enter: ")
    try:
        copy = app.connect(file)
    except DoctorError as exc:
        print(str(exc) if exc.code == "CONNECTED_BEFORE" else f"{exc}\nOr add this to it yourself:\n\n{shown}")
        return
    print(f"Connected   {file}" + (f"\n            the old file is kept as {copy.name}" if copy else "")
          + f"\n            Start {app.label} again now, and switch its web search on.")


def _any_app() -> None:
    print("The app needs these settings for a local MCP server (also called stdio). Most apps, such as LM Studio, take this form:\n\n"
          f"{entry_text()}\n\nIn VS Code, the command  MCP: Open User Configuration  opens the file, and it takes this form:\n\n"
          + json.dumps({"servers": {NAME: {**STDIO, **entry()}}}, indent=2, ensure_ascii=False)
          + "\n\nApps that run only on a website, and phones, cannot reach SAP on this PC.")


def connect_ai(ai: str, folder: Path, ask, ask_hidden) -> None:
    print()
    if ai == "claude":
        _claude(ask)
    elif ai == "key":
        _own_chat(folder, ask, ask_hidden)
    elif ai == "other":
        _any_app()
    else:
        _app(ai, ask)


def setup(where: str = "", fixes_in: list[str] | None = None, ai: str = "", ask=input, ask_hidden=getpass) -> int:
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
    if ai != "none":
        connect_ai(ai or ask_ai(ask), folder, ask, ask_hidden)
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
        print("Claude Desktop was not found on this PC. Install it and run this again, or choose another AI.\n"
              f"This is what it needs, if you want to add it yourself:\n\n{entry_text()}")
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
