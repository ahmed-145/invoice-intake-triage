"""Pipeline: intake -> extract -> validate -> post or hold -> digest.

CLI
  python -m invoice_triage.pipeline run --inbox inbox --run-id 2026-12-09-run-1
  python -m invoice_triage.pipeline approve --token TOKEN --approver "Name"
  python -m invoice_triage.pipeline reject  --token TOKEN --approver "Name" --note "..."
  python -m invoice_triage.pipeline queue
  python -m invoice_triage.pipeline ledger
"""
from __future__ import annotations

import argparse
import csv
import json
import secrets
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

from .config import DEFAULT, Config
from .digest import write as write_digest
from .extract import extract
from .ledger import Ledger, hash_token
from .mailbox import EmailItem, iter_emails
from .masterdata import load_purchase_orders, load_suppliers
from .validate import Context, validate

CSV_FIELDS = [
    "invoice_no", "supplier_id", "supplier_name", "invoice_date", "subtotal", "vat",
    "total", "currency", "po_number", "status", "reason_code", "source_email",
    "attempts", "processed_at",
]


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return ordered[index]


def _context(cfg: Config, as_of: date, ledger: Ledger) -> Context:
    by_tax, by_name = load_suppliers(cfg.master_data / "suppliers.csv")
    orders = load_purchase_orders(cfg.master_data / "purchase_orders.csv")
    return Context(
        suppliers_by_tax=by_tax,
        suppliers_by_name=by_name,
        purchase_orders=orders,
        ledger=ledger,
        today=as_of,
        tolerance=cfg.tolerance_abs,
        date_window_days=cfg.date_window_days,
    )


def _email_key(item: EmailItem) -> str:
    """Idempotency key for an email with no usable attachment."""
    import hashlib
    return hashlib.sha256(item.path.read_bytes()).hexdigest()


def process_one(item: EmailItem, ledger: Ledger, ctx: Context, threshold: float,
                cfg: Config) -> dict:
    started = time.perf_counter()
    record = {
        "email": item.path.name,
        "subject": item.subject,
        "sender": item.sender,
        "attachment": None,
        "sha256": None,
        "invoice_no": None,
        "supplier_id": None,
        "supplier_name": None,
        "po_number": None,
        "total": None,
        "currency": None,
        "status": None,
        "reason_code": None,
        "reason_detail": {},
        "attempts": 0,
        "extraction_chars": 0,
        "skipped_duplicate_delivery": False,
        "approval_token": None,
    }

    def stamp() -> dict:
        record["duration_ms"] = round((time.perf_counter() - started) * 1000, 2)
        return record

    pdfs = item.pdf_attachments
    if not pdfs:
        key = _email_key(item)
        existing = ledger.seen(key)
        if existing is not None:
            record["skipped_duplicate_delivery"] = True
            record["invoice_no"] = existing["invoice_no"]
            record["supplier_name"] = existing["supplier_name"]
            record["status"] = existing["status"]
            record["reason_code"] = existing["reason_code"]
            return stamp()
        record["status"] = "EXCEPTION"
        record["reason_code"] = "NO_PDF_ATTACHMENT"
        record["reason_detail"] = {"attachments": [a.filename for a in item.attachments]}
        record["invoice_no"] = f"unparsed:{item.path.stem}"
        ledger.record(_row(record, key, None, item))
        return stamp()

    attachment = pdfs[0]
    record["attachment"] = attachment.filename
    record["sha256"] = attachment.sha256

    existing = ledger.seen(attachment.sha256)
    if existing is not None:
        record["skipped_duplicate_delivery"] = True
        record["invoice_no"] = existing["invoice_no"]
        record["supplier_name"] = existing["supplier_name"]
        record["status"] = existing["status"]
        record["reason_code"] = existing["reason_code"]
        return stamp()

    result = extract(
        attachment.content,
        max_attempts=cfg.max_attempts,
        backoff_base_s=cfg.backoff_base_s,
        timeout_s=cfg.pdf_timeout_s,
    )
    record["attempts"] = result.attempts
    record["extraction_chars"] = len(result.text)

    if result.dead_letter:
        record["status"] = "DEAD_LETTER"
        record["reason_code"] = result.dead_letter
        record["reason_detail"] = {"errors": result.errors, "attempts": result.attempts}
        record["invoice_no"] = f"unparsed:{attachment.filename}"
        ledger.record(_row(record, attachment.sha256, attachment.sha256, item))
        return stamp()

    inv = result.fields
    record.update({
        "invoice_no": inv.get("invoice_no") or f"unparsed:{attachment.filename}",
        "supplier_name": inv.get("supplier_name"),
        "invoice_date": inv.get("invoice_date"),
        "subtotal": inv.get("subtotal"),
        "vat": inv.get("vat"),
        "total": inv.get("total"),
        "currency": inv.get("currency"),
        "po_number": inv.get("po_number"),
    })

    outcome, reason, detail = validate(inv, ctx)
    record["reason_code"] = reason
    record["reason_detail"] = detail
    if detail.get("supplier_id"):
        record["supplier_id"] = detail["supplier_id"]

    if outcome == "POSTED" and ((inv["currency"] != "EGP") or (inv["total"] >= threshold)):
        outcome = "PENDING_APPROVAL"
        record["reason_code"] = "ABOVE_APPROVAL_THRESHOLD"
        record["reason_detail"] = {
            "total": inv["total"],
            "currency": inv["currency"],
            "threshold_egp": threshold,
        }

    record["status"] = outcome
    row = _row(record, attachment.sha256, attachment.sha256, item)
    if outcome == "POSTED":
        ledger.post(row)
        return stamp()

    ledger.record(row)
    if outcome == "PENDING_APPROVAL":
        token = secrets.token_urlsafe(9)
        record["approval_token"] = token
        ledger.open_approval(hash_token(token), row, _now())
    return stamp()


