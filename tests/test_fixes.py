"""Fixes of several modules, from the approval to the check afterwards. What was not approved must not happen."""
import json
import re
import threading
from datetime import datetime, timedelta
from unittest import mock

from sapdoctor import approval
from sapdoctor.approval import fix_text
from sapdoctor.errors import ReadFailed
from sapdoctor.fixes import QUIET, WIDE, _same_field
from sapdoctor.sap import FIXING
from tests.base import SapTest
from tests.company import FAULTY, REQUEST, SAVED, button, columns, ctxt, question


HELP = {"title": "Open and Close Posting Periods", "url": "https://help.sap.com/docs/periods", "says": "OB52 opens a period, S/4HANA 2023"}


class Fixing(SapTest):
    PERIOD = {"RRCTY": "0", "BUKRS": "1000", "MKOAR": "+", "BKONT": "ZZZZZZZZZZ"}

    def period_case(self) -> dict:
        """F5 201: read the variant and its periods, then conclude."""
        self.doc.open_case("Posting an invoice in FB50 for 24.12.2026 failed", "F5", "201", ["012", "2026"], area="FI")
        got = self.doc.read_tables([{"table": "T001", "filters": {"BUKRS": "1000"}, "fields": ["BUKRS", "OPVAR"]},
                                    {"table": "T001B", "filters": {"BUKRS": "1000"}}])["results"]
        self.variant, self.periods = (r["evidence"] for r in got)
        return self.doc.conclude(
            "cause_proven", "Period 12/2026 is not open in posting period variant 1000.",
            [{"evidence": "user", "means": "FB50 stopped with F5 201"}],
            [{"evidence": self.periods, "where": {"MKOAR": "+"}, "field": "TOPE1", "is": "11", "means": "open to period 11"}],
            [{"cause": "The company code has no variant", "because": [
                {"evidence": self.variant, "field": "OPVAR", "is": "1000", "means": "variant 1000 is assigned"}]}])

    def propose_period(self, **kw) -> dict:
        entry = {"action": "change", "table": "T001B", "key": self.PERIOD, "values": {"TOPE1": "012"},
                 "sources": {"TOPE1": "user"}, **kw.pop("entry", {})}
        return self.doc.propose_fix(**{
            "what": "Open period 12/2026 in variant 1000", "retest": "Post the invoice in FB50 again", "undo": "Set it back to 011",
            "transactions": ["OB52"], "entries": [entry], "transport": REQUEST, "sources": [HELP], **kw})

    def started(self, **kw) -> dict:
        self.period_case()
        self.propose_period(**kw)
        self.decide()
        return self.doc.start_fix()

    def accounts_case(self) -> None:
        """An invoice without revenue accounts, found by the full diagnosis."""
        self.assertEqual(self.doc.diagnose_billing(FAULTY)["cause_code"], "NO_VKOA_ENTRY")

    def accounts(self, *keys, **kw) -> dict:
        return self.doc.propose_fix(**{
            "what": "Add revenue accounts for sales organization 2000", "retest": f"Release {FAULTY} in VF02", "undo": "Delete the entries",
            "transactions": ["VKOA"], "transport": REQUEST, "saves": 1, "sources": [HELP], "entries": [
                {"action": "add", "table": "C005", "key": {"KAPPL": "V", "KSCHL": "KOFI", "KTOPL": "INT", "VKORG": "2000", "KVSL1": k},
                 "values": {"SAKN1": a}, "sources": {"SAKN1": "user"}} for k, a in keys], **kw})


class LookedUp(Fixing):
    """Every fix is looked up on the web first, and the user sees where."""
    BLOG = {"title": "Period closed?", "url": "https://community.sap.com/t5/x/ba-p/1", "says": "Look at account type +"}
    FAKE = {"title": "Notes", "url": "https://sap.com.example.org/help", "says": "Same solution"}

    def shown(self) -> str:
        kept = self.doc.fixer.approvals.stored(self.doc.fixer.approvals.newest())
        return fix_text(kept["plan"], kept["case"])

    def test_no_fix_without_looking_it_up(self):
        self.period_case()
        said = self.refused("LOOK_IT_UP", self.propose_period, sources=[])
        self.assertIn("no_sources", said)
        self.refused("LOOK_IT_UP", self.doc.propose_fix, "x", "y", how="by_hand", steps=["z"])
        self.assertIn("web", self.doc.conclude("cause_likely", "x", because=[
            {"evidence": self.periods, "where": {"MKOAR": "+"}, "field": "TOPE1", "is": "11", "means": "m"}], next_check="y")["next_step"])

    def test_the_user_sees_where_with_sap_first(self):
        self.period_case()
        self.propose_period(sources=[self.FAKE, self.BLOG, HELP, HELP])
        text = self.shown()
        places = [text.index(w) for w in ("Looked up on the web by the assistant", "- SAP: Open and", "- SAP Community: Period closed?",
                                          "- other website: Notes", "Changes")]
        self.assertEqual(places, sorted(places))
        self.assertEqual(text.count(HELP["url"]), 1)
        self.assertIn(HELP["url"], self.doc.case.report())

    def test_nothing_found_is_said(self):
        self.period_case()
        self.propose_period(sources=[], no_sources="No web search in this program\nTransport    none")
        self.assertIn("\nNOTHING LOOKED UP on the web: No web search in this program Transport none\n", self.shown())

    def test_a_source_is_a_whole_page(self):
        self.period_case()
        for wrong in ({"url": "file:///C:/x"}, {"url": "javascript:alert(1)"}, {"url": "https://help.sap.com@evil.org/"}, {"url": "help"},
                      {"url": "https://a.b/ x"}, {"url": "https://[x"}, {"title": " "}, {"says": ""}):
            self.refused("BAD_SOURCE", self.propose_period, sources=[{**HELP, **wrong}])
        self.refused("BAD_SOURCE", self.propose_period, sources=[{**HELP, "url": f"https://a.b/{n}"} for n in range(7)])

    def test_another_source_needs_another_approval(self):
        self.period_case()
        self.propose_period()
        plan = self.doc.fixer.approvals.stored(self.doc.fixer.approvals.newest())["plan"]
        self.assertNotEqual(approval.digest(plan), approval.digest({**plan, "sources": [self.FAKE]}))

    def test_the_user_switched_it_off(self):
        self.assertNotIn("web", self.doc.status())
        self.doc.settings.look_up = False
        self.period_case()
        self.propose_period(sources=[])
        self.assertNotIn("on the web", self.shown())
        self.assertIn("switched looking up off", self.doc.status()["web"])


