"""What every diagnosis shares: comparing SAP values, counting reads, and ending safely."""
from __future__ import annotations

from ..errors import DoctorError, ReadFailed
from ..reader import Rows
from ..report import UNKNOWN, Evidence, Report
from ..values import nonzero, same, to_date        # noqa: F401  the diagnoses take these from here


class Budget:
    """Counts reads, refuses an identical repeat, and gives each read an evidence id."""

    def __init__(self, reader, report: Report, limit: int):
        self.reader, self.report, self.limit = reader, report, limit
        self.seen: set = set()

    def read(self, table: str, filters: dict[str, str], fields: list[str]) -> tuple[Rows, Evidence]:
        key = (table, tuple(sorted(filters.items())))
        if key in self.seen:
            raise ReadFailed("REPEATED_READ", f"{table} was about to be read twice with the same filter.")
        if len(self.seen) >= self.limit:
            raise ReadFailed("READ_LIMIT", f"The limit of {self.limit} reads per diagnosis is reached.")
        self.seen.add(key)
        rows = self.reader.read(table, filters, fields)
        ev = Evidence(rows.evidence or f"E{len(self.report.evidence) + 1}", table, dict(filters), len(rows.rows))
        if rows.truncated:
            ev.shows = "list is incomplete"
        self.report.evidence.append(ev)
        return rows, ev


def guarded(steps, reader, report: Report, max_reads: int) -> Report:
    """Run a diagnosis. Any refusal or failed read ends it without naming a cause."""
    try:
        return steps(Budget(reader, report, max_reads), report)
    except DoctorError as exc:
        report.proposed_fix, report.fix_data, report.retest = None, None, []
        report.add("note", f"The diagnosis stopped: {exc}")
        return report.finish(UNKNOWN, exc.code, "The checks could not be completed, so no cause is named.",
                             "Remove the reason above and run the diagnosis again.")
