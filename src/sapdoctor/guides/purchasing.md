# Purchasing, inventory, invoice verification (MM)

| What you see | Read | It is the cause if | Fixed in |
|---|---|---|---|
| Supplier not in the purchasing organization | LFM1: LIFNR, EKORG; LFB1 for the company code | No row, or SPERM or LOEVM is set (also in LFA1) | BP, role supplier |
| Purchasing organization not responsible for the plant (ME 004) | T024W: WERKS, EKORG; T024E for its company code | No row for the plant and organization | OX17, with the organization from the user |
| Material not maintained in the plant | MARC: MATNR, WERKS; MARD for the storage location | No row | MM01 to extend |
| Material blocked (ME 053) | MARA: MSTAE; MARC: MMSTA; T141: MMSTA (DEINK for purchasing) | A status that blocks the step (B is an error, A a warning) | MM02, if whoever set it agrees |
| No source or price | EINA: MATNR, LIFNR; EINE: INFNR, EKORG, WERKS; EORD, EKPO | No info record, expired or blocked | ME11, ME12, ME01; the price from the user |
| Release strategy: cannot receive | EKKO: FRGKE, FRGSX, FRGZU; EBAN: FRGKZ; T16FE for the meaning | Not released | ME29N or ME54N, by the approver themselves |
| Goods receipt refused | EKPO: ELIKZ, LOEKZ, WEPOS, MENGE; EKBE: EBELN, EBELP | Delivery completed, deleted, no receipt expected, or quantity already received | ME22N, if purchasing agrees |
| Quantity exceeded | EKPO: UEBTO, UEBTK; EKBE | More than ordered plus tolerance | ME22N: tolerance or quantity from the user |
| "Deficit" in stock (M7 021) | MARD: MATNR, WERKS (LABST, INSME, SPEME); MCHB with batches; MSKA for sales order stock | Stock is in another place, type or batch, or not there | Transfer or receipt in MIGO, with the place from the user |
| Posting only possible in periods (M7 053) | MARV: BUKRS (LFGJA, LFMON, VMGJA, VMMON, XRUEM) | The posting date is outside both periods | Another date, or MMPV if finance agrees |
| Account determination not possible (M8 147) | Variables: chart, transaction key, grouping, modification, valuation class. T030: KTOPL, KTOSL; T001K: BWKEY (BWMOD); MBEW: MATNR, BWKEY (BKLAS) | No T030 row for the combination, or a wrong valuation class in MBEW | OBYC, account from the user; or MM02 |
| Movement type not allowed, or a field is required | T156, T156B, T157H; M7 001 names the table and key | The named row is missing | OMJJ |
| Invoice blocked for payment | RBKP: BELNR, GJAHR (RBSTAT, ZLSPR); RSEG: SPGRP price, SPGRM quantity, SPGRT date; T169G for the limits | A block reason is X | Correct price or receipt, or MRBR if the user accepts the difference |
| Invoice cannot be posted | EKBE for receipts and invoices so far; EKPO: WEBRE, REPOS, EREKZ, MWSKZ | No receipt yet, final invoice set, or tax code missing | By the cause |
| Valuation missing or price zero | MBEW: MATNR, BWKEY (VPRSV, STPRS, VERPR, PEINH); CKMLHD; T001K: MLBWA | No row, or price 0 | MM01 accounting view, CK24 or MR21, with the price from the user |
| Reservation or component missing | RESB: RSNUM or AUFNR (XLOEK, KZEAR, LGORT, CHARG) | Deleted, finally issued or no storage location | MB22, CO02 |
| Number range | NRIV: OBJECT EINKBELEG, BANF, MATBELEG, RE_BELEG or RF_BELEG | See start | The number range transaction of the object, with the interval from the user |

Special stock: SOBKZ E sales order, K consignment, Q project, O at the subcontractor.
Purchase order history is in EKBE: VGABE 1 goods receipt, 2 invoice; SHKZG H is a reversal or return.
