"""Reading any table, searching the logs, explaining messages, and what a conclusion needs."""
import json

from sapdoctor.errors import ReadFailed
from sapdoctor.link import NOT_STARTED
from sapdoctor.messages import taken_from
from tests.base import SapTest
from tests.company import FAULTY
from tests.layouts import FIELDS
from tests.world import Table


class Reading(SapTest):
    def test_any_table_with_ranges_dates_and_late_fields(self):
        got = self.read("WIDE", {"F30": "X", "DOC": {"from": "1", "to": "9"}}, ["DOC", "F30"])
        self.assertEqual([r["DOC"] for r in got["rows"]], ["1", "3", "5", "7", "9"])
        got = self.read("WIDE", {"LASTDATE": "2026-12-02"}, ["DOC", "LASTDATE"])
        self.assertEqual({r["LASTDATE"] for r in got["rows"]}, {"02.12.2026"})
        got = self.read("WIDE", {"LASTDATE": {"from": "2026-12-27", "to": "2026-12-28"}, "F30": "Y"}, ["DOC"])
        self.assertEqual({int(r["DOC"]) % 28 for r in got["rows"]}, {26})

    def test_long_lists_are_marked_incomplete(self):
        got = self.read("WIDE", {"F30": "X"}, ["DOC"])
        self.assertEqual((got["rows_found"], got["complete"], len(got["rows"])), (150, True, 50))
        got = self.read("WIDE", {"DOC": {"from": "1", "to": "300"}}, ["DOC"])
        self.assertEqual((got["rows_found"], got["complete"]), (200, False))

    def test_all_fields_without_blanks(self):
        got = self.read("WIDE", {"DOC": "7"})
        self.assertEqual(got["rows"], [{"DOC": "7", "F01": "7", "F30": "X", "LASTDATE": "08.12.2026"}])
        self.assertIn("F02", got["blank_in_every_row"])

    def test_wrong_names_get_a_useful_answer(self):
        self.assertIn("LABST", self.read("MARD", {"MATNR": "1001"}, ["LABSTT"])["message"])
        self.assertIn("TOPE1", self.read("T001B", {"TOPE": "1"})["message"])
        self.assertEqual(self.read("NOTABLE", {"A": "1"})["error"], "TABLE_NOT_SHOWN")
        self.refused("NO_SUCH_TABLE", self.doc.describe_table, "NOTABLE")

    def test_closed_tables_and_wildcards(self):
        for table in ("USR02", "PA0008", "RFCDES", "CCARD"):
            self.assertEqual(self.read(table, {"A": "1"})["error"], "TABLE_NOT_ALLOWED")
        self.assertEqual(self.read("MARD", {"MATNR": "25*"})["error"], "BAD_VALUE")
        self.assertEqual(self.read("MARD", {})["error"], "FILTER_REQUIRED")
        self.sap.closed.append("BKPF")
        self.assertEqual(self.read("BKPF", {"BUKRS": "1000"})["error"], "NOT_AUTHORIZED")

    def test_blank_values(self):
        """SE16N reads an empty input as "any value", so the rows are compared here."""
        self.rows("WIDE")[6]["F30"] = self.rows("WIDE")[250]["F30"] = ""
        got = self.read("WIDE", {"DOC": {"from": "1", "to": "300"}, "F30": ""}, ["DOC"])
        self.assertEqual(([r["DOC"] for r in got["rows"]], got["complete"]), (["7", "251"], True))
        self.assertIn("F30=blank", got["filters"])
        self.assertEqual(self.read("WIDE", {"DOC": "8", "F30": ""}, ["DOC"])["rows_found"], 0)
        long = self.read("WIDE", {"DOC": {"from": "1", "to": "300"}, "F02": ""}, ["DOC"])
        self.assertEqual((long["rows_found"], long["complete"]), (200, False))
        self.assertEqual(self.read("WIDE", {"F30": ""}, ["DOC"])["error"], "FILTER_REQUIRED")
        self.assertEqual(self.read("WIDE", {"DOC": "7", "F30": ""})["error"], "FIELDS_REQUIRED")
        self.assertEqual(self.read("WIDE", {"DOC": "7", "PASSWORD": ""}, ["DOC"])["error"], "FIELD_NOT_ALLOWED")

    def test_the_users_own_limits(self):
        self.doc = self.doctor(blocked_tables=("MARD",))
        self.assertEqual(self.read("MARD", {"MATNR": "1001"})["error"], "TABLE_NOT_ALLOWED")
        self.doc = self.doctor(max_reads_per_case=2, max_rows=3)
        self.assertEqual(self.read("WIDE", {"F30": "X"}, ["DOC"])["rows_found"], 3)
        self.read("T001", {"BUKRS": "1000"}, ["OPVAR"])
        self.refused("READ_LIMIT", self.read, "WIDE", {"DOC": "3"}, ["DOC"])

    def test_describe_and_compare(self):
        found = self.doc.describe_table("mard", "labst")
        self.assertEqual([f["field"] for f in found["fields"]], ["MANDT", "MATNR", "WERKS", "LGORT", "LABST"])
        got = self.doc.compare("T001", {"BUKRS": "1000"}, {"BUKRS": "2000"})
        self.assertEqual(got["differences"], {"OPVAR": {"faulty": "1000", "healthy": "2000"}})
        got = self.doc.compare("T030", {"BKLAS": "7920"}, {"BKLAS": "7900"}, ["KTOSL", "KONTS"])
        self.assertEqual(got["only_in_faulty"], [{"KTOSL": "BSX", "KONTS": "792000"}])

    def test_what_is_known_survives_a_restart(self):
        self.doc.describe_table("WIDE")
        before = len(self.link.asked)
        self.doctor().describe_table("WIDE")
        self.assertLess(len(self.link.asked) - before, before)

    def test_a_filter_that_se16n_does_not_take_is_applied_to_the_rows(self):
        """Many text fields have no input there."""
        self.sap.tables["CDHDR"].locked = ("OBJECTID",)
        self.rows("CDHDR").append({**self.rows("CDHDR")[0], "OBJECTID": "0000100012"})
        got = self.read("CDHDR", {"OBJECTCLAS": "DEBI", "OBJECTID": "0000100011"}, ["USERNAME"])
        self.assertEqual((got["rows_found"], got["rows"][0]["OBJECTID"]), (1, "0000100011"))
        self.assertEqual(self.read("CDHDR", {"OBJECTID": "1"})["error"], "FILTER_LOCKED")
        self.sap.tables["WIDE"].locked = ("LASTDATE",)
        got = self.read("WIDE", {"DOC": {"from": "1", "to": "60"}, "LASTDATE": {"from": "2026-12-05", "to": "2026-12-05"}}, ["DOC"])
        self.assertEqual([r["DOC"] for r in got["rows"]], ["4", "32", "60"])

    def test_the_dictionary_without_its_text_view(self):
        self.sap.closed.append("DD03M")
        self.assertEqual(self.doc.describe_table("T001")["fields_in_table"], 6)

    def test_a_table_with_more_fields_than_one_search_returns(self):
        self.sap.tables["ACDOCA"] = Table("RCLNT* DOCNR* " + " ".join(f"F{n:03d}" for n in range(700)) + " LAST", [
            {"DOCNR": "1", "LAST": "Y"}], "A")
        self.sap.dictionary()
        self.assertEqual(self.doc.describe_table("ACDOCA", "last")["fields_in_table"], 703)

    def test_dates_and_amounts_as_this_user_writes_them(self):
        self.rows("USR01")[0].update(DATFM="2", DCPFM="X")
        reader = self.doc._tables()
        self.assertEqual(reader.typed(("2026-12-02", "x")), ("12/02/2026", "x"))
        self.assertEqual(reader.typed_amount("1200.5"), "1200.5")
        self.rows("USR01")[0].update(DATFM="", DCPFM="")
        self.doc = self.doctor()
        self.doc.memories.clear()
        (self.tmp / "systems" / "S4D-100.json").unlink()
        reader = self.doc._tables()
        self.assertEqual((reader.typed("2026-12-02"), reader.typed_amount("1200.5")), ("02.12.2026", "1200,5"))


