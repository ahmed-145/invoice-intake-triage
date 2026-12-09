# PRD — Supplier Invoice Intake & Three-Way Match

**Version:** 1.0 · **Date:** 9 December 2026 · **Owner:** Ahmed Mahmoud Abbas
**Status:** reference build on synthetic data. No client, no company, no testimonials.

## 1. Problem

A small Egyptian distributor receives 200–400 supplier invoices a month by email. Today a
bookkeeper opens each one, reads the PDF, retypes nine fields into a spreadsheet, matches the
invoice to a purchase order by hand, checks the 14% VAT line, and files the PDF. The work is
repetitive and the mistakes are expensive: a duplicate payment, a 13% VAT line that slipped
through, an invoice posted against a closed purchase order.

## 2. What this builds

A service that reads the accounts-payable inbox, extracts the invoice fields, checks them against
supplier master data and open purchase orders, posts the clean ones automatically below a value
threshold, holds everything above the threshold or failing a check for a human decision, and
sends one digest per run. Nothing is posted twice, and every decision leaves an audit row.

## 3. In scope

- Intake from an email drop folder (`.eml`). Gmail/IMAP is a config adapter, not new logic.
- Text-layer PDF invoices, EGP and foreign currency, multiple suppliers.
- Checks: supplier known, invoice number not already paid, arithmetic, VAT rate against master,
  PO exists / open / same supplier / same currency / enough remaining, invoice date window.
- Human approval queue for high-value and exception invoices, single-use approval tokens.
- Idempotent reruns, bounded retries, dead-letter queue, run digest, per-run cost accounting.

## 4. Out of scope (stated, not hidden)

- OCR for scanned invoices: they are dead-lettered with `NO_TEXT_LAYER`, never guessed.
- Arabic-only invoices: the current extractor matches Latin field labels.
- Payment execution, ERP write-back, supplier portal, multi-company books.

## 5. Pipeline

1. **Intake** — parse `.eml`, pull PDF attachments, hash each one (SHA-256).
2. **Idempotency gate** — a hash already in the ledger is a duplicate delivery: skip, count it.
3. **Extract** — `pdftotext -layout`, then labelled-field regexes. 3 attempts, exponential backoff.
4. **Validate** — ordered checks, first failure wins, each with a reason code.
5. **Decide** — `POSTED` (auto, below threshold), `PENDING_APPROVAL` (above threshold), or
   `EXCEPTION` (a check failed) / `DEAD_LETTER` (unreadable).
6. **Approve** — human reviews the queue, approves or rejects with a one-time token; approval
   posts the invoice and draws down the PO in one transaction.
7. **Report** — Markdown + HTML digest: what posted, what is waiting, what failed and why,
   retries used, wall clock, CPU, per-invoice latency.

### Reason codes

| Code | Meaning |
|---|---|
| `NO_PDF_ATTACHMENT` | email carried no PDF |
| `CORRUPT_ATTACHMENT` | PDF unreadable after retries |
| `NO_TEXT_LAYER` | scanned/image PDF, needs OCR (not configured) |
| `EXTRACTION_INCOMPLETE` | a required field was not found |
| `UNKNOWN_SUPPLIER` | tax ID and name both unmatched in master data |
| `DUPLICATE_INVOICE` | same supplier + invoice number already posted |
| `ARITHMETIC_MISMATCH` | subtotal + VAT ≠ total |
| `VAT_RATE_MISMATCH` | charged rate ≠ supplier master rate |
| `MISSING_PO` | no PO reference on the invoice |
| `PO_NOT_FOUND` | PO not in master data |
| `PO_CLOSED` | PO is not open for further invoicing |
| `PO_SUPPLIER_MISMATCH` | PO belongs to another supplier |
| `CURRENCY_MISMATCH` | invoice currency ≠ PO currency |
| `OVER_PO_TOLERANCE` | invoice total exceeds the PO's remaining balance |
| `DATE_OUT_OF_WINDOW` | invoice dated in the future or older than 90 days |

## 6. Approval policy

- Clean invoice **under EGP 10,000**: auto-posted.
- Clean invoice **at or above EGP 10,000**: `PENDING_APPROVAL`, nothing posted until a human
  approves. Threshold is config, not code.
- Any exception: human decides. Approving an exception records the override reason.
- Approval tokens are single use; approving twice is refused, so a rerun cannot double-post.

## 7. Idempotency

Attachment SHA-256 is the idempotency key and the ledger primary key. Posting writes the ledger
row and the PO drawdown in one SQLite transaction. Re-running the same inbox posts zero new
invoices; the run log reports them as `skipped_duplicate_delivery`.

## 8. Success criteria (measured on the recorded run)

- 25 synthetic invoices across 16 distinct outcomes, every one landing on its expected outcome.
- Rerun of the same inbox posts nothing new.
- Every retry, hold and dead-letter visible in the run log with attempt counts.
- Per-run and per-month cost computed from measured resources, not estimated from a brochure.

## 9. Honesty rules

Synthetic data only. No client, no savings figure in currency, no invented handling times.
The before/after compares *countable steps* (manual steps per invoice vs human steps remaining)
and *measured machine time* from the run log.
