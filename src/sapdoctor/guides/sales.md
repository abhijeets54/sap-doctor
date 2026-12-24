# Sales, shipping, billing, pricing (SD, LE)

An invoice without accounting document: doctor_diagnose_billing. An order item without price: doctor_diagnose_price.

| What you see | Read | It is the cause if | Fixed in |
|---|---|---|---|
| Customer not defined for the sales area | KNVV: KUNNR, VKORG, VTWEG, SPART. TVTA: the sales area itself | No row. Also check shared channel and division in TVTA (VTWKU, SPAKU) | BP, role customer; OVX settings |
| Order type not allowed for the sales area | TVAKZ: VKORG, VTWEG, SPART, AUART; TVAK for the type itself | No row | OVAZ |
| Material not defined for the sales organization | MVKE: MATNR, VKORG, VTWEG | No row, or VMSTA blocks it | MM01 to extend, MM02 |
| No item category | T184: AUART, MTPOS, VWPOS, UEPST. MTPOS comes from MVKE | No row for the combination | VOV4 |
| No schedule line category | TVEPZ: PSTYV, DISMM. DISMM comes from MARC | No row for it and none with a blank MRP type | VOV5 |
| Order incomplete | VBUV: VBELN | It lists the missing fields (TBNAM, FDNAM) per item | VA02; rules in OVA2 |
| Quantity not confirmed | VBEP: VBELN (WMENG ordered, BMENG confirmed); MARD, MARC-MTVFP, MARC-DISMM | Stock or lead time is missing. MD04 shows supply and demand | Receipt of stock, MRP or MM02 |
| Order on credit hold | VBAK: CMGST | B or C | VKM3 or the credit case, if the credit team agrees |
| Delivery cannot be created | VBAK: LIFSK; TVLSP: LFART, LIFSP; VBAP: VSTEL, LFSTA; VBEP: BMENG, EDATU, LIFSP | Delivery block with a row in TVLSP for the delivery type, no shipping point, nothing confirmed, or date after the selection date | VA02; shipping point in OVL2 |
| No shipping point | TVSTZ: VSBED, LADGR, WERKS. VSBED from VBAK, which takes it from TVAK or KNVV; LADGR from MARC | No row. If VBAK and KNVV differ, the condition was changed in the order | VA02 for a wrong condition; OVL2, with the shipping point from the user |
| No route | TROLZ: ALAND, AZONE, VSBED, TRAGR, LLAND, LZONE. TRAGR from MARA, LZONE from KNA1 | No row or a blank zone or group | 0VRF |
| Collective delivery or billing run with errors | VBFS: SAMMG | Message per document (MSGID, MSGNO, MSGV1 to MSGV4) | As the message says |
| Goods issue refused | LIPS: VBELN (LGORT, CHARG, KOSTA, LVSTA, WBSTA); MARD; MARV | Storage location or batch missing, picking open, not enough stock, or period closed | VL02N, button Post Goods Issue; see purchasing |
| Not due for billing | LIKP: WBSTK, FKSTK; VBAP: FKREL, FAKSP; VBAK: FAKSK; TVFSP: FAKSP, FKART | Goods issue missing, item not relevant for billing, or billing block | VL02N, VA02, VOV7 |
| Billing type not allowed from this document | TVCPF: FKARN with LFARV or AUARV, PSTYV | No row for the source type and item category | VTFL, VTFA, VTFF |
| Tax missing | KNVI: KUNNR, ALAND, TATYP; MLAN: MATNR, ALAND; TSTL for the country | Tax classification blank, or no tax record for the combination | BP, MM02, VK11 with the rate from the user |
| Partner missing | VBPA: VBELN; KNVP: KUNNR and sales area | Function not in KNVP, or mandatory in the partner procedure (TPAER) | BP |

A delivery block can also stop the confirmation of the quantity. Once it is removed, SAP schedules the item again, often for a later
date (weekend, holiday, lead time). VL01N then needs a selection date that is not before the new date.

Order of checks: header block, item status, schedule line, master data, setting.

Status values in VBAK, VBAP, LIKP and LIPS: blank not relevant, A not started, B in part, C done.
Price records: A tables by key, KONH and KONP by KNUMH; LOEVM_KO is the deletion flag.
The document flow is in VBFA: VBELV is the document before, VBELN the one after.
An invoice whose cause is fixed still has to be released: VF02, button Release to Accounting.
