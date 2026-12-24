"""An invented company in the simulated SAP system S4D, client 100. No number, name or key here comes from a real system.

Company codes 1000 and 2000, chart of accounts INT, plant P100, sales organizations 1000 (complete) and 2000 (without revenue
accounts), materials 1001 and 1002, customer 100011.
"""
from __future__ import annotations

from tests.layouts import FIELDS
from tests.world import Table, World

FAULTY, HEALTHY, ORDER, REQUEST = "90001234", "90001230", "5001", "S4DK900123"
DUMP = "FC014MESSAGE_TYPE_XAP015ZSD_PRICE_CHECKAI018ZSD_PRICE_CHECKF01AL003214TC004VA01"
GL = ("G/L Account Number", "SKA1", "SAKNR")
KEY = "MANDT* KAPPL* KSCHL* KTOPL* VKORG* "


def message(cls, number, text):
    return {"SPRSL": "EN", "ARBGB": cls, "MSGNR": number, "TEXT": text}


def price(document, item, step, ctype, kind, value, key="", account="", statistic=""):
    return {"KNUMV": document, "KPOSN": item, "STUNR": step, "KSCHL": ctype, "KOAID": kind, "KWERT": value, "KVSL1": key,
            "SAKN1": account, "KSTAT": statistic}


def access(kvewe, seq, *numbers):
    return [{"KVEWE": kvewe, "KAPPL": "V", "KOZGF": seq, "KOLNR": str(10 * n), "KOTABNR": t} for n, t in enumerate(numbers, 1)]


