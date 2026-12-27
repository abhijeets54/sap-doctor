"""The settings file and the folder that everything of SAP Doctor is kept in."""
from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .errors import Refused

THIS_PC, RDP = "this-pc", "rdp"
SYSTEM = re.compile(r"^[A-Z][A-Z0-9]{2}/\d{3}$")
# What stays closed for fixes until the user opens it here, in their own file.
EXTRAS = {"production": "clients that SAP marks as productive", "users_and_roles": "users, roles and authorizations",
          "transport_release": "releasing transport requests", "hr_data": "personnel and payroll data"}


def home() -> Path:
    return Path(os.environ.get("SAP_DOCTOR_HOME") or Path.home() / ".sap-doctor")


@dataclass
class Settings:
    folder: Path = field(default_factory=home)
    where: str = THIS_PC                          # where SAP GUI runs: this-pc or rdp
    read_systems: tuple[str, ...] = ()            # empty: every system you are logged on to
    change_systems: tuple[str, ...] = ()          # fixes are only possible here, such as S4D/100
    extras: frozenset[str] = frozenset()
    table_transaction: str = "SE16N"
    blocked_tables: tuple[str, ...] = ()
    display_transactions: tuple[str, ...] = ()    # more transactions of your own that only show something
    look_up: bool = True                          # every fix is looked up on the web first
    max_rows: int = 200
    max_reads_per_case: int = 60
    max_reads_per_diagnosis: int = 25
    answer_within: float = 45.0
    approval: str = "window"                      # window or terminal
    chat: dict = field(default_factory=dict)

    @property
    def file(self) -> Path:
        return self.folder / "settings.toml"

    def stamp(self) -> int:
        return self.file.stat().st_mtime_ns if self.file.exists() else 0

    @property
    def share(self) -> Path:
        """The folder that the remote desktop sees too."""
        return self.folder / "rdp"

    @classmethod
    def load(cls, folder: Path | None = None) -> "Settings":
        folder = Path(folder) if folder else home()
        file = folder / "settings.toml"
        if not file.exists():
            return cls(folder)
        try:
            data = tomllib.loads(file.read_text(encoding="utf-8-sig"))
        except tomllib.TOMLDecodeError as exc:
            raise Refused("BAD_SETTINGS", f"{file} cannot be read: {exc}") from None
        sap, fixes, reading, limits = (data.get(k, {}) for k in ("sap", "fixes", "reading", "limits"))
        where = str(sap.get("where", THIS_PC))
        if where not in (THIS_PC, RDP):
            raise Refused("BAD_SETTINGS", f"{file}: 'where' is \"{THIS_PC}\" or \"{RDP}\", not \"{where}\".")
        return cls(folder, where, systems(file, sap.get("read_systems", [])), systems(file, fixes.get("systems", [])),
                   frozenset(name for name in EXTRAS if fixes.get(name) is True),
                   str(reading.get("table_transaction", "SE16N")).upper(),
                   tuple(str(t).upper() for t in reading.get("blocked_tables", [])),
                   tuple(str(t).upper() for t in reading.get("display_transactions", [])), reading.get("look_up") is not False,
                   min(max(int(limits.get("rows", 200)), 1), 500),
                   min(max(int(limits.get("reads_per_case", 60)), 1), 300),
                   min(max(int(limits.get("reads_per_diagnosis", 25)), 1), 40),
                   min(max(float(limits.get("answer_within_seconds", 45)), 5), 220),
                   "terminal" if fixes.get("approve_in") == "terminal" else "window", dict(data.get("chat", {})))


def systems(file: Path, names: list) -> tuple[str, ...]:
    out = tuple(str(n).strip().upper() for n in names)
    if wrong := [n for n in out if not SYSTEM.match(n)]:
        raise Refused("BAD_SETTINGS", f"{file}: write a system as \"S4D/100\" (system ID and client), not \"{wrong[0]}\".")
    return out


