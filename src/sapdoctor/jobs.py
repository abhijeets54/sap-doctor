"""Runs one piece of SAP work at a time and lets the caller come back for an answer that takes longer.

Reading over RDP takes minutes, while an MCP client gives up on a tool call after about one minute. So a call answers in
time either way: with the result, or with a job number. The work goes on, and its result is kept.
"""
from __future__ import annotations

import queue
import threading
import time

KEPT = 30                               # finished jobs whose answers can still be fetched


class Job:
    def __init__(self, job_id: str, name: str, key: str, action):
        self.id, self.name, self.key, self.action = job_id, name, key, action
        self.started, self.first_note, self.result = 0.0, 0, None
        self.done = threading.Event()


class Worker:
    def __init__(self):
        self.notes: list[str] = []                       # what the running work is doing, newest last
        self.jobs: dict[str, Job] = {}
        self.count, self.ended = 0, False
        self.closing = threading.Event()                 # reading stops at the next table
        self.lock, self.queue = threading.Lock(), queue.Queue()
        self.thread = threading.Thread(target=self._work, name="sap-work", daemon=True)
        self.thread.start()

    def _work(self) -> None:
        while (job := self.queue.get()) is not None:
            job.first_note, job.started = len(self.notes), time.monotonic()
            job.result = job.action()
            job.done.set()

    def start(self, name: str, key: str, action) -> Job:
        """The same work is never started twice at the same time."""
        with self.lock:
            if self.ended:
                raise RuntimeError("SAP Doctor is closing.")
            open_jobs = [j for j in self.jobs.values() if not j.done.is_set()]
            if same := next((j for j in open_jobs if (j.name, j.key) == (name, key)), None):
                return same
            self.count += 1
            job = self.jobs[f"J{self.count}"] = Job(f"J{self.count}", name, key, action)
            for old in [j.id for j in self.jobs.values() if j.done.is_set()][:max(0, len(self.jobs) - KEPT)]:
                del self.jobs[old]
            self.queue.put(job)
            return job

    def find(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id.strip().upper())

    def wanted(self) -> bool:
        """Is other work waiting, or is the client gone?"""
        return self.ended or not self.queue.empty()

    def running(self) -> Job | None:
        return next((j for j in list(self.jobs.values()) if j.started and not j.done.is_set()), None)

    def progress(self, job: Job) -> dict:
        if not job.started:
            return {"doing": ["waiting for the work before it"]}
        return {"seconds": round(time.monotonic() - job.started), "doing": self.notes[job.first_note:][-3:]}

    def finish(self, patience: float = 20) -> None:
        """The client is gone. Reading stops soon; a fix that is being entered is never cut off in the middle."""
        with self.lock:
            self.ended = True
            self.queue.put(None)
        self.thread.join(patience)
        self.closing.set()
        self.thread.join(180)
