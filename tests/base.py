"""What the tests share: SAP Doctor on the simulated system of tests/company.py."""
import tempfile
import unittest
from pathlib import Path

from sapdoctor.app import Doctor
from sapdoctor.approval import APPROVED, REJECTED
from sapdoctor.errors import DoctorError
from sapdoctor.settings import Settings
from tests.company import world
from tests.world import FakeLink


class SapTest(unittest.TestCase):
    windows: list | None = None                  # the windows that the user has open
    settings: dict = {}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.sap = world(windows=self.windows)
        self.link = FakeLink(self.sap)
        self.doc = self.doctor()

    def doctor(self, link=None, **more) -> Doctor:
        given = {"change_systems": ("S4D/100",), "approval": "terminal", **self.settings, **more}
        doctor = Doctor(Settings(self.tmp, **given), link or self.link)
        doctor.fixer.patience = doctor.settle = 0
        return doctor

    def refused(self, code, action, *args, **kw) -> str:
        with self.assertRaises(DoctorError) as err:
            action(*args, **kw)
        self.assertEqual(err.exception.code, code, err.exception)
        return str(err.exception)

    def read(self, table, filters, fields=None) -> dict:
        return self.doc.read_tables([{"table": table, "filters": filters, "fields": fields}])["results"][0]

    def rows(self, table) -> list[dict]:
        return self.sap.tables[table].rows

    def decide(self, decision=APPROVED) -> None:
        """Stands in for the person at the approval window."""
        self.doc.fixer.approvals.decide(self.doc.case.data["fix"], decision)

    def reject(self) -> None:
        self.decide(REJECTED)

    def typed(self) -> list[str]:
        """Everything that was typed anywhere, in order."""
        return [s["text"] for op, a in self.link.asked if op == "steps" for s in a["steps"] if s["do"] == "type"]
