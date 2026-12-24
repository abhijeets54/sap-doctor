"""The window with the error stays as it is, and display transactions in a window of our own only show something."""
from sapdoctor.errors import Refused
from sapdoctor.screens import Screen, label_of, typing
from sapdoctor.viewer import VIEW_BUTTON
from tests.base import SapTest
from tests.company import button, columns, ctxt, question

GRID, TREE = "wnd[0]/usr/cntlGRID/shellcont/shell", "wnd[0]/usr/cntlTREE/shellcont/shell"
ST22 = {
    "start": {"title": "ABAP Runtime Errors", "program": "RSSHOWRABAX", "controls": [
        {"id": "wnd[0]/usr/cmbSTATUS", "text": "All", "input": True, "key": "", "choices": [["", "All"], ["A", "Canceled"], ["F", "Finished"]]}],
        "buttons": [button("wnd[0]/usr/btnTODAY", "Today")],
        "go": {"press wnd[0]/usr/btnTODAY": "list", "key 8": "list", "key 0": "start"}},
    "list": {"title": "Runtime Errors", "program": "RSSHOWRABAX", "screen": 200,
             "lists": [{"id": GRID, "columns": ["TIME", "ERROR", "IBAN"], "cells": [["10:15:00", "MESSAGE_TYPE_X", "DE12"]]}],
             "trees": [{"id": TREE, "nodes": [{"key": "  1", "text": "What happened?"}]}],
             "go": {f"open {GRID} 0": "dump", f"open {TREE}   1": "dump"}},
    "dump": {"title": "Runtime Error Long Text", "program": "RSSHOWRABAX", "screen": 300,
             "texts": [{"id": "wnd[0]/usr/shell", "text": "Program ZSD_PRICE_CHECK, line 214", "input": False}],
             "popups": [{"title": "Information", "controls": [{"id": "wnd[1]/usr/lbl[1,0]", "text": "10"},
                                                              {"id": "wnd[1]/usr/lbl[8,0]", "text": "Net price missing"}],
                         "buttons": [button("wnd[1]/tbar[0]/btn[0]", "", "Continue (Enter)")]}],
             "go": {"key 0": "text", "key 12": "text"}},
    "text": {"title": "Runtime Error Long Text", "program": "RSSHOWRABAX", "screen": 300, "unread": ["web page"], "texts": [
        {"id": "wnd[0]/usr/shell", "text": "Program ZSD_PRICE_CHECK, line 214", "input": False}], "go": {}},
}


class TheErrorOnTheScreen(SapTest):
    windows = [{"transaction": "VA01", "page": "error"}]

    def test_it_is_read_and_left_alone(self):
        seen = self.doc.look_at_screen()
        self.assertEqual((seen["transaction"], seen["message"]["class"], seen["message"]["variables"][1]), ("VA01", "V1", "1000"))
        self.assertEqual(seen["blank_inputs"], [{"field": "VBKD-ZTERM", "label": "Pyt Terms", "required": True}])
        self.assertEqual(seen["tables"][0]["rows"][0]["RV45A-MABNR"], "1003")
        self.doc.open_case("The order for material 1003 stopped in VA01", "V1", "382", seen["message"]["variables"])
        self.assertEqual(self.doc.case.evidence[0]["kind"], "screen")
        got = self.read("MARD", {"MATNR": "1003"}, ["WERKS"])
        done = self.doc.conclude("cause_proven", "Material 1003 does not exist in any plant.",
                                 [{"evidence": "E1", "contains": "1003 is not defined", "means": "the message on the screen"}],
                                 [{"evidence": got["evidence"], "no_row": True, "means": "no stock record"}],
                                 [{"cause": "The plant is wrong", "because": [
                                     {"evidence": self.read("MARD", {"WERKS": "P100"}, ["MATNR"])["evidence"],
                                      "where": {"MATNR": "1001"}, "means": "other materials are there"}]}])
        self.assertIn("no stock record", done["text"])
        window = self.link.windows[0]
        self.assertEqual((window.code, window.name, window.typed), ("VA01", "error", {}))
        self.assertTrue(all(a["window"] != window.key for op, a in self.link.asked if op in ("table", "steps", "close")))

    def test_a_picture(self):
        self.assertTrue(self.doc.look_at_screen(picture=True)["_png"])
        self.assertNotIn("_png", self.doc.look_at_screen())

    def test_several_windows(self):
        self.link._add("MM02", "start")
        got = self.doc.look_at_screen()
        self.assertEqual([w["transaction"] for w in got["windows"]], ["VA01", "MM02"])
        self.assertEqual(self.doc.look_at_screen(2)["transaction"], "MM02")
        self.refused("NO_SUCH_WINDOW", self.doc.look_at_screen, 7)

    def test_only_the_menu_is_open(self):
        self.link.windows.pop(0)
        self.link._add("SESSION_MANAGER", "")
        self.assertIn("repeat the step", self.doc.look_at_screen()["next_step"])


