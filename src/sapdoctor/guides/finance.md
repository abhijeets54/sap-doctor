# Finance and controlling (FI, CO, AA)

| What you see | Read | It is the cause if | Fixed in |
|---|---|---|---|
| Posting period not open (F5 201) | T001: BUKRS (OPVAR). T001B: BUKRS = the OPVAR value, MKOAR (+ all, D customer, K supplier, S G/L, M material, A asset); FRYE1, FRPE1, TOYE1, TOPE1 | The posting period lies outside both intervals for + or for the account type | Another posting date, or OB52 if finance agrees |
| G/L account missing or blocked | SKA1: KTOPL, SAKNR (XSPEB); SKB1: BUKRS, SAKNR (XSPEB, XINTB, FSTAG, MITKZ) | No row in SKB1, blocked, only automatic postings, or a reconciliation account | FS00, with the account from the user |
| Required field (F5 808) | SKB1: FSTAG; T001: FSTVA; T004F: BUKRS = the FSTVA value, FSTAG; TBSL for the posting key | The field status group makes it required and the posting program does not fill it | OBC4 or another group in FS00 |
| Every posting stops: ledger settings (FINS_ACDOC_CUST 201) | FINSC_LD_CMP: RLDNR with CURTPH '' (BUKRS, CURTPH); DBTABLOG with doctor_what_changed | The company code with a blank CURTPH, often a new one. It stops all others too. A blank ACC_PRINCIPLE or PERIV alone is common and not the cause | by_hand: an SAP administrator corrects the entry. For the leading ledger, FINSC_LEDGER takes no input in CURTPH and has no New Entries or Delete, and saving the entry again does not fill it. FINS_CUST_CONS_CHK lists what is wrong |
| Balance not zero (F5 702) | The document itself; for interfaces, BKPF and BSEG of a similar document | Rounding, missing tax or missing line in the source | In the source |
| CO object required (KI 235) | CSKB: KOKRS, KSTAR (KATYP); TKA3A: BUKRS, KSTAR; the document line | Cost element needs an object and there is no default | Enter one, or OKB9 with the user's cost center |
| Cost center locked or not valid | CSKS: KOKRS, KOSTL (DATAB, DATBI, BKZKP, BUKRS) | Date outside the validity, or X in the lock | KS02, if controlling agrees |
| Profit center missing (GLT2 201) | CEPC: PRCTR, KOKRS; the record that should give it: MARC, CSKS, AUFK, VBAP | The source has no profit center | The master record, or the split constants |
| CO period locked | KAPS: KOKRS, GJAHR, VERSN, VRGNG | The column of that period is locked | OKP1, if controlling agrees |
| Tax code | T007A: KALSM, MWSKZ; T030K: KTOPL, KTOSL, MWSKZ; T005: LAND1 (KALSM) | Code unknown for the country, or no tax account | FTXP or OB40, with code and account from the user |
| Exchange rate missing (SG 105) | TCURR: KURST, FCURR, TCURR; TCURF for the factor | No row for the pair. Dates are stored inverted | OB08, with the rate from the user |
| Number range (F5, NR) | T003: BLART (NUMKR); NRIV: OBJECT RF_BELEG, SUBOBJECT = company code, NRRANGENR | No row for the year, or full | FBN1, with the interval from the user |
| Payment run leaves an item out | REGUH and REGUP: LAUFD, LAUFI; BSEG: ZLSPR, ZLSCH; LFB1: ZAHLS, ZWELS; LFBK for the bank | Payment block, no method, no bank details, or not due. The log of the proposal says it | BP or FB02, then a new proposal in F110 |
| Clearing not possible | BSEG: AUGBL; SKB1: XOPVW, WAERS; T043G for tolerances | Already cleared, no open item management, or difference too large | FB02 or FS00; the user decides about differences |
| Asset cannot be posted | ANLA: BUKRS, ANLN1 (XSPEB, DEAKT, ZUGDT); ANLB; ANLC for the year | Blocked, retired, or the fiscal year is not open for assets | AS02, or the year-end steps, if asset accounting agrees |
| Order or project cannot be posted | AUFK or PRPS: OBJNR; JEST: OBJNR with INACT blank; TJ02T: ISTAT for the text | Locked, technically complete or closed; not released | KO02, CO02 or CJ20N: the status, if the owner agrees |
| Settlement fails | COBRB: OBJNR; AUFK for the settlement profile's order type | No rule, not 100 percent, or receiver closed | KO02, with rule and receiver from the user |
| SD or MM posting fails in finance | First the finance cause above, then doctor_diagnose_billing or the MM guide | | |

T001B: read all rows of the variant, because + cannot be used as a filter.
Every journal line is in ACDOCA: RBUKRS, BELNR, GJAHR. BKPF: AWTYP and AWKEY lead back to the source document.
A message from a Z or Y class often comes from the company's own validation: ask finance which rule it is (OB28, GGB0).
