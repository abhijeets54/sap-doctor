"""The way to the worker that sits next to SAP GUI: a pipe on the same PC, or a shared folder over RDP.

One request, one answer. The worker does one thing at a time, so a request that takes long is not repeated: the next one
waits for it.
"""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from .errors import DoctorError, ReadFailed, Refused
from .settings import RDP, Settings

WORKER = Path(__file__).with_name("worker") / "worker.ps1"
WORKER_VERSION = re.search(r"\$Version = '(.+?)'", WORKER.read_text(encoding="utf-8"))[1]     # stays if only the rest changed
PATIENCE = 600.0                       # seconds for one request; the caller answers "still working" long before that
REFUSALS = {"NOT_MY_WINDOW", "NOT_ALLOWED", "BAD_CODE", "UNKNOWN_STEP", "UNKNOWN_REQUEST", "TOO_MANY_WINDOWS"}


class Link:
    def __init__(self):
        self.run, self.n, self.owed = secrets.token_hex(8), 0, 0     # owed: a request whose answer never came
        self.lock = threading.Lock()

    def ask(self, op: str, patience: float = PATIENCE, **args) -> dict:
        with self.lock:
            if self.owed:
                owed, self.owed = self.owed, 0
                self._wait(owed, patience)
            self.n += 1
            self._send({"run": self.run, "n": self.n, "op": op, "args": args})
            try:
                answer = self._wait(self.n, patience)
            except ReadFailed as exc:
                exc.unsure = True
                if exc.code == "TIMEOUT":
                    self.owed = self.n
                raise
        if answer.get("ok"):
            return answer["result"]
        problem = answer.get("problem") or {}
        code, text = str(problem.get("code") or "SAP_GUI"), str(problem.get("text") or "SAP GUI gave no reason.")
        error = (Refused if code in REFUSALS else ReadFailed)(code, text)
        error.unsure = bool(answer.get("acted"))
        raise error

    def _send(self, request: dict) -> None:
        raise NotImplementedError

    def _wait(self, n: int, patience: float) -> dict:
        raise NotImplementedError

    def close(self) -> None:
        pass


class PipeLink(Link):
    """SAP GUI on the same PC. The worker is started when it is needed and ends together with SAP Doctor."""

    def __init__(self, command: list[str] | None = None, env: dict | None = None):
        super().__init__()
        self.command, self.env = command or self._command(), env
        self.process: subprocess.Popen | None = None
        self.answers: queue.Queue = queue.Queue()

    @staticmethod
    def _command() -> list[str]:
        shell = shutil.which("powershell")
        if not shell:
            raise Refused("NO_POWERSHELL", "SAP Doctor needs Windows with SAP GUI. If SAP GUI runs in a remote desktop, set "
                                           "where = \"rdp\" in the settings.")
        return [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-STA", "-File", str(WORKER)]

    def _send(self, request: dict) -> None:
        if self.process is None or self.process.poll() is not None:
            self.answers = queue.Queue()
            hidden = {"creationflags": 0x08000000} if sys.platform == "win32" else {}         # no console window
            self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.PIPE, env=self.env, **hidden)
            self.errors: list[str] = []
            threading.Thread(target=self._read, args=(self.process, self.answers), daemon=True).start()
            threading.Thread(target=self._read_errors, args=(self.process,), daemon=True).start()
        self.process.stdin.write((json.dumps(request) + "\n").encode())
        self.process.stdin.flush()

    @staticmethod
    def _read(process: subprocess.Popen, answers: queue.Queue) -> None:
        for line in process.stdout:
            try:
                answers.put(json.loads(line.decode("utf-8", "replace"), strict=False))
            except ValueError:
                continue                                   # anything else that PowerShell prints
        answers.put(None)

    def _read_errors(self, process: subprocess.Popen) -> None:
        for line in process.stderr:
            self.errors = [*self.errors, line.decode("utf-8", "replace").strip()][-20:]

    def _wait(self, n: int, patience: float) -> dict:
        until = time.monotonic() + patience
        while True:
            try:
                answer = self.answers.get(timeout=max(0.01, until - time.monotonic()))
            except queue.Empty:
                raise ReadFailed("TIMEOUT", NO_ANSWER) from None
            if answer is None:
                time.sleep(0.2)                            # the last error lines arrive a moment later
                said = " ".join(self.errors)[-600:]
                self.process, self.owed = None, 0
                raise ReadFailed("NOT_RUNNING", f"The worker for SAP GUI ended. {said or 'It gave no reason.'}")
            if answer.get("n") == n and answer.get("run") == self.run:
                return answer

    def close(self) -> None:
        if self.process and self.process.poll() is None:
            try:
                self.process.stdin.close()                 # the worker closes its own SAP window and ends
                self.process.wait(10)
            except (OSError, subprocess.TimeoutExpired):
                self.process.kill()


