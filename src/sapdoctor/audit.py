"""What SAP Doctor did, one line per event. Every line starts with a seal over itself and the line before it, so a line that was
changed or removed later is noticed."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

from .link import Turn

SEAL = 64                                      # length of a seal; one space and the event follow


class Audit:
    def __init__(self, file: Path):
        self.file = Path(file)

    def write(self, event: str, **data) -> None:
        text = json.dumps({"at": datetime.now().astimezone().isoformat(timespec="seconds"), "event": event, **data}, ensure_ascii=False)
        self.file.parent.mkdir(parents=True, exist_ok=True)
        turn = Turn(self.file.with_suffix(".lock"))         # Claude Desktop and a terminal may both be writing
        turn.take(10)
        try:
            with self.file.open("ab") as log:
                log.write(f"{seal(self._last(), text)} {text}\n".encode())
        finally:
            turn.give()

    def _last(self) -> str:
        """The seal of the last line. Only the end of the file is read, because the log grows for years."""
        if not self.file.exists():
            return ""
        with self.file.open("rb") as log:
            size, back, tail = log.seek(0, 2), 0, b""
            while back < size and b"\n" not in tail:
                back = min(size, back + 65536)
                log.seek(size - back)
                tail = log.read().rstrip(b"\n")
        return tail.rpartition(b"\n")[2][:SEAL].decode()

    def events(self) -> list[dict]:
        return [json.loads(line[SEAL + 1:]) for line in self._lines()]

    def first_wrong_line(self) -> int:
        """The number of the first line that does not fit to the one before it; 0 if all of them do."""
        before = ""
        for n, line in enumerate(self._lines(), 1):
            if line[:SEAL] != seal(before, line[SEAL + 1:]):
                return n
            before = line[:SEAL]
        return 0

    def _lines(self) -> list[str]:
        return self.file.read_text(encoding="utf-8").split("\n")[:-1] if self.file.exists() else []


def seal(before: str, text: str) -> str:
    return hashlib.sha256(f"{before} {text}".encode()).hexdigest()
