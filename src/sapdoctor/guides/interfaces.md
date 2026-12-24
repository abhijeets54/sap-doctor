# Interfaces (IDoc, queues, RFC, OData, batch input)

Start with doctor_recent_errors and the kinds idoc, queue, application_log or batch_input.

## IDoc

EDIDC: DOCNUM gives status, direction, message type and partner. EDIDS: DOCNUM gives the history. The message is in STAMID,
STAMNO and STAPA1 to STAPA4: explain it like any other message, in the module of the document.

| Status | Meaning | Next step |
|---|---|---|
| 51 | Application document not posted | The message in EDIDS is the real error. Find its cause in that module's guide |
| 56 | Added with errors | Partner profile missing. EDP21: SNDPRN, SNDPRT, SNDPFC, MESTYP, MESCOD, MESFCT, TEST must match the IDoc |
| 60, 26 | Syntax error | Segment or field missing or too long; the text names it. Sender or IDoc type |
| 63, 65 | Not passed to the application | Process code in EDP21 (EVCODE), or a dump at that time |
| 64 | Waiting | No error. The job with RBDAPP01 has not run |
| 02, 04, 05, 29 | Not sent | EDP13: RCVPRN, RCVPRT, RCVPFC, MESTYP; port and connection. 29: distribution model |
| 30 | Waiting to be sent | The job with RSEOUT00 has not run |
| 03, 12 | Sent | Missing in the other system: look at SM58 (ARFCSSTATE) and there |

"Messages have been issued: number" (MK 101, material master): the messages are in SLG1, object MATU, external number = the IDoc.
A partner profile can be there today and have been missing on the day of the IDoc: then only the processing is missing.

After the cause is removed, process the IDoc again in BD87, as a fix of its own. Never create the document by hand as well: it
would exist twice.

## Queues and remote calls

| State | Meaning |
|---|---|
| SYSFAIL | The function failed in the target system. The text is the real error |
| CPICERR | The connection failed. Network, logon or the target system is down |
| RETRY, ARETRY | A temporary problem; it is tried again |
| STOP | Someone stopped the queue |

The first entry blocks all entries behind it with the same queue name, so solve only the oldest one: TRFCQIN or TRFCQOUT with
QNAME, sorted by time. For a short dump behind it, search doctor_recent_errors for dumps at the same time in the target system.
After the cause is removed, restart the queue in SMQ1 or SMQ2, or the call in SM58, as a fix of its own. Never delete an entry:
that loses the document.

## OData and Fiori

| What you see | Usual cause |
|---|---|
| 401, 403 | Not logged on, or no authorization for the service. SU53 with that user |
| 404 | Service not active in /IWFND/MAINT_SERVICE, or the node in SICF |
| 500 | A dump, or an error in the service. /IWFND/ERROR_LOG has the text, ST22 the dump |
| Tile or app missing | Catalog or role missing. For the security team |

## Batch input and migration

APQI: GROUPID gives the session and its state. The screen error is in the session's log (SM35).
"No batch input data for screen" (00 344): an extra popup or screen came up that the recording does not know, often after a
change of settings or with another user's parameters.