class FolderLink(Link):
    """SAP GUI in a remote desktop. Both sides see one folder of this PC; every file in it is signed.

    The remote side only ever writes files, because deleting and renaming takes seconds on a redirected drive.
    """
    beat = 0.05                        # seconds between two looks for the answer
    taken_within = 20.0                # the worker says at once that it has a request, but the drive can be slow
    starts_within = 30.0               # a worker that was asked to start again after an update

    def __init__(self, folder: Path, code: str):
        super().__init__()
        self.folder, self.key = Path(folder), pairing_key(code)
        self.guard, self.renewed = None, set()

    def _read(self, name: str) -> dict | None:
        """Content of a signed file; None if it is missing, half-written or signed with another code."""
        try:
            text = (self.folder / name).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        sign, content, *_ = [*text.split("\n", 2), ""]                         # the rest is left over from a longer text
        if not hmac.compare_digest(sign, mac(self.key, content)):
            return None
        return json.loads(content, strict=False)

    def _send(self, request: dict) -> None:
        self.guard = Turn(self.folder / "turn.lock")
        self.guard.take(30)
        try:
            for _ in range(20):
                if worker := self._read("worker.txt"):
                    break
                time.sleep(self.beat)
            else:
                known = (self.folder / "worker.txt").exists()
                raise ReadFailed("WRONG_CODE" if known else "NOT_RUNNING", (
                    "The worker in the remote desktop uses another pairing code. Close its window, run 'sap-doctor setup' on "
                    "this PC to see the code, and start the worker again." if known else NOT_STARTED))
            if worker["version"] != WORKER_VERSION and not (worker := self._renewed(worker)):
                worker = self._read("worker.txt") or {"version": "unknown"}
                raise ReadFailed("OLD_WORKER", f"The worker in the remote desktop is version {worker['version']}, but SAP Doctor needs "
                                               f"{WORKER_VERSION}. Close its window there and start start-worker.cmd again.")
            self._put({**request, "worker": worker["worker"]})
            self.sent = time.monotonic()
        except BaseException:
            self.guard.give()
            raise

    def _renewed(self, old: dict) -> dict | None:
        """After an update the worker in the remote desktop still runs the old script. It is asked once to start again."""
        if old["worker"] in self.renewed:
            return None
        self.renewed.add(old["worker"])
        self._put({"run": secrets.token_hex(8), "n": 1, "op": "restart", "args": {}, "worker": old["worker"]})
        until = time.monotonic() + self.starts_within
        while time.monotonic() < until:
            if (worker := self._read("worker.txt")) and worker["version"] == WORKER_VERSION:
                return worker
            time.sleep(self.beat)
        return None

    def _put(self, request: dict) -> None:
        """Always as many bytes, because the drive over there remembers the size of a file for a while."""
        content = json.dumps(request)
        content += " " * (-len(content) % 8192)
        overwrite(self.folder / "request.txt", f"{mac(self.key, content)}\n{content}\n")

    def _is(self, name: str, n: int) -> dict | None:
        found = self._read(name)
        return found if found and (found.get("run"), found.get("n")) == (self.run, n) else None

    def _wait(self, n: int, patience: float) -> dict:
        until, taken = time.monotonic() + patience, False
        try:
            while True:
                if answer := self._is("answer.txt", n):
                    return answer
                taken = taken or bool(self._is("taken.txt", n))
                if not taken and time.monotonic() > self.sent + self.taken_within:
                    with contextlib.suppress(ReadFailed):
                        self._put({})                                          # so that nobody does it later
                    raise ReadFailed("NOT_RUNNING", NOT_STARTED)
                if time.monotonic() > until:
                    raise ReadFailed("TIMEOUT", NO_ANSWER)
                time.sleep(self.beat)
        finally:
            self.guard.give()