class Connection(SapTest):
    def test_nothing_runs(self):
        self.link.fail = {"windows": ReadFailed("NOT_RUNNING", NOT_STARTED)}
        self.assertIn("start-worker.cmd", self.refused("NOT_RUNNING", self.read, "T001", {"BUKRS": "1000"}))

    def test_a_reading_window_that_was_closed_is_opened_again(self):
        self.read("T001", {"BUKRS": "1000"}, ["OPVAR"])
        mine = next(w for w in self.link.windows if w.key in self.link.mine)
        self.link.windows.remove(mine)
        self.assertEqual(self.read("T001", {"BUKRS": "2000"}, ["OPVAR"])["rows"], [{"OPVAR": "2000"}])
        self.assertEqual(len(self.link.windows), 2)

    def test_the_window_of_the_user_is_never_used(self):
        self.read("T001", {"BUKRS": "1000"}, ["OPVAR"])
        self.doc.display("SM37")
        mine = [w.key for w in self.link.windows if w.key in self.link.mine]
        self.assertEqual(len(mine), 1)
        self.assertEqual({a["window"] for op, a in self.link.asked if op in ("table", "steps")}, set(mine))
        self.doc.close()
        self.assertEqual([w.code for w in self.link.windows], ["SESSION_MANAGER"])

    def test_only_systems_in_the_settings(self):
        self.doc = self.doctor(read_systems=("Q4H/100",))
        self.assertIn("Q4H/100", self.refused("NOT_LOGGED_ON", self.read, "T001", {"BUKRS": "1000"}))
        self.refused("NOT_LOGGED_ON", self.doc.use_system, "S4D/100")

    def test_nobody_is_logged_on(self):
        self.link.windows.clear()
        self.assertIn("Log on", self.refused("NOT_LOGGED_ON", self.read, "T001", {"BUKRS": "1000"}))

    def test_status(self):
        got = self.doc.status()
        self.assertEqual([w["system"] for w in got["windows"]], ["S4D/100"])
        self.assertEqual(got["fixes_allowed_in"], ["S4D/100"])


