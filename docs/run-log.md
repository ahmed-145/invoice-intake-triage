# Recorded run log

The exact command sequence behind `runs/2026-12-09-run-1/` and `runs/2026-12-09-run-2-rerun/`,
copied from the terminal. Approval tokens below are from this recorded ledger and are single use;
two of the three were consumed during the run and the third is still open on purpose.

```
$ export PYTHONPATH=src
```
=== RUN 1: first pass over the inbox ===
{
  "emails": 26,
  "posted": 9,
  "pending_approval": 3,
  "exceptions": 11,
  "dead_letters": 2,
  "skipped_duplicate_delivery": 1,
  "retries_used": 4,
  "wall_clock_s": 1.785,
  "cpu_s": 0.113
}
digest: runs/2026-12-09-run-1/digest.md
=== APPROVE INV-2026-1102 (14,193.00 EGP) ===
{
  "ok": true,
  "decision": "approved",
  "invoice_no": "INV-2026-1102",
  "total": 14193.0,
  "currency": "EGP",
  "po_number": "PO-1002",
  "approver": "A. Mahmoud"
}
=== REJECT INV-2026-1107 (17,100.00 EGP) ===
{
  "ok": true,
  "decision": "rejected",
  "invoice_no": "INV-2026-1107",
  "approver": "A. Mahmoud",
  "note": "quantity on invoice does not match the goods received note, returned to supplier"
}
=== REPLAY the used approval token ===
{
  "ok": false,
  "error": "token_already_used",
  "used_at": "2026-12-09T19:38:21+00:00"
}
=== QUEUE ===
{
  "pending": [
    {
      "invoice_no": "INV-2026-1110",
      "supplier_name": "Nile Textiles Co",
      "total": 11286.0,
      "currency": "EGP",
      "po_number": "PO-1001"
    }
  ]
}
=== RUN 2: same inbox again ===
{
  "emails": 26,
  "posted": 0,
  "pending_approval": 0,
  "exceptions": 0,
  "dead_letters": 0,
  "skipped_duplicate_delivery": 26,
  "retries_used": 0,
  "wall_clock_s": 0.059,
  "cpu_s": 0.059
}
digest: runs/2026-12-09-run-2-rerun/digest.md
=== LEDGER ===
{
  "counts": {
    "DEAD_LETTER": {
      "count": 2,
      "value": 0
    },
    "EXCEPTION": {
      "count": 11,
      "value": 46110.0
    },
    "PENDING_APPROVAL": {
      "count": 1,
      "value": 11286.0
    },
    "POSTED": {
      "count": 10,
      "value": 65356.2
    },
    "REJECTED": {
      "count": 1,
      "value": 17100.0
    }
  }
}
```

## What the transcript shows, in order

1. **Run 1** processes 26 emails: 9 posted, 3 held for approval, 11 exceptions, 2 dead letters,
   1 duplicate delivery skipped, in 1.785 s of wall clock.
2. **Approve** posts INV-2026-1102 for 14,193.00 EGP and records the approver and the note.
3. **Reject** refuses INV-2026-1107 with a reason and never posts it.
4. **Replay** of the used approval token is refused with `token_already_used`.
5. **Queue** shows the one invoice still waiting.
6. **Run 2** on the same inbox posts nothing: 26 skipped, 0 exceptions, PO drawdown unchanged.
7. **Ledger** shows the final state: 10 posted (65,356.20 EGP), 1 pending, 1 rejected, 11
   exceptions, 2 dead letters.

The token values in the transcript are printed by the digest and the run log because the digest is
this build's delivery channel. In production they would go to the approver by email and would not
appear in a committed file.
