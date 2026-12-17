# Invoice intake and three-way match

A distributor’s accounts payable team retypes supplier invoices from email and checks each one against an open purchase order.  
A duplicate invoice, an incorrect VAT charge, or a bill above the remaining PO balance can slip into the ledger.

A working automation for the most repetitive job in a small distributor's back office: turning
supplier invoice emails into posted, matched ledger entries, and holding the ones that need a person.

**The demo runs on a synthetic inbox with fake suppliers and invoices, so it is a worked example rather than a production system.** No client, no company, no testimonial. Every number
in this README comes from the recorded run committed in `runs/`, and you can reproduce all of it
with `make demo`.

- 25 synthetic supplier invoices, 16 distinct outcomes, every one landing on its expected outcome
- 9 posted without a human, 3 held for approval because of value, 11 exceptions, 2 dead letters
- 1.8 s of wall clock for the batch, 0.11 s of CPU
- a rerun of the same inbox posts nothing (26 duplicate deliveries skipped)
- 14 tests, including the full-batch assertion against `fixtures/expected-outcomes.csv`

## The process it replaces

A bookkeeper at a distributor with 200 to 400 supplier invoices a month does this for every invoice:

1. Open the email in the shared AP mailbox
2. Download the attachment
3. Open the PDF
4. Find the supplier in the master list
5. Retype invoice number, date, PO, subtotal, VAT and total into the ledger sheet
6. Open the purchase order sheet
7. Compare the invoice total against what is left on the PO
8. Check the VAT rate
9. Save the PDF into the supplier folder
10. Update the PO remaining column
11. Mark the row as ready to pay

Eleven steps, of which four are judgement and seven are transcription. The transcription is where
the expensive mistakes come from: a duplicate payment, a 13% VAT line, an invoice posted against a
closed PO.

## What the pipeline does

```mermaid
flowchart TD
    A["Local inbox of .eml files"] --> B{"PDF attached?"}
    B -->|No| E["Exception with reason"]
    B -->|Yes| C{"Attachment hash already in ledger?"}
    C -->|Yes| S["Skip duplicate delivery"]
    C -->|No| D["Extract labelled fields with pdftotext"]
    D -->|Unreadable after 3 attempts| F["Dead letter"]
    D -->|Readable| G["Validate fields, supplier, VAT and purchase order"]
    G -->|First failed check| E
    G -->|Valid and below EGP 10,000| L["Post invoice and draw down PO in one SQLite transaction"]
    G -->|Valid and at least EGP 10,000| H["Reserve PO value and await approval"]
    H -->|Approve with single-use token| L
    H -->|Reject| R["Record rejection and reason"]
```

```
 inbox/*.eml
     |
     v
 [intake]            parse email, pull PDF attachments, SHA-256 each one
     |
     v
 [idempotency gate]  -- hash already in the ledger --> skip, count it, post nothing
     |
     v
 [extract]           pdftotext -layout, labelled-field regexes
     |               3 attempts, exponential backoff
     |               exhausted --> DEAD_LETTER (scanned page needs OCR, or the file is broken)
     v
 [validate]          15 ordered checks against master data and open POs, first failure wins
     |
     +--> EXCEPTION --> a person decides
     |
     v
 [threshold]         total >= 10,000 EGP --> PENDING_APPROVAL
     |               single-use token, nothing posted until a human approves
     v
 POSTED              ledger row + PO drawdown in one transaction
     |
     v
 digest.md / digest.html / metrics.json / CSV exports
```

The check order matters. Arithmetic and VAT are checked before the PO, because a supplier who
cannot add up is a different conversation from a supplier who invoiced the wrong purchase order.