TEMPLATE = """# Settings of SAP Doctor. Change them here; SAP Doctor itself cannot.

[sap]
# "this-pc": SAP GUI runs on this PC. "rdp": it runs in a remote desktop.
where = "this-pc"
read_systems = []            # empty: every system you are logged on to. Or only some: ["S4D/100"]

[fixes]
# Fixes are only possible in these systems, such as ["S4D/100"], and only after you approved each one. Empty: no fixes at all.
systems = []
approve_in = "window"        # "window" or "terminal"
production = false           # true: also in clients that SAP marks as productive
users_and_roles = false      # true: also changes to users, roles and authorizations
transport_release = false    # true: also releasing transport requests
hr_data = false              # true: also reading and changing personnel and payroll data

[reading]
table_transaction = "SE16N"  # or your own copy of it, such as "ZSE16N"
blocked_tables = []          # tables that SAP Doctor must not read
display_transactions = []    # more transactions that only show something, such as "ZSTATUS"
look_up = true               # look every fix up on the web first, in SAP's documentation and the SAP Community. false: no web search

[limits]
rows = 200                   # most rows of one read
reads_per_case = 60
reads_per_diagnosis = 25
answer_within_seconds = 45   # then the answer is "still working", and the assistant asks again

[chat]                       # only for "sap-doctor chat", which works without another app
provider = "anthropic"       # "anthropic", "openai", "gemini", "openrouter", or "other". The setup asks for it, and for the key
model = "claude-opus-5-6"
effort = "medium"            # how much Claude thinks: "low", "medium", "high"; "" for models without this setting
key_from = ""                # an environment variable that holds the key, instead of the key that you gave in the setup
address = ""                 # for "other", a service with the interface of OpenAI: such as "http://localhost:11434/v1"
"""


def write(folder: Path, where: str, change: list[str]) -> Settings:
    """The two answers of the setup. In a file that is already there, everything else stays as it is."""
    file = folder / "settings.toml"
    old = file.read_text(encoding="utf-8-sig") if file.exists() else TEMPLATE
    wanted = systems(file, change)
    listed = ", ".join(f'"{s}"' for s in wanted)
    new = re.sub(r'(?m)^(\s*where\s*=\s*)"[^"\n]*"', lambda m: f'{m[1]}"{where}"', old, count=1)
    new = re.sub(r"(?m)^(\s*systems\s*=\s*)\[[^\]]*\]", lambda m: f"{m[1]}[{listed}]", new, count=1)
    folder.mkdir(parents=True, exist_ok=True)
    if new != old or not file.exists():
        file.write_text(new, encoding="utf-8")
    found = Settings.load(folder)
    if (found.where, found.change_systems) != (where, wanted):
        raise Refused("BAD_SETTINGS", f'{file} is written in another way. Put where = "{where}" under [sap] and systems = [{listed}] '
                                      "under [fixes] yourself.")
    return found


def write_chat(folder: Path, **values: str) -> Settings:
    """The answers about the model, under [chat]. Every other line of the file stays as it is."""
    file = folder / "settings.toml"
    lines = (file.read_text(encoding="utf-8-sig") if file.exists() else TEMPLATE).splitlines()
    heads = [i for i, line in enumerate(lines) if re.match(r"\s*\[", line)]
    start = next((i for i in heads if re.match(r"\s*\[\s*chat\s*\]", lines[i])), None)
    if start is None:
        lines += ["", "[chat]"]
        start = len(lines) - 1
    end = next((i for i in heads if i > start), len(lines))
    for name, value in values.items():
        if not re.fullmatch(r"[^\"\\\x00-\x1f]*", value):
            raise Refused("BAD_SETTINGS", f"{name} cannot hold quotation marks or a backslash.")
        at = next((i for i in range(start + 1, end) if re.match(rf"\s*{name}\s*=", lines[i])), None)
        if at is None:
            lines.insert(start + 1, f'{name} = "{value}"')
            end += 1
        else:
            lines[at] = re.sub(r'^(\s*\w+\s*=\s*)("[^"]*"|\'[^\']*\')', lambda m: f'{m[1]}"{value}"', lines[at])
    folder.mkdir(parents=True, exist_ok=True)
    file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    found = Settings.load(folder)
    if any(found.chat.get(k) != v for k, v in values.items()):
        raise Refused("BAD_SETTINGS", f"{file} is written in another way. Put these under [chat] yourself: "
                                      + ", ".join(f'{k} = "{v}"' for k, v in values.items()))
    return found