class Displays(SapTest):
    def setUp(self):
        super().setUp()
        self.sap.pages["ST22"] = ST22

    def test_a_job_log(self):
        seen = self.doc.display("SM37", {"BTCH2170-USERNAME": "BATCH", "BTCH2170-ABORTED": "X"}, "execute")
        self.assertEqual(seen["lines"], [{"line": 12, "text": "[ ]  BILLING_NIGHT  Canceled", "can_be_marked": True}])
        self.assertEqual(self.typed(), ["BATCH"])
        self.doc.display(then="mark", row="12")
        seen = self.doc.display(then="press", button="Job log")
        self.assertIn("customer 100011", seen["lists"][0]["rows"][0]["TEXT"])
        self.assertEqual(self.doc.display(then="back")["title"], "Job Overview")
        self.assertEqual(self.doc.display(then="open", row="12")["title"], "Job Log")
        self.doc.open_case("The night billing job was cancelled")
        self.doc.conclude("cause_likely", "The customer is blocked.", because=[
            {"evidence": self.doc.case.evidence[-1]["id"], "contains": "billing block for customer 100011", "means": "job log"}],
            next_check="Read KNVV.")

    def test_what_a_display_never_does(self):
        self.refused("TRANSACTION_NOT_ALLOWED", self.doc.display, "VA01")
        self.refused("NOTHING_OPEN", self.doc.display, then="enter")
        self.doc.display("SM37", then="execute")
        self.refused("BUTTON_NOT_ALLOWED", self.doc.display, then="press", button="Delete")
        self.refused("NOT_FOUND", self.doc.display, then="press", button="Spool")
        self.refused("BAD_ACTION", self.doc.display, then="save")
        self.refused("NO_SUCH_FIELD", self.doc.display, fill={"X": "1"})
        self.sap.pages["SM37"]["jobs"]["buttons"].append(button("wnd[0]/tbar[1]/btn[8]", "Repeat", "Repeat scheduling (F8)"))
        self.doc.display("SM37", then="execute")
        self.refused("KEY_NOT_ALLOWED", self.doc.display, then="execute")           # F8 means "repeat the job" here

    def test_lists_trees_popups_and_long_texts(self):
        self.doc.display("ST22")
        seen = self.doc.display(then="press", button="today")
        self.assertEqual(seen["lists"][0]["rows"], [{"row": 0, "TIME": "10:15:00", "ERROR": "MESSAGE_TYPE_X", "IBAN": "(filled)"}])
        self.assertEqual(seen["trees"][0]["nodes"], [{"key": "1", "text": "What happened?"}])
        self.refused("WHICH_LIST", self.doc.display, then="open", row="0")
        self.refused("NO_SUCH_ROW", self.doc.display, then="open", row="5", list_id=GRID)
        seen = self.doc.display(then="open", row="0", list_id=GRID)
        self.assertEqual(seen["popups"][0]["lines"], [{"line": 0, "text": "10  Net price missing"}])
        seen = self.doc.display(then="cancel")
        self.assertIn("line 214", seen["texts"][0])
        self.assertIn("web page", seen["not_readable"])

    def test_a_dropdown_list(self):
        self.doc.display("ST22")
        self.assertIn("A Canceled", self.refused("BAD_VALUE", self.doc.display, fill={"STATUS": "Failed"}))
        seen = self.doc.display(fill={"STATUS": "canceled"}, then="enter")
        self.assertEqual(seen["fields"], [{"field": "STATUS", "value": "A Canceled", "input": True}])

    def test_a_field_named_by_its_label(self):
        self.doc.display("SM37", fill={"user name": "MILLER"}, then="execute")
        self.assertEqual(self.typed()[-1], "MILLER")

    def test_reading_and_displaying_take_turns(self):
        self.doc.display("SM37", then="execute")
        self.assertEqual(self.read("T001", {"BUKRS": "1000"}, ["OPVAR"])["rows_found"], 1)
        self.refused("SCREEN_CHANGED", self.doc.display, then="back")
        self.refused("NOTHING_OPEN", self.doc.display, then="back")

    def test_a_transaction_of_the_users_own(self):
        self.refused("TRANSACTION_NOT_ALLOWED", self.doc.display, "MM02")
        self.doc = self.doctor(display_transactions=("MM02",))
        self.assertEqual(self.doc.display("MM02")["screen"], "60")
        self.doc = self.doctor(display_transactions=("ZNEW",))
        self.assertIn("does not exist", self.refused("NOT_OPENED", self.doc.display, "ZNEW"))


