# Any error, any module: how to find the cause

An SAP error is almost always one of these. Decide which ones fit, then prove or rule out each with a row.

| Kind of cause | The row that proves it |
|---|---|
| A setting is missing | The setting's table has no row for the whole key, and the answer is complete |
| Master data is not extended or is blank | No row for this plant, sales area, company code or purchasing organization; or the field is blank |
| Something is blocked or marked for deletion | A block or deletion flag in the master record or the document (LOEKZ, LVORM, SPERR, AUFSD, LIFSK, FAKSK) |
| The document has the wrong status | A status field in the document; for orders, networks and notifications JEST with TJ02T for the text |
| A period or validity does not fit the date | T001B (finance), MARV (stock), valid-from and valid-to fields |
| A number range is missing or full | NRIV: no row for the object, subobject and year, or NRLEVEL has reached TONUMBER |
| The user may not do it | SU53 right after the failure, with the same user |
| Someone else has it open | SM12, or a message that names a user. Wait or ask that user; nothing is broken |
| A program fails | A dump in ST22, or a message from a customer-specific class (Z or Y). A developer or an SAP Note fixes it |

## Steps

1. **Get the exact error.** doctor_look_at_screen while it is on the screen. doctor_recent_errors when it happened
   earlier, in a job, an interface or for another user. With only a text, doctor_explain_message with text.
   No message, but a wrong or missing result: start from the document that should be there, its status fields and its
   document flow (VBFA), and compare it with one that is right.
2. **doctor_open_case.** Say what the user did, with the document number. Read the solved cases it returns, but prove the
   cause again here.
3. **doctor_explain_message** with class, number and the text as shown. Its values usually name the missing key. For a class
   you do not know, ask for its owner.
4. **Write down at most three possible causes** and the row that decides each. Ask yourself: what does the program read
   just before it gives this message? If you do not know the message, search the web for it (guide sources).
5. **Read those rows in one call.** Use doctor_describe_table before you guess a field name.
6. **Still open?** Compare with a document, material or organization that works (doctor_compare). Ask what changed since it
   last worked (doctor_what_changed). Open the log that belongs to it (doctor_display).
7. **doctor_conclude.** If a statement is refused, correct it or choose a weaker verdict. Do not bend the statement.
8. **Look the fix up** in SAP's documentation, the SAP Community and blogs before you propose it (guide sources).

## Facts that save time

- Texts of a status or type field: doctor_describe_table gives its domain; read DD07T with DOMNAME and DDLANGUAGE EN.
- A missing entry is only proven when the answer says complete: true.
- "Entry X does not exist in table Y": the message names the table and the key. Read exactly that.
- Settings of a copied organization (company code, plant, sales organization) are often incomplete: compare the new one
  with the one it was copied from.
- If the same step works for another user, look at authorizations and user parameters (USR05). If it worked yesterday, look
  at what changed, at periods and at number ranges.

## S/4HANA differences

| Older systems | In S/4HANA read |
|---|---|
| KONV (price conditions of documents) | PRCD_ELEMENTS |
| VBUK, VBUP (status) | The status fields in VBAK, VBAP, LIKP, LIPS, VBRK |
| MKPF, MSEG (material documents) | MATDOC; the old names still answer |
| BSIS, BSAS, BSID, BSAD, BSIK, BSAK, COEP | ACDOCA; the old names still answer |
| KNA1 or LFA1 alone | BUT000 too; CVI_CUST_LINK and CVI_VEND_LINK connect them |
| Credit management in FD32 | UKMBP_CMS_SGM and the credit status CMGST in the order |

## Who fixes what

After the user's approval, SAP Doctor does what their SAP user can do on a screen: settings, master data, documents, releases,
postings, reversals, restarts of jobs, IDocs and queues. Read the guide fixing first.
The user decides prices, amounts, quantities, G/L accounts, tolerances, and whether a period is opened or a block is released.
Closed until the user opens it in the settings file: productive clients, users and roles, the release of transport requests, HR data.
Never on the screens: programs, SAP Notes, tables that are the same for all clients, the system itself. Propose those by_hand, and
say exactly what the person needs.
