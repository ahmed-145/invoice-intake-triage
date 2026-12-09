# Cost model

Every number here is measured on the recorded run in `runs/2026-12-09-run-1/` and priced against a
published rate, read on 9 December 2026. Nothing is estimated from a vendor brochure.

## What the run actually used

From `runs/2026-12-09-run-1/metrics.json`:

| Resource | Measured |
|---|---|
| Emails processed | 26 |
| PDF attachments read | 25 |
| Wall clock | 1.785 s |
| CPU time | 0.113 s |
| Per-invoice latency p50 | 8.76 ms |
| Per-invoice latency p95 | 770.05 ms |
| Retries | 4 attempts of extra work (2 dead letters, 3 attempts each) |
| Ledger after the batch | 49,152 bytes for 25 invoice rows |

The gap between 1.785 s of wall clock and 0.113 s of CPU is backoff. The two dead letters sleep
0.25 s and 0.5 s between attempts, which is 1.5 s of the batch doing nothing on purpose.

## Rates used

| Item | Rate | Source |
|---|---|---|
| Standard GitHub-hosted Linux runner, public repository | free | https://docs.github.com/en/billing/concepts/product-billing/github-actions |
| Standard GitHub-hosted Linux 2-core runner, billed | 0.006 USD per minute | https://docs.github.com/en/billing/reference/actions-minute-multipliers |
| poppler `pdftotext` | open source, no charge | ships with Debian/Ubuntu as `poppler-utils` |
| SQLite | open source, no charge | in the Python standard library |

## Per batch

| Item | Cost |
|---|---|
| Compute, public repository | 0.00 USD |
| Compute, if the same job were billed (1 job, rounded up to 1 minute) | 0.006 USD |
| Storage growth (48 KB per 25 invoices) | 0.00 USD |
| PDF text extraction | 0.00 USD |
| **Per batch, as deployed** | **0.00 USD** |
| **Per batch, worst case if billed** | **0.006 USD** |

## Per month

Assumption, stated plainly because it is not a client figure: **300 supplier invoices a month**,
which is a small distributor's volume and matches the 200 to 400 range in the PRD.

- Batches per month: 300 / 25 = 12
- Compute per month: 12 x 1.785 s = 21.4 s of wall clock, about 1.4 s of CPU
- Billed minutes if this were not a public repository: 12 minutes
- **Monthly compute: 0.00 USD on a public repository, 0.072 USD if billed**
- **Cost per invoice: 0.00024 USD if billed, 0.00 USD as deployed**
- Storage growth: about 0.6 MB a month, about 6.9 MB a year

## What this model does not include

- **Human review time.** 16 of the 25 invoices in the batch needed a decision. That is the real
  recurring cost and it is not priced here, because pricing it would mean inventing a salary and a
  handling time.
- **OCR.** Scanned invoices are dead-lettered, not read. If the business needs them, that is a
  paid per-page service and the cost depends on volume and language. No number is claimed because
  none was measured.
- **Mailbox.** Intake reads a local folder. A Gmail or IMAP mailbox is not billed per message, but
  that is an assertion about a product this build does not call, so it stays out of the total.
- **A server.** There is none. If someone wanted this on a small VPS instead of a CI cron, the VPS
  is the whole cost, and that is a hosting decision rather than an automation cost.

## Why the compute number is small enough to be boring

The pipeline does no work per invoice that scales with anything expensive. Extraction is a
subprocess over a 2 KB PDF, validation is dictionary lookups, and posting is one SQLite
transaction. 300 invoices a month is four orders of magnitude below where any of this stops being
free. The interesting cost is the exceptions, not the compute.
