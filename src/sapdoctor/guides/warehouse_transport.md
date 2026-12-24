# Warehouse and transportation (WM, EWM, TM, shipment)

First find out which one runs: T320 (WERKS, LGORT) names a warehouse number for WM. EWM tables start with /SCWM/, TM tables
with /SCMTMS/. Use doctor_describe_table on them; many keys are GUIDs, so start from the readable number.

## WM

| What you see | Read | It is the cause if | Fixed in |
|---|---|---|---|
| No transfer order | LTBK, LTBP: LGNUM, TBNUM; LIPS: VBELN (LGNUM, LGTYP, KOSTA, LVSTA) | Requirement missing, or delivery not relevant for WM | LT03, LT04 |
| No bin or stock found | LQUA: LGNUM, MATNR; LAGP: LGNUM, LGTYP, LGPLA (SKZUA, SKZUE, SPGRU, KZINV); MLGN, MLGT: MATNR, LGNUM | Bin blocked, stock in another type, no material data for the warehouse | LS02N, MM02 |
| Search strategy | T334T, T334B: LGNUM; T333: LGNUM, BWLVS | No row for the movement type or the storage type indicator | OMLY |
| Difference between IM and WM | MARD and LQUA; LTAK: LGNUM, TANUM (KQUIT) | Transfer order not confirmed, or posting change open (LUBU) | LT12, LU02 |

## EWM

| What you see | Read | It is the cause if |
|---|---|---|
| Delivery did not arrive in EWM | doctor_recent_errors with queue and idoc; TRFCQIN, TRFCQOUT | The queue stands on SYSFAIL; the message names the reason, mostly missing product or location data |
| No warehouse task | /SCWM/AQUA for available stock, /SCWM/ORDIM_O open tasks, /SCWM/ORDIM_C confirmed, /SCWM/LAGP for the bin | Stock reserved by an open task, bin blocked, or no strategy. The log: SLG1, object /SCWM/WME |
| Goods issue not in the ERP system | Queues again; MARV and MARD on the ERP side | Period or stock in the ERP system |

## Transportation in ERP (shipment)

| What you see | Read | It is the cause if |
|---|---|---|
| Delivery not selected for a shipment | LIKP: VBELN (ROUTE, VSTEL, LFART, TRSTA); VTTP: VBELN; TVRO: ROUTE (TDIIX); TVLK: LFART (TDIIX) | TRSTA is blank: no route, or the route or delivery type has no TDIIX. TRSTA C: already in a shipment |
| No route in the order or delivery | TVST: VSTEL (ALAND, AZONE); KNA1: KUNNR (LAND1, LZONE); MARA: TRAGR; VBAK: VSBED; then TROLZ with all six | A zone is blank, or TROLZ has no such row |
| Shipment status or cost | VTTK: TKNUM (STTRG, STABF, FBSTA, ARSTA); VFKK, VFKP: REBEL; VFSI | Status not reached, no cost type, or no price (application F) |
| Shipment cost not transferred | VFKP: FKNUM (STBER, STABR, STFRE, EBELN); T001B; the purchasing organization in TTDS | Account assignment or purchase order missing |

## TM

| What you see | Read | It is the cause if |
|---|---|---|
| Freight order or unit | /SCMTMS/D_TORROT: TOR_ID (TOR_CAT, TOR_TYPE, LIFECYCLE and the other status fields) | A status or block that stops the step |
| No freight unit from an order or delivery | /SCMTMS/D_TRQROT for the requirement; SLG1 for the time; queues | No building rule, no location, or a queue error |
| Charges or settlement | /SCMTMS/D_SFIROT; SLG1; NRIV | No agreement for date, carrier and lane; or posting refused in finance or purchasing |

Most TM and EWM messages are in the application log. Search SLG1 with the date, the time and the user.
