"""What a diagnosis returns. Every finding points at the reads that prove it."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

HEALTHY, FAULT, UNKNOWN, NOT_APPLICABLE = "healthy", "fault_found", "could_not_determine", "not_applicable"
VERDICT_TEXT = {HEALTHY: "No fault found", FAULT: "Fault found", UNKNOWN: "Could not determine the cause",
                NOT_APPLICABLE: "Nothing to diagnose"}


@dataclass
class Evidence:
    id: str
    table: str
    filters: dict[str, str]
    rows: int
    shows: str = ""


@dataclass
class Finding:
    result: str                      # pass | fail | note
    text: str
    evidence: list[str] = field(default_factory=list)


@dataclass
class Report:
    name: str
    document: str
    subject: str = "billing document"
    verdict: str = UNKNOWN
    cause_code: str = ""
    cause: str = ""
    findings: list[Finding] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    proposed_fix: dict | None = None      # in words; doctor_propose_fix turns it into a fix that the user can approve
    fix_data: dict | None = None          # the same with SAP's field values
    retest: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    next_check: str = ""

    def add(self, result: str, text: str, *evidence: str) -> None:
        self.findings.append(Finding(result, text, [e for e in evidence if e]))

    def finish(self, verdict: str, code: str, cause: str, next_check: str = "") -> "Report":
        self.verdict, self.cause_code, self.cause, self.next_check = verdict, code, cause, next_check
        return self

    def to_dict(self) -> dict:
        return asdict(self)

    def to_text(self) -> str:
        out = [f"{VERDICT_TEXT[self.verdict]}: {self.subject} {self.document}", "", self.cause, ""]
        marks = {"pass": "OK  ", "fail": "FAIL", "note": "NOTE"}
        out.append("Checks")
        for f in self.findings:
            ref = f"  [{', '.join(f.evidence)}]" if f.evidence else ""
            out.append(f"  {marks[f.result]}  {f.text}{ref}")
        if self.proposed_fix:
            out += ["", "Proposed fix (not applied)"]
            out += [f"  {k}: {v}" for k, v in self.proposed_fix.items()]
        if self.retest:
            out += ["", "Retest after the fix"] + [f"  - {r}" for r in self.retest]
        if self.warnings:
            out += ["", "Also worth knowing"] + [f"  - {w}" for w in self.warnings]
        if self.next_check:
            out += ["", f"Next check: {self.next_check}"]
        out += ["", "Evidence"]
        for e in self.evidence:
            flt = ", ".join(f"{k}={v}" for k, v in e.filters.items())
            out.append(f"  {e.id:<4} {e.table} ({flt}): {e.rows} row{'' if e.rows == 1 else 's'}"
                       + (f"; {e.shows}" if e.shows else ""))
        return "\n".join(out) + "\n"