| Reason code | What it means |
|---|---|
| `NO_PDF_ATTACHMENT` | the email carried no PDF |
| `CORRUPT_ATTACHMENT` | the PDF could not be read after 3 attempts |
| `NO_TEXT_LAYER` | scanned image, needs OCR, which is not configured here |
| `EXTRACTION_INCOMPLETE` | a required field was not found on the page |
| `UNKNOWN_SUPPLIER` | tax ID and name both unmatched in master data |
| `DUPLICATE_INVOICE` | same supplier and invoice number already posted or pending |
| `ARITHMETIC_MISMATCH` | subtotal + VAT does not equal the stated total |
| `VAT_RATE_MISMATCH` | charged rate differs from the supplier's master rate |
| `MISSING_PO` | no PO reference on the invoice |
| `PO_NOT_FOUND` | PO is not in master data |
| `PO_CLOSED` | PO is closed for further invoicing |
| `PO_SUPPLIER_MISMATCH` | PO belongs to a different supplier |
| `CURRENCY_MISMATCH` | invoice currency differs from the PO currency |
| `OVER_PO_TOLERANCE` | invoice exceeds what is left on the PO, including value already held by pending approvals |
| `DATE_OUT_OF_WINDOW` | invoice dated in the future or older than 90 days |
| `ABOVE_APPROVAL_THRESHOLD` | clean invoice, held because of its value |

## The recorded run

`runs/2026-12-09-run-1/` is the first pass over the 26-email inbox.

| Outcome | Invoices | What happened |
|---|---|---|
| Posted | 9 | clean, below the 10,000 EGP threshold |
| Waiting for approval | 3 | clean, at or above the threshold |
| Exception | 11 | failed one of the validation checks |
| Dead letter | 2 | one scanned page, one truncated file, both after 3 attempts |
| Duplicate delivery skipped | 1 | identical attachment already in the ledger |

Then the approval step: one held invoice approved, one rejected with a reason, one left in the
queue, and the used token replayed to prove it cannot post twice.

Then `runs/2026-12-09-run-2-rerun/`: the same inbox again. 26 emails seen, 26 skipped, 0 posted,
0 exceptions. The PO drawdown did not move.

Machine numbers from `runs/2026-12-09-run-1/metrics.json`:

| Metric | Value |
|---|---|
| Emails processed | 26 |
| Wall clock | 1.79 s |
| CPU time | 0.11 s |
| Per-invoice latency p50 / p95 | 7.9 ms / 770 ms |
| Retries used | 4 (two dead letters, 3 attempts each) |
| Ledger size after the batch | 48 KB for 25 invoices |

The p95 is 770 ms because the two dead letters sit through 0.25 s and 0.5 s of backoff. Of the
1.79 s wall clock, about 1.5 s is deliberate waiting, not work. That is the honest cost of not
giving up on a file the first time it fails to read.

## Failure handling

Every failure in the run is a real one, produced by a real file, not a mocked exception:

| Fixture | What it is | What the pipeline did |
|---|---|---|
| `INV-2026-1137.pdf` | the invoice rendered to an image and wrapped in a PDF with no text layer | read 3 times, got no text, dead-lettered `NO_TEXT_LAYER` |
| `INV-2026-1138.pdf` | the same PDF truncated to 20% of its bytes, the way a broken relay delivers it | `pdftotext` exited 1 three times, dead-lettered `CORRUPT_ATTACHMENT` |
| `INV-2026-1135.pdf` | 4,500 EGP against a PO with 3,000 EGP open | held `OVER_PO_TOLERANCE`, with the remaining balance in the detail |
| `INV-2026-1132.pdf` | 13% VAT charged instead of 14% | held `VAT_RATE_MISMATCH`, charged rate and master rate both recorded |
| `INV-2026-1102.pdf` (second copy) | same invoice number, different amount | held `DUPLICATE_INVOICE` |
| `001` delivered twice | byte-identical email | skipped by attachment hash, never reached extraction |

Retry behaviour is covered by tests as well as by the run: `test_transient_read_failure_is_retried_then_succeeds`
fails the reader twice and asserts the third attempt parses, and
`test_exhausted_retries_dead_letter_a_corrupt_file` asserts the dead letter after exactly 3 attempts.

## Human in the loop

Nothing above the threshold is posted without a decision, and no decision can be applied twice.

