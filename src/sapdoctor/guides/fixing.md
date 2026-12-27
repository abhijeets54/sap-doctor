# Fixing: the way through SAP screens

Read this before doctor_propose_fix. The user approves a fix as a whole, so put everything SAP will need into it at once.
Then they decide only once. Look the fix up on the web first (guide sources), and give the pages in sources.

If the cause is a setting or master data and the failed document has to be processed again, both belong in the same fix. For an
invoice without revenue accounts: transactions VKOA and VF02, the entries, the invoice number in other_values, the button Release to
Accounting, and expect with VBRK, RFBSK is C. If SAP may ask a question on the way, put its answer into buttons as well; it does no
harm if the question never comes. Save the entries first, then open the second transaction with doctor_fix_step. Leave the second
part out only if the user wants to do it themselves.

A changed header field often makes SAP ask about the items, with its own words on the buttons (Redetermine, Do not determine). Approve
{"label": "Yes", "when": "a word of the question"} for it: Yes and No stand for the first and the second button.

Make sure that the screen can do it before you propose. A field that a table shows can still take no input in its transaction, and a
view can lack New Entries or Delete. Ask the user to open the entry and read it with doctor_look_at_screen: input, blank_inputs
and takes_input name the fields that can be typed. If the field turns out to be closed during a fix, do not ask for one addition after another: stop with
doctor_check_fix and propose by_hand.

## Which kind of fix

| The cause | The fix |
|---|---|
| A setting is missing or wrong | entries for the table behind the view, its transaction or SM30, and the transport request from the user |
| Master data is not extended, or a field is blank | entries if one table shows it (MARC, MVKE, KNVV); otherwise other_values and expect |
| A document has a block, a wrong field or a missing item | other_values: the document number and the new values. expect: the row afterwards |
| Something only waits: a release, a posting, a restart | buttons and expect. saves is 0 if the button does the work by itself |
| A period is closed | The user chooses: another date in the document, or open the period (T001B in OB52; MMPV or MMRV for stock) |
| Someone else has it open | No fix. Wait, or ask that user |
| A program error | by_hand: an SAP Note or a developer, with the dump, the program, the line and how to repeat it |
| A missing authorization | by_hand: the security team, with object, field and value from SU53 |

## What belongs in the plan

- **entries**: every key field, blank ones too, written as the table stores them. Read the entry of a case that works first; its
  values show the pattern. Never guess a value: it comes from the user, or from evidence.
- **other_values**: everything else that is typed. The view name in SM30 (field VIEWNAME), document numbers, selections. Name the
  field for values of one character.
  SAP fills in what the user typed last on an initial screen, such as a material in ME11. If it does not belong to this case, empty the
  field with then=enter in the same step as the approved values. This needs no approval of its own, except in mass transactions and in fixes with a button
  that does something at once, such as Execute. There, name the blank field in other_values.
- **buttons**: what does something at once (Release to Accounting, Post Goods Issue, Process, Delete), and the answers to SAP's
  questions, with words of the question: {"label": "Yes", "when": "release"}. Not needed: Save, New Entries, Position, Copy As,
  Details, Back, Continue.
- **transport**: SAP asks for it when settings are saved. Only the user knows the request.
- **undo**: how it is reversed (VF11 cancels an invoice, VL09 a goods issue, FB08 a document), or plainly that it cannot be undone.

## Table views: SM30 and most transactions for settings

1. SM30: type the view into VIEWNAME, then press Maintain (newer releases call it Edit). Transactions such as OB52, OVL2 or VOV4 open their view directly. To find the
   view of a table before you propose the fix, read DD26S with TABNAME = the table and AS4LOCAL = A, field VIEWNAME. A view that has a
   row in TVDIR (TABNAME = the view) can be maintained in SM30.
2. A window "Determine Work Area" wants the first key fields: type them, then press Apply. Afterwards only these entries are shown, so an entry of another plant cannot be copied: use New Entries.
3. Find the entry: press Position..., type the key into the small window, enter. The entry is now the first row. The fields there are
   SVALD-VALUE[0], [1] and so on: read their labels first, because their order can differ from the key.
4. Change: type into that row. A field that is not in the list is on the detail screen: mark the row, then press Details.
5. Add: press New Entries and type key and values of a row in one step. To copy a similar entry: mark it, press Copy As..., change
   the key, enter.
6. Delete: mark the row, press Delete, then save.
7. then=save. If SAP asks for the transport request: then=transport. "Data was saved" means that it is done.

With a tree on the left (V/08, VTFL, OMJJ, SM34 and other view clusters): mark the row on the upper level first, then open the folder
below it in the tree with then=open, list_id of the tree and the key of the node.
VKOA starts with a list of tables: open the row of the table that the diagnosis names, then New Entries.

