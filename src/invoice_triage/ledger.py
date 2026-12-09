"""SQLite ledger: invoices, purchase-order drawdown, approval audit trail."""
from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS invoices (
    idempotency_key  TEXT PRIMARY KEY,
    invoice_no       TEXT NOT NULL,
    supplier_id      TEXT,
    supplier_name    TEXT,
    invoice_date     TEXT,
    subtotal         REAL,
    vat              REAL,
    total            REAL,
    currency         TEXT,
    po_number        TEXT,
    status           TEXT NOT NULL,
    reason_code      TEXT,
    reason_detail    TEXT,
    source_email     TEXT,
    attachment_sha   TEXT,
    attempts         INTEGER DEFAULT 0,
    received_at      TEXT,
    processed_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_invoices_number ON invoices(supplier_id, invoice_no);
CREATE INDEX IF NOT EXISTS idx_invoices_status ON invoices(status);

CREATE TABLE IF NOT EXISTS po_drawdown (
    po_number TEXT PRIMARY KEY,
    drawn     REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS approvals (
    token_hash      TEXT PRIMARY KEY,
    idempotency_key TEXT NOT NULL,
    invoice_no      TEXT,
    decision        TEXT NOT NULL,
    approver        TEXT NOT NULL,
    note            TEXT,
    value           REAL,
    currency        TEXT,
    created_at      TEXT,
    used_at         TEXT
);
"""


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Ledger:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn, conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    # --- reads -----------------------------------------------------------
    def seen(self, idempotency_key: str) -> sqlite3.Row | None:
        with closing(self._connect()) as conn:
            return conn.execute(
                "SELECT * FROM invoices WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()

    def invoice_number_seen(self, supplier_id: str | None, invoice_no: str) -> sqlite3.Row | None:
        with closing(self._connect()) as conn:
            return conn.execute(
                "SELECT * FROM invoices WHERE supplier_id = ? AND invoice_no = ? "
                "AND status IN ('POSTED','PENDING_APPROVAL')",
                (supplier_id, invoice_no),
            ).fetchone()

    def drawn(self, po_number: str) -> float:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT drawn FROM po_drawdown WHERE po_number = ?", (po_number,)
            ).fetchone()
        return float(row["drawn"]) if row else 0.0

    def reserved(self, po_number: str) -> float:
        """Value held by invoices waiting for approval, so two cannot both fit."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(total),0) AS v FROM invoices "
                "WHERE po_number = ? AND status = 'PENDING_APPROVAL'",
                (po_number,),
            ).fetchone()
        return float(row["v"])

    def available(self, po_number: str, open_amount: float) -> float:
        return open_amount - self.drawn(po_number) - self.reserved(po_number)

    def counts(self) -> dict:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS n, COALESCE(SUM(total),0) AS v "
                "FROM invoices GROUP BY status"
            ).fetchall()
        return {r["status"]: {"count": r["n"], "value": round(r["v"], 2)} for r in rows}

    def posted_value_by_currency(self) -> dict:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT currency, COUNT(*) AS n, SUM(total) AS v FROM invoices "
                "WHERE status = 'POSTED' GROUP BY currency"
            ).fetchall()
        return {r["currency"]: {"count": r["n"], "value": round(r["v"], 2)} for r in rows}

    def rows_by_status(self, status: str) -> list[sqlite3.Row]:
        with closing(self._connect()) as conn:
            return conn.execute(
                "SELECT * FROM invoices WHERE status = ? ORDER BY invoice_no", (status,)
            ).fetchall()

    def all_rows(self) -> list[sqlite3.Row]:
        with closing(self._connect()) as conn:
            return conn.execute("SELECT * FROM invoices ORDER BY processed_at").fetchall()

    # --- writes ----------------------------------------------------------
    def record(self, row: dict) -> None:
        cols = ",".join(row.keys())
        marks = ",".join("?" for _ in row)
        with closing(self._connect()) as conn, conn:
            conn.execute(f"INSERT OR REPLACE INTO invoices ({cols}) VALUES ({marks})",
                         tuple(row.values()))

    def post(self, row: dict) -> None:
        """Insert a posted invoice and draw down its PO in one transaction.

        Refuses to post the same idempotency key twice, so a rerun or a double
        approval cannot double-count the drawdown.
        """
        cols = ",".join(row.keys())
        marks = ",".join("?" for _ in row)
        with closing(self._connect()) as conn, conn:
            existing = conn.execute(
                "SELECT status FROM invoices WHERE idempotency_key = ?",
                (row["idempotency_key"],),
            ).fetchone()
            if existing and existing["status"] == "POSTED":
                raise RuntimeError("already posted: %s" % row["idempotency_key"])
            conn.execute(f"INSERT OR REPLACE INTO invoices ({cols}) VALUES ({marks})",
                         tuple(row.values()))
            if row.get("po_number"):
                conn.execute(
                    "INSERT INTO po_drawdown (po_number, drawn) VALUES (?, ?) "
                    "ON CONFLICT(po_number) DO UPDATE SET drawn = drawn + excluded.drawn",
                    (row["po_number"], row["total"]),
                )

    def open_approval(self, token_hash: str, row: dict, created_at: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO approvals (token_hash, idempotency_key, invoice_no, decision, "
                "approver, note, value, currency, created_at, used_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,NULL)",
                (token_hash, row["idempotency_key"], row["invoice_no"], "pending", "",
                 None, row["total"], row["currency"], created_at),
            )

    def get_approval(self, token_hash: str) -> sqlite3.Row | None:
        with closing(self._connect()) as conn:
            return conn.execute(
                "SELECT * FROM approvals WHERE token_hash = ?", (token_hash,)
            ).fetchone()

    def close_approval(self, token_hash: str, decision: str, approver: str,
                       note: str | None, used_at: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "UPDATE approvals SET decision = ?, approver = ?, note = ?, used_at = ? "
                "WHERE token_hash = ?",
                (decision, approver, note, used_at, token_hash),
            )

    def update_status(self, idempotency_key: str, status: str, reason_code: str | None = None) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "UPDATE invoices SET status = ?, reason_code = ? WHERE idempotency_key = ?",
                (status, reason_code, idempotency_key),
            )