class EarlierErrors(SapTest):
    def test_errors_of_all_modules_are_found(self):
        got = self.doc.recent_errors("2026-12-23", "2026-12-24")
        by = {e["kind"]: e for e in got["errors"]}
        self.assertEqual(sorted(e["kind"] for e in got["errors"]), sorted([
            "dump", "update", "job", "application_log", "idoc", "queue", "billing", "production", "batch_input"]))
        self.assertEqual(got["errors"], sorted(got["errors"], key=lambda e: e["when"], reverse=True))
        self.assertIn("MESSAGE_TYPE_X in ZSD_PRICE_CHECK, line 214", by["dump"]["what"])
        self.assertEqual(by["dump"]["transaction"], "VA01")
        self.assertIn("status 51", by["idoc"]["what"])
        self.assertIn("SYSFAIL", by["queue"]["what"])
        self.assertIn(FAULTY, by["billing"]["what"])
        self.assertEqual(by["production"]["message"]["class"], "M7")
        self.assertEqual(got["not_checked"], [])
        del self.sap.tables["AFFW"]
        got = self.doc.recent_errors("2026-12-23", "2026-12-24", kinds=["production", "idoc"])
        self.assertEqual([n["what"] for n in got["not_checked"]], ["Goods movements that failed at confirmation"])

    def test_the_same_error_is_listed_once(self):
        logs = self.sap.tables["BALHDR"]
        one = next(r for r in logs.rows if r["MSG_CNT_E"].strip() not in ("", "0"))
        for minute in range(10, 60):
            logs.add(**{**one, "LOGNUMBER": f"9{minute}", "EXTNUMBER": f"202612240{minute}", "ALDATE": "2026-12-24", "ALTIME": f"23:{minute}:00"})
        got = self.doc.recent_errors("2026-12-23", "2026-12-24")
        self.assertEqual((got["errors_found"], got["different_errors"]), (59, 10))
        self.assertEqual((got["errors"][0]["when"], got["errors"][0]["times"]), ("2026-12-24 23:59:00", 50))

    def test_one_job_is_one_error_and_names_its_client(self):
        jobs = self.sap.tables["TBTCO"]
        for number in ("0005460A", "0005460B", "00054608"):
            jobs.add(JOBNAME="CLEANUP", JOBCOUNT=number, SDLUNAME="BATCH", ENDDATE="2026-12-24", ENDTIME="01:00:00", STATUS="A", AUTHCKMAN="600")
        got = [e for e in self.doc.recent_errors("2026-12-24", "2026-12-24", kinds=["job"])["errors"] if "CLEANUP" in e["what"]]
        self.assertEqual([(e["times"], e["what"].endswith("in client 600")) for e in got], [(3, True)])

    def test_too_many_dumps_are_read_day_by_day(self):
        dumps = self.sap.tables["SNAP_BEG"]
        one = dumps.rows[0]
        for day in ("2026-12-20", "2026-12-21", "2026-12-22", "2026-12-23"):
            for n in range(150):
                dumps.add(**{**one, "DATUM": day, "UZEIT": f"0{n // 60}:{n % 60:02d}:00", "SEQNO": "000", "UNAME": day[-2:]})
        got = self.doc.recent_errors("2026-12-20", "2026-12-24", kinds=["dump"])
        self.assertEqual((got["errors_found"], got["checked"][0]["complete"], got["checked"][0]["read_from"]), (601, False, "2026-12-20"))
        self.assertEqual({e["user"] for e in got["errors"]}, {"TESTER", "20", "21", "22", "23"})

    def test_dumps_in_an_older_system(self):
        table = self.sap.tables.pop("SNAP_BEG")
        self.sap.tables["SNAP"] = Table(FIELDS["SNAP"], table.rows, "L")
        got = self.doc.recent_errors("2026-12-23", "2026-12-24", kinds=["dump"])
        self.assertEqual((got["errors_found"], got["checked"][0]["table"], got["not_checked"]), (1, "SNAP", []))

    def test_one_user_and_one_kind(self):
        got = self.doc.recent_errors("2026-12-23", "2026-12-24", "miller", ["update", "dump"])
        self.assertEqual([e["kind"] for e in got["errors"]], ["update"])
        self.refused("BAD_KIND", self.doc.recent_errors, kinds=["everything"])
        self.refused("BAD_DATE", self.doc.recent_errors, "2026-01-01", "2026-12-24")

    def test_what_changed(self):
        got = self.doc.what_changed("2026-12-15", "2026-12-24", table="T030")
        self.assertEqual([(r["request"], r["user"], r["text"]) for r in got["requests"]], [("S4DK900130", "MILLER", "Stock accounts")])
        self.assertEqual(got["entries"][0]["key"], "100INTBSX")
        self.assertEqual([(r["user"], r["change"], r["key"]) for r in got["table_log"]], [("MILLER", "changed", "100INTBSX")])
        del self.sap.tables["DBTABLOG"]
        got = self.doc.what_changed("2026-12-15", "2026-12-24", table="T030")
        self.assertEqual(got["not_checked"][0]["what"], "table log")
        got = self.doc.what_changed("2026-12-15", "2026-12-24", object_class="DEBI", object_id="100011")
        self.assertEqual(got["documents"][0]["fields"][0], {"table": "KNVV", "key": "", "field": "AUFSD", "change": "changed",
                                                            "old": "", "new": "01"})
        self.refused("WHAT_CHANGED", self.doc.what_changed, "2026-12-15")


