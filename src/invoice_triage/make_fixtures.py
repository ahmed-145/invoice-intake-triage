"""Build the synthetic inbox: 25 supplier invoice emails plus one redelivery.

Every invoice is a deterministic fixture with an expected outcome recorded in
fixtures/expected-outcomes.csv, and the test suite asserts the pipeline agrees
with it. Nothing here is real customer data.
"""
from __future__ import annotations

import argparse
import csv
import email.policy
import io
import os
import subprocess
import tempfile
from email.message import EmailMessage
from email.utils import format_datetime
from datetime import datetime, timedelta, timezone
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

SUPPLIERS = {
    "SUP-001": ("Nile Textiles Co", "512-345-678", "niletextiles.example"),
    "SUP-002": ("Cairo Print & Packaging", "514-220-119", "cairopriant.example"),
    "SUP-003": ("Delta Plastics Industries", "517-884-203", "deltaplastics.example"),
    "SUP-004": ("Alexandria Fasteners", "519-117-462", "alexfasteners.example"),
    "SUP-005": ("Red Sea Electronics", "521-663-908", "redseaelectronics.example"),
}

AP_MAILBOX = "ap@delta-trading.example"
MAIL_DATE = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)


def _spec(idx, supplier, invoice_no, date, subtotal, vat, total, po, expected,
          reason=None, kind="clean", currency="EGP", vat_rate=14.0,
          supplier_name=None, tax_id=None, note=""):
    name, tax, domain = SUPPLIERS.get(supplier, (supplier_name, tax_id, "horustrading.example"))
    return dict(
        idx=idx, supplier_id=supplier, supplier_name=name, tax_id=tax, domain=domain,
        invoice_no=invoice_no, date=date, subtotal=subtotal, vat=vat, total=total,
        currency=currency, po=po, expected=expected, reason=reason, kind=kind,
        vat_rate=vat_rate, note=note,
    )