NO_ANSWER = ("SAP did not answer in time. Look at the screen with SAP: it may still be working, or SAP Logon asks whether a "
             "script may access SAP GUI. Then click OK there.")
NOT_STARTED = ("The worker is not running in the remote desktop. Log on to SAP there and start start-worker.cmd from the "
               "shared folder. If its window is open, SAP is still busy: wait and try again.")


class Turn:
    """Two programs of SAP Doctor on one PC, such as Claude Desktop and the command line, take turns."""

    def __init__(self, path: Path):
        self.path, self.file = path, None

    def take(self, patience: float) -> None:
        until = time.monotonic() + patience
        self.file = open(self.path, "a+b")
        while True:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    self.file.seek(0)
                    msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except OSError:
                if time.monotonic() > until:
                    self.file.close()
                    raise ReadFailed("BUSY", "Another SAP Doctor on this PC is working in SAP. Try again in a moment.") from None
                time.sleep(0.1)

    def give(self) -> None:
        if self.file and not self.file.closed:
            if sys.platform == "win32":
                import msvcrt
                self.file.seek(0)
                try:
                    msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass                                   # closing the file gives it back as well
            self.file.close()


def overwrite(file: Path, text: str) -> None:
    """Into the same file every time, because the remote side sees a file that it knows sooner than a new one.

    The signature tells it whether it has read the whole text. The file never gets shorter, because the remote side keeps
    it open and remembers its size.
    """
    for _ in range(100):
        try:
            with open(file, "r+b" if file.exists() else "wb") as out:
                out.write(text.encode("utf-8"))
            return
        except PermissionError:                            # another program has it open, such as a virus scanner
            time.sleep(0.05)
    raise ReadFailed("NOT_RUNNING", f"{file} is in use by another program.")


def pairing_key(code: str) -> bytes:
    return hashlib.sha256(("sap-doctor " + re.sub(r"[^A-Z0-9]", "", code.upper())).encode()).digest()


def mac(key: bytes, text: str) -> str:
    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).hexdigest()


def new_code() -> str:
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "-".join("".join(secrets.choice(letters) for _ in range(4)) for _ in range(5))


def code_file(settings: Settings) -> Path:
    return settings.folder / "pairing-code.txt"


def prepare_share(settings: Settings) -> str:
    """The shared folder with the worker in it. Returns the pairing code, which is not in that folder."""
    share, file = settings.share, code_file(settings)
    share.mkdir(parents=True, exist_ok=True)
    code = file.read_text(encoding="utf-8").strip() if file.exists() else ""
    if not code:
        code = new_code()
        file.write_text(code + "\n", encoding="utf-8")
    for name, content in (("worker.ps1", WORKER.read_bytes()), ("start-worker.cmd", WORKER.with_name("start-worker.cmd").read_bytes()),
                          ("code-check.txt", mac(pairing_key(code), "sap-doctor").encode())):
        if not (share / name).exists() or (share / name).read_bytes() != content:
            (share / name).write_bytes(content)
    return code


def connect(settings: Settings) -> Link:
    if settings.where != RDP:
        return PipeLink()
    if not code_file(settings).exists():
        raise Refused("NOT_SET_UP", "Run 'sap-doctor setup' first. It prepares the folder for the remote desktop.")
    return FolderLink(settings.share, prepare_share(settings))              # a new version also brings its worker there


__all__ = ["Link", "PipeLink", "FolderLink", "connect", "prepare_share", "DoctorError"]
