# Invoice intake run 2026-12-09-run-1

As-of date `2026-12-09` · approval threshold `10,000.00 EGP` · emails processed **26**

| Outcome | Invoices | Notes |
|---|---|---|
| Posted | 9 | clean and below the approval threshold |
| Waiting for approval | 3 | clean, at or above the threshold |
| Exception | 11 | failed a validation check |
| Dead letter | 2 | unreadable after retries |
| Duplicate delivery skipped | 1 | same attachment hash seen before |

## Posted

| Invoice | Supplier | PO | Total | Attempts |
|---|---|---|---|---|
| INV-2026-1101 | Nile Textiles Co | PO-1001 | 4,788.00 EGP | 1 |
| INV-2026-1103 | Delta Plastics Industries | PO-1003 | 3,534.00 EGP | 1 |
| INV-2026-1104 | Nile Textiles Co | PO-1001 | 9,975.00 EGP | 1 |
| INV-2026-1105 | Alexandria Fasteners | PO-1004 | 2,257.20 EGP | 1 |
| INV-2026-1106 | Cairo Print & Packaging | PO-1002 | 7,182.00 EGP | 1 |
| INV-2026-1108 | Delta Plastics Industries | PO-1003 | 2,736.00 EGP | 1 |
| INV-2026-1109 | Alexandria Fasteners | PO-1004 | 6,384.00 EGP | 1 |
| INV-2026-1111 | Red Sea Electronics | PO-1005 | 5,415.00 EGP | 1 |
| INV-2026-1112 | Delta Plastics Industries | PO-1006 | 8,892.00 EGP | 1 |

## Waiting for a human

Nothing below has been posted. Approve or reject with the token.

| Invoice | Supplier | Total | Approval token |
|---|---|---|---|
| INV-2026-1102 | Cairo Print & Packaging | 14,193.00 EGP | `Sd6WC2ARyr2t` |
| INV-2026-1107 | Red Sea Electronics | 17,100.00 EGP | `lsegTl5kdB9c` |
| INV-2026-1110 | Nile Textiles Co | 11,286.00 EGP | `ZFmwSkIoRORL` |

## Why invoices were held

### DUPLICATE_INVOICE (1)

| Invoice | Supplier | Attempts | Detail |
|---|---|---|---|
| INV-2026-1102 | Cairo Print & Packaging | 1 | supplier_id=SUP-002, invoice_no=INV-2026-1102 |

### UNKNOWN_SUPPLIER (1)

| Invoice | Supplier | Attempts | Detail |
|---|---|---|---|
| INV-2026-1131 | Horus Trading LLC | 1 | supplier_name=Horus Trading LLC, supplier_tax_id=771-882-993 |

### VAT_RATE_MISMATCH (1)

| Invoice | Supplier | Attempts | Detail |
|---|---|---|---|
| INV-2026-1132 | Alexandria Fasteners | 1 | charged_rate=13.0, master_rate=14.0 |

### ARITHMETIC_MISMATCH (1)

| Invoice | Supplier | Attempts | Detail |
|---|---|---|---|
| INV-2026-1133 | Nile Textiles Co | 1 | subtotal=5000.0, vat=700.0, total=5800.0, difference=100.0 |

### PO_NOT_FOUND (1)

| Invoice | Supplier | Attempts | Detail |
|---|---|---|---|
| INV-2026-1134 | Delta Plastics Industries | 1 | po_number=PO-9999 |

### OVER_PO_TOLERANCE (1)

| Invoice | Supplier | Attempts | Detail |
|---|---|---|---|
| INV-2026-1135 | Cairo Print & Packaging | 1 | po_number=PO-1007, invoice_total=4500.0, po_remaining=3000.0 |

### MISSING_PO (1)

| Invoice | Supplier | Attempts | Detail |
|---|---|---|---|
| INV-2026-1136 | Red Sea Electronics | 1 | supplier_id=SUP-005 |

### DATE_OUT_OF_WINDOW (1)

| Invoice | Supplier | Attempts | Detail |
|---|---|---|---|
| INV-2026-1139 | Cairo Print & Packaging | 1 | invoice_date=2027-03-01, today=2026-12-09, window_days=90 |

### PO_CLOSED (1)

| Invoice | Supplier | Attempts | Detail |
|---|---|---|---|
| INV-2026-1140 | Nile Textiles Co | 1 | po_number=PO-1008, po_status=closed |

### CURRENCY_MISMATCH (1)

| Invoice | Supplier | Attempts | Detail |
|---|---|---|---|
| INV-2026-1141 | Red Sea Electronics | 1 | invoice_currency=USD, po_currency=EGP |

### NO_PDF_ATTACHMENT (1)

| Invoice | Supplier | Attempts | Detail |
|---|---|---|---|
| unparsed:025-INV-2026-1142 | - | 0 | attachments=['INV-2026-1142.xlsx'] |

### NO_TEXT_LAYER (1)

| Invoice | Supplier | Attempts | Detail |
|---|---|---|---|
| unparsed:INV-2026-1137.pdf | - | 3 | errors=['empty_text', 'empty_text', 'empty_text'], attempts=3 |

### CORRUPT_ATTACHMENT (1)

| Invoice | Supplier | Attempts | Detail |
|---|---|---|---|
| unparsed:INV-2026-1138.pdf | - | 3 | errors=['exit_1', 'exit_1', 'exit_1'], attempts=3 |

## Run metrics

| Metric | Value |
|---|---|
| Wall clock | 1.78 s |
| CPU time | 0.11 s |
| Per-invoice latency p50 / p95 | 8 ms / 770 ms |
| Retries used | 4 |
| Attachments read | 25 |
| Ledger size | 48.0 KB |

## Ledger after this run

| Status | Invoices | Value |
|---|---|---|
| DEAD_LETTER | 2 | 0.00 EGP |
| EXCEPTION | 11 | 46,110.00 EGP |
| PENDING_APPROVAL | 3 | 42,579.00 EGP |
| POSTED | 9 | 51,163.20 EGP |