## Actions on documents

| To do | Transaction | Typed and pressed | It worked if |
|---|---|---|---|
| Release an invoice to accounting | VF02 | VBRK-VBELN, button Release to Accounting | VBRK: RFBSK is C |
| Cancel an invoice | VF11 | The number, save | VBRK: FKSTO is X |
| Remove a block in an order | VA02 | VBAK-VBELN, enter, the block field blank, save | VBAK: LIFSK or FAKSK is blank |
| Create a delivery | VL01N | LIKP-VSTEL, LV50C-DATBI, LV50C-VBELN, enter, save. The selection date must reach the confirmed date in VBEP, which moves when a block is removed: plan a date two weeks ahead | VBAP: LFSTA is C |
| Create an invoice | VF01 | KOMFK-VBELN[0], enter, save. A warning on the way: enter | LIKP: FKSTK is C |
| Change the shipping condition | VA02 | Header details, tab Shipping, VBAK-VSBED, save. SAP asks about routes and shipping for all items: {"label": "Yes", "when": "shipping"} | VBAP: VSTEL is filled |
| Extend a material | MM01 | RMMG1-MATNR, enter, mark the view, Continue, the plant, Continue, fields, save | MARC: a row for the plant |
| Enter a route in a delivery | VL02N | LIKP-VBELN, enter, tab Shipment, LIKP-ROUTE, save | LIKP: ROUTE; TRSTA is A if it is relevant for transport |
| Post a goods issue | VL02N | LIKP-VBELN, button Post Goods Issue. Without storage location or picking: first enter, tab Picking, LIPS-LGORT[0] and LIPSD-PIKMG[0] | LIKP: WBSTK is C |
| Reverse a goods issue | VL09 | The delivery, execute, mark, button Cancel/Reverse, question | LIKP: WBSTK is A |
| Release an order from credit hold | VKM3 | The order, execute, mark, button Release, save | VBAK: CMGST is D |
| Change a purchase order | ME22N | Item fields, save | EKPO: the field |
| Release a blocked supplier invoice | MRBR | Company code and invoice, execute, mark, button Release Invoice, save | BSEG of its accounting document: ZLSPR is blank |
| Process an IDoc again | BD87 | EDIDC-DOCNUM, execute, open the line, button Process | EDIDC: STATUS is 53 |
| Restart a queue | SMQ1, SMQ2 | Queue name, execute, mark, button Unlock or Activate | TRFCQOUT or TRFCQIN: no row |
| Repeat a cancelled job | SM37 | Job name, user, date, execute, mark, menu Job > Repeat Scheduling | TBTCO: a new row with STATUS F |
| Post goods movements that failed | COGI | Order or plant, execute, correct the row, save | AFFW: no row |
| Reverse a journal entry | FB08 | Number, company code, year, reason, save | BKPF: STBLG is filled |

Button names differ a little between releases. If a name is wrong, SAP Doctor lists the ones on the screen; use doctor_extend_fix with
the right one. When a transaction of the display list shows the same screen (VA03 for VA02), look at it first with doctor_display.
A mass transaction must select only the documents of this case. Never leave its selection blank.

## Business partners in S/4HANA

BP shows one role at a time. Choose the role first, then type. New customer: role FLCU00 (company code) first, save, then add FLCU01
(sales). New supplier: FLVN00, save, then FLVN01 (purchasing). Changing the role with unsaved data loses what was typed.
FD05, XD05, FD02 and VD02 lead to BP. When it saves, SAP may ask "Display this message for this business partner again?" about warnings:
approve {"label": "No", "times": 2, "when": "Display this message"} from the start, and saves one more than needed, because the
first No only closes the question. Yes brings the same question back.

## What SAP may answer

| What comes up | What to do |
|---|---|
| Transport request wanted | then=transport |
| A question with Yes and No | Only a button that was approved. Otherwise doctor_extend_fix, with the words of the question |
| A question that is a web page and cannot be read | Ask the user what it says, then doctor_extend_fix with these words |
| A list of messages before the save goes on, such as a consistency check | Read them. An error: stop. Otherwise the approved Continue. Foresee it: {"label": "Continue", "when": "messages"} |
| Information window with only Continue | Read it, then=enter |
| Warning in the message line | Read it. then=enter goes on; tell the user if it matters |
| Error in the message line | Nothing was saved. Correct what it names. The same error three times ends the fix |
| Locked by a user | Stop with doctor_check_fix and tell the user who has it open |
| Changes are not allowed in this client | Stop. The change is made in the development system and transported |
| No changes were made | The values were there already. Look at the cause again |

After a time-out or an unclear answer, never repeat a posting, release or restart. Call doctor_check_fix first: it shows whether the
first one worked.
