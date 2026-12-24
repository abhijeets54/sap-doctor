"""The two full diagnoses: an invoice and an order as they are, then the same with one thing broken at a time."""
import json

from tests.base import SapTest
from tests.company import FAULTY, HEALTHY, ORDER


class Broken(SapTest):
    def row(self, table, **where) -> dict:
        return next(r for r in self.rows(table) if all(r[k] == v for k, v in where.items()))

    def expect(self, code, verdict="fault_found", **kw) -> dict:
        got = self.diagnose(**kw)
        self.assertEqual((got["verdict"], got["cause_code"]), (verdict, code), got["text"])
        if verdict == "could_not_determine":
            self.assertTrue(got["next_check"])
            self.assertIsNone(got["proposed_fix"])
        return got


class Invoice(Broken):
    def diagnose(self, number=FAULTY) -> dict:
        self.doc = self.doctor()
        return self.doc.diagnose_billing(number)

    def account(self, table, **values) -> None:
        """Give sales organization 2000 an account in one of the tables of VKOA."""
        row = {"KAPPL": "V", "KSCHL": "KOFI", "KTOPL": "INT", "VKORG": "2000", "KTGRD": "01", "KTGRM": "01", "KVSL1": "ERL",
               "SAKN1": "800000", **values}
        self.sap.tables[table].add(**{k: v for k, v in row.items() if k in self.sap.tables[table].names})

    def test_no_account(self):
        got = self.expect("NO_VKOA_ENTRY")
        self.assertIn("2000", got["cause"])
        self.assertEqual(got["proposed_fix"]["table"], "005")
        self.assertNotIn("800000", json.dumps(got["proposed_fix"]))              # the user chooses the account
        self.assertTrue(any("ERS" in w for w in got["warnings"]))
        known = {e["id"] for e in got["evidence"]}
        self.assertTrue(all(set(f["evidence"]) <= known and (f["evidence"] or f["result"] != "fail") for f in got["findings"]))
        self.assertEqual(self.doc.case.data["conclusion"]["verdict"], "cause_proven")

    def test_healthy(self):
        self.expect("", "healthy", number=HEALTHY)
        self.row("BKPF")["AWKEY"] = "0090000999"
        self.expect("FI_DOCUMENT_NOT_FOUND", "could_not_determine", number=HEALTHY)

    def test_billing_type_without_procedure(self):
        self.row("TVFK")["KALSMC"] = ""
        self.expect("NO_ACCOUNT_PROCEDURE")

    def test_condition_without_account_key(self):
        for row in self.rows("PRCD_ELEMENTS"):
            if row["KNUMV"] == "0000000894" and row["KSCHL"] == "PR00":
                row["KVSL1"] = ""
        self.expect("NO_ACCOUNT_KEY")

    def test_entry_added_after_billing(self):
        self.account("C005")
        self.expect("RELEASE_PENDING")

    def test_general_entry_counts(self):
        self.account("C004")
        self.expect("RELEASE_PENDING")

    def test_entry_for_another_group_does_not_match(self):
        self.account("C003", KTGRM="02")
        self.expect("NO_VKOA_ENTRY")

    def test_blank_assignment_groups(self):
        self.account("C003")
        for row in self.rows("VBRP"):
            row["KTGRM"] = ""
        self.assertIn("MM02", self.expect("BLANK_ASSIGNMENT_GROUP")["proposed_fix"]["transaction"])
        self.rows("C003").clear()
        self.account("C002")
        self.row("VBRK", VBELN=FAULTY)["KTGRD"] = ""
        self.assertIn("BP", self.expect("BLANK_ASSIGNMENT_GROUP")["proposed_fix"]["transaction"])

    def test_other_status(self):
        head = self.row("VBRK", VBELN=FAULTY)
        head["RFBSK"], self.row("TVFK")["RFBFK"] = "A", "X"
        self.expect("POSTING_BLOCK")
        head["RFBSK"] = "K"
        self.expect("STATUS_K", "could_not_determine")
        head["FKSTO"] = "X"
        self.expect("CANCELLED", "not_applicable")

    def test_finance_refused_it(self):
        """A blank status: SAP kept no reason, so the usual ones are checked."""
        self.row("VBRK", VBELN=FAULTY)["RFBSK"] = ""
        self.expect("STATUS_BLANK", "could_not_determine")
        self.row("NRIV", NRRANGENR="94")["TOYEAR"] = "2024"
        self.expect("NO_NUMBER_RANGE")
        self.row("KNA1", KUNNR="100011")["SPERR"] = "X"
        self.expect("CUSTOMER_BLOCKED")
        self.rows("KNB1").clear()
        self.expect("CUSTOMER_NOT_IN_COMPANY_CODE")

    def test_no_guess(self):
        self.expect("NOT_FOUND", "could_not_determine", number="1")
        self.sap.closed.append("T682I")
        self.expect("NOT_AUTHORIZED", "could_not_determine")
        self.sap.closed.clear()
        for row in self.rows("PRCD_ELEMENTS"):
            row["SAKN1"] = "800000"
        self.expect("OTHER_ACCOUNT", "could_not_determine")

    def test_account_table_with_unknown_key(self):
        self.sap.tables["C003"].names.insert(5, "ZZNEW")
        self.sap.tables["C003"].keys.add("ZZNEW")
        self.sap.tables["C003"].types["ZZNEW"] = "CHAR"
        self.sap.dictionary()
        self.expect("ACCESS_NOT_CHECKED", "could_not_determine")

    def test_read_limit(self):
        self.settings = {"max_reads_per_diagnosis": 5}
        self.expect("READ_LIMIT", "could_not_determine")


