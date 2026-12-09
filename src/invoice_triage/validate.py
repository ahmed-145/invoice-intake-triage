"""Ordered validation checks against master data and open purchase orders."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

REQUIRED_FIELDS = (
    "supplier_name",
    "supplier_tax_id",
    "invoice_no",
    "invoice_date",
    "currency",
    "subtotal",
    "vat",
    "total",
)


@dataclass
class Context:
    suppliers_by_tax: dict
    suppliers_by_name: dict
    purchase_orders: dict
    ledger: object
    today: date
    tolerance: float = 0.01
    date_window_days: int = 90


def _norm(text: str | None) -> str:
    return " ".join((text or "").lower().split())


def validate(inv: dict, ctx: Context) -> tuple[str, str | None, dict]:
    """Return (outcome, reason_code, detail).

    outcome is POSTED, PENDING_APPROVAL or EXCEPTION. The first failing check
    wins, so the reason code names the first thing a human should look at.
    """
    missing = [f for f in REQUIRED_FIELDS if inv.get(f) in (None, "")]
    if missing:
        return "EXCEPTION", "EXTRACTION_INCOMPLETE", {"missing": missing}

    supplier = ctx.suppliers_by_tax.get(inv["supplier_tax_id"]) or \
        ctx.suppliers_by_name.get(_norm(inv["supplier_name"]))
    if supplier is None:
        return "EXCEPTION", "UNKNOWN_SUPPLIER", {
            "supplier_name": inv["supplier_name"],
            "supplier_tax_id": inv["supplier_tax_id"],
        }

    if ctx.ledger.invoice_number_seen(supplier["supplier_id"], inv["invoice_no"]):
        return "EXCEPTION", "DUPLICATE_INVOICE", {
            "supplier_id": supplier["supplier_id"],
            "invoice_no": inv["invoice_no"],
        }

    gap = abs(inv["subtotal"] + inv["vat"] - inv["total"])
    if gap > ctx.tolerance:
        return "EXCEPTION", "ARITHMETIC_MISMATCH", {
            "subtotal": inv["subtotal"],
            "vat": inv["vat"],
            "total": inv["total"],
            "difference": round(gap, 2),
        }

    if inv["subtotal"] > 0:
        charged = inv["vat"] / inv["subtotal"]
        master_rate = float(supplier["vat_rate"])
        if abs(charged - master_rate) > 0.001:
            return "EXCEPTION", "VAT_RATE_MISMATCH", {
                "charged_rate": round(charged * 100, 2),
                "master_rate": round(master_rate * 100, 2),
            }

    po_number = inv.get("po_number")
    if not po_number:
        return "EXCEPTION", "MISSING_PO", {"supplier_id": supplier["supplier_id"]}

    po = ctx.purchase_orders.get(po_number)
    if po is None:
        return "EXCEPTION", "PO_NOT_FOUND", {"po_number": po_number}
    if po["status"] != "open":
        return "EXCEPTION", "PO_CLOSED", {"po_number": po_number, "po_status": po["status"]}
    if po["supplier_id"] != supplier["supplier_id"]:
        return "EXCEPTION", "PO_SUPPLIER_MISMATCH", {
            "po_number": po_number,
            "po_supplier": po["supplier_id"],
            "invoice_supplier": supplier["supplier_id"],
        }
    if inv["currency"] != po["currency"]:
        return "EXCEPTION", "CURRENCY_MISMATCH", {
            "invoice_currency": inv["currency"],
            "po_currency": po["currency"],
        }

    available = ctx.ledger.available(po_number, float(po["open_amount"]))
    if inv["total"] > available + ctx.tolerance:
        return "EXCEPTION", "OVER_PO_TOLERANCE", {
            "po_number": po_number,
            "invoice_total": inv["total"],
            "po_remaining": round(available, 2),
        }

    invoice_date = date.fromisoformat(inv["invoice_date"])
    if invoice_date > ctx.today + timedelta(days=1) or \
            invoice_date < ctx.today - timedelta(days=ctx.date_window_days):
        return "EXCEPTION", "DATE_OUT_OF_WINDOW", {
            "invoice_date": inv["invoice_date"],
            "today": ctx.today.isoformat(),
            "window_days": ctx.date_window_days,
        }

    return "POSTED", None, {"supplier_id": supplier["supplier_id"]}
