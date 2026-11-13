# InvoiceDesk: invoice PDF to reasoned decision

PS-1 (Finance / AP) case study. Takes a vendor invoice PDF, clean or scanned, and decides **Approved**, **Needs review** or **Rejected**. Every step and reason is on screen. Nothing is paid or emailed: replies are drafts.

## Run it

```bash
./run.sh          # http://localhost:8000. Needs Python 3.10+, tesseract and poppler-utils
# or
docker build -t invoicedesk . && docker run -p 8000:8000 invoicedesk
```

Optional: set `ANTHROPIC_API_KEY` to add Claude as a second reader. Without it, the rule parser reads alone.
Tests: `.venv/bin/python -m pytest tests`

## The process

| # | Stage | What happens | Can stop or hold because |
|---|---|---|---|
| 1 | Receive file | Fingerprints the file | Not a PDF, or over 15 MB (upload refused) |
| 2 | Read document | Uses the text layer, or OCR for scans | Damaged, password protected or blank |
| 3 | Pull out fields | Vendor, number, dates, PO, tax, total, bank, lines | Nothing stops here: gaps go to stage 4 |
| 4 | Check the invoice | Type, required fields, read confidence, sums, date | Missing fields, sums wrong, unsure reading, credit note |
| 5 | Vendor and bank | Compares with the vendor list and bank on file | Unknown, lookalike or blocked vendor; changed bank |
| 6 | Duplicates | Same file, same number in any format, or same amount with a close date or extended number | Duplicate or possible duplicate |
| 7 | PO match | Quoted or suggested PO, running total, tolerance, tax, currency, limit | Over PO, closed PO, wrong vendor, guessed PO |
| 8 | Decide | Worst check wins, picks an owner, drafts a reply | |

## Design decisions

- **Rules decide, AI only reads.** An AP lead must be able to explain any payment, and the same invoice must always get the same result. Anything Claude reads must be found in the document, or it is thrown away. If the two readers disagree on a key field, a person checks it.
- **When unsure, hold. Reject only on hard facts.** Reject means exact duplicate, blocked vendor or missing required fields. Everything else goes to a person.
- **All checks always run,** so a reviewer sees every issue at once.
- **Compare before-tax amounts.** POs are before tax, and invoices show tax in several ways. Taking a total at face value would call a correct invoice 20% over.
- **Tolerance is the smaller of 2% or $250,** so the percentage does not allow a large overcharge on a big PO.
- **The running total counts,** including invoices on hold. One worker runs invoices in order, so two cannot spend the same balance.

## Scenarios (in `samples/`)

| Scenario | Why it is hard | Result |
|---|---|---|
| Clean invoice | Baseline | Approved |
| 1.5% over PO | Must not stop AP for a small difference | Approved, difference recorded |
| **Edge 1: split PO**, milestones 2 and 3 | M2 has the same amount as M1 but is not a duplicate. M3 is fine alone but overspends the PO | M2 approved, M3 held for Procurement |
| **Edge 2: scan, no PO, VAT inside total** | Needs OCR, tax removal and PO suggestion together | Held, with the right PO suggested |
| **Edge 3: hidden duplicate** | New file, date and number (`INV-2291-R`). Every other check passes | Held as a possible duplicate |
| **Edge 4: changed bank details** | Everything is right except the account | Held for Treasury: call the number on file, no email |
| No number or date | Cannot be recorded | Rejected, with a draft reply |

## Demo order (about 5 minutes)

Press **Reset demo** on the Dashboard first, because the data remembers earlier runs.

1. Clean invoice: walk through the stages and the decision.
2. Milestone 2, then milestone 3: show the PO bar turn red.
3. Bank change: this is the fraud case. Show the callback step, and that no email is drafted.
4. Scan: open Details on "Read document" to show the OCR text, then approve with a reason.
5. Dashboard and review queue, then upload an unseen file if time allows.

## Assumptions

- The company is fictional (Brightwater Foods). All vendors, POs, bank details and invoices are made up.
- CSV files in `data/` stand in for the procurement system. Thresholds are in `data/policy.json`.
- Upload stands in for an email inbox.
- 03/04/2026 style dates are read day first for GBP and EUR, month first otherwise, and flagged as unsure.
- Limits apply in the invoice currency. There is no exchange-rate logic: a currency different from the PO is held.

## Known limits and what comes next

- The rule parser handles common layouts. An unfamiliar layout usually ends in a hold or rejection for missing fields, not a wrong approval. Claude is the intended cover here.
- Each stage pauses 450 ms so people can follow it (`STAGE_PACING_MS=0` turns it off). Times shown leave this out.
- PO checks work on totals. There is no line-by-line price check or goods receipt (three-way match), and one invoice maps to one PO. These come next.
- No login: the reviewer name is free text and anyone can press Reset. A real deployment needs sign-in.
- Next: mailbox intake, ERP connection, and sending approved replies.
