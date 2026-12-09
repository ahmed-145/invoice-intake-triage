# Invoice intake run 2026-12-09-run-2-rerun

As-of date `2026-12-09` · approval threshold `10,000.00 EGP` · emails processed **26**

| Outcome | Invoices | Notes |
|---|---|---|
| Posted | 0 | clean and below the approval threshold |
| Waiting for approval | 0 | clean, at or above the threshold |
| Exception | 0 | failed a validation check |
| Dead letter | 0 | unreadable after retries |
| Duplicate delivery skipped | 26 | same attachment hash seen before |

## Run metrics

| Metric | Value |
|---|---|
| Wall clock | 0.06 s |
| CPU time | 0.06 s |
| Per-invoice latency p50 / p95 | 0 ms / 0 ms |
| Retries used | 0 |
| Attachments read | 25 |
| Ledger size | 48.0 KB |

## Ledger after this run

| Status | Invoices | Value |
|---|---|---|
| DEAD_LETTER | 2 | 0.00 EGP |
| EXCEPTION | 11 | 46,110.00 EGP |
| PENDING_APPROVAL | 1 | 11,286.00 EGP |
| POSTED | 10 | 65,356.20 EGP |
| REJECTED | 1 | 17,100.00 EGP |
