# Output, printing, forms, workflow

## Output (order, delivery, invoice, purchase order)

| Question | Read | Meaning |
|---|---|---|
| Is there an output at all? | NAST: KAPPL, OBJKY (the number with leading zeros). KAPPL: V1 order, V2 delivery, V3 billing, EF purchase order, V7 shipment | No row: no condition record, a requirement not met, or the new output management is used |
| Was it processed? | NAST: VSTAT, VSZTP, NACHA, LDEST, CMFPNR | 0 waiting, 1 done, 2 error. VSZTP 1 waits for a job (RSNAST00), 3 for the user, 4 at once |
| Why did it fail? | CMFP: APLID WFMC, NR = CMFPNR | The messages, in order |
| Which program and form? | TNAPR: KSCHL, NACHA, KAPPL | PGNAM, RONAM, FONAM or SFORM missing |
| Which printer? | NAST: LDEST; TSP03: PADEST | Blank or unknown device |
| Can it print by itself? | NACH: KNUMH of the condition record (NACHA, LDEST, VSZTP); USR01: BNAME of the user (SPLD) | NACHA 1 with LDEST blank, and the user has no default printer: no output is created, even though a record exists |
| Condition record | The B table of the access sequence: T682I with KVEWE B, then KONH-like key fields | Missing for this partner or organization |

A new record needs all of it at once: key, partner function, medium, time, and for a printout the printer. Check the record and the
printer before you propose the first fix. In VV12 the printer is behind the button Communication. The output screen of a document is
saved from its list of outputs, not from Further data or Communication method: go back first.
An output that waits (VSTAT 0) takes the time of the corrected record when its output screen is opened in the document: look at the list
before you type the time, and save.

In S/4HANA some documents use the new output management instead (decision tables, app Manage Output Items). Then NAST stays
empty. Compare with a document that did print.

## Printing

TSP01: RQOWNER gives the spool requests; RQPJSERR and RQPJHERR count output requests with errors, RQERROR the error status.
No spool request at all: the output or the program failed before printing.

## Workflow

| Question | Read | Meaning |
|---|---|---|
| Is it in error? | SWWWIHEAD: WI_STAT ERROR, or WI_ID | WI_STAT READY waits for someone, STARTED is open at someone, ERROR stopped |
| Why? | SWWLOGHIST: WI_ID | WORKAREA is the message class, MESSAGE the number, VARIABLE1 to 4 the variables |
| Which document? | SWW_WI2OBJ: INSTID, TYPEID | The work items of a document |
| Nobody got it | The agent rule of the task | No agent found: the workflow team checks the rule and the organizational plan |

After the cause is removed, SWPR restarts a workflow that stopped with an error. The output of a document is repeated in the document
itself (VA02, VL02N, VF02, ME22N), in its output screen.