class Names(SapTest):
    def part(self, **page) -> "Screen":
        self.sap.pages["ZX"] = {"start": {"title": "Test", "program": "ZX", **page}}
        window = self.link._add("ZX", "start")
        return Screen(self.link.do_look({"window": window.key, "wish": {"menus": True}})).top

    def test_labels(self):
        self.assertEqual(label_of({"text": "", "tip": "Save (Ctrl+S)"}), "Save")
        self.assertEqual(label_of({"text": "Document", "tip": "Post document (F5)"}), "Document / Post document")
        self.assertEqual(label_of({"text": "Details", "tip": "Details (F2)"}), "Details")

    def test_one_name_twice(self):
        part = self.part(controls=[ctxt("wnd[0]/usr/subA/ctxtX-WERKS", "P100"), ctxt("wnd[0]/usr/subB/ctxtX-WERKS", "P200"),
                                   ctxt("wnd[0]/usr/pwdX-CODE", "secret"), ctxt("wnd[0]/usr/ctxtY-WERKS", "P300", input=False)],
                         buttons=[button("wnd[0]/usr/btnA", "Details"), button("wnd[0]/usr/btnB", "Details")])
        self.assertEqual(part.input("X-WERKS")["text"], "P100")
        self.assertEqual(part.input("X-WERKS #2")["text"], "P200")
        self.assertRaises(Refused, part.input, "WERKS")
        self.assertRaises(Refused, part.input, "X-CODE")
        self.assertEqual(list(part.buttons), ["Details", "Details #2"])
        self.assertRaises(Refused, typing, part, "Y-WERKS", "P100", "", None)
        self.assertNotIn("secret", str(part.shown()))

    def test_rows_of_tables(self):
        cells = [[str(n), f"M{n}"] for n in range(40)]
        table = "wnd[0]/usr/tblZ"
        part = self.part(tables=[{"id": table, "columns": columns("Z", "POSNR*", "MATNR"), "cells": cells, "seen": 10, "rows": 40}])
        self.assertEqual(part.shown()["tables"][0]["shows"], "rows 0 to 9 of 40; use scroll for others")
        self.assertRaises(Refused, part.input, "MATNR[12]")
        self.assertEqual(part.input("MATNR[3]")["id"], f"{table}/ctxtZ-MATNR[1,3]")
        window = self.link.windows[-1]
        window.tops[table] = 10
        part = Screen(self.link.do_look({"window": window.key})).top
        self.assertEqual(part.input("Z-MATNR[12]")["id"], f"{table}/ctxtZ-MATNR[1,2]")
        self.assertEqual(part.input("Z-MATNR[12]")["text"], "M12")

    def test_a_row_with_only_a_unit_sign_is_blank(self):
        shown = self.part(tables=[{"id": "wnd[0]/usr/tblX", "columns": columns("L", "POSNR", "PROZ1*"),
                                   "cells": [["10", "%"], ["", "%"], ["", "%"]]}]).shown()["tables"][0]
        self.assertEqual((len(shown["rows"]), shown["blank_rows"]), (1, "1 to 2"))

    def test_buttons_that_only_show_something(self):
        for name, shows in (("Search", True), ("Header Details", True), ("Item Details", True), ("Delete Selected Locks", False),
                            ("Reset", False), ("Search and delete", False)):
            self.assertEqual(bool(VIEW_BUTTON.match(name)), shows, name)

    def test_menus_and_questions(self):
        part = self.part(menus=[{"id": "wnd[0]/mbar/menu[0]", "text": "Table view > Transport"}], popups=[question("Exit", "Save data?", "Yes", "No")])
        self.assertEqual(part.shown(), {"dialog": "Save data?", "buttons": ["Yes", "No"]})