class Price(Broken):
    def diagnose(self, item="") -> dict:
        self.doc = self.doctor()
        return self.doc.diagnose_price(ORDER, item)

    def setUp(self):
        super().setUp()
        self.expect("", "healthy")
        prices = self.rows("PRCD_ELEMENTS")
        self.price = next(r for r in prices if r["KNUMV"] == "0000000891")
        prices.remove(self.price)
        self.row("VBAP")["NETWR"] = "0,00"

    def test_expired_or_later(self):
        self.row("A304").update(DATAB="2026-11-01", DATBI="2026-11-30")
        self.assertIn("30.11.2026", self.expect("RECORD_EXPIRED")["cause"])
        self.row("A304").update(DATAB="2027-01-01", DATBI="9999-12-31")
        self.expect("BEFORE_VALIDITY")

    def test_no_record(self):
        self.rows("A304").clear()
        self.assertIn("You give the price", str(self.expect("NO_PRICE_RECORD")["proposed_fix"]))

    def test_deletion_flag(self):
        self.row("KONP")["LOEVM_KO"] = "X"
        self.expect("RECORD_MARKED_FOR_DELETION")

    def test_other_sales_organization(self):
        self.row("A304")["VKORG"] = "2000"
        self.assertIn("sales organization 2000 instead of 1000", self.expect("RECORD_FOR_OTHER_KEY")["cause"])

    def test_record_created_later(self):
        self.row("KONH")["ERDAT"] = "2026-12-24"
        self.expect("REPRICE_PENDING")

    def test_record_is_fine_so_no_guess(self):
        self.expect("RECORD_EXISTS", "could_not_determine")

    def test_item_category_without_pricing(self):
        self.row("TVAP")["PRSFD"] = ""
        self.expect("ITEM_NOT_PRICED")

    def test_no_pricing_procedure(self):
        self.row("VBAK")["KALSM"] = ""
        self.expect("REPRICE_PENDING")
        self.rows("T683V").pop(1)
        self.expect("NO_OVKK_ENTRY")
        self.rows("T683V").clear()
        self.row("KNVV")["KALKS"] = ""
        self.expect("CUSTOMER_PROCEDURE_BLANK")
        self.row("TVAK")["KALVG"] = ""
        self.expect("DOCUMENT_PROCEDURE_BLANK")

    def test_price_there_but_net_value_zero(self):
        self.rows("PRCD_ELEMENTS").append(self.price)
        self.expect("NET_VALUE_ZERO", "could_not_determine")

    def test_rejected_and_missing_items(self):
        self.expect("ITEM_NOT_FOUND", "could_not_determine", item="99")
        self.row("VBAP")["ABGRU"] = "01"
        self.expect("REJECTED", "not_applicable")


del Broken
