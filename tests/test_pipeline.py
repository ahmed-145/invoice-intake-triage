"""Tests for the invoice intake pipeline.

Run with:  PYTHONPATH=src python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from invoice_triage import make_fixtures as fx
from invoice_triage.config import Config
from invoice_triage.extract import extract, parse_fields, pdf_to_text
from invoice_triage.ledger import Ledger, hash_token
from invoice_triage.masterdata import load_purchase_orders, load_suppliers
from invoice_triage.pipeline import approve, reject, run
from invoice_triage.validate import Context, validate

AS_OF = date(2026, 12, 9)
THRESHOLD = 10000.0


def make_config(tmp: Path) -> Config:
    return Config(master_data=REPO / "master_data", ledger_path=tmp / "ledger" / "invoices.db")


def context(cfg: Config, ledger: Ledger) -> Context:
    by_tax, by_name = load_suppliers(cfg.master_data / "suppliers.csv")
    return Context(
        suppliers_by_tax=by_tax,
        suppliers_by_name=by_name,
        purchase_orders=load_purchase_orders(cfg.master_data / "purchase_orders.csv"),
        ledger=ledger,
        today=AS_OF,
        tolerance=cfg.tolerance_abs,
        date_window_days=cfg.date_window_days,
    )


def spec(**overrides) -> dict:
    base = dict(
        idx=1, supplier_id="SUP-001", supplier_name="Nile Textiles Co",
        tax_id="512-345-678", domain="niletextiles.example", invoice_no="INV-TEST-1",
        date="2026-11-14", subtotal=4200.00, vat=588.00, total=4788.00, currency="EGP",
        po="PO-1001", expected="POSTED", reason=None, kind="clean", vat_rate=14.0, note="",
    )
    base.update(overrides)
    return base


def write_inbox(directory: Path, specs: list[dict]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for item in specs:
        attachment = (f"{item['invoice_no']}.pdf", fx.build_invoice_pdf(item))
        (directory / f"{item['idx']:03d}-{item['invoice_no']}.eml").write_bytes(
            fx.build_email(item, attachment))


class ExtractionTests(unittest.TestCase):
    def test_labelled_fields_are_parsed_from_a_text_layer_pdf(self):
        text, error = pdf_to_text(fx.build_invoice_pdf(spec()), 10)
        self.assertIsNone(error)
        fields = parse_fields(text)
        self.assertEqual(fields["invoice_no"], "INV-TEST-1")
        self.assertEqual(fields["po_number"], "PO-1001")
        self.assertAlmostEqual(fields["subtotal"], 4200.00)
        self.assertAlmostEqual(fields["vat"], 588.00)
        self.assertAlmostEqual(fields["total"], 4788.00)
        self.assertAlmostEqual(fields["vat_rate_charged"], 0.14)

    def test_transient_read_failure_is_retried_then_succeeds(self):
        good = fx.build_invoice_pdf(spec())
        text, _ = pdf_to_text(good, 10)
        calls = {"n": 0}

        def flaky(data, timeout):
            calls["n"] += 1
            if calls["n"] < 3:
                return "", "timeout"
            return text, None

        result = extract(good, max_attempts=3, sleeper=lambda s: None, reader=flaky)
        self.assertEqual(result.attempts, 3)
        self.assertEqual(result.errors, ["timeout", "timeout"])
        self.assertIsNone(result.dead_letter)
        self.assertEqual(result.fields["invoice_no"], "INV-TEST-1")

    def test_exhausted_retries_dead_letter_a_corrupt_file(self):
        result = extract(b"not a pdf", max_attempts=3, sleeper=lambda s: None,
                         reader=lambda data, timeout: ("", "exit_1"))
        self.assertEqual(result.attempts, 3)
        self.assertEqual(result.dead_letter, "CORRUPT_ATTACHMENT")

    def test_empty_text_layer_dead_letters_as_needs_ocr(self):
        result = extract(b"%PDF-1.4", max_attempts=3, sleeper=lambda s: None,
                         reader=lambda data, timeout: ("", None))
        self.assertEqual(result.attempts, 3)
        self.assertEqual(result.dead_letter, "NO_TEXT_LAYER")


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg = make_config(self.tmp)
        self.ledger = Ledger(self.cfg.ledger_path)
        self.ctx = context(self.cfg, self.ledger)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_clean_invoice_posts(self):
        outcome, reason, detail = validate(parse_fields(pdf_to_text(
            fx.build_invoice_pdf(spec()), 10)[0]), self.ctx)
        self.assertEqual((outcome, reason), ("POSTED", None))
        self.assertEqual(detail["supplier_id"], "SUP-001")

    def test_vat_rate_mismatch_is_caught(self):
        fields = parse_fields(pdf_to_text(fx.build_invoice_pdf(
            spec(subtotal=10000.00, vat=1300.00, total=11300.00, vat_rate=13.0)), 10)[0])
        outcome, reason, detail = validate(fields, self.ctx)
        self.assertEqual(reason, "VAT_RATE_MISMATCH")
        self.assertEqual(detail["charged_rate"], 13.0)
        self.assertEqual(detail["master_rate"], 14.0)

    def test_arithmetic_mismatch_is_caught(self):
        fields = parse_fields(pdf_to_text(fx.build_invoice_pdf(
            spec(subtotal=5000.00, vat=700.00, total=5800.00)), 10)[0])
        _, reason, detail = validate(fields, self.ctx)
        self.assertEqual(reason, "ARITHMETIC_MISMATCH")
        self.assertEqual(detail["difference"], 100.0)

    def test_unknown_supplier_is_caught(self):
        fields = parse_fields(pdf_to_text(fx.build_invoice_pdf(
            spec(supplier_id="SUP-999", supplier_name="Horus Trading LLC",
                 tax_id="771-882-993")), 10)[0])
        _, reason, _ = validate(fields, self.ctx)
        self.assertEqual(reason, "UNKNOWN_SUPPLIER")

    def test_closed_po_is_caught(self):
        fields = parse_fields(pdf_to_text(fx.build_invoice_pdf(
            spec(po="PO-1008", subtotal=1500.00, vat=210.00, total=1710.00)), 10)[0])
        _, reason, _ = validate(fields, self.ctx)
        self.assertEqual(reason, "PO_CLOSED")

    def test_pending_invoice_reserves_po_value(self):
        """Two invoices cannot both fit under one PO: the second is held."""
        po_supplier = dict(supplier_id="SUP-002", supplier_name="Cairo Print & Packaging",
                           tax_id="514-220-119", domain="cairopriant.example")
        first = parse_fields(pdf_to_text(fx.build_invoice_pdf(
            spec(invoice_no="INV-A", po="PO-1007", subtotal=1754.39, vat=245.61,
                 total=2000.00, **po_supplier)), 10)[0])
        self.ledger.record({
            "idempotency_key": "key-a", "invoice_no": "INV-A", "supplier_id": "SUP-002",
            "supplier_name": "Cairo Print & Packaging", "invoice_date": "2026-12-01",
            "subtotal": 1754.39, "vat": 245.61, "total": 2000.00, "currency": "EGP",
            "po_number": "PO-1007", "status": "PENDING_APPROVAL", "reason_code": None,
            "reason_detail": "{}", "source_email": "x.eml", "attachment_sha": "a",
            "attempts": 1, "received_at": "", "processed_at": "",
        })
        second = parse_fields(pdf_to_text(fx.build_invoice_pdf(
            spec(invoice_no="INV-B", po="PO-1007", subtotal=1754.39, vat=245.61,
                 total=2000.00, **po_supplier)), 10)[0])
        outcome, reason, detail = validate(second, self.ctx)
        self.assertEqual(outcome, "EXCEPTION")
        self.assertEqual(reason, "OVER_PO_TOLERANCE")
        self.assertEqual(detail["po_remaining"], 1000.00)


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg = make_config(self.tmp)
        self.inbox = self.tmp / "inbox"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_rerun_posts_nothing_twice(self):
        write_inbox(self.inbox, [spec(idx=1), spec(idx=2, invoice_no="INV-TEST-2",
                                                subtotal=1000.00, vat=140.00, total=1140.00)])
        first = run(self.inbox, self.tmp / "runs", "run-1", self.cfg.ledger_path, AS_OF,
                    THRESHOLD, self.cfg)
        second = run(self.inbox, self.tmp / "runs", "run-2", self.cfg.ledger_path, AS_OF,
                     THRESHOLD, self.cfg)
        self.assertEqual(first["metrics"]["posted"], 2)
        self.assertEqual(second["metrics"]["posted"], 0)
        self.assertEqual(second["metrics"]["skipped_duplicate_delivery"], 2)
        ledger = Ledger(self.cfg.ledger_path)
        self.assertEqual(ledger.counts()["POSTED"]["count"], 2)
        # The PO was drawn down once, not twice.
        self.assertAlmostEqual(ledger.drawn("PO-1001"), 4788.00 + 1140.00)

    def test_approval_token_is_single_use(self):
        write_inbox(self.inbox, [spec(subtotal=12450.00, vat=1743.00, total=14193.00,
                                      po="PO-1002", supplier_id="SUP-002",
                                      supplier_name="Cairo Print & Packaging",
                                      tax_id="514-220-119",
                                      domain="cairopriant.example")])
        payload = run(self.inbox, self.tmp / "runs", "run-1", self.cfg.ledger_path, AS_OF,
                      THRESHOLD, self.cfg)
        token = payload["items"][0]["approval_token"]
        self.assertIsNotNone(token)
        first = approve(token, "Reviewer", "checked", self.cfg.ledger_path, self.cfg)
        self.assertTrue(first["ok"])
        second = approve(token, "Reviewer", "again", self.cfg.ledger_path, self.cfg)
        self.assertFalse(second["ok"])
        self.assertEqual(second["error"], "token_already_used")
        self.assertEqual(Ledger(self.cfg.ledger_path).counts()["POSTED"]["count"], 1)

    def test_rejection_never_posts(self):
        write_inbox(self.inbox, [spec(subtotal=12450.00, vat=1743.00, total=14193.00,
                                      po="PO-1002", supplier_id="SUP-002",
                                      supplier_name="Cairo Print & Packaging",
                                      tax_id="514-220-119",
                                      domain="cairopriant.example")])
        payload = run(self.inbox, self.tmp / "runs", "run-1", self.cfg.ledger_path, AS_OF,
                      THRESHOLD, self.cfg)
        result = reject(payload["items"][0]["approval_token"], "Reviewer", "wrong qty",
                        self.cfg.ledger_path)
        self.assertTrue(result["ok"])
        counts = Ledger(self.cfg.ledger_path).counts()
        self.assertNotIn("POSTED", counts)
        self.assertEqual(counts["REJECTED"]["count"], 1)


class FixtureSuiteTests(unittest.TestCase):
    """The whole synthetic batch must land on its recorded expectations."""

    def test_every_fixture_lands_on_its_expected_outcome(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            inbox = tmp / "inbox"
            expected_csv = tmp / "expected.csv"
            fx.write_fixtures(inbox, expected_csv)
            cfg = make_config(tmp)
            payload = run(inbox, tmp / "runs", "run-1", cfg.ledger_path, AS_OF, THRESHOLD, cfg)

            with open(expected_csv, newline="", encoding="utf-8") as handle:
                expected = list(csv.DictReader(handle))
            actual = {item["email"]: item for item in payload["items"]}

            for row in expected:
                item = actual[row["email"]]
                if row["expected_status"] == "SKIPPED_DUPLICATE_DELIVERY":
                    self.assertTrue(item["skipped_duplicate_delivery"], row["email"])
                    continue
                self.assertEqual(item["status"], row["expected_status"], row["email"])
                self.assertEqual(item["reason_code"] or "", row["expected_reason"], row["email"])

            metrics = payload["metrics"]
            self.assertEqual(metrics["emails"], 26)
            self.assertEqual(metrics["posted"], 9)
            self.assertEqual(metrics["pending_approval"], 3)
            self.assertEqual(metrics["exceptions"], 11)
            self.assertEqual(metrics["dead_letters"], 2)
            self.assertEqual(metrics["skipped_duplicate_delivery"], 1)
            self.assertEqual(metrics["retries_used"], 4)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