def tables() -> dict[str, Table]:
    return {
        "T100": Table("SPRSL* ARBGB* MSGNR* TEXT", [
            message("F5", "201", "Posting period & & is not open"), message("F5", "263", "The difference is too large"),
            message("M8", "147", "Account determination for entry & & & & not possible"),
            message("M7", "021", "Deficit of & & : & & & &"),
            message("V1", "382", "Material &1 is not defined for sales org.&2, distr.chan.&3, language &4"),
            message("VF", "051", "Document &1 saved (error in account determination)."),
            message("F5", "999", "Something else"), message("ZF", "001", "Company rule & violated")], "S"),
        "DOKTL": Table("ID* OBJECT* LANGU* TYP* DOKVERSION* LINE* DOKFORMAT DOKTEXT", [
            {"ID": "NA", "OBJECT": "F5201", "LANGU": "EN", "TYP": "T", "DOKVERSION": "1", "LINE": n, "DOKFORMAT": f, "DOKTEXT": t}
            for n, (f, t) in enumerate([("U1", "&CAUSE&"), ("AS", "Period &V1& of fiscal year <Z>&V2&</> is not open for the "
                                                                  "variant &V4&.")])], "S"),
        "TADIR": Table("PGMID* OBJECT* OBJ_NAME* KORRNUM SRCSYSTEM AUTHOR SRCDEP DEVCLASS", [
            {"PGMID": "R3TR", "OBJECT": "MSAG", "OBJ_NAME": "ZF", "AUTHOR": "DEV01", "DEVCLASS": "ZFIN"},
            {"PGMID": "R3TR", "OBJECT": "MSAG", "OBJ_NAME": "F5", "AUTHOR": "SAP", "DEVCLASS": "FBAS"}], "S"),
        "TDEVC": Table("DEVCLASS* INTSYS COMPONENT", [{"DEVCLASS": "FBAS", "COMPONENT": "HLA0009598"}], "S"),
        "DF14L": Table("FCTR_ID* AS4LOCAL* PS_POSID", [{"FCTR_ID": "HLA0009598", "AS4LOCAL": "A", "PS_POSID": "FI-GL"}], "S"),
        # finance
        "T001": Table("MANDT* BUKRS* BUTXT OPVAR FSTVA KTOPL", [
            {"BUKRS": "1000", "OPVAR": "1000", "KTOPL": "INT"}, {"BUKRS": "2000", "OPVAR": "2000", "KTOPL": "INT"}]),
        "T001B": Table("MANDT* RRCTY* BUKRS* MKOAR* BKONT* VKONT FRYE1:NUMC FRPE1:NUMC TOYE1:NUMC TOPE1:NUMC", [
            {"RRCTY": "0", "BUKRS": v, "MKOAR": k, "BKONT": "ZZZZZZZZZZ", "FRYE1": "2026", "FRPE1": "001", "TOYE1": "2026", "TOPE1": p}
            for v, k, p in (("1000", "+", "011"), ("1000", "D", "012"), ("2000", "+", "012"))],
            texts={"TOPE1": ("To per.1", "", ""), "MKOAR": ("Account type", "", "")}),
        "T030": Table("MANDT* KTOPL* KTOSL* BWMOD* KOMOK* BKLAS* KONTS KONTH", [
            {"KTOPL": "INT", "KTOSL": "BSX", "BKLAS": "3000", "KONTS": "300000", "KONTH": "300000"},
            {"KTOPL": "INT", "KTOSL": "BSX", "BKLAS": "7920", "KONTS": "792000", "KONTH": "792000"}], texts={"KONTS": GL, "KONTH": GL}),
        "BKPF": Table("MANDT* BUKRS* BELNR* GJAHR* BLART BLDAT:DATS BUDAT:DATS AWTYP AWKEY STBLG", [
            {"BUKRS": "1000", "BELNR": "9400000000", "GJAHR": "2026", "BLART": "RV", "BUDAT": "2026-12-23", "AWTYP": "VBRK",
             "AWKEY": "0090001230"}], "A"),
        "NRIV": Table("CLIENT* OBJECT* SUBOBJECT* NRRANGENR* TOYEAR* FROMNUMBER TONUMBER NRLEVEL EXTERNIND", [
            {"OBJECT": "RF_BELEG", "SUBOBJECT": "1000", "NRRANGENR": "94", "TOYEAR": "2026", "FROMNUMBER": "9400000000",
             "TONUMBER": "9499999999", "NRLEVEL": "9400000001"}], "W"),
        "T003": Table("MANDT* BLART* NUMKR", [{"BLART": "RV", "NUMKR": "94"}]),
        "KNB1": Table("MANDT* KUNNR* BUKRS* AKONT SPERR", [{"KUNNR": "100011", "BUKRS": "1000", "AKONT": "140000"}], "A"),
        "KNA1": Table("MANDT* KUNNR* SPERR LOEVM", [{"KUNNR": "100011"}], "A"),
        # materials
        "MBEW": Table("MANDT* MATNR* BWKEY* BWTAR* LVORM LBKUM:QUAN SALK3:CURR VPRSV VERPR:CURR STPRS:CURR PEINH BKLAS", [
            {"MATNR": "1001", "BWKEY": "P100", "BKLAS": "7920"}, {"MATNR": "1009", "BWKEY": "P100", "BKLAS": "7900"}], "A"),
        "MARD": Table("MANDT* MATNR* WERKS* LGORT* LABST:QUAN INSME:QUAN SPEME:QUAN", [
            {"MATNR": "1001", "WERKS": "P100", "LGORT": "FG01", "LABST": "0", "INSME": "100"}], "A"),
        "MARC": Table("MANDT* MATNR* WERKS* PSTAT LVORM MMSTA MINBE:QUAN", [
            {"MATNR": "1001", "WERKS": "P100", "MMSTA": "01", "MINBE": "10,000"}], "A",
            texts={"MMSTA": ("Plant-Specific Material Status", "T141", "")}),
        "CSKX": Table("KEY* TEXT", [{"KEY": "A", "TEXT": "for all clients"}]),
        # billing and pricing
        "VBRK": Table("MANDT* VBELN* FKART VKORG VTWEG SPART FKDAT:DATS KNUMV BUKRS RFBSK KTGRD NETWR:CURR WAERK FKSTO BELNR KUNRG ERNAM "
                      "ERDAT:DATS ERZET", [
                          {"VBELN": FAULTY, "FKART": "F2", "VKORG": "2000", "VTWEG": "10", "SPART": "00", "FKDAT": "2026-12-23",
                           "KNUMV": "0000000894", "BUKRS": "1000", "RFBSK": "B", "KTGRD": "01", "NETWR": "1.200,00", "WAERK": "EUR", "KUNRG": "100011",
                           "ERNAM": "TESTER", "ERDAT": "2026-12-23", "ERZET": "18:20:00"},
                          {"VBELN": HEALTHY, "FKART": "F2", "VKORG": "1000", "VTWEG": "10", "SPART": "00", "FKDAT": "2026-12-23",
                           "KNUMV": "0000000893", "BUKRS": "1000", "RFBSK": "C", "KTGRD": "01", "NETWR": "650,00", "WAERK": "EUR",
                           "BELNR": "9400000000", "ERNAM": "TESTER", "ERDAT": "2026-12-23", "ERZET": "18:10:00"}], "A"),
        "VBRP": Table("MANDT* VBELN* POSNR* MATNR WERKS PSTYV KTGRM NETWR:CURR", [
            {"VBELN": n, "POSNR": p, "MATNR": m, "WERKS": "P100", "PSTYV": "TAN", "KTGRM": "01", "NETWR": v}
            for n, p, m, v in ((FAULTY, "10", "1001", "750,00"), (FAULTY, "20", "1002", "450,00"), (HEALTHY, "10", "1001", "650,00"))], "A"),
        "TVFK": Table("MANDT* FKART* KALSMC RFBFK BLART", [{"FKART": "F2", "KALSMC": "KOFI00"}]),
        "PRCD_ELEMENTS": Table("CLIENT* KNUMV* KPOSN* STUNR* KSCHL KOAID KWERT:CURR KVSL1 SAKN1 KSTAT KINAK", [
            price("0000000894", "10", "20", "PR00", "B", "750,00", "ERL"), price("0000000894", "10", "100", "K007", "A", "0,00", "ERS"),
            price("0000000894", "10", "900", "MWST", "D", "142,50", "MWS"), price("0000000894", "10", "940", "VPRS", "G", "400,00", statistic="X"),
            price("0000000894", "20", "20", "PR00", "B", "450,00", "ERL"),
            price("0000000893", "10", "20", "PR00", "B", "650,00", "ERL", "800000"),
            price("0000000891", "10", "20", "PR00", "B", "650,00", "ERL")], "A"),
        "T683S": Table("MANDT* KVEWE* KAPPL* KALSM* STUNR* ZAEHK* KSCHL KOBLI KSTAT KOBED", [
            {"KVEWE": "C", "KAPPL": "V", "KALSM": "KOFI00", "STUNR": "10", "ZAEHK": "1", "KSCHL": "KOFI"},
            {"KVEWE": "C", "KAPPL": "V", "KALSM": "KOFI00", "STUNR": "20", "ZAEHK": "1", "KSCHL": "KOFK", "KOBED": "3"},
            {"KVEWE": "A", "KAPPL": "V", "KALSM": "ZSTD01", "STUNR": "20", "KSCHL": "PR00", "KOBLI": "X"},
            {"KVEWE": "A", "KAPPL": "V", "KALSM": "ZSTD01", "STUNR": "100", "KSCHL": "K007"},
            {"KVEWE": "A", "KAPPL": "V", "KALSM": "ZSTD01", "STUNR": "900", "KSCHL": "MWST", "KOBLI": "X"}]),
        "T685": Table("MANDT* KVEWE* KAPPL* KSCHL* KOZGF", [
            {"KVEWE": "C", "KAPPL": "V", "KSCHL": "KOFI", "KOZGF": "KOFI"}, {"KVEWE": "C", "KAPPL": "V", "KSCHL": "KOFK", "KOZGF": "KOFI"},
            {"KVEWE": "A", "KAPPL": "V", "KSCHL": "PR00", "KOZGF": "PR02"}]),
        "T685A": Table("MANDT* KAPPL* KSCHL* KOAID", [{"KAPPL": "V", "KSCHL": "PR00", "KOAID": "B"}, {"KAPPL": "V", "KSCHL": "MWST", "KOAID": "D"}]),
        "T682I": Table("KVEWE* KAPPL* KOZGF* KOLNR* KOTABNR", access("C", "KOFI", "001", "002", "003", "005", "004") +
                       access("A", "PR02", "305", "304"), "S"),
        "C001": Table(KEY + "KTGRD* KTGRM* KVSL1* SAKN1", texts={"SAKN1": GL}),
        "C002": Table(KEY + "KTGRD* KVSL1* SAKN1", texts={"SAKN1": GL}),
        "C003": Table(KEY + "KTGRM* KVSL1* SAKN1", texts={"SAKN1": GL}),
        "C004": Table(KEY + "SAKN1", texts={"SAKN1": GL}),
        "C005": Table(KEY + "KVSL1* SAKN1", [
            {"KAPPL": "V", "KSCHL": "KOFI", "KTOPL": "INT", "VKORG": "1000", "KVSL1": k, "SAKN1": a}
            for k, a in (("ERL", "800000"), ("ERS", "888000"))], texts={"SAKN1": GL}),
        "VBAK": Table("MANDT* VBELN* AUART VKORG VTWEG SPART KUNNR KNUMV KALSM NETWR:CURR WAERK ERDAT:DATS", [
            {"VBELN": ORDER, "AUART": "OR", "VKORG": "1000", "VTWEG": "10", "SPART": "00", "KUNNR": "100011", "KNUMV": "0000000891",
             "KALSM": "ZSTD01", "NETWR": "650,00", "WAERK": "EUR", "ERDAT": "2026-12-23"}], "A"),
        "VBAP": Table("MANDT* VBELN* POSNR* MATNR PMATN PSTYV NETWR:CURR ABGRU WERKS MATKL VRKME", [
            {"VBELN": ORDER, "POSNR": "10", "MATNR": "1001", "PSTYV": "TAN", "NETWR": "650,00", "WERKS": "P100", "MATKL": "L001",
             "VRKME": "EA"}], "A"),
        "VBKD": Table("MANDT* VBELN* POSNR* PRSDT:DATS KONDA PLTYP KDGRP", [{"VBELN": ORDER, "PRSDT": "2026-12-23"}], "A"),
        "TVAK": Table("MANDT* AUART* KALVG", [{"AUART": "OR", "KALVG": "A"}]),
        "TVAP": Table("MANDT* PSTYV* PRSFD", [{"PSTYV": "TAN", "PRSFD": "X"}]),
        "KNVV": Table("MANDT* KUNNR* VKORG* VTWEG* SPART* KALKS AUFSD", [
            {"KUNNR": "100011", "VKORG": "1000", "VTWEG": "10", "SPART": "00", "KALKS": "1"}], "A"),
        "T683V": Table("MANDT* VKORG* VTWEG* SPART* KALVG* KALKS* KALSM", [
            {"VKORG": "1000", "VTWEG": "10", "SPART": "00", "KALVG": "A", "KALKS": k, "KALSM": "ZSTD01"} for k in ("", "1")]),
        "A304": Table("MANDT* KAPPL* KSCHL* VKORG* VTWEG* MATNR* KFRST* DATBI*:DATS KBSTAT DATAB:DATS KNUMH", [
            {"KAPPL": "V", "KSCHL": "PR00", "VKORG": "1000", "VTWEG": "10", "MATNR": "1001", "DATBI": "9999-12-31", "DATAB": "2026-12-01",
             "KNUMH": "0000007222"}], "A"),
        "A305": Table("MANDT* KAPPL* KSCHL* VKORG* VTWEG* KUNNR* MATNR* KFRST* DATBI*:DATS KBSTAT DATAB:DATS KNUMH", (), "A"),
        "KONP": Table("MANDT* KNUMH* KOPOS* KSCHL KBETR:CURR KONWA LOEVM_KO", [
            {"KNUMH": "0000007222", "KOPOS": "01", "KSCHL": "PR00", "KBETR": "65,00", "KONWA": "EUR"}], "A"),
        "KONH": Table("MANDT* KNUMH* ERNAM ERDAT:DATS", [{"KNUMH": "0000007222", "ERDAT": "2026-12-01"}], "A"),
        # logs
        "SNAP_BEG": Table(FIELDS["SNAP_BEG"], [
            {"DATUM": "2026-12-24", "UZEIT": "10:15:00", "UNAME": "TESTER", "MANDT": "100", "SEQNO": "000", "FLIST": DUMP},
            {"DATUM": "2026-12-24", "UZEIT": "10:15:00", "UNAME": "TESTER", "MANDT": "100", "SEQNO": "001", "FLIST": "x"},
            {"DATUM": "2026-10-01", "UZEIT": "08:00:00", "UNAME": "TESTER", "MANDT": "100", "SEQNO": "000", "FLIST": DUMP}], "L"),
        "VBHDR": Table(FIELDS["VBHDR"], [
            {"VBKEY": "K1", "VBMANDT": "100", "VBUSR": "MILLER", "VBTCODE": "MIGO", "VBREPORT": "SAPLMIGO", "VBSTATE": "254",
             "VBDATE": "20261223181500"}], "L"),
        "TBTCO": Table(FIELDS["TBTCO"], [
            {"JOBNAME": "BILLING_NIGHT", "JOBCOUNT": "0100", "SDLUNAME": "BATCH", "ENDDATE": "2026-12-24", "ENDTIME": "02:00:11",
             "STATUS": "A"},
            {"JOBNAME": "GOOD", "JOBCOUNT": "0101", "ENDDATE": "2026-12-24", "ENDTIME": "03:00:00", "STATUS": "F"}], "L"),
        "BALHDR": Table(FIELDS["BALHDR"], [
            {"LOGNUMBER": "1", "OBJECT": "V", "ALDATE": "2026-12-24", "ALTIME": "09:00:00", "MSG_CNT_E": "3"},
            {"LOGNUMBER": "2", "OBJECT": "V", "ALDATE": "2026-12-24", "ALTIME": "09:05:00", "MSG_CNT_E": "0"}], "A"),
        "EDIDC": Table(FIELDS["EDIDC"], [
            {"DOCNUM": "4711", "STATUS": "51", "DIRECT": "2", "MESTYP": "ORDERS", "UPDDAT": "2026-12-24", "UPDTIM": "11:00:00"},
            {"DOCNUM": "4712", "STATUS": "53", "DIRECT": "2", "MESTYP": "ORDERS", "UPDDAT": "2026-12-24", "UPDTIM": "11:01:00"}], "A"),
        "EDIDS": Table(FIELDS["EDIDS"], [
            {"DOCNUM": "4711", "LOGDAT": "2026-12-24", "LOGTIM": "11:00:00", "COUNTR": "2", "STATUS": "51", "STAMID": "V1",
             "STAMNO": "382", "STAPA1": "1003", "STAPA2": "1000", "STAPA3": "10", "STAPA4": "EN"}], "A"),
        "TRFCQOUT": Table(FIELDS["TRFCQOUT"], [
            {"QNAME": "DLVS4D1", "DEST": "EWM", "QSTATE": "SYSFAIL", "QRFCFNAM": "BAPI_DLV", "QRFCDATUM": "2026-12-24",
             "QRFCUZEIT": "12:00:00", "ERRMESS": "Product 1001 does not exist"}], "L"),
        "TRFCQIN": Table(FIELDS["TRFCQIN"], (), "L"),
        "ARFCSSTATE": Table(FIELDS["ARFCSSTATE"], (), "L"),
        "NAST": Table(FIELDS["NAST"], (), "A"),
        "VBSK": Table(FIELDS["VBSK"], (), "A"),
        "AFFW": Table(FIELDS["AFFW"], [
            {"WEBLNR": "1", "ERSDA": "2026-12-24", "ERZET": "07:00:00", "MATNR": "1001", "WERKS": "P100", "BWART": "261",
             "AUFNR": "1000001", "MSGID": "M7", "MSGNO": "021", "MSGV1": "BA", "MSGV2": "10"}], "A"),
        "APQI": Table(FIELDS["APQI"], [
            {"DATATYP": "BDC", "MANDANT": "100", "GROUPID": "MM_LOAD", "PROGID": "ZLOAD", "QSTATE": "E", "CREATOR": "MILLER",
             "CREDATE": "2026-12-23", "CRETIME": "10:00:00"},
            {"DATATYP": "BDC", "MANDANT": "200", "GROUPID": "OTHER", "QSTATE": "E", "CREDATE": "2026-12-23"},
            {"DATATYP": "BDC", "MANDANT": "100", "GROUPID": "DONE", "QSTATE": "F", "CREDATE": "2026-12-23"}], "L"),
        "SWWWIHEAD": Table(FIELDS["SWWWIHEAD"], (), "A"),
        # changes
        "E070": Table("TRKORR* TRFUNCTION TRSTATUS TARSYSTEM KORRDEV AS4USER AS4DATE:DATS AS4TIME STRKORR", [
            {"TRKORR": REQUEST, "TRSTATUS": "D", "AS4USER": "TESTER", "AS4DATE": "2026-12-20", "AS4TIME": "10:00:00"},
            {"TRKORR": "S4DK900130", "TRSTATUS": "R", "AS4USER": "MILLER", "AS4DATE": "2026-12-22", "AS4TIME": "10:00:00"},
            {"TRKORR": "S4DK900001", "TRSTATUS": "R", "AS4USER": "MILLER", "AS4DATE": "2026-01-02", "AS4TIME": "10:00:00"}], "S"),
        "E071K": Table(FIELDS["E071K"], [
            {"TRKORR": "S4DK900130", "PGMID": "R3TR", "OBJECT": "TABU", "OBJNAME": "T030", "AS4POS": "1", "MASTERNAME": "V_T030",
             "TABKEY": "100INTBSX"}, {"TRKORR": REQUEST, "OBJNAME": "T683V", "AS4POS": "1"}], "S"),
        "E07T": Table("TRKORR* LANGU* AS4TEXT", [{"TRKORR": "S4DK900130", "LANGU": "EN", "AS4TEXT": "Stock accounts"}], "S"),
        "DBTABLOG": Table(FIELDS["DBTABLOG"], [
            {"LOGDATE": "2026-12-22", "LOGTIME": "09:58:00", "LOGID": "7", "TABNAME": "T030", "LOGKEY": "100INTBSX",
             "USERNAME": "MILLER", "TCODE": "OBYC", "OPTYPE": "U"}], "L"),
        "CDHDR": Table(FIELDS["CDHDR"], [
            {"OBJECTCLAS": "DEBI", "OBJECTID": "0000100011", "CHANGENR": "77", "USERNAME": "MILLER", "UDATE": "2026-12-23",
             "UTIME": "16:00:00", "TCODE": "BP"}], "A"),
        "CDPOS": Table("MANDANT* OBJECTCLAS* OBJECTID* CHANGENR* TABNAME* TABKEY* FNAME* CHNGIND* VALUE_NEW VALUE_OLD", [
            {"OBJECTCLAS": "DEBI", "OBJECTID": "0000100011", "CHANGENR": "77", "TABNAME": "KNVV", "FNAME": "AUFSD", "CHNGIND": "U",
             "VALUE_NEW": "01", "VALUE_OLD": ""}], "A"),
        "WIDE": Table("MANDT* DOC* " + " ".join(f"F{n:02d}" for n in range(1, 41)) + " LASTDATE:DATS", [
            {"DOC": str(n), "F30": "X" if n % 2 else "Y", "F01": str(n), "LASTDATE": f"2026-12-{n % 28 + 1:02d}"} for n in range(1, 301)], "A"),
    }