def _row(record: dict, key: str, sha: str | None, item: EmailItem) -> dict:
    return {
        "idempotency_key": key,
        "invoice_no": record["invoice_no"],
        "supplier_id": record.get("supplier_id"),
        "supplier_name": record.get("supplier_name"),
        "invoice_date": record.get("invoice_date"),
        "subtotal": record.get("subtotal"),
        "vat": record.get("vat"),
        "total": record.get("total"),
        "currency": record.get("currency"),
        "po_number": record.get("po_number"),
        "status": record["status"] or "",
        "reason_code": record.get("reason_code"),
        "reason_detail": json.dumps(record.get("reason_detail") or {}),
        "source_email": item.path.name,
        "attachment_sha": sha,
        "attempts": record.get("attempts", 0),
        "received_at": item.received_at,
        "processed_at": _now(),
    }


def _write_csv(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def run(inbox: Path, out_dir: Path, run_id: str, ledger_path: Path, as_of: date,
        threshold: float, cfg: Config = DEFAULT) -> dict:
    ledger = Ledger(ledger_path)
    ctx = _context(cfg, as_of, ledger)

    wall_start = time.perf_counter()
    cpu_start = time.process_time()
    items = [process_one(item, ledger, ctx, threshold, cfg) for item in iter_emails(inbox)]
    wall = time.perf_counter() - wall_start
    cpu = time.process_time() - cpu_start

    latencies = [i["duration_ms"] for i in items]
    ledger_rows = ledger.all_rows()
    metrics = {
        "run_id": run_id,
        "as_of": as_of.isoformat(),
        "threshold_egp": threshold,
        "emails": len(items),
        "attachments": sum(1 for i in items if i["attachment"]),
        "posted": sum(1 for i in items if i["status"] == "POSTED" and not i["skipped_duplicate_delivery"]),
        "pending_approval": sum(1 for i in items if i["status"] == "PENDING_APPROVAL" and not i["skipped_duplicate_delivery"]),
        "exceptions": sum(1 for i in items if i["status"] == "EXCEPTION" and not i["skipped_duplicate_delivery"]),
        "dead_letters": sum(1 for i in items if i["status"] == "DEAD_LETTER" and not i["skipped_duplicate_delivery"]),
        "skipped_duplicate_delivery": sum(1 for i in items if i["skipped_duplicate_delivery"]),
        "retries_used": sum(max(0, i["attempts"] - 1) for i in items),
        "wall_clock_s": round(wall, 3),
        "cpu_s": round(cpu, 3),
        "latency_p50_ms": round(_percentile(latencies, 0.5), 2),
        "latency_p95_ms": round(_percentile(latencies, 0.95), 2),
        "latency_max_ms": round(max(latencies) if latencies else 0.0, 2),
        "ledger_bytes": ledger_path.stat().st_size if ledger_path.exists() else 0,
        "ledger_rows": len(ledger_rows),
    }

    run_dir = out_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "run_id": run_id,
        "as_of": as_of.isoformat(),
        "threshold": threshold,
        "items": items,
        "metrics": metrics,
        "cumulative": ledger.counts(),
        "posted_value_by_currency": ledger.posted_value_by_currency(),
    }
    (run_dir / "run-log.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    _write_csv(run_dir / "ledger-export.csv", [dict(r) for r in ledger_rows])
    _write_csv(run_dir / "exceptions.csv",
               [dict(r) for r in ledger_rows if r["status"] in ("EXCEPTION", "DEAD_LETTER")])
    _write_csv(run_dir / "approvals-pending.csv",
               [dict(r) for r in ledger_rows if r["status"] == "PENDING_APPROVAL"])
    write_digest(payload, run_dir)
    return payload


def approve(token: str, approver: str, note: str | None, ledger_path: Path,
            cfg: Config = DEFAULT) -> dict:
    ledger = Ledger(ledger_path)
    approval = ledger.get_approval(hash_token(token))
    if approval is None:
        return {"ok": False, "error": "unknown_token"}
    if approval["used_at"]:
        return {"ok": False, "error": "token_already_used", "used_at": approval["used_at"]}
    row = ledger.seen(approval["idempotency_key"])
    if row is None or row["status"] != "PENDING_APPROVAL":
        return {"ok": False, "error": "not_pending", "status": row["status"] if row else None}

    orders = load_purchase_orders(cfg.master_data / "purchase_orders.csv")
    po = orders.get(row["po_number"])
    if po is None:
        return {"ok": False, "error": "po_missing_at_approval", "po_number": row["po_number"]}
    reserved_others = ledger.reserved(row["po_number"]) - row["total"]
    available = float(po["open_amount"]) - ledger.drawn(row["po_number"]) - reserved_others
    if row["total"] > available + cfg.tolerance_abs:
        return {"ok": False, "error": "OVER_PO_TOLERANCE",
                "po_number": row["po_number"], "invoice_total": row["total"],
                "po_available": round(available, 2)}

    updated = dict(row)
    updated["status"] = "POSTED"
    updated["reason_code"] = None
    ledger.post(updated)
    ledger.close_approval(hash_token(token), "approved", approver, note, _now())
    return {"ok": True, "decision": "approved", "invoice_no": row["invoice_no"],
            "total": row["total"], "currency": row["currency"],
            "po_number": row["po_number"], "approver": approver}


def reject(token: str, approver: str, note: str, ledger_path: Path) -> dict:
    ledger = Ledger(ledger_path)
    approval = ledger.get_approval(hash_token(token))
    if approval is None:
        return {"ok": False, "error": "unknown_token"}
    if approval["used_at"]:
        return {"ok": False, "error": "token_already_used", "used_at": approval["used_at"]}
    row = ledger.seen(approval["idempotency_key"])
    if row is None or row["status"] != "PENDING_APPROVAL":
        return {"ok": False, "error": "not_pending", "status": row["status"] if row else None}
    ledger.update_status(row["idempotency_key"], "REJECTED", "REJECTED_BY_APPROVER")
    ledger.close_approval(hash_token(token), "rejected", approver, note, _now())
    return {"ok": True, "decision": "rejected", "invoice_no": row["invoice_no"],
            "approver": approver, "note": note}


def queue(ledger_path: Path) -> list[dict]:
    ledger = Ledger(ledger_path)
    return [dict(r) for r in ledger.rows_by_status("PENDING_APPROVAL")]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Supplier invoice intake pipeline")
    parser.add_argument("--ledger", default=str(DEFAULT.ledger_path))
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="process an inbox drop folder")
    run_p.add_argument("--inbox", required=True)
    run_p.add_argument("--run-id", required=True)
    run_p.add_argument("--out", default="runs")
    run_p.add_argument("--as-of", default=date.today().isoformat())
    run_p.add_argument("--threshold", type=float, default=10000.0)

    approve_p = sub.add_parser("approve", help="approve a held invoice")
    approve_p.add_argument("--token", required=True)
    approve_p.add_argument("--approver", required=True)
    approve_p.add_argument("--note", default=None)

    reject_p = sub.add_parser("reject", help="reject a held invoice")
    reject_p.add_argument("--token", required=True)
    reject_p.add_argument("--approver", required=True)
    reject_p.add_argument("--note", required=True)

    sub.add_parser("queue", help="list invoices waiting for approval")
    sub.add_parser("ledger", help="print ledger counts")

    args = parser.parse_args(argv)
    ledger_path = Path(args.ledger)

    if args.command == "run":
        payload = run(Path(args.inbox), Path(args.out), args.run_id, ledger_path,
                      date.fromisoformat(args.as_of), args.threshold)
        m = payload["metrics"]
        print(json.dumps({k: m[k] for k in ("emails", "posted", "pending_approval",
                                           "exceptions", "dead_letters",
                                           "skipped_duplicate_delivery", "retries_used",
                                           "wall_clock_s", "cpu_s")}, indent=2))
        print(f"digest: {Path(args.out) / args.run_id / 'digest.md'}")
        return 0

    if args.command == "approve":
        result = approve(args.token, args.approver, args.note, ledger_path)
    elif args.command == "reject":
        result = reject(args.token, args.approver, args.note, ledger_path)
    elif args.command == "queue":
        result = {"pending": [{k: r[k] for k in ("invoice_no", "supplier_name", "total",
                                                "currency", "po_number")}
                              for r in queue(ledger_path)]}
    else:
        result = {"counts": Ledger(ledger_path).counts()}

    print(json.dumps(result, indent=2))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
