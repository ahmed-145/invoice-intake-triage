# Manual baseline

The "before" side of the before/after. This is a documented procedure, not a timed study: nobody was
observed doing this work, so the comparison counts steps, and no time saving is claimed anywhere in
this repo.

## The manual path, per invoice

| # | Step | Kind |
|---|---|---|
| 1 | Open the email in the shared AP mailbox | navigation |
| 2 | Download the attachment | navigation |
| 3 | Open the PDF | navigation |
| 4 | Find the supplier in the master list | lookup |
| 5 | Retype invoice number, date, PO, subtotal, VAT, total, currency | transcription |
| 6 | Open the purchase order sheet | navigation |
| 7 | Compare the invoice total against the PO remaining | judgement |
| 8 | Check the VAT rate | judgement |
| 9 | Save the PDF into the supplier folder | filing |
| 10 | Update the PO remaining column | transcription |
| 11 | Mark the row as ready to pay | transcription |

Seven of the eleven are transcription or navigation. Four are judgement, and the pipeline keeps
three of those four (steps 4, 7, 8 become automated checks; the decision to pay stays human).

## The automated path

| Outcome | Human steps |
|---|---|
| Clean invoice below the threshold (9 in the batch) | 0 |
| Clean invoice above the threshold (3) | 3: read the digest line, check the PO against the delivery note, approve or reject |
| Exception (11) | 3: read the reason code, open the PDF, decide what to do with the supplier |
| Dead letter (2) | 3: read the reason, try to open the file, ask the supplier to resend |

## The count

| | Manual | Automated |
|---|---|---|
| Invoices | 25 | 25 |
| Human steps | 275 | 48 |
| Steps removed | | 227 (83%) |
| Invoices that never reach a person | 0 | 9 (36%) |

The 16 invoices that still reach a person are the honest number to quote in a sales conversation.
A first month on a real inbox looks like this, because supplier master data is never clean and two
of these 25 invoices fail on data rather than on software. The target after a month of fixing
master data is a human touch on about a third of invoices, not on none of them.

## What would make the "before" stronger

A real client's inbox and a stopwatch on one bookkeeper for one batch. Both are missing on purpose:
this is a reference build on synthetic data, and inventing either one would make every other number
in the repo worth less.