class Messages(SapTest):
    def test_explain_with_hint(self):
        got = self.doc.explain_message("f5", "201", ["012", "2026", "", "1000"])
        self.assertEqual(got["short_text"], "Posting period 012 2026 is not open")
        self.assertIn("Period 012 of fiscal year 2026", got["long_text"])
        self.assertIn("T001B", got["where_to_look"]["check"])
        self.assertNotIn("where_to_look", self.doc.explain_message("F5", "999"))

    def test_only_a_text(self):
        got = self.doc.explain_message(text="Posting period 012 2026 is not open")
        self.assertEqual(got["messages"], [{"class": "F5", "number": "201", "text": "Posting period & & is not open"}])
        got = self.doc.explain_message(text="Material 1003 is not defined for sales org.1000, distr.chan.10, language EN")
        self.assertEqual(got["messages"][0]["number"], "382")
        self.assertEqual(self.doc.explain_message(text="Nothing like this anywhere")["messages"], [])
        got = self.doc.explain_message("VF", text="Posting period 012 2026 is not open")            # the class was a wrong guess
        self.assertEqual([m["class"] for m in got["messages"]], ["F5"])

    def test_the_values_come_from_the_text(self):
        got = self.doc.explain_message("F5", "201", text="Posting period 012 2026 is not open")
        self.assertEqual(got["variables"], ["012", "2026"])
        for template, shown, values in (
                ("Material &1 is not defined for sales org.&2, distr.chan.&3, language &4",
                 "Material 1003 is not defined for sales org.1000, distr.chan.10, language EN", ["1003", "1000", "10", "EN"]),
                ("Deficit of & & : & & & &", "Deficit of BA 10 : 1001 P100 FG01 X", ["BA", "10", "1001", "P100", "FG01", "X"]),
                ("&2 is locked by &1", "Order 394 is locked by MILLER", ["MILLER", "Order 394"]),
                ("Enter a valid date", "Enter a valid date", []), ("Buchungsperiode & &", "Posting period 012 2026", [])):
            self.assertEqual(taken_from(template, shown), values, template)

    def test_text_search_where_se16n_does_not_offer_it(self):
        self.sap.tables["T100"].locked = ("TEXT",)
        got = self.doc.explain_message(text="Posting period 012 2026 is not open")
        self.assertIn("message_class", got["next_step"])
        got = self.doc.explain_message("F5", text="Posting period 012 2026 is not open")
        self.assertEqual([m["number"] for m in got["messages"]], ["201"])

    def test_who_owns_it(self):
        self.assertEqual(self.doc.explain_message("F5", "201", owner=True)["owner"]["component"], "FI-GL")
        mine = self.doc.explain_message("ZF", "001", ["R1"], owner=True)["owner"]
        self.assertEqual((mine["custom"], mine["author"]), (True, "DEV01"))


