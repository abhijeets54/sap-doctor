"""sap-doctor check: is everything in place, from the settings to a table read in SAP? It changes nothing."""
from __future__ import annotations

import time

from . import __version__
from .approval import window_possible
from .errors import DoctorError
from .install import APPS, claude_files, connected
from .link import connect
from .memory import Memory
from .plans import Planner
from .reader import Reader
from .sap import READING, Sap, place
from .services import OTHER, SERVICES, key_for, which
from .settings import RDP, Settings

OK, NOTE, PROBLEM = "OK", "NOTE", "PROBLEM"
ADVICE = {
    "NO_SAP_GUI": "Start SAP Logon and log on. If it is open: it must not run as administrator when SAP Doctor does not.",
    "SCRIPTING_OFF": "In SAP Logon open Options, Accessibility & Scripting, Scripting, tick Enable scripting and log on again.",
    "SERVER": "The system administrator sets the profile parameter sapgui/user_scripting to TRUE (transaction RZ11). Then log on "
              "again.",
}


def sap(settings: Settings, link):
    """Every step from the worker to the first table. It ends at the first one that does not work."""
    began = time.monotonic()
    hello = link.ask("hello", patience=60)
    place_of = "in the remote desktop" if settings.where == RDP else "on this PC"
    if hello["problem"]:
        yield PROBLEM, "SAP GUI", f"{hello['problem']['text']} {ADVICE.get(hello['problem']['code'], '')}"
        return
    yield OK, "SAP GUI", f"{hello['sap_gui']} {place_of}, PowerShell {hello['powershell']}, answer in {time.monotonic() - began:.1f} s"
    doctor = Sap(link, settings)
    found = doctor.windows()
    for note in found["notes"]:
        yield PROBLEM, "SAP server", f"{note} {ADVICE['SERVER']}"
    systems = sorted({place(w) for w in found["windows"] if not w["busy"] and doctor.readable(place(w))})
    if not systems:
        if not found["notes"]:
            doctor.choose()                                      # raises with the reason
        return
    for system in systems:
        doctor.choose(system)
        yield OK, "Logged on", f"{system}, SAP user {doctor.user}"
        reader, began = Reader(doctor, Memory()), time.monotonic()
        rows = reader.read("T000", {"MANDT": system.split("/")[1]}, ["MTEXT"]).rows
        yield OK, "Tables", f"read {len(rows)} row of T000 with {settings.table_transaction} in {time.monotonic() - began:.1f} s"
        try:
            kind = Planner(doctor, reader, None).client()["text"]
            yield OK, "Fixes", f"allowed in {system} ({kind}), after you approved each one"
        except DoctorError as exc:
            yield NOTE, "Fixes", f"{exc} SAP Doctor finds the cause there and changes nothing."
        doctor.give_back(READING)


def around(settings: Settings):
    if settings.approval == "terminal" or not window_possible():
        yield OK, "Approval", "you approve fixes in a terminal with: sap-doctor approve"
    else:
        yield OK, "Approval", "a window opens for every fix, and you decide there"
    ready = [app.label for app in APPS.values() if app.connected(app.file())]
    for label in ready:
        yield OK, "AI app", f"connected to {label}"
    try:
        service = which(settings.chat)
        if settings.chat and (key_for(settings.chat, settings.folder) or service == OTHER):
            yield OK, "Own chat", f"{SERVICES[service].label}, model {settings.chat.get('model')}. Start it with: sap-doctor chat"
            ready.append("chat")
    except DoctorError as exc:
        yield PROBLEM, "Own chat", str(exc)
    files = claude_files()
    if ready and not (files and all(connected(f) for f in files)):
        return
    if not files:
        yield NOTE, "Claude Desktop", "not found on this PC. SAP Doctor also works with other apps and with a key: run sap-doctor setup"
    elif all(connected(f) for f in files):
        yield OK, "Claude Desktop", "connected. After the setup, quit it completely and start it again once"
    else:
        yield PROBLEM, "Claude Desktop", "SAP Doctor is not in its settings. Run: sap-doctor setup"


def check(settings: Settings, link=None, show=print) -> int:
    problems = 0

    def line(mark: str, what: str, text: str) -> None:
        nonlocal problems
        problems += mark == PROBLEM
        show(f"{mark:<9}{what:<16}{text.strip()}")
    show(f"SAP Doctor {__version__}\n")
    if not settings.file.exists():
        line(PROBLEM, "Settings", "there are none yet. Run: sap-doctor setup")
        return 1
    line(OK, "Settings", str(settings.file))
    try:
        link = link or connect(settings)
        try:
            for step in sap(settings, link):
                line(*step)
        finally:
            link.close()
    except DoctorError as exc:
        line(PROBLEM, "SAP", f"{exc} {ADVICE.get(exc.code, '')}")
    for step in around(settings):
        line(*step)
    show("\nEverything works. Now ask your AI, for example: \"Look at my SAP screen. What is wrong?\"" if not problems else
         f"\n{problems} problem{'s' if problems > 1 else ''} to solve. Then run  sap-doctor check  again.")
    return 1 if problems else 0