SPECS = [
    _spec(1, "SUP-001", "INV-2026-1101", "2026-11-14", 4200.00, 588.00, 4788.00, "PO-1001", "POSTED"),
    _spec(2, "SUP-002", "INV-2026-1102", "2026-11-18", 12450.00, 1743.00, 14193.00, "PO-1002", "PENDING_APPROVAL",
          "ABOVE_APPROVAL_THRESHOLD", note="clean but above the 10,000 EGP threshold"),
    _spec(3, "SUP-003", "INV-2026-1103", "2026-11-20", 3100.00, 434.00, 3534.00, "PO-1003", "POSTED"),
    _spec(4, "SUP-001", "INV-2026-1104", "2026-11-22", 8750.00, 1225.00, 9975.00, "PO-1001", "POSTED"),
    _spec(5, "SUP-004", "INV-2026-1105", "2026-11-24", 1980.00, 277.20, 2257.20, "PO-1004", "POSTED"),
    _spec(6, "SUP-002", "INV-2026-1106", "2026-11-25", 6300.00, 882.00, 7182.00, "PO-1002", "POSTED"),
    _spec(7, "SUP-005", "INV-2026-1107", "2026-11-26", 15000.00, 2100.00, 17100.00, "PO-1005", "PENDING_APPROVAL",
          "ABOVE_APPROVAL_THRESHOLD", note="largest invoice of the batch"),
    _spec(8, "SUP-003", "INV-2026-1108", "2026-11-27", 2400.00, 336.00, 2736.00, "PO-1003", "POSTED"),
    _spec(9, "SUP-004", "INV-2026-1109", "2026-11-28", 5600.00, 784.00, 6384.00, "PO-1004", "POSTED"),
    _spec(10, "SUP-001", "INV-2026-1110", "2026-11-29", 9900.00, 1386.00, 11286.00, "PO-1001", "PENDING_APPROVAL",
          "ABOVE_APPROVAL_THRESHOLD", note="clean but above the threshold"),
    _spec(11, "SUP-005", "INV-2026-1111", "2026-11-30", 4750.00, 665.00, 5415.00, "PO-1005", "POSTED"),
    _spec(12, "SUP-003", "INV-2026-1112", "2026-12-01", 7800.00, 1092.00, 8892.00, "PO-1006", "POSTED"),
    _spec(13, "SUP-002", "INV-2026-1102", "2026-12-02", 6000.00, 840.00, 6840.00, "PO-1002", "EXCEPTION",
          "DUPLICATE_INVOICE", note="same invoice number as #2, different amount"),
    _spec(14, "SUP-999", "INV-2026-1131", "2026-12-02", 3500.00, 490.00, 3990.00, "PO-1001", "EXCEPTION",
          "UNKNOWN_SUPPLIER", supplier_name="Horus Trading LLC", tax_id="771-882-993",
          note="supplier not in master data"),
    _spec(15, "SUP-004", "INV-2026-1132", "2026-12-02", 10000.00, 1300.00, 11300.00, "PO-1004", "EXCEPTION",
          "VAT_RATE_MISMATCH", vat_rate=13.0, note="13% VAT charged instead of 14%"),
    _spec(16, "SUP-001", "INV-2026-1133", "2026-12-03", 5000.00, 700.00, 5800.00, "PO-1001", "EXCEPTION",
          "ARITHMETIC_MISMATCH", note="subtotal + VAT does not equal the stated total"),
    _spec(17, "SUP-003", "INV-2026-1134", "2026-12-03", 2000.00, 280.00, 2280.00, "PO-9999", "EXCEPTION",
          "PO_NOT_FOUND", note="references a PO that does not exist"),
    _spec(18, "SUP-002", "INV-2026-1135", "2026-12-04", 3947.37, 552.63, 4500.00, "PO-1007", "EXCEPTION",
          "OVER_PO_TOLERANCE", note="PO-1007 only has 3,000.00 EGP open"),
    _spec(19, "SUP-005", "INV-2026-1136", "2026-12-04", 1500.00, 210.00, 1710.00, "", "EXCEPTION",
          "MISSING_PO", note="no PO reference on the invoice"),
    _spec(20, "SUP-001", "INV-2026-1137", "2026-12-04", 2600.00, 364.00, 2964.00, "PO-1001", "DEAD_LETTER",
          "NO_TEXT_LAYER", kind="scanned", note="scanned image, no text layer, OCR not configured"),
    _spec(21, "SUP-003", "INV-2026-1138", "2026-12-04", 1800.00, 252.00, 2052.00, "PO-1003", "DEAD_LETTER",
          "CORRUPT_ATTACHMENT", kind="corrupt", note="attachment truncated in transit"),
    _spec(22, "SUP-002", "INV-2026-1139", "2027-03-01", 5000.00, 700.00, 5700.00, "PO-1010", "EXCEPTION",
          "DATE_OUT_OF_WINDOW", note="dated in the future"),
    _spec(23, "SUP-001", "INV-2026-1140", "2026-12-05", 1500.00, 210.00, 1710.00, "PO-1008", "EXCEPTION",
          "PO_CLOSED", note="PO-1008 is closed"),
    _spec(24, "SUP-005", "INV-2026-1141", "2026-12-05", 2000.00, 280.00, 2280.00, "PO-1009", "EXCEPTION",
          "CURRENCY_MISMATCH", currency="USD", note="USD invoice against an EGP purchase order"),
    _spec(25, "SUP-004", "INV-2026-1142", "2026-12-06", 4200.00, 588.00, 4788.00, "PO-1004", "EXCEPTION",
          "NO_PDF_ATTACHMENT", kind="xlsx", note="spreadsheet instead of a PDF"),
]

LINE_ITEMS = [
    ("Goods supplied per purchase order", "1", None),
    ("Freight and handling", "1", None),
    ("Packaging materials", "1", None),
]


def _money(value: float) -> str:
    return f"{value:,.2f}"


def build_invoice_pdf(spec: dict) -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    y = height - 60

    def text(line: str, size: int = 10, font: str = "Helvetica", dy: int = 16) -> None:
        nonlocal y
        pdf.setFont(font, size)
        pdf.drawString(60, y, line)
        y -= dy

    text(spec["supplier_name"], size=15, font="Helvetica-Bold", dy=22)
    text("TAX INVOICE", size=11, font="Helvetica-Bold", dy=14)
    text(f"Supplier: {spec['supplier_name']}")
    text(f"Supplier Tax ID: {spec['tax_id']}")
    text(f"Invoice No: {spec['invoice_no']}")
    text(f"Invoice Date: {spec['date']}")
    text(f"PO Number: {spec['po']}")
    text(f"Currency: {spec['currency']}")
    y -= 6
    text("Description                                 Qty      Unit price        Amount",
         size=9, font="Helvetica-Bold")
    share = round(spec["subtotal"] / 3, 2)
    for index, (label, qty, _) in enumerate(LINE_ITEMS):
        amount = share if index < 2 else round(spec["subtotal"] - 2 * share, 2)
        text(f"{label:<42}{qty:>4}{_money(amount):>16}{_money(amount):>16}", size=9)
    y -= 4
    text(f"Subtotal: {_money(spec['subtotal'])} {spec['currency']}")
    text(f"VAT ({spec['vat_rate']:.0f}%): {_money(spec['vat'])} {spec['currency']}")
    text(f"Total Due: {_money(spec['total'])} {spec['currency']}", font="Helvetica-Bold")
    y -= 10
    text("Payment terms: 30 days from invoice date", size=9)
    text("This is a synthetic document generated for a public reference build.", size=8)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _scanned_variant(pdf_bytes: bytes) -> bytes:
    """Render the invoice to a PNG and wrap it in a PDF with no text layer."""
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "source.pdf"
        source.write_bytes(pdf_bytes)
        subprocess.run(["pdftoppm", "-png", "-r", "110", str(source), str(Path(tmp) / "page")],
                       check=True, capture_output=True)
        page = sorted(Path(tmp).glob("page*.png"))[0]
        buffer = io.BytesIO()
        width, height = A4
        pdf = canvas.Canvas(buffer, pagesize=A4)
        pdf.drawImage(ImageReader(str(page)), 0, 0, width=width, height=height)
        pdf.showPage()
        pdf.save()
        return buffer.getvalue()


