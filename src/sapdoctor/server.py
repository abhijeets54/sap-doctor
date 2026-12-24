"""MCP server over stdio: JSON-RPC 2.0, one message per line, standard library only."""
from __future__ import annotations

import json
import sys
import threading
import time

from . import __version__
from .app import GUIDES
from .jobs import Worker
from .tools import INSTRUCTIONS, TOOLS, answer, outcome, run, wrong_arguments

MODERN = ["2026-07-28"]                                            # every request says its version; there is no handshake
WITH_HANDSHAKE = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
META = "io.modelcontextprotocol/"
ME = {"name": "sap-doctor", "title": "SAP Doctor", "version": __version__}
CAN = {"tools": {}, "resources": {}}


class NotPossible(Exception):
    def __init__(self, code: int, message: str, data: dict | None = None):
        super().__init__(message)
        self.error = {"code": code, "message": message, **({"data": data} if data else {})}


def envelope(request: dict, **content) -> dict:
    return {"jsonrpc": "2.0", "id": request.get("id"), **content}


class Server:
    def __init__(self, new_doctor, answer_within: float = 0):
        """new_doctor() is called in the working thread, because all SAP work stays in one thread."""
        self.new_doctor, self.given, self.doctor = new_doctor, answer_within, None
        self.worker, self.output = Worker(), threading.Lock()

    @property
    def answer_within(self) -> float:
        return self.given or (self.doctor.settings.answer_within if self.doctor else 45.0)

    # -- tools ------------------------------------------------------------
    def tool(self, name: str, args: dict) -> dict:
        asked = time.monotonic()
        if name not in TOOLS:
            return answer({"error": "UNKNOWN_TOOL", "message": f"There is no tool {name}."}, True)
        if wrong := wrong_arguments(name, args):
            return answer({"error": "BAD_ARGUMENTS", "message": wrong}, True)
        if name == "doctor_guide":
            return outcome(name, lambda: run(None, name, args))
        if name == "doctor_wait":
            job = self.worker.find(args["job"])
            if job is None:
                return answer({"error": "NO_SUCH_JOB", "message": f"There is no job {args['job']}."}, True)
        elif name == "doctor_status" and (job := self.worker.running()):
            return answer({"status": "busy", "job": job.id, "work": job.name, **self.worker.progress(job)})
        else:
            job = self.worker.start(name, json.dumps(args, sort_keys=True), lambda: outcome(name, lambda: self.work(name, args)))
        if job.done.wait(max(0.1, self.answer_within - (time.monotonic() - asked))):
            return job.result
        return answer({"status": "still_working", "job": job.id, "work": job.name, **self.worker.progress(job),
                       "next_step": f"Call doctor_wait with job {job.id}. Do not start this work again."})

    def work(self, name: str, args: dict) -> dict:
        if self.doctor and self.doctor.outdated():           # the user changed the settings meanwhile
            self.doctor.close()
            self.doctor = None
        if self.doctor is None:
            doctor = self.new_doctor()
            doctor.notes, doctor.closing = self.worker.notes, self.worker.closing
            doctor.fixer.wanted = self.worker.wanted
            self.doctor = doctor
        return run(self.doctor, name, args)

    # -- protocol ----------------------------------------------------------
    def answer_to(self, request: dict) -> dict:
        params = request.get("params") or {}
        version = (params.get("_meta") or {}).get(META + "protocolVersion")
        try:
            if version and version not in MODERN:
                raise NotPossible(-32022, "Unsupported protocol version", {"supported": MODERN + WITH_HANDSHAKE, "requested": version})
            found = self._result(str(request.get("method")), params, bool(version))
        except NotPossible as exc:
            return envelope(request, error=exc.error)
        return envelope(request, result={"resultType": "complete", **found, "_meta": {META + "serverInfo": ME}} if version else found)

    def _result(self, method: str, params: dict, modern: bool) -> dict:
        files = {f"guide://{p.stem}": p for p in sorted(GUIDES.glob("*.md"))}
        keep = {"ttlMs": 3_600_000, "cacheScope": "public"} if modern else {}
        match method:
            case "tools/call":
                return self.tool(params.get("name", ""), params.get("arguments") or {})
            case "tools/list":
                return {"tools": [{"name": n, "description": d, "inputSchema": s, "annotations": a} for n, (d, s, a) in TOOLS.items()],
                        **keep}
            case "resources/list":
                return {"resources": [{"uri": uri, "name": p.stem, "mimeType": "text/markdown"} for uri, p in files.items()], **keep}
            case "resources/read":
                uri = params.get("uri")
                if uri not in files:
                    raise NotPossible(-32602 if modern else -32002, f"No resource {uri}")
                return {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": files[uri].read_text(encoding="utf-8")}], **keep}
            case "server/discover" if modern:
                return {"supportedVersions": MODERN + WITH_HANDSHAKE, "capabilities": CAN, "instructions": INSTRUCTIONS, **keep}
            case "initialize" if not modern:
                asked = params.get("protocolVersion")
                return {"protocolVersion": asked if asked in WITH_HANDSHAKE else WITH_HANDSHAKE[0], "capabilities": CAN,
                        "serverInfo": ME, "instructions": INSTRUCTIONS}
            case "ping" if not modern:
                return {}
        raise NotPossible(-32601, f"Unknown method {method}")

    def _reply(self, request: dict) -> None:
        try:
            self._print(self.answer_to(request))
        except Exception as fault:                               # a mistake in SAP Doctor must not end the conversation
            print(f"sap-doctor: {type(fault).__name__}: {fault}", file=sys.stderr)
            self._print(envelope(request, error={"code": -32603, "message": type(fault).__name__}))

    def _print(self, answer_line: dict) -> None:
        with self.output:
            print(json.dumps(answer_line), flush=True)

    def serve(self) -> None:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
        waiting = []
        for text in filter(str.strip, sys.stdin):
            try:
                request = json.loads(text)
            except ValueError:
                request = None
            if not isinstance(request, dict):
                self._print(envelope({}, error={"code": -32700, "message": "Parse error"}))
            elif request.get("id") is None:           # a notification wants no answer
                continue
            elif request.get("method") == "tools/call":     # each call waits on its own, so none holds up another
                thread = threading.Thread(target=self._reply, args=(request,), daemon=True)
                thread.start()
                waiting = [t for t in waiting if t.is_alive()] + [thread]
            else:
                self._reply(request)
        for thread in waiting:                        # the last calls may still be on their way into the queue
            thread.join(0.2)
        self.worker.finish()
        for thread in waiting:
            thread.join(self.answer_within)
        if self.doctor:
            self.doctor.close()
