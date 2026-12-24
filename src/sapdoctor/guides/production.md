# Production, quality, maintenance, projects (PP, QM, PM, PS)

| What you see | Read | It is the cause if | Fixed in |
|---|---|---|---|
| No BOM found | MAST: MATNR, WERKS, STLAN; STKO: STLNR (STLST, DATUV, LKENZ); STPO | No row, not active, or valid later | CS01, CS02 |
| No routing found | MAPL: MATNR, WERKS, PLNTY; PLKO: PLNNR, PLNAL (STATU, DATUV, LOEKZ) | No row, not released (STATU 4), or lot size outside | CA01, CA02 |
| No production version | MKAL: MATNR, WERKS (ADATU, BDATU, MKSP, STLAL, PLNNR). S/4HANA needs one for MRP | No row, expired or locked | C223, MM02 |
| MRP does not plan it | MARC: MATNR, WERKS (DISMM, DISPO, DISLS, BESKZ, SOBSL, LVORM); MD04 | MRP type ND, no MRP controller, or no demand | MM02 |
| Order cannot be created | T399X: WERKS, AUART; TCO11: WERKS, AUART; TCX00: WERKS, AUFTG 3, AUFTA (the order type); T003O: AUART (NUMKR); MARC: PSTAT; without a routing also TCO41: WERKS, AUART. Check all of them: SAP names only the first gap | No order type parameters for the plant (CO 490), no check control, no scheduling parameters (CT 604), no number range, or PSTAT without A, the work scheduling view (CO 070) | OPL8, OPJK, OPU3, CO82, MM01 |
| No operation in the order (CO 831) | MAPL, MKAL: MATNR, WERKS; TCO41: WERKS, AUART (default operation) | No routing or production version, and no default values either | CA01, C223, or OPJG |
| Order cannot be released or changed | AUFK: AUFNR (OBJNR, LOEKZ); JEST: OBJNR with INACT blank; TJ02T: ISTAT | A status that forbids it; missing material or capacity | CO02 |
| Missing parts | RESB: AUFNR (BDMNG, ENMNG, LGORT, XLOEK); MARD | Required more than issued and in stock | Supply |
| Goods movement failed at confirmation | AFFW: AUFNR (MSGID, MSGNO, MSGV1 to MSGV4, MATNR, LGORT, CHARG) | The message in the row says it: mostly stock, storage location, batch or period | Remove the cause, then post it again in COGI |
| Confirmation refused | AFRU: AUFNR; AFVC, AFVV: AUFPL; T001B and MARV for the date | Operation already final, sequence, or period closed | CO13 cancels a confirmation, CO11N enters it, with the quantities from the user |
| Work center | CRHD: ARBPL, WERKS (OBJID, LVORM); CRCO: OBJID (KOSTL, LSTAR, ENDDA) | No cost center or activity for the date | CR02 |
| Activity price missing | COST: OBJNR of cost center and activity type, GJAHR | No price for the period | KP26, with the price from the user |
| Cost estimate with errors | KEKO: MATNR, WERKS (KALKA, KADKY, FEH_STA, LOSGR); CK13N shows the log | FEH_STA other than KA, VO or FR | BOM, routing, prices |
| Cost estimate cannot be marked or released | KEKO: FEH_STA; MARC: LOSGR; MARV for the period | Errors in the estimate, no costing lot size, or period closed | MM02, then CK24 if costing agrees |
| No inspection lot | QMAT: MATNR, WERKS, ART (AKTIV); T156S: QM control of the movement; QALS: MATNR, WERKS | Inspection type missing or not active | MM02, QM view |
| Stock stays in inspection | QALS: PRUEFLOS (OBJNR, LMENGE01); QAVE; JEST | No usage decision | QA11, with the decision from the user |
| Maintenance order or notification | AFIH: AUFNR; AUFK; QMEL: QMNUM; JEST; EQUI, ILOA for the account assignment | Status, or no cost center on the equipment | IW32, IE02 |
| Project element | PRPS: POSID (OBJNR, BELKZ, FAKKZ); JEST | Not released, or not an account assignment element | CJ20N |

System status short texts are in TJ02T (SPRAS E). User status: JEST-STAT starting with E, text in TJ30T with the status
profile from JSTO.