def _corrupt_variant(pdf_bytes: bytes) -> bytes:
    """Truncate the file the way a broken mail relay does."""
    return pdf_bytes[: max(64, int(len(pdf_bytes) * 0.2))]


def build_email(spec: dict, attachment: tuple[str, bytes] | None) -> bytes:
    message = EmailMessage()
    message["From"] = f"{spec['supplier_name']} <billing@{spec['domain']}>"
    message["To"] = AP_MAILBOX
    message["Subject"] = f"Invoice {spec['invoice_no']} - {spec['supplier_name']}"
    message["Date"] = format_datetime(MAIL_DATE + timedelta(minutes=spec["idx"] * 7))
    message["Message-ID"] = f"<{spec['invoice_no'].lower()}@{spec['domain']}>"
    message.set_content(
        "Hello,\n\nPlease find our invoice attached.\n\n"
        "Regards,\nAccounts Receivable\n" + spec["supplier_name"]
    )
    if attachment:
        filename, content = attachment
        if filename.endswith(".pdf"):
            message.add_attachment(content, maintype="application", subtype="pdf",
                                   filename=filename)
        else:
            message.add_attachment(
                content,
                maintype="application",
                subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                filename=filename,
            )
    return message.as_bytes()


def write_fixtures(inbox: Path, expected_csv: Path) -> list[dict]:
    inbox.mkdir(parents=True, exist_ok=True)
    for stale in inbox.glob("*.eml"):
        stale.unlink()

    rows = []
    for spec in SPECS:
        pdf = build_invoice_pdf(spec)
        if spec["kind"] == "scanned":
            attachment = (f"{spec['invoice_no']}.pdf", _scanned_variant(pdf))
        elif spec["kind"] == "corrupt":
            attachment = (f"{spec['invoice_no']}.pdf", _corrupt_variant(pdf))
        elif spec["kind"] == "xlsx":
            attachment = (f"{spec['invoice_no']}.xlsx", b"PK\x03\x04synthetic-placeholder")
        else:
            attachment = (f"{spec['invoice_no']}.pdf", pdf)

        raw = build_email(spec, attachment)
        name = f"{spec['idx']:03d}-{spec['invoice_no']}.eml"
        (inbox / name).write_bytes(raw)
        rows.append({
            "email": name,
            "invoice_no": spec["invoice_no"],
            "supplier": spec["supplier_name"],
            "total": f"{spec['total']:.2f}",
            "currency": spec["currency"],
            "expected_status": spec["expected"],
            "expected_reason": spec["reason"] or "",
            "note": spec["note"],
        })

    # One email delivered twice, byte for byte: the idempotency gate must skip it.
    first = (inbox / "001-INV-2026-1101.eml").read_bytes()
    (inbox / "026-redelivery-INV-2026-1101.eml").write_bytes(first)
    rows.append({
        "email": "026-redelivery-INV-2026-1101.eml",
        "invoice_no": "INV-2026-1101",
        "supplier": "Nile Textiles Co",
        "total": "4788.00",
        "currency": "EGP",
        "expected_status": "SKIPPED_DUPLICATE_DELIVERY",
        "expected_reason": "",
        "note": "identical bytes to 001, must not post twice",
    })

    expected_csv.parent.mkdir(parents=True, exist_ok=True)
    with open(expected_csv, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the synthetic inbox")
    parser.add_argument("--inbox", default="inbox")
    parser.add_argument("--expected", default="fixtures/expected-outcomes.csv")
    args = parser.parse_args()
    rows = write_fixtures(Path(args.inbox), Path(args.expected))
    print(f"wrote {len(rows)} emails to {args.inbox} and expectations to {args.expected}")


if __name__ == "__main__":
    main()