# -- screens -----------------------------------------------------------------------------
def ctxt(cid, text="", label="", input=True, **more):
    return {"id": cid, "text": text, "label": label, "input": input, **more}


def button(cid, text, tip="", tool=""):
    return {"id": cid, "text": text, "tip": tip, **({"tool": tool} if tool else {})}


def columns(prefix, *names):
    """BUKRS* is a column that takes no input."""
    return [{"kind": "ctxt", "name": f"{prefix}-{n.rstrip('*')}", "title": n.rstrip("*").title(), "input": not n.endswith("*")} for n in names]


def request_popup(given=""):
    return {"title": "Prompt for transportable Customizing request", "controls": [
        ctxt("wnd[1]/usr/ctxtKO008-TRKORR", given, "Request"), {"id": "wnd[1]/usr/txtKO013-AS4TEXT", "text": "", "input": False}],
        "buttons": [button("wnd[1]/tbar[0]/btn[0]", "", "Continue (Enter)"), button("wnd[1]/tbar[0]/btn[8]", "", "Create Request (F8)"),
                    button("wnd[1]/tbar[0]/btn[12]", "", "Cancel (F12)")]}


def question(title, text, *answers):
    return {"title": title, "dialog": text, "buttons": [button(f"wnd[1]/usr/btnSPOP-OPTION{n}", a) for n, a in enumerate(answers, 1)]}