class FromErrorToSolved(Fixing):
    def test_a_posting_period(self):
        self.assertIn("Cause proven", self.period_case()["text"])
        proposal = self.propose_period()
        self.assertEqual(proposal["changes"], ["Change in T001B (RRCTY=0 BUKRS=1000 MKOAR=+ BKONT=ZZZZZZZZZZ): TOPE1 from 011 to 012"])
        self.assertEqual(self.doc.start_fix()["status"], "waiting_for_approval")
        self.assertFalse(self.doc.fixer.open)
        self.decide()
        seen = self.doc.start_fix()
        self.assertEqual((seen["transaction"], seen["fix"]["saves_left"], seen["to_do"]["transport"]), ("OB52", 1, REQUEST))

        self.assertIn("MKOAR is D here", self.refused("WRONG_PLACE", self.doc.fix_step, fill={"TOPE1[1]": "012"}))
        self.assertIn("BUKRS is 2000", self.refused("WRONG_PLACE", self.doc.fix_step, fill={"TOPE1[2]": "012"}))
        self.refused("NOT_IN_FIX", self.doc.fix_step, fill={"TOPE1[0]": "016"})
        self.refused("NOT_IN_FIX", self.doc.fix_step, fill={"FRPE1[0]": "012"})
        self.refused("NOT_IN_FIX", self.doc.fix_step, then="press", button="Delete")
        self.refused("NOT_IN_FIX", self.doc.fix_step, "OB53")

        self.assertEqual(self.doc.fix_step(then="press", button="Position...")["popups"][0]["title"], "Another entry")
        self.doc.fix_step(fill={"SVALD-VALUE[0]": "1000"}, then="enter")
        asks = self.doc.fix_step(fill={"TOPE1[0]": "012"}, then="save")
        self.assertIn("then=transport", asks["next_step"])
        self.refused("USE_TRANSPORT", self.doc.fix_step, then="enter")               # another request is filled in there
        self.refused("USE_TRANSPORT", self.doc.fix_step, fill={"TRKORR": "S4DK900099"})
        saved = self.doc.fix_step(then="transport")
        self.assertEqual((saved["message"]["text"], saved["fix"]["saves_left"]), (SAVED["text"], 0))
        self.assertEqual(self.typed(), ["1000", "012", REQUEST])
        self.refused("NO_SAVE_LEFT", self.doc.fix_step, then="save")

        done = self.doc.check_fix()
        self.assertEqual((done["entries"][0]["in_sap"], done["cause_gone"], done["saved"]), (True, True, 1))
        self.assertFalse(self.doc.fixer.open)
        self.assertEqual(self.rows("T001B")[0]["TOPE1"], "012")
        self.refused("NOT_CONFIRMED", self.doc.close_case, "solved")
        report = self.doc.close_case("solved", "user")["report"]
        with open(report, encoding="utf-8") as file:
            self.assertIn("Open period 12/2026", file.read())

        again = self.doctor().open_case("Posting in FB50 stopped", "F5", "201")["similar_solved_cases"][0]
        self.assertEqual(again["cause"], "Period 12/2026 is not open in posting period variant 1000.")
        self.assertIn("V_T001B-TOPE1 = 012; save", again["how_it_was_fixed"])

    def test_a_setting_and_its_document_with_one_approval(self):
        """The whole repair is one fix: the user decides once, and the invoice is posted at the end."""
        self.accounts_case()
        self.accounts(("ERL", "800000"), transactions=["VKOA", "VF02"],
                      buttons=[{"label": "Release to Accounting"}, {"label": "Yes", "when": "accounting?"}],
                      other_values=[{"value": FAULTY, "field": "VBRK-VBELN", "why": "the invoice", "source": "E1"}],
                      expect=[{"table": "VBRK", "where": {"VBELN": FAULTY}, "field": "RFBSK", "is": "C"}],
            no_sources="There is no web search here")
        self.decide()
        self.doc.start_fix()
        self.doc.fix_step(then="open", row="1")
        self.doc.fix_step(then="press", button="New Entries")
        line = {"KAPPL": "V", "KSCHL": "KOFI", "KTOPL": "INT", "VKORG": "2000", "KVSL1": "ERL", "SAKN1": "800000"}
        self.doc.fix_step(fill={f"{f}[0]": v for f, v in line.items()}, then="save")
        self.doc.fix_step(then="transport")
        self.doc.fix_step("VF02")
        self.doc.fix_step(fill={"VBRK-VBELN": FAULTY}, then="press", button="Release to Accounting")
        self.assertEqual(self.doc.fix_step(then="press", button="Yes")["message"]["number"], "311")
        done = self.doc.check_fix()
        self.assertEqual(([e["in_sap"] for e in done["entries"]], done["error_gone"]), ([True, True], True))

    def test_waiting_for_the_decision(self):
        """The fix starts by itself after the decision, and a closed window is shown again."""
        self.period_case()
        self.propose_period()
        fixer, shown = self.doc.fixer, []
        fixer.patience = 20
        threading.Timer(0.5, self.decide).start()
        self.assertEqual(self.doc.start_fix()["transaction"], "OB52")
        self.doc.check_fix()

        self.period_case()
        self.propose_period()
        fixer.wanted = lambda: True                                       # the user asked for something else meanwhile
        self.assertEqual(self.doc.start_fix()["status"], "waiting_for_approval")
        fixer.wanted = lambda: False
        fixer.approvals.closed = lambda: True
        ask, fixer.approvals.ask = fixer.approvals.ask, lambda plan, case: shown.append(plan["id"])
        self.assertIn("closed the window", self.doc.start_fix()["next_step"])
        self.assertEqual(len(shown), 1)
        self.decide()
        self.assertEqual(self.doc.start_fix()["transaction"], "OB52")
        self.assertEqual(len(shown), 1)
        fixer.approvals.ask = ask

    def test_accounts_an_addition_and_a_release(self):
        """Two entries at once, SAP asks for more than was approved, then a second fix that posts."""
        self.accounts_case()
        self.accounts(("ERL", "800000"), ("ERS", "888000"), transport=REQUEST)
        self.decide()
        seen = self.doc.start_fix()
        self.assertEqual(seen["tables"][0]["rows"][1]["T681-KOTABNR"], "005")
        self.assertEqual(self.doc.fix_step(then="open", row="1")["title"], 'Change View "Acct Key": Overview')
        self.doc.fix_step(then="press", button="New Entries")
        self.refused("NOT_IN_FIX", self.doc.fix_step, fill={"VKORG[0]": "2000", "KVSL1[0]": "ERF"})
        both = {f"{f}[{r}]": v for r, line in enumerate((("V", "KOFI", "INT", "2000", "ERL", "800000"),
                                                         ("V", "KOFI", "INT", "2000", "ERS", "888000")))
                for f, v in zip(("KAPPL", "KSCHL", "KTOPL", "VKORG", "KVSL1", "SAKN1"), line)}
        wrong = {**both, "SAKN1[0]": "888000", "SAKN1[1]": "800000"}
        self.assertIn("KVSL1 is ERL here", self.refused("WRONG_PLACE", self.doc.fix_step, fill=wrong))
        self.assertEqual(self.doc.fix_step(fill=both, then="save")["popups"][0]["title"], "Prompt for transportable Customizing request")
        self.doc.fix_step(then="transport")
        done = self.doc.check_fix()
        self.assertEqual(([e["in_sap"] for e in done["entries"]], done["cause_gone"], done["error_gone"]), ([True, True], True, False))
        self.assertIn("release", done["cause_now"].lower())

        self.doc.diagnose_billing(FAULTY)
        self.doc.propose_fix(
            f"Release {FAULTY} to accounting", "Look at the accounting document in VF03", undo="Cancel the invoice in VF11",
            transactions=["VF02"], other_values=[{"value": FAULTY, "field": "VBRK-VBELN", "why": "the invoice", "source": "E1"}],
            buttons=[{"label": "Release to Accounting"}], saves=0,
            expect=[{"table": "VBRK", "where": {"VBELN": FAULTY}, "field": "RFBSK", "is": "C"}],
            no_sources="There is no web search here")
        self.decide()
        self.doc.start_fix()
        self.refused("NO_SAVE_LEFT", self.doc.fix_step, then="save")
        self.refused("NOT_IN_FIX", self.doc.fix_step, then="execute")
        asks = self.doc.fix_step(fill={"VBELN": FAULTY}, then="press", button="Release to Accounting")
        self.assertIn("to accounting?", asks["popups"][0]["dialog"])
        self.assertIn("Yes", self.refused("ANSWER_BY_NAME", self.doc.fix_step, then="enter"))
        self.refused("NOT_IN_FIX", self.doc.fix_step, then="press", button="Yes")

        added = self.doc.extend_fix("SAP asks whether to release the document", buttons=[{"label": "Yes", "when": "accounting?"}])
        self.assertEqual(added["status"], "waiting_for_approval")
        self.assertEqual(self.doc.fix_step(then="press", button="Yes")["status"], "waiting_for_approval")
        self.decide()
        self.assertEqual(self.doc.fix_step(then="press", button="Yes")["message"]["number"], "311")
        done = self.doc.check_fix()
        self.assertEqual((done["error_gone"], done["entries"][0]["in_sap"]), (True, True))
        self.assertIn("close the case", done["next_step"])
        self.assertEqual(self.doc.close_case("solved", done["evidence"])["outcome"], "solved")

    def material_status(self, **more):
        self.doc.open_case("Material 1001 cannot be planned", "M3", "351")
        seen = self.read("MARC", {"MATNR": "1001", "WERKS": "P100"}, ["MMSTA"])["evidence"]
        self.doc.conclude("cause_likely", "The plant status 01 blocks planning.", because=[
            {"evidence": seen, "field": "MMSTA", "is": "01", "means": "blocked"}], next_check="Run MD04 again")
        self.doc.propose_fix("Remove the plant status", "Run MD04", undo="Set 01 again", transactions=["MM02"], entries=[
            {"action": "change", "table": "MARC", "key": {"MATNR": "1001", "WERKS": "P100"}, "values": {"MMSTA": ""},
             "sources": {"MMSTA": "user"}}], sources=[HELP], **more)
        self.decide()
        self.assertEqual(self.doc.start_fix()["title"], "Change Material (Initial Screen)")

    def test_what_sap_remembers_is_emptied_without_asking(self):
        start = self.sap.pages["MM02"]["start"]
        start["controls"].append(ctxt("wnd[0]/usr/ctxtRMMG1-VKORG", "9999", "Sales Org."))
        self.material_status()
        own = {"MATNR": "1001", "WERKS": "P100"}
        self.refused("NOT_IN_FIX", self.doc.fix_step, fill={"VKORG": ""}, then="enter")            # nothing approved beside it
        self.refused("NOT_IN_FIX", self.doc.fix_step, fill={**own, "VKORG": "1000"}, then="enter")  # another value
        self.refused("NOT_IN_FIX", self.doc.fix_step, fill={**own, "VKORG": ""}, then="save")
        for change in {"title": "Change View: Details"}, {"screen": 1000}:
            old = {k: start[k] for k in change}
            start.update(change)
            self.doc.fix_step("MM02")
            self.refused("NOT_IN_FIX", self.doc.fix_step, fill={**own, "VKORG": ""}, then="enter")
            start.update(old)
        self.doc.fix_step("MM02")
        with mock.patch("sapdoctor.fixes.WIDE", re.compile("MM02")):                              # as in a mass transaction
            self.refused("NOT_IN_FIX", self.doc.fix_step, fill={**own, "VKORG": ""}, then="enter")
        self.doc.fix_step(fill=own)
        self.refused("NOT_IN_FIX", self.doc.fix_step, fill={"MATNR": ""}, then="enter")            # the fix wants a value there
        seen = self.doc.fix_step(fill={**own, "VKORG": ""}, then="enter")
        self.assertIn("1001 (Finished)", seen["title"])
        self.refused("NOT_IN_FIX", self.doc.fix_step, fill={"MINBE": ""}, then="enter")            # real data of the material

    def test_a_button_that_runs_something_keeps_the_question(self):
        self.sap.pages["MM02"]["start"]["controls"].append(ctxt("wnd[0]/usr/ctxtRMMG1-VKORG", "9999", "Sales Org."))
        self.material_status(buttons=[{"label": "Execute"}])
        self.refused("NOT_IN_FIX", self.doc.fix_step, fill={"MATNR": "1001", "WERKS": "P100", "VKORG": ""}, then="enter")

    def test_an_answer_to_a_question_does_not(self):
        self.sap.pages["MM02"]["start"]["controls"].append(ctxt("wnd[0]/usr/ctxtRMMG1-VKORG", "9999", "Sales Org."))
        self.material_status(buttons=[{"label": "Yes", "when": "change the status"}])
        self.assertIn("Finished", self.doc.fix_step(fill={"MATNR": "1001", "WERKS": "P100", "VKORG": ""}, then="enter")["title"])
        for code in "MM06", "XD05", "FK06", "MD01", "MRBR":
            self.assertTrue(WIDE.match(code))
        self.assertFalse(WIDE.match("ME11") or WIDE.match("MM02"))

    def test_master_data(self):
        """A material status on a tab of MM02, without a transport request."""
        self.material_status()
        self.refused("NOT_IN_FIX", self.doc.fix_step, fill={"MATNR": "1002"})
        self.doc.fix_step(fill={"MATNR": "1001", "WERKS": "P100"}, then="enter")
        self.refused("NOT_IN_FIX", self.doc.fix_step, fill={"MINBE": "5"})
        self.assertEqual(self.doc.fix_step(fill={"MMSTA": ""}, then="save")["message"]["text"], "Material 1001 changed")
        done = self.doc.check_fix()
        self.assertEqual((done["entries"][0]["in_sap"], done["cause_gone"]), (True, True))

    def test_by_hand(self):
        self.refused("NO_CAUSE", self.doc.propose_fix, "x", "y", how="by_hand", steps=["z"])
        self.period_case()
        out = self.doc.propose_fix("Period 12 is opened", "Post again", how="by_hand", steps=["Ask the controller"], who="Finance",
                                   sources=[HELP])
        self.assertEqual((out["who"], out["applied"]), ("Finance", False))
        self.assertIn("  - SAP: Open and Close Posting Periods", out["looked_up"])
        self.refused("BY_HAND", self.doc.start_fix)
        self.assertFalse(self.doc.check_fix()["cause_gone"])
        self.rows("T001B")[0]["TOPE1"] = "012"                       # Finance did it
        self.assertTrue(self.doc.check_fix()["cause_gone"])

    def test_the_window_of_a_fix_can_be_looked_at(self):
        self.started()
        seen = self.doc.look_at_screen(picture=True)
        self.assertEqual((seen["transaction"], bool(seen["_png"])), ("OB52", True))
        self.assertNotEqual(self.doc.look_at_screen(1)["transaction"], "OB52")
        self.assertEqual(self.doc.fix_step()["transaction"], "OB52")