```
$ python -m invoice_triage.pipeline approve --token D1MY... --approver "A. Mahmoud" \
      --note "PO-1002 checked against delivery note 4412"
{"ok": true, "decision": "approved", "invoice_no": "INV-2026-1102", "total": 14193.0, ...}

$ python -m invoice_triage.pipeline approve --token D1MY... --approver "A. Mahmoud"
{"ok": false, "error": "token_already_used", "used_at": "2026-12-09T19:39:04+00:00"}
```

The full transcript is in `docs/run-log.md`. Approvals are append-only rows in the `approvals`
table with approver, note and timestamp, so the ledger can always answer "who let this through".

Held invoices reserve their value against the PO while they wait. Two invoices cannot both fit
under the same remaining balance: the second one is held rather than approved into an over-draw.

## Idempotency

The attachment SHA-256 is the ledger's primary key. Posting writes the invoice row and the PO
drawdown inside one SQLite transaction, and the post path refuses a key that is already `POSTED`.
Re-running the inbox therefore does nothing at all:

| | Run 1 | Run 2 (rerun) |
|---|---|---|
| Emails seen | 26 | 26 |
| Posted | 9 | 0 |
| Skipped as duplicate delivery | 1 | 26 |
| PO-1001 drawn | 14,763.00 EGP | 14,763.00 EGP |

## Running cost

Measured on the recorded run, priced against published rates.