class Conclusions(SapTest):
    def setUp(self):
        super().setUp()
        self.refused("NO_CASE", self.doc.conclude, "not_found", next_check="x")
        self.doc.open_case("Posting an invoice in FB50 for 24.12.2026 failed", "F5", "201", ["012", "2026"], area="FI")
        got = self.doc.read_tables([{"table": "T001", "filters": {"BUKRS": "1000"}, "fields": ["BUKRS", "OPVAR"]},
                                    {"table": "T001B", "filters": {"BUKRS": "1000"}}])["results"]
        self.variant, self.periods = (r["evidence"] for r in got)

    def test_every_statement_needs_its_rows(self):
        ok = {"evidence": self.periods, "where": {"MKOAR": "+"}, "field": "TOPE1", "is": "11", "means": "x"}
        user = {"evidence": "user", "means": "seen"}
        other = [{"cause": "y", "because": [{"evidence": self.variant, "field": "OPVAR", "is": "1000", "means": "z"}]}]

        def says(expected, *args, **kw):
            self.assertIn(expected, self.refused("NOT_SUPPORTED", self.doc.conclude, *args, **kw))
        says("no evidence 'E99'", "cause_proven", "c", [user], [{**ok, "evidence": "E99"}], other)
        says("shows TOPE1 = 011", "cause_proven", "c", [user], [{**ok, "is": "012"}], other)
        says("WAERS was not read", "cause_proven", "c", [user], [{**ok, "field": "WAERS"}], other)
        says("does not prove its cause", "cause_proven", "c", [ok], [ok], other)
        says("at least one other", "cause_proven", "c", [user], [ok])
        says("show that the error is real", "cause_proven", "c", [], [ok], other)
        says("name the row with 'where'", "cause_proven", "c", [user], [{**ok, "where": {}}], other)
        says("does have 2", "cause_proven", "c", [user], [{"evidence": self.periods, "no_row": True, "means": "x",
                                                         "where": {"BUKRS": "1000"}}], other)
        says("next_check", "cause_likely", "c", [], [ok])
        says("no evidence 'user'", "cause_proven", "c", [user], [user], other)
        long = self.read("WIDE", {"DOC": {"from": "1", "to": "300"}}, ["DOC"])["evidence"]
        says("proves nothing", "cause_proven", "c", [user], [{"evidence": long, "no_row": True, "where": {"DOC": "299"},
                                                              "means": "x"}], other)
        self.assertEqual(self.doc.case.problem({"evidence": self.read("T001", {"BUKRS": "1000"}, ["OPVAR"])["evidence"],
                                                "where": {"BUKRS": "1000"}, "field": "OPVAR", "is": "1000"}), "")   # a filter is known
        screen = self.doc.case.add("screen", "Display of ST22", [], text=json.dumps({"text": 'Variable:  "LO_OBJECT".'}))
        self.assertEqual(self.doc.case.problem({"evidence": screen, "contains": 'variable: "lo_object"'}), "")
        self.assertIn("'contains'", self.doc.case.problem({"evidence": screen, "where": {"row": "0"}, "field": "ERRORID", "is": "X"}))
        self.refused("BAD_VERDICT", self.doc.conclude, "sure")
        self.assertIn("Cause proven", self.doc.conclude("cause_proven", "c", [user], [ok], other)["text"])

    def test_what_a_new_case_takes_along(self):
        first = self.doc.case.id
        seen = self.doc.recent_errors("2026-12-24", "2026-12-24", kinds=["idoc"])["errors"][0]["evidence"]
        opened = self.doc.open_case("IDoc 4711 was not posted", document="4711")
        self.assertEqual([e["id"] for e in opened["evidence"]], [seen])
        self.assertNotEqual(self.read("T001", {"BUKRS": "1000"}, ["OPVAR"])["evidence"], seen)
        self.assertEqual({c["case"]: c["state"] for c in self.doc.list_cases()}[first], "parked")
        self.assertEqual(self.doctor().case.id, opened["case"])                 # the open case is found after a restart
        self.doc.recent_errors("2026-12-24", "2026-12-24", kinds=["job"])
        self.doc.case.evidence[-1]["at"] = "2026-12-01 08:00:00"
        self.assertEqual(self.doc.open_case("Another error much later")["evidence"], [])