class TheApproval(Fixing):
    def test_it_shows_everything(self):
        self.accounts_case()
        self.accounts(("ERL", "800000"), other_values=[{"value": "ZK", "why": "layout", "field": "KALSM"}],
                      buttons=[{"label": "Yes", "times": 2, "when": "overwrite"}])
        text = fix_text(self.doc.case.data["fix"], self.doc.case.data)
        for part in ("S4D/100, test client, SAP user TESTER", "Add to C005: KAPPL=V KSCHL=KOFI KTOPL=INT VKORG=2000 KVSL1=ERL, "
                     "SAKN1 = 800000", "you gave this value", "ZK in KALSM: layout (SUGGESTED BY THE ASSISTANT", "Yes, 2 times, when SAP "
                     "shows: overwrite", f"Transport    {REQUEST}", "Saves        at most 1", "Undo         Delete the entries"):
            self.assertIn(part, text)

    def test_a_no_is_a_no(self):
        self.period_case()
        self.propose_period()
        self.reject()
        self.assertEqual(self.doc.start_fix()["status"], "rejected")
        self.assertFalse(self.doc.fixer.open)

    def test_a_changed_fix_needs_a_new_approval(self):
        self.period_case()
        self.propose_period()
        self.decide()
        plan = self.doc.case.data["fix"]
        plan["entries"][0]["values"]["TOPE1"] = "016"
        self.assertEqual(self.doc.start_fix()["status"], "waiting_for_approval")
        plan["entries"][0]["values"]["TOPE1"] = "012"
        self.doc.start_fix()
        plan["entries"][0]["values"]["TOPE1"] = "016"
        self.refused("NOT_APPROVED", self.doc.fix_step, fill={"TOPE1[0]": "016"})

    def test_a_forged_or_old_decision_does_not_count(self):
        self.period_case()
        self.propose_period()
        self.decide()
        file = next((self.tmp / "fixes").glob("*.decision.json"))
        record = json.loads(file.read_text())
        for change in ({"signature": "0" * 64}, {"at": (datetime.now() - timedelta(hours=1)).isoformat()}):
            file.write_text(json.dumps([{**record[0], **change}]))
            self.assertEqual(self.doc.start_fix()["status"], "waiting_for_approval", change)
        file.write_text(json.dumps(record))
        self.addCleanup(setattr, approval, "HOURS", approval.HOURS)
        approval.HOURS = -1
        self.assertEqual(self.doc.start_fix()["status"], "expired")

    def test_a_rejected_addition_leaves_the_fix_as_it_was(self):
        self.started()
        self.doc.extend_fix("SAP asks for one more save", saves=1)
        self.reject()
        self.assertEqual(self.doc.fix_step(then="enter")["status"], "rejected")
        self.assertEqual(self.doc.fix_step(then="enter")["fix"]["saves_left"], 1)
        self.doc.extend_fix("SAP asks for one more save", saves=1)
        self.decide()
        self.assertEqual(self.doc.fix_step(then="enter")["fix"]["saves_left"], 2)

    def test_the_transport_request_can_come_later(self):
        self.rows("T000")[0]["CCCORACTIV"] = ""
        self.started(transport="")
        asks = self.doc.fix_step(fill={"TOPE1[0]": "012"}, then="save")
        self.assertIn("doctor_extend_fix", asks["next_step"])
        self.refused("TRANSPORT_REQUIRED", self.doc.fix_step, then="transport")
        self.doc.extend_fix("SAP asks for a transport request", transport=REQUEST)
        self.decide()
        self.assertEqual(self.doc.fix_step(then="transport")["message"]["text"], SAVED["text"])