SAVED = {"type": "S", "class": "SV", "number": "018", "text": "Data was saved"}
T001B, VKOA = "wnd[0]/usr/tblSAPL0F00TCTRL_V_T001B", "wnd[0]/usr/tblSAPMV12ATCTRL_C005"


def pages() -> dict[str, dict]:
    periods = [["1000", "+", "ZZZZZZZZZZ", "001", "2026", "011", "2026"], ["1000", "D", "ZZZZZZZZZZ", "001", "2026", "012", "2026"],
               ["2000", "+", "ZZZZZZZZZZ", "001", "2026", "012", "2026"], [""] * 7]
    ob52 = {"title": "Change View \"Posting Periods: Specify Time Intervals\": Overview", "program": "SAPL0F00", "screen": 100,
            "tables": [{"id": T001B, "columns": columns("V_T001B", "BUKRS*", "MKOAR*", "BKONT*", "FRPE1", "FRYE1", "TOPE1", "TOYE1"),
                        "cells": periods, "rows": 40}],
            "buttons": [button("wnd[0]/tbar[0]/btn[11]", "", "Save (Ctrl+S)"), button("wnd[0]/tbar[1]/btn[5]", "New Entries", "New Entries (F5)"),
                        button("wnd[0]/usr/btnVIM_POSI_PUSH", "Position...", ""), button("wnd[0]/tbar[1]/btn[14]", "Delete", "Delete... (Shift+F2)")]}
    change = {"change": "change", "table": "T001B", "where": {"BUKRS": "1000", "MKOAR": "+"},
              "values": {"TOPE1": f"={T001B}/ctxtV_T001B-TOPE1[5,0]"}}
    blank = [["", "", "", "", "", ""] for _ in range(5)]
    names = ("KAPPL", "KSCHL", "KTOPL", "VKORG", "KVSL1", "SAKN1")
    added = [{"change": "add", "table": "C005", "where": {n: f"={VKOA}/ctxtC005-{n}[{c},{r}]" for c, n in enumerate(names)}} for r in (0, 1)]
    accounts = [["V", "KOFI", "INT", "1000", "ERL", "800000"], ["V", "KOFI", "INT", "1000", "ERS", "888000"]]
    vbrk = "wnd[0]/usr/ctxtVBRK-VBELN"
    return {
        "OB52": {"start": {**ob52, "go": {"key 0": "start", "key 11": {"to": "ask"}, "press wnd[0]/usr/btnVIM_POSI_PUSH": "position",
                                          "key 3": {"code": "SESSION_MANAGER", "to": ""}, "key 82": "start",
                                          "press wnd[0]/tbar[1]/btn[14]": "start"}},
                 "ask": {**ob52, "over": "start", "popups": [request_popup("S4DK900099")], "go": {"key 0": {"to": "start", "bar": SAVED, "do": [change]},
                                                                                 "key 12": "start"}},
                 "position": {**ob52, "over": "start", "popups": [{"title": "Another entry", "controls": [
                     {"id": "wnd[1]/usr/sub:SAPLSPO4:0300/txtSVALD-KEYTEXT[0,0]", "text": "Variant", "input": False},
                     ctxt("wnd[1]/usr/sub:SAPLSPO4:0300/ctxtSVALD-VALUE[0,21]")],
                     "buttons": [button("wnd[1]/tbar[0]/btn[0]", "", "Continue (Enter)"), button("wnd[1]/tbar[0]/btn[12]", "", "Cancel (F12)")]}],
                     "go": {"key 0": "start", "key 12": "start"}}},
        "VKOA": {"start": {"title": "Assign G/L Accounts", "program": "SAPMV12A", "screen": 100, "tables": [
                     {"id": "wnd[0]/usr/tblSAPMV12ATCTRL_T681", "columns": columns("T681", "KOTABNR*", "GSTXT*"),
                      "cells": [["001", "Cust.Grp/MaterialGrp/AcctKey"], ["005", "Acct Key"]]}],
                 "buttons": [button("wnd[0]/tbar[0]/btn[11]", "", "Save (Ctrl+S)")],
                 "go": {"choose wnd[0]/usr/tblSAPMV12ATCTRL_T681/ctxtT681-KOTABNR[0,1]": "list"}},
                 "list": {"title": "Change View \"Acct Key\": Overview", "program": "SAPL0VKOA", "screen": 5, "tables": [
                     {"id": VKOA, "columns": columns("C005", *(n + "*" for n in names[:5]), "SAKN1"), "cells": accounts}],
                     "buttons": [button("wnd[0]/tbar[1]/btn[5]", "New Entries", "New Entries (F5)")],
                     "go": {"press wnd[0]/tbar[1]/btn[5]": "new", "key 3": "start"}},
                 "new": {"title": "New Entries: Overview of Added Entries", "program": "SAPL0VKOA", "screen": 5, "tables": [
                     {"id": VKOA, "columns": columns("C005", *names), "cells": blank}],
                     "buttons": [button("wnd[0]/tbar[0]/btn[11]", "", "Save (Ctrl+S)")], "go": {"key 0": "new", "key 11": "asknew"}},
                 "asknew": {"over": "new", "title": "New Entries: Overview of Added Entries", "program": "SAPL0VKOA", "screen": 5, "tables": [
                     {"id": VKOA, "columns": columns("C005", *names), "cells": blank}], "popups": [request_popup()],
                     "go": {"key 0": {"to": "list", "bar": SAVED, "do": added}, "key 12": "new"}}},
        "VF02": {"start": {"title": "Change Billing Document", "program": "SAPMV60A", "screen": 101, "controls": [ctxt(vbrk, "", "Billing document")],
                           "buttons": [button("wnd[0]/tbar[1]/btn[16]", "Release to Accounting", "Release to Accounting (Shift+F4)"),
                                       button("wnd[0]/tbar[1]/btn[8]", "Execute", "Execute (F8)")],
                           "menus": [{"id": "wnd[0]/mbar/menu[0]/menu[4]", "text": "Billing document > Release to Accounting"},
                                     {"id": "wnd[0]/mbar/menu[2]/menu[1]", "text": "Goto > Accounting overview"}],
                           "go": {"key 0": "document", "press wnd[0]/tbar[1]/btn[16]": "sure", "pick wnd[0]/mbar/menu[0]/menu[4]": "sure",
                                  "pick wnd[0]/mbar/menu[2]/menu[1]": "document", "key 12": "start"}},
                 "document": {"title": "Invoice (F2) 90001234 Change: Overview", "program": "SAPMV60A", "screen": 104,
                              "controls": [ctxt("wnd[0]/usr/txtVBRK-NETWR", "1.200,00", "Net Value", False)], "go": {"key 3": "start", "key 11": {"to": "start", "bar": SAVED}}},
                 "sure": {"over": "start", "title": "Change Billing Document", "program": "SAPMV60A", "screen": 101, "controls": [ctxt(vbrk, "", "Billing document")],
                          "popups": [question("Release", "Release billing document 90001234 to accounting?", "Yes", "No", "Cancel")],
                          "go": {"press wnd[1]/usr/btnSPOP-OPTION1": {"to": "start", "bar": {
                              "type": "S", "class": "VF", "number": "311", "text": "Document 90001234 has been saved"},
                              "do": [{"change": "change", "table": "VBRK", "where": {"VBELN": FAULTY}, "values": {"RFBSK": "C", "BELNR": "9400000001"}},
                                     {"change": "add", "table": "BKPF", "where": {
                                         "BUKRS": "1000", "BELNR": "9400000001", "GJAHR": "2026", "BLART": "RV", "BUDAT": "2026-12-23",
                                         "AWTYP": "VBRK", "AWKEY": "00" + FAULTY}}]},
                              "press wnd[1]/usr/btnSPOP-OPTION2": "start", "key 12": "start"}}},
        "MM02": {"start": {"title": "Change Material (Initial Screen)", "program": "SAPLMGMM", "screen": 60, "controls": [
                     ctxt("wnd[0]/usr/ctxtRMMG1-MATNR", "", "Material"), ctxt("wnd[0]/usr/ctxtRMMG1-WERKS", "", "Plant")],
                     "go": {"key 0": "data"}},
                 "data": {"title": "Change Material 1001 (Finished)", "program": "SAPLMGMM", "screen": 4004, "controls": [
                     ctxt("wnd[0]/usr/tabsTABSPR1/tabpSP24/ssubSUB1/ctxtMARC-WERKS", "P100", "Plant", False),
                     ctxt("wnd[0]/usr/tabsTABSPR1/tabpSP24/ssubSUB1/ctxtMARC-MMSTA", "01", "Plant-sp.matl status"),
                     ctxt("wnd[0]/usr/tabsTABSPR1/tabpSP24/ssubSUB1/txtMARC-MINBE", "10,000", "Reorder Point")],
                     "tabs": [{"id": "wnd[0]/usr/tabsTABSPR1/tabpSP24", "text": "MRP 1", "on": True},
                              {"id": "wnd[0]/usr/tabsTABSPR1/tabpSP25", "text": "MRP 2"}],
                     "go": {"pick wnd[0]/usr/tabsTABSPR1/tabpSP24": "data", "pick wnd[0]/usr/tabsTABSPR1/tabpSP25": "data", "key 0": "data",
                            "key 11": {"to": "start", "bar": {**SAVED, "text": "Material 1001 changed"}, "do": [
                                {"change": "change", "table": "MARC", "where": {"MATNR": "1001", "WERKS": "P100"},
                                 "values": {"MMSTA": "=wnd[0]/usr/tabsTABSPR1/tabpSP24/ssubSUB1/ctxtMARC-MMSTA"}}]}}}},
        "SM37": {"start": {"title": "Simple Job Selection", "program": "SAPLBTCH", "screen": 2170, "controls": [
                     ctxt("wnd[0]/usr/txtBTCH2170-JOBNAME", "*", "Job name", need=True), ctxt("wnd[0]/usr/txtBTCH2170-USERNAME", "TESTER", "User name"),
                     {"id": "wnd[0]/usr/chkBTCH2170-ABORTED", "text": "Canceled", "input": True, "on": False}],
                     "buttons": [button("wnd[0]/tbar[1]/btn[8]", "Execute", "Execute (F8)")], "go": {"key 8": "jobs"}},
                 "jobs": {"title": "Job Overview", "program": "SAPLBTCH", "screen": 120, "controls": [
                     {"id": "wnd[0]/usr/chk[1,12]", "text": "", "input": True}, {"id": "wnd[0]/usr/lbl[4,12]", "text": "BILLING_NIGHT"},
                     {"id": "wnd[0]/usr/lbl[50,12]", "text": "Canceled"}],
                     "buttons": [button("wnd[0]/tbar[1]/btn[37]", "Job log", ""), button("wnd[0]/tbar[1]/btn[14]", "Delete", "Delete job")],
                     "go": {"press wnd[0]/tbar[1]/btn[37]": "log", "choose wnd[0]/usr/lbl[4,12]": "log", "key 3": "start"}},
                 "log": {"title": "Job Log", "program": "SAPLBTCH", "screen": 130, "lists": [{"id": "wnd[0]/usr/cntlLOG/shellcont/shell",
                                                                                           "columns": ["TIME", "TEXT"], "titles": ["Time", "Message text"],
                                                                                           "cells": [["02:00:11", "Billing block for customer 100011"]]}],
                         "go": {"key 3": "jobs", "open wnd[0]/usr/cntlLOG/shellcont/shell 0": "log"}}},
        "SLG1": {"start": {"title": "Analyse Application Log", "program": "SAPLSBAL", "screen": 100, "controls": [
                     ctxt("wnd[0]/usr/ctxtBALHDR-OBJECT", "", "Object")], "buttons": [button("wnd[0]/tbar[1]/btn[8]", "Execute", "Execute (F8)")],
                     "go": {"key 8": "logs"}},
                 "logs": {"title": "Display logs", "program": "SAPLSBAL", "screen": 200, "trees": [{"id": "wnd[0]/usr/cntlT/shellcont/shell",
                                                                                                    "columns": ["&Hierarchy", "COUNT"], "nodes": [
                     {"key": "          1", "text": "24.12.2026 09:00 Sales document", "folder": True, "open": False}]}],
                     "go": {"expand wnd[0]/usr/cntlT/shellcont/shell           1": "open", "open wnd[0]/usr/cntlT/shellcont/shell           1": "open"}},
                 "open": {"title": "Display logs", "program": "SAPLSBAL", "screen": 200, "texts": [
                     {"id": "wnd[0]/usr/cntlX/shellcont/shell", "text": "Material 1003 is not defined for sales org. 1000", "input": False}], "go": {}}},
        "VA01": {"start": {"title": "Create Sales Documents", "program": "SAPMV45A", "screen": 101, "controls": [ctxt("wnd[0]/usr/ctxtVBAK-AUART")]},
                 "error": {"title": "Create Standard Order: Overview", "program": "SAPMV45A", "screen": 4001, "controls": [
                     ctxt("wnd[0]/usr/ctxtKUAGV-KUNNR", "100011", "Sold-to party"), ctxt("wnd[0]/usr/ctxtVBKD-ZTERM", "", "Pyt Terms", need=True)],
                     "tables": [{"id": "wnd[0]/usr/tblSAPMV45ATCTRL_U", "columns": columns("RV45A", "POSNR*", "MABNR", "KWMENG"),
                                 "cells": [["10", "1003", "5"], ["", "", ""]]}],
                     "bar": {"type": "E", "class": "V1", "number": "382", "values": ["1003", "1000", "10", "EN"],
                             "text": "Material 1003 is not defined for sales org.1000, distr.chan.10, language EN"}}},
    }


def world(**kw) -> World:
    return World(tables(), pages(), **kw)
