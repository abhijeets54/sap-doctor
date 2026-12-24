"""SAP Doctor on the simulated system, as a program of its own: python -m tests.pretend serve"""
import sys

from sapdoctor import app, check, cli
from tests.company import world
from tests.world import FakeLink

if __name__ == "__main__":
    app.connect = check.connect = lambda settings: FakeLink(world())
    sys.exit(cli.main())