class WhileTheUserIsAway(Fixing):
    def away(self, words: str = "1000", hours: float = 3, fixes: int = 5, transport: str = REQUEST) -> None:
        """Stands in for the person at the window of the away period."""
        self.doc.fixer.approvals.away.begin("S4D/100", words, transport, hours, fixes)

    def proposed(self, **kw) -> dict:
        self.period_case()
        return self.propose_period(**kw)

    def test_a_fix_within_the_limits_runs(self):
        self.away()
        self.assertIn("no window opens", self.proposed()["next_step"])
        self.assertIn("to_do", self.doc.start_fix())
        self.assertIn("user_is_away", self.doc.status())
        self.doc.extend_fix("SAP asks for one more save", saves=1)
        self.assertEqual(self.doc.fix_step(then="enter")["fix"]["saves_left"], 2)
        self.assertIn("approved_while_away", (self.doc.audit.file).read_text())

    def test_what_is_outside_waits(self):
        for limits, why in (({"words": "ZTEST"}, "not one of your own"), ({"transport": "S4DK900999"}, "transport request")):
            self.away(**limits)
            self.assertIn(why, self.proposed()["next_step"])
            self.assertEqual(self.doc.start_fix()["status"], "waiting_for_approval")
        self.away(fixes=1)
        self.proposed()
        self.assertIn("used up", self.proposed()["next_step"])

    def test_nothing_is_deleted(self):
        self.away()
        self.assertIn("deletes", self.proposed(buttons=[{"label": "Delete", "times": 1}])["next_step"])

    def test_a_productive_client(self):
        away, grant = self.doc.fixer.approvals.away, {"system": "S4D/100", "words": ["1000"], "transport": "", "fixes": 5}
        self.proposed()
        plan = {**self.doc.case.data["fix"], "client": "PRODUCTIVE client"}
        self.assertIn("not a test client", away.outside(grant, plan, self.doc.case.data, self.tmp / "fixes"))

    def test_it_ends_and_cannot_be_forged(self):
        away = self.doc.fixer.approvals.away
        self.away()
        grant = json.loads(away.file.read_text())
        for change in ({"words": ["ZTEST"]}, {"until": "2099-01-01T00:00:00"}, {"signature": ""}):
            away.file.write_text(json.dumps({**grant, **change}))
            self.assertIsNone(away.grant(), change)
        self.away()
        away.end()
        self.assertNotIn("no window opens", self.proposed()["next_step"])

    def test_limits_that_are_too_wide(self):
        for code, limits in (("WORDS", {"words": ""}), ("WORDS", {"words": "Z"}), ("LIMITS", {"hours": 24}), ("LIMITS", {"fixes": 1000})):
            self.refused(code, self.away, **limits)
        self.refused("SYSTEM", self.doc.fixer.approvals.away.begin, "PRD/100", "ZTEST", "", 1, 1)


