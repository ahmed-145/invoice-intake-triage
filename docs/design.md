# Design notes

## Why this process

An Egyptian distributor with 200 to 400 invoices a month pays for one of two things: a bookkeeper
to retype them, or an automation to read them. The work is boring, it is monthly, and the mistakes
cost real money (a duplicate payment, a wrong VAT line, an invoice against a closed PO). It is
also the kind of build a small business can hand to a freelancer without an ERP migration.

The alternative I weighed was inbound lead capture and follow-up. It is a bigger market, but the
failure modes are soft (a lead not followed up looks like nothing happened) and a case study about
it cannot show a retry, a hold or an audit trail. This process can.

## Decisions and why

**Rule-based extraction instead of an LLM.** On 25 known supplier templates, regexes over
`pdftotext -layout` are exact, free and instant. An LLM call per invoice adds cost, latency and a
new failure mode (a plausible wrong number) to a job where the number is the whole point. If the
inbox had 60 supplier layouts, the shape would change: a per-supplier template registry first, an
LLM extraction step with the same validation behind it second. The validation layer is what makes
either one safe.

**Validation before any posting, in a fixed order.** The order is a product decision, not a code
detail. Arithmetic and VAT come before the PO checks, because "this supplier cannot add up" is a
different conversation from "this supplier invoiced the wrong PO", and the reason code decides who
picks it up.

**Held invoices reserve PO value.** `PENDING_APPROVAL` rows count against the PO's remaining
balance, not just posted ones. Otherwise two invoices could each fit under the remaining balance,
both be approved a day apart, and over-draw the PO. There is a test for exactly that:
`test_pending_invoice_reserves_po_value`.

**The approval token is single use and the post path refuses a posted key.** Two separate guards,
because they fail in different ways: the token stops a person clicking twice, the key check stops a
rerun or a replay from double-counting. `test_approval_token_is_single_use` and
`test_rerun_posts_nothing_twice` cover them.

**Dead letters are a real outcome, not an error log.** A file the pipeline cannot read is a state
with a reason code, a place in the digest and a row in the ledger, because someone has to go back
to that supplier. Silently dropping it is how a supplier goes unpaid for two months.

**Non-EGP invoices are held, not converted.** There is no FX source in this build, and a made-up
rate in an accounts-payable ledger is worse than a held invoice.

## State machine

```
                    +-----------+
  new email  -----> |  INTAKE   |
                    +-----+-----+
                          |
              hash seen? -+--> SKIPPED (counted, no row change)
                          |
                    +-----v-----+
                    | EXTRACT    |--3 attempts--+
                    +-----+------+              |
                          |                     v
                    +-----v------+        DEAD_LETTER
                    | VALIDATE   |
                    +-----+------+
                          |
        +-----------------+------------------+
        |                 |                  |
   EXCEPTION      PENDING_APPROVAL        POSTED
        |                 |
        |           approve/reject
        |                 |
        v                 v
     EXCEPTION        POSTED / REJECTED
```

## What breaks first in production

1. **Supplier layout drift.** A supplier changes their template and extraction quietly returns
   `None` for a field. The pipeline holds the invoice as `EXTRACTION_INCOMPLETE`, which is the right
   behaviour, but someone has to notice the pattern in the digest. A per-supplier extraction success
   rate would surface it faster than a daily list of holds.
2. **Arabic invoices.** The extractor matches Latin labels. An Arabic-only invoice will be held as
   `EXTRACTION_INCOMPLETE` every time, which is noisy but not dangerous.
3. **Credit notes and partial payments.** Not modelled. A credit note would currently arrive as an
   invoice with a negative total, or fail arithmetic, depending on how the supplier formats it.
4. **Two people approving at once.** SQLite serialises the write, so the second approval sees the
   updated balance, but there is no queue UI. At one approver it does not matter. At three it does.
5. **The digest as a control.** A human has to read it. If nobody reads it, held invoices sit. The
   next thing this build needs is not more automation, it is a nudge when the queue is older than a
   day.

## Testing approach

14 tests, standard library `unittest`, no network, no paid services. The one that matters most is
`test_every_fixture_lands_on_its_expected_outcome`: it generates the whole 26-email inbox, runs the
batch, and asserts every invoice's status and reason code against `fixtures/expected-outcomes.csv`.
If a check order changes or a tolerance moves, that test fails before a README number becomes a lie.