| Item | Measured | Basis | Cost |
|---|---|---|---|
| Compute per batch | 1.79 s wall, 0.11 s CPU for 25 invoices | standard GitHub-hosted Linux runner in a public repository is free ([GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions), read 9 Dec 2026) | 0.00 USD |
| Same batch if billed | one job, rounded up to 1 minute | Linux 2-core at 0.006 USD/minute ([GitHub rate card](https://docs.github.com/en/billing/reference/actions-minute-multipliers), read 9 Dec 2026) | 0.006 USD |
| Storage | 48 KB for 25 invoices, about 1.9 KB per invoice | SQLite file in the repo | 0.00 USD |
| PDF text extraction | 25 PDFs, 0.11 s of CPU | poppler `pdftotext`, open source | 0.00 USD |
| Scheduler | one cron entry | GitHub Actions schedule | 0.00 USD |

**Monthly at 300 invoices** (assumption, not a client figure): 12 batches, 21.4 s of compute,
12 billed minutes, **0.07 USD per month** if the minutes were billed and **0.00 USD** on a public
repository. That is 0.00024 USD per invoice. The ledger grows about 0.6 MB a month.

The real monthly cost is not compute. It is the human decisions the exceptions require (16 of 25
invoices in this batch, which is a messy first month, not a steady state) and, if scanned invoices
matter to the business, an OCR service that this build does not include and therefore does not
price.

## Before and after, in countable steps

Steps, not minutes. Nobody was timed doing this by hand, so no time saving is claimed.

| | Manual | This pipeline |
|---|---|---|
| Invoices in the batch | 25 | 25 |
| Steps per clean invoice | 11 | 0 |
| Invoices that never reach a person | 0 | 9 |
| Invoices that reach a person | 25 | 16 |
| Steps per invoice that reaches a person | 11 | 3 (read the reason, open the PDF, decide) |
| Total human steps | 275 | 48 |

227 of 275 manual steps removed in the fixture scenario, counted as steps, not time. The 48 that remain are the ones that should stay human: 11 failed a
check, 2 were unreadable, 3 were clean but above the value threshold. Two of the 11 are data
problems rather than software problems (one supplier is missing from master data, one is invoicing
at 13% VAT). Fixing those removes two decisions a month, and the pipeline would still hold both
invoices if the master data went wrong again.

## Results and how they were measured

| Result | How it was measured |
|---|---|
| 9 posted, 3 pending approval, 11 exceptions, 2 dead letters | The first pass counted outcomes across 26 emails. One repeat delivery was skipped, leaving 25 ledger rows. The full-batch test checks each fixture against its [expected outcome](fixtures/expected-outcomes.csv). |
| 26 deliveries skipped, 0 additional postings | The same inbox was processed against the existing ledger. PO-1001’s drawdown remained 14,763.00 EGP. [Rerun metrics](runs/2026-12-09-run-2-rerun/metrics.json) · [Run transcript](docs/run-log.md) |
| 1.785 s elapsed, 0.113 s Python process CPU | The pipeline timed the batch with `perf_counter()` and `process_time()`. Per-item durations gave a median of 7.91 ms and a 95th percentile of 770.20 ms. Two unreadable files incurred four retries and 1.5 s of backoff. [First-pass metrics](runs/2026-12-09-run-1/metrics.json) |
| 49,152 bytes for 25 ledger rows | The pipeline recorded the SQLite file size and row count after the first batch. [First-pass metrics](runs/2026-12-09-run-1/metrics.json) |
| 227 of 275 manual steps removed in the fixture scenario, counted as steps, not time | The baseline counts 25 × 11 manual steps before automation and 16 × 3 review steps afterward. Human handling time was never measured. [Manual baseline](docs/manual-baseline.md) |

## Known limits

- **Scanned invoices are dead-lettered, not read.** Adding OCR is a config change in shape but a
  real decision in cost, and Arabic OCR is a different problem from English. Not claimed here.
- **Arabic-only invoices are not parsed.** The extractor matches Latin field labels. Egyptian
  suppliers issue both.
- **Rule-based extraction, not a model.** On these 25 templates it is exact and free. On a real
  inbox with 60 supplier layouts it would need a template per supplier or an LLM extraction step
  with the same validation behind it. The validation layer is the part that would catch a bad
  extraction either way.
- **Currency conversion is not implemented.** A non-EGP invoice is held for approval rather than
  converted, because a made-up FX rate in a ledger is worse than a held invoice.
- **Email intake reads a folder.** The Gmail/IMAP adapter is the same interface with a different
  `iter_emails`. It is not written, so the recorded run is a folder drop, and the README says so.
- **SQLite, single process.** Fine for a few hundred invoices a month. Not a multi-user system.
- **Approval tokens are printed in the digest.** In production they would go by email to the
  approver. Here the digest is the delivery channel so the demo is self-contained.

## Run it yourself

```bash
git clone https://github.com/ahmed-145/invoice-intake-triage.git
cd invoice-intake-triage
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt      # reportlab, only for generating the synthetic invoices
sudo apt-get install -y poppler-utils # pdftotext

make demo AS_OF=2026-12-09  # generate the inbox and run it twice using the recorded validation date
make test        # 14 tests, including the full-batch expectation check
```

The demo writes `runs/<run-id>/` with the digest, the run log, the metrics and the CSV exports.

## Tests

`make test` runs 14 tests with Python’s `unittest`. [Test suite](tests/test_pipeline.py)

| Tests | What they check |
|---|---|
| 4 extraction tests | Read labelled fields from a PDF, recover after transient failures, and dead-letter corrupt files and scans without a text layer. |
| 6 validation and posting tests | Post a clean invoice, catch VAT and arithmetic errors, flag an unknown supplier or closed PO, and reserve PO value while approval is pending. |
| 3 rerun and approval tests | Replaying the inbox cannot post twice, an approval token works once, and rejecting an invoice never posts it. |
| 1 full-batch test | Compare every synthetic invoice with its expected outcome in the fixture CSV. |

## Repo layout

```
src/invoice_triage/     pipeline, extraction, validation, ledger, digest, fixture generator
master_data/            suppliers and open purchase orders (synthetic)
fixtures/               expected outcome for every synthetic invoice
tests/                  14 tests, unittest, no network
runs/                   the recorded runs: digests, run logs, metrics, CSV exports
docs/                   run log, cost model, design notes, manual baseline
```

## Licence

MIT. The data is synthetic and generated by `src/invoice_triage/make_fixtures.py`.