class ButtonsOfTheOutputScreen(Fixing):
    def test_only_those_that_show_something_are_free(self):
        for label in ("Further data", "Communication method", "Processing log", "Determin.analysis", "Expand; enlarge", "Compress; reduce"):
            self.assertTrue(QUIET.match(label), label)
        for label in ("Repeat output", "Change output", "Delete (once)"):
            self.assertFalse(QUIET.match(label), label)


class WhatIsNotProposed(Fixing):
    def test_entries_are_checked_first(self):
        self.period_case()
        self.refused("TRANSPORT_REQUIRED", self.propose_period, transport="")
        self.refused("BAD_TRANSPORT", self.propose_period, transport="MY REQUEST")
        self.refused("NO_SOURCE", self.propose_period, entry={"sources": {}})
        self.refused("NO_SOURCE", self.propose_period, entry={"sources": {"TOPE1": self.variant}})
        self.refused("ENTRY_EXISTS", self.propose_period, entry={"action": "add"})
        self.refused("NOTHING_TO_CHANGE", self.propose_period, entry={"values": {"TOPE1": "11"}})
        self.refused("BAD_ENTRY", self.propose_period, entry={"key": {"BUKRS": "1000"}})
        self.refused("BAD_ENTRY", self.propose_period, entry={"values": {"TOPE": "012"}})
        self.refused("BAD_ENTRY", self.propose_period, entry={"action": "delete"})
        self.refused("ENTRY_NOT_FOUND", self.propose_period, entry={"key": {**self.PERIOD, "BUKRS": "1811"}})
        self.refused("ALL_CLIENTS", self.propose_period, entry={"table": "CSKX", "key": {"KEY": "A"}})
        self.refused("TABLE_NOT_ALLOWED", self.propose_period, entry={"table": "USR02", "key": {"BNAME": "X"}})
        self.refused("RETEST_REQUIRED", self.propose_period, retest="")
        self.refused("UNDO_REQUIRED", self.propose_period, undo="")
        self.refused("ENTRIES_REQUIRED", self.propose_period, transactions=["SM30"], entries=[])
        self.refused("EXPECT_REQUIRED", self.propose_period, entries=[])
        self.refused("BAD_VALUE", self.propose_period, other_values=[{"value": "X", "why": "a tick"}])

    def test_transactions(self):
        self.period_case()
        for code in ("SE38", "SE16N", "SM49", "STMS", "SCC4", "SU01", "SE10", "PA30", "RZ11", "SM59", "SM69", "SNOTE"):
            self.refused("TRANSACTION_NOT_ALLOWED", self.propose_period, transactions=[code])
        self.doc = self.doctor(extras=frozenset({"users_and_roles", "hr_data", "transport_release"}))
        for code in ("SU01", "SE10", "PA30", "SM58", "BD87", "SM13", "/N/SCWM/MON"):
            self.assertTrue(self.doc._planner().transaction(code))

    def test_prices_quantities_and_accounts_come_from_the_user(self):
        self.accounts_case()
        entry = {"action": "add", "table": "C005", "key": {"KAPPL": "V", "KSCHL": "KOFI", "KTOPL": "INT", "VKORG": "2000", "KVSL1": "ERL"},
                 "values": {"SAKN1": "800000"}, "sources": {"SAKN1": "E16"}}
        self.assertIn("Ask the user", self.refused("USER_DECIDES", self.accounts, entries=[entry]))
        price = {"action": "change", "table": "KONP", "key": {"KNUMH": "0000007222", "KOPOS": "01"}, "values": {"KBETR": "70.5"},
                 "sources": {"KBETR": "E1"}}
        self.refused("USER_DECIDES", self.accounts, entries=[price], transactions=["VK12"])
        plan = self.accounts(entries=[{**price, "sources": {"KBETR": "user"}}], transactions=["VK12"])
        self.assertIn("KBETR from 65,00 to 70,5", plan["changes"][0])

    def test_systems_and_clients(self):
        self.period_case()
        self.doc.sap.settings.change_systems = ()
        self.assertIn("settings.toml", self.refused("SYSTEM_NOT_OPEN", self.propose_period))
        self.doc.sap.settings.change_systems = ("S4D/100",)
        self.rows("T000")[0]["CCCORACTIV"] = "2"
        self.refused("CLIENT_CLOSED", self.propose_period)
        self.rows("T000")[0].update(CCCORACTIV="1", CCCATEGORY="P")
        self.refused("PRODUCTION", self.propose_period)
        self.doc.sap.settings.extras = frozenset({"production"})
        self.propose_period()
        self.assertIn("PRODUCTIVE client", fix_text(self.doc.case.data["fix"], self.doc.case.data))


