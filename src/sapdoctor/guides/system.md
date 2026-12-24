# System: dumps, updates, jobs, locks, authorizations, number ranges, transports

## Short dumps (ST22, table SNAP_BEG with SEQNO 000)

| Runtime error | Usual cause | Next step |
|---|---|---|
| MESSAGE_TYPE_X | The program found an impossible state and stopped on purpose | The message in the dump and the include name it; search for an SAP Note |
| TIME_OUT | Ran too long in dialog | Smaller selection or a job; look for a missing filter |
| TSV_TNEW_PAGE_ALLOC_FAILED, SYSTEM_NO_ROLL | Too much data in memory | Smaller selection |
| SAPSQL_ARRAY_INSERT_DUPREC, DUPLICATE_KEY errors | The row exists already | Often a number range that is behind: compare NRIV with the highest number in the table |
| CONVT_NO_NUMBER, CONVT_OVERFLOW | Text in a number field, or a number too large | The dump names the field and value |
| OBJECTS_OBJREF_NOT_ASSIGNED, GETWA_NOT_ASSIGNED | Program error, often with incomplete data | Developer or SAP Note |
| SYNTAX_ERROR, LOAD_PROGRAM_NOT_FOUND | A program is broken or missing, often after a transport | doctor_what_changed with the time of the first dump |
| CALL_FUNCTION_REMOTE_ERROR, CALL_FUNCTION_SEND_ERROR | The other system failed | Dumps and queues there |
| DBIF errors, DBSQL_SQL_ERROR | Database: space, lock or connection | System administrator |

The program tells who fixes it: a name with Z or Y is customer code, so a developer; everything else needs an SAP Note.
Search with the error, the program and the include.

## Failed updates (SM13)

VBHDR lists them, VBERROR has the message (ARBGB, MSGNR, VARMSGVAL). The user believed it was saved, but the document does not
exist, so there can be a gap in the numbers. Find the cause, then repeat the update in SM13 if it offers that, or enter the document
again. Never both.

## Jobs

TBTCO: STATUS A cancelled, F finished, S released, P scheduled, R running. TBTCP: JOBNAME, JOBCOUNT gives PROGNAME, VARIANT and
AUTHCKNAM. The reason is in the job log (SM37). Usual: user locked, variant missing, a lock, a dump, or data the program refuses.
A job that did not run at all: no row for that day, or waiting for the job before it. After the cause is removed, repeat it in SM37.

## Locks

"Currently locked by" or "being processed by" (MC 601 and many others): SM12 shows who. If that user is still working, wait. An
old lock without a session is removed by the system administrator.

## Authorizations

SU53 right after the failure, with the same user, shows the object, the field and the value that is missing. AGR_USERS gives the
roles of a user, AGR_1251 the values in a role, AGR_1016 the profile of a role. If the role allows the action, look at UST04 with the
user: without the profile there, the user comparison in PFCG was not run. The security team changes roles; never propose a wider role as the fix.

## Number ranges

NRIV: OBJECT, SUBOBJECT, NRRANGENR, TOYEAR. Missing for the new year, or NRLEVEL at TONUMBER. Common objects: RF_BELEG finance,
RV_BELEG sales documents, EINKBELEG purchasing, MATBELEG material documents, AUFTRAG orders, DEBITOR, KREDITOR, BU_PARTNER.
Number ranges are not transported in most systems, so after a go-live or a client copy they are often missing.

## Changes and transports

doctor_what_changed with a table lists its entries in transport requests. E070: TRSTATUS R released, D open. A setting that works
in one system and is missing in the next was not transported or not released. Changes for all clients affect everyone.
"Changes not permitted" for the client: the system administrator decides, never a workaround.

## Users

USR05: BNAME gives the parameters, which fill fields silently (company code, plant, price list). USR01: DATFM and DCPFM give
the date and number format; a wrong format breaks batch input and file uploads.
