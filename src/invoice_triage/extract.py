"""Turn a PDF invoice into fields, with retries and a dead-letter path.

Extraction is deliberately rule based: the fixtures are text-layer PDFs with
labelled fields. Scanned invoices need OCR, which is not configured here, so
they are dead-lettered with a reason code instead of being guessed at.
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from typing import Callable

NUMBER = r"([\d,]+\.\d{2})"

PATTERNS = {
    "supplier_name": re.compile(r"^\s*Supplier:\s*(.+)$", re.MULTILINE),
    "supplier_tax_id": re.compile(r"^\s*Supplier Tax ID:\s*([\d\-]+)\s*$", re.MULTILINE),
    "invoice_no": re.compile(r"^\s*Invoice No:\s*([A-Za-z0-9\-/]+)\s*$", re.MULTILINE),
    "invoice_date": re.compile(r"^\s*Invoice Date:\s*(\d{4}-\d{2}-\d{2})\s*$", re.MULTILINE),
    "po_number": re.compile(r"^\s*PO Number:\s*([A-Za-z0-9\-]*)\s*$", re.MULTILINE),
    "currency": re.compile(r"^\s*Currency:\s*([A-Z]{3})\s*$", re.MULTILINE),
    "subtotal": re.compile(r"^\s*Subtotal:\s*" + NUMBER, re.MULTILINE),
    "vat": re.compile(r"^\s*VAT\s*\(\s*(\d+(?:\.\d+)?)%\s*\):\s*" + NUMBER, re.MULTILINE),
    "total": re.compile(r"^\s*Total Due:\s*" + NUMBER, re.MULTILINE),
}


@dataclass
class ExtractionResult:
    text: str = ""
    fields: dict = field(default_factory=dict)
    attempts: int = 0
    errors: list = field(default_factory=list)
    dead_letter: str | None = None


def _money(raw: str) -> float:
    return float(raw.replace(",", ""))


def pdf_to_text(data: bytes, timeout: float) -> tuple[str, str | None]:
    """Run pdftotext. Returns (text, error). error is a short code or None."""
    handle = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
    try:
        handle.write(data)
        handle.close()
        try:
            proc = subprocess.run(
                ["pdftotext", "-layout", handle.name, "-"],
                capture_output=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return "", "timeout"
        except FileNotFoundError:
            return "", "pdftotext_missing"
        if proc.returncode != 0:
            return "", "exit_%d" % proc.returncode
        return proc.stdout.decode("utf-8", "replace"), None
    finally:
        try:
            os.unlink(handle.name)
        except OSError:
            pass


def parse_fields(text: str) -> dict:
    fields: dict = {}
    for name, pattern in PATTERNS.items():
        match = pattern.search(text)
        if not match:
            fields[name] = None
            continue
        if name == "vat":
            fields["vat_rate_charged"] = float(match.group(1)) / 100.0
            fields["vat"] = _money(match.group(2))
        elif name in ("subtotal", "total"):
            fields[name] = _money(match.group(1))
        else:
            value = match.group(1).strip()
            fields[name] = value or None
    return fields


def extract(
    data: bytes,
    max_attempts: int = 3,
    backoff_base_s: float = 0.25,
    timeout_s: float = 10.0,
    reader: Callable[[bytes, float], tuple[str, str | None]] = pdf_to_text,
    sleeper: Callable[[float], None] = time.sleep,
) -> ExtractionResult:
    """Extract with bounded retries.

    A timeout, a non-zero exit or empty text is treated as transient and
    retried with exponential backoff. Once attempts are exhausted the file is
    dead-lettered: empty text means there is no text layer (needs OCR), a
    failed read means the file itself is unusable.
    """
    result = ExtractionResult()
    last_error: str | None = None
    for attempt in range(1, max_attempts + 1):
        result.attempts = attempt
        text, error = reader(data, timeout_s)
        if error is None and text.strip():
            result.text = text
            result.fields = parse_fields(text)
            return result
        last_error = error or "empty_text"
        result.errors.append(last_error)
        if attempt < max_attempts:
            sleeper(backoff_base_s * (2 ** (attempt - 1)))
    if last_error == "empty_text":
        result.dead_letter = "NO_TEXT_LAYER"
    elif last_error in ("timeout", "pdftotext_missing"):
        result.dead_letter = "EXTRACTOR_UNAVAILABLE"
    else:
        result.dead_letter = "CORRUPT_ATTACHMENT"
    return result