class WhenThingsChange(Fixing):
    def test_sap_changed_since_the_proposal(self):
        self.period_case()
        self.propose_period()
        self.decide()
        self.rows("T001B")[0]["TOPE1"] = "010"
        self.refused("SAP_CHANGED", self.doc.start_fix)
        self.rows("T001B")[0]["TOPE1"] = "011"
        self.link.world.user = "OTHER"
        self.refused("OTHER_USER", self.doc.start_fix)

    def test_the_user_touched_the_window_of_the_fix(self):
        self.started()
        window = next(w for w in self.link.windows if w.code == "OB52")
        self.link.show(window, "VF02", "start")
        got = self.doc.fix_step(fill={"TOPE1[0]": "012"}, then="save")
        self.assertIn("had changed", got["note"])
        self.assertEqual((got["transaction"], got["fix"]["saves_left"], window.typed), ("VF02", 1, {}))
        self.refused("NOT_IN_FIX", self.doc.fix_step, fill={"VBRK-VBELN": "1000"})
        self.refused("NOT_IN_FIX", self.doc.fix_step, then="save")
        self.assertEqual(self.doc.fix_step("OB52")["transaction"], "OB52")

    def test_the_window_of_the_fix_was_closed(self):
        self.started()
        self.link.windows = [w for w in self.link.windows if w.code != "OB52"]
        self.refused("WINDOW_GONE", self.doc.fix_step, then="enter")
        self.assertIn("Nothing was saved", self.doc.check_fix()["next_step"])
        self.assertEqual(self.doc.start_fix()["transaction"], "OB52")        # the approval still holds

    def test_reading_while_a_fix_is_open(self):
        self.started()
        self.assertEqual(self.read("T001", {"BUKRS": "2000"}, ["OPVAR"])["rows_found"], 1)
        self.assertEqual(self.doc.fix_step(then="enter")["transaction"], "OB52")
        for action in (lambda: self.doc.open_case("Another error came up"), lambda: self.doc.use_system("S4D/100"),
                       lambda: self.doc.close_case("parked"), self.propose_period):
            self.refused("FIX_IS_OPEN", action)
        self.assertEqual(len([w for w in self.link.windows if w.key in self.link.mine]), 2)

    def test_the_same_error_three_times(self):
        self.sap.pages["OB52"]["start"]["go"]["key 0"] = {"to": "start", "bar": {
            "type": "E", "class": "00", "number": "058", "text": "Entry 1000 does not exist"}}
        self.started()
        for _ in range(3):
            self.assertEqual(self.doc.fix_step(then="enter")["message"]["kind"], "error")
        self.refused("SAME_ERROR", self.doc.fix_step, then="enter")

    def test_a_save_without_an_answer_counts(self):
        self.started()
        for code, sent, left in (("BUSY", False, 1), ("TIMEOUT", True, 0)):
            lost = ReadFailed(code, "SAP did not answer.")
            lost.unsure = sent
            self.link.fail = {"steps": lost}
            self.refused(code, self.doc.fix_step, fill={"TOPE1[0]": "012"}, then="save")
            self.assertEqual(self.doc.fix_step()["fix"]["saves_left"], left)
        self.doc.check_fix()
        self.refused("ALREADY_RUN", self.doc.start_fix)

    def test_sap_closes_the_window_while_it_saves(self):
        self.sap.pages["OB52"]["start"]["go"]["key 11"] = {"ends": True}
        self.started()
        self.refused("SAP_GUI", self.doc.fix_step, fill={"TOPE1[0]": "012"}, then="save")
        self.assertIn("Find out whether the change was saved", self.doc.check_fix()["next_step"])
        self.refused("ALREADY_RUN", self.doc.start_fix)

    def test_a_save_that_sap_refuses_does_not_count(self):
        self.sap.pages["OB52"]["start"]["go"]["key 11"] = {"to": "start", "bar": {
            "type": "E", "class": "SV", "number": "001", "text": "Choose the key from the allowed namespace"}}
        self.started()
        self.assertEqual(self.doc.fix_step(fill={"TOPE1[0]": "012"}, then="save")["fix"]["saves_left"], 1)

    def test_a_save_that_ends_in_a_warning_is_not_used_up(self):
        pages = self.sap.pages["OB52"]
        warns = {"type": "W", "class": "00", "number": "001", "text": "Check the period"}
        pages["warned"] = {**pages["start"], "over": "start", "go": dict(pages["start"]["go"])}
        pages["start"]["go"]["key 11"] = {"to": "warned", "bar": warns}
        self.started()
        self.assertEqual(self.doc.fix_step(fill={"TOPE1[0]": "012"}, then="save")["fix"]["saves_left"], 0)
        self.assertIn("then=transport", self.doc.fix_step(then="save")["next_step"])     # the same save, not a second one
        self.doc.fix_step(then="transport")
        self.refused("NO_SAVE_LEFT", self.doc.fix_step, then="save")

    def test_a_fix_is_not_closed_while_sap_waits_for_enter(self):
        self.sap.pages["OB52"]["start"]["go"]["key 11"] = {"to": "start", "bar": {
            "type": "W", "class": "00", "number": "001", "text": "Check the period"}}
        self.started()
        self.doc.fix_step(fill={"TOPE1[0]": "012"}, then="save")
        self.assertIn("then=enter", self.refused("SAP_WAITS", self.doc.check_fix))
        self.assertTrue(self.doc.fixer.open)
        self.doc.check_fix()
        self.assertFalse(self.doc.fixer.open)

    def test_a_document_is_corrected_and_the_setting_stays(self):
        """The cause can still be there although the fix did all that it was to do."""
        self.period_case()
        self.doc.propose_fix(
            f"Release {FAULTY} to accounting", "Look at the accounting document in VF03", undo="Cancel it", transactions=["VF02"],
            other_values=[{"value": FAULTY, "field": "VBRK-VBELN", "why": "the invoice", "source": "user"}], saves=1,
            expect=[{"table": "VBRK", "where": {"VBELN": FAULTY}, "field": "RFBSK", "is": "C"}],
            no_sources="There is no web search here")
        self.decide()
        self.doc.start_fix()
        next(r for r in self.rows("VBRK") if r["VBELN"] == FAULTY)["RFBSK"] = "C"
        done = self.doc.check_fix()
        self.assertEqual((done["entries"][0]["in_sap"], done["cause_gone"]), (True, False))
        self.assertIn("The retest decides: Look at the accounting document in VF03.", done["next_step"])

    def test_a_transaction_code_with_a_hyphen(self):
        self.assertEqual(self.doc._planner().transaction("f-02"), "F-02")

    def views(self, program: str = "", **popup) -> None:
        """A window for choosing something, as in MM01, comes up after Enter."""
        start = self.sap.pages["OB52"]["start"]
        table = {"id": "wnd[1]/usr/tblSAPLMGMMTC_VIEW", "columns": columns("M", "DYTXT"), "cells": [["Basic Data 1"], ["Sales: Plant"]]}
        self.sap.pages["OB52"]["views"] = {**start, **({"program": program} if program else {}), "over": "start", "popups": [{
            "title": "Select View(s)", "tables": [table],
            "buttons": [button("wnd[1]/tbar[0]/btn[0]", "", "Continue"), button("wnd[1]/tbar[0]/btn[5]", "", "Org. Levels")], **popup}],
            "go": {"key 0": "start", "press wnd[1]/tbar[0]/btn[0]": "start"}}
        start["go"]["key 0"] = "views"
        self.started()
        self.assertTrue(self.doc.fix_step(then="enter")["popups"])

    def test_a_window_to_choose_something_is_no_question(self):
        self.views()
        self.refused("NO_SUCH_ROW", self.doc.fix_step, then="mark", row="Costing")
        self.doc.fix_step(then="mark", row="sales: plant")
        self.refused("NOT_IN_FIX", self.doc.fix_step, then="press", button="Org. Levels")
        self.assertNotIn("popups", self.doc.fix_step(then="press", button="Continue"))

    def test_a_window_that_only_informs_can_be_closed(self):
        self.views(title="Routing selection", tables=[], buttons=[button("wnd[1]/tbar[0]/btn[0]", "", "Exit")])
        self.assertNotIn("popups", self.doc.fix_step(then="press", button="Exit"))

    def test_the_work_area_of_a_view(self):
        self.views("SAPLSVIX", title="Determine Work Area: Entry", tables=[], buttons=[
            button("wnd[1]/tbar[0]/btn[0]", "", "Apply"), button("wnd[1]/tbar[0]/btn[5]", "", "New Selection")])
        self.refused("NOT_IN_FIX", self.doc.fix_step, then="press", button="New Selection")
        self.assertNotIn("popups", self.doc.fix_step(then="press", button="Apply"))

    def test_exit_beside_another_button_is_a_decision(self):
        self.views(title="Data will be lost", tables=[], buttons=[button("wnd[1]/tbar[0]/btn[0]", "", "Exit"),
                                                                  button("wnd[1]/tbar[0]/btn[5]", "", "Save")])
        self.refused("NOT_IN_FIX", self.doc.fix_step, then="press", button="Exit")

    def test_the_same_button_for_two_questions(self):
        start = self.sap.pages["OB52"]["start"]
        for name, title, after in (("first", "Change the price?", "second"), ("second", "Change the date?", "start")):
            self.sap.pages["OB52"][name] = {**start, "over": "start", "popups": [{
                "title": title, "tables": [], "buttons": [button("wnd[1]/tbar[0]/btn[1]", "", "Yes"), button("wnd[1]/tbar[0]/btn[2]", "", "No")]}],
                "go": {"press wnd[1]/tbar[0]/btn[1]": after}}
        start["go"]["key 0"] = "first"
        self.started(buttons=[{"label": "Yes", "when": "price"}, {"label": "Yes", "when": "date"}])
        self.assertEqual(self.doc.fix_step(then="enter")["fix"]["buttons_left"], {"Yes": 2})
        self.assertEqual(self.doc.fix_step(then="press", button="Yes")["fix"]["buttons_left"], {"Yes": 1})
        self.assertNotIn("popups", self.doc.fix_step(then="press", button="Yes"))
        self.doc.fix_step(then="enter")
        self.refused("BUTTON_USED", self.doc.fix_step, then="press", button="Yes")

    def test_a_question_that_cannot_be_read(self):
        start = self.sap.pages["OB52"]["start"]
        self.sap.pages["OB52"]["asks"] = {**start, "over": "start", "popups": [{
            "title": "Warning", "unread": [1], "buttons": [button("wnd[1]/tbar[0]/btn[1]", "", "Yes"), button("wnd[1]/tbar[0]/btn[2]", "", "No")]}],
            "go": {"press wnd[1]/tbar[0]/btn[2]": "start"}}
        start["go"]["key 0"] = "asks"
        self.started(buttons=[{"label": "Yes"}, {"label": "No", "when": "price"}])
        self.assertIn("cannot be read", self.doc.fix_step(then="enter")["popups"][0]["not_readable"])
        for name in ("Yes", "No"):
            self.refused("QUESTION_NOT_READABLE", self.doc.fix_step, then="press", button=name)
        self.refused("WHEN_REQUIRED", self.doc.extend_fix, "SAP asks", buttons=[{"label": "No"}])
        self.doc.extend_fix("SAP asks", buttons=[{"label": "No", "when": "Display this message again"}])
        self.decide()
        self.assertNotIn("popups", self.doc.fix_step(then="press", button="No"))

    def test_yes_when_sap_uses_other_words(self):
        start = self.sap.pages["OB52"]["start"]
        self.sap.pages["OB52"]["asks"] = {**start, "over": "start", "popups": [
            question("Adjust items", "Redetermine shipping for all items?", "Redetermine", "Do not determine", "Cancel")],
            "go": {"press wnd[1]/usr/btnSPOP-OPTION1": "start"}}
        start["go"]["key 0"] = "asks"
        self.started(buttons=[{"label": "Yes", "when": "shipping"}])
        self.doc.fix_step(then="enter")
        self.refused("NOT_IN_FIX", self.doc.fix_step, then="press", button="Do not determine")
        self.assertNotIn("popups", self.doc.fix_step(then="press", button="Redetermine"))

    def test_a_copy_of_an_approved_field(self):
        for approved, shown, same in (("KNB1-SPERR", "GS_KNB1-SPERR", True), ("LFA1-NAME1", "*LFA1-NAME1", True), ("KNB1-SPERR", "KNB1-SPERR", True),
                                      ("KNB1-SPERR", "KNA1-SPERR", False), ("KNB1-SPERR", "GS_KNB1-LOEVM", False), ("KNB1-SPERR", "KNB10-SPERR", False)):
            self.assertEqual(_same_field(approved, shown), same, (approved, shown))

    def test_clearing_a_field_needs_no_source(self):
        self.period_case()
        self.propose_period(entry={"values": {"TOPE1": ""}, "sources": {}})

    def test_a_window_that_deletes_is_a_question(self):
        self.views(title="Delete entries")
        self.refused("ANSWER_BY_NAME", self.doc.fix_step, then="enter")
        self.refused("NOT_IN_FIX", self.doc.fix_step, then="press", button="Continue")

    def test_a_menu_without_listing_the_menus_first(self):
        self.accounts_case()
        self.accounts(("ERL", "800000"), transactions=["VKOA", "VF02"], buttons=[{"label": "Release to Accounting"}],
                      other_values=[{"value": FAULTY, "field": "VBRK-VBELN", "why": "the invoice", "source": "E1"}])
        self.decide()
        self.doc.start_fix()
        self.doc.fix_step("VF02")
        self.assertIn("Invoice", self.doc.fix_step(then="menu", button="Goto > Accounting overview")["title"])
        self.doc.fix_step("VF02")
        window = self.link._find(self.sap_window(), True)
        self.link.show(window, "VF02", "document")   # the user went on in the window meanwhile
        self.assertIn("nothing was typed", self.doc.fix_step(then="menu", button="Billing document > Release to Accounting")["note"])

    def sap_window(self) -> str:
        return self.doc.sap.own[FIXING]

    def selection(self, program: str) -> None:
        """Execute on a first screen, as in VK12 and in a report."""
        page = {"title": "Select", "program": program, "screen": 1000, "buttons": [button("wnd[0]/tbar[1]/btn[8]", "", "Execute (F8)")]}
        self.sap.pages["OB52"]["start"] = {**page, "go": {"key 8": "start", "press wnd[0]/tbar[1]/btn[8]": "start"}}
        self.started()

    def test_execute_only_lists_condition_records(self):
        self.selection("RV13B005")
        self.doc.fix_step(then="execute")
        self.doc.fix_step(then="press", button="Execute")

    def test_execute_in_a_report_needs_the_approval(self):
        self.selection("RSNAST00")
        self.refused("NOT_IN_FIX", self.doc.fix_step, then="execute")

    def test_what_sap_writes_a_moment_later(self):
        """The check looks again before it says that the values are not there."""
        self.started()
        self.doc.fix_step(fill={"TOPE1[0]": "012"}, then="save")
        self.doc.fix_step(then="transport")
        row, planner = self.rows("T001B")[0], self.doc._planner
        row["TOPE1"], looks = "011", []

        def later():
            looks.append(1)
            if len(looks) == 3:
                row["TOPE1"] = "012"
            return planner()
        self.doc._planner = later
        done = self.doc.check_fix()
        self.assertEqual((done["entries"][0]["in_sap"], done["cause_gone"], len(looks)), (True, True, 3))

    def test_a_fix_after_a_restart(self):
        self.period_case()
        fix = self.propose_period()["fix"]
        self.decide()
        self.doc.open_case("Another error came up")
        self.doc = self.doctor()
        self.assertEqual(self.doc.start_fix(fix)["transaction"], "OB52")
        self.refused("NO_SUCH_FIX", self.doctor().start_fix, "20200101-000000-1")
